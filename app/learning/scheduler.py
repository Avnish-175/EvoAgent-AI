"""Scheduled Learning Engine (Phase 5.1): periodic, checkpointed, overlap-safe learning cycles."""

from datetime import datetime, timedelta, timezone
import threading
from typing import Any, Callable, Dict, Optional

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import EpisodicMemoryModel, FeedbackModel, ScheduledJobModel
from app.db.session import SessionLocal
from app.learning.consolidator import ExperienceConsolidator
from app.learning.job_manager import BackgroundJobManager
from app.learning.strategy_optimizer import PostgresStrategyOptimizer
from app.memory.semantic import SemanticMemoryStore
from app.services.learning_service import LearningService

logger = get_logger(__name__)

DEFAULT_SCHEDULED_JOB_KEY = "scheduled_learning_cycle"


class ScheduledLearningService:
    """Executes bounded, idempotent scheduled learning cycles using Phase 3 & 5 components."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        semantic_memory: Optional[SemanticMemoryStore] = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._semantic = semantic_memory
        self._job_manager = BackgroundJobManager(
            db=db,
            max_retries=settings.learning_max_retries,
            backoff_seconds=settings.learning_retry_backoff_seconds,
        )

    def get_or_create_schedule(self) -> ScheduledJobModel:
        sched = (
            self._db.query(ScheduledJobModel)
            .filter(ScheduledJobModel.job_key == DEFAULT_SCHEDULED_JOB_KEY)
            .first()
        )
        if sched:
            return sched

        now = datetime.now(timezone.utc)
        sched = ScheduledJobModel(
            job_key=DEFAULT_SCHEDULED_JOB_KEY,
            enabled=self._settings.learning_scheduler_enabled,
            interval_hours=self._settings.learning_schedule_interval_hours,
            batch_size=self._settings.learning_batch_size,
            lookback_days=self._settings.learning_lookback_days,
            consolidation_enabled=self._settings.learning_consolidation_enabled,
            next_run_at=now + timedelta(hours=self._settings.learning_schedule_interval_hours)
            if self._settings.learning_scheduler_enabled
            else None,
            is_running=False,
        )
        self._db.add(sched)
        self._db.commit()
        self._db.refresh(sched)
        return sched

    def update_config(
        self,
        enabled: Optional[bool] = None,
        interval_hours: Optional[int] = None,
        batch_size: Optional[int] = None,
        lookback_days: Optional[int] = None,
        consolidation_enabled: Optional[bool] = None,
    ) -> ScheduledJobModel:
        sched = self.get_or_create_schedule()
        if enabled is not None:
            sched.enabled = enabled
        if interval_hours is not None:
            sched.interval_hours = interval_hours
        if batch_size is not None:
            sched.batch_size = batch_size
        if lookback_days is not None:
            sched.lookback_days = lookback_days
        if consolidation_enabled is not None:
            sched.consolidation_enabled = consolidation_enabled

        if sched.enabled:
            sched.next_run_at = datetime.now(timezone.utc) + timedelta(
                hours=sched.interval_hours
            )
        else:
            sched.next_run_at = None

        self._db.commit()
        self._db.refresh(sched)
        logger.info(
            "Updated scheduler config: enabled=%s interval=%sh batch=%s lookback=%sd",
            sched.enabled,
            sched.interval_hours,
            sched.batch_size,
            sched.lookback_days,
        )
        return sched

    def run_scheduled_cycle(
        self,
        trigger_source: str = "scheduler",
        existing_job_id: Optional[str] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Run one bounded, overlap-protected scheduled learning cycle."""
        sched = self.get_or_create_schedule()
        if not sched.enabled and not force and trigger_source == "scheduler":
            return {"skipped": True, "reason": "Scheduler is disabled."}

        if sched.is_running:
            logger.warning("Skipping overlapping scheduled learning cycle.")
            return {"skipped": True, "reason": "Scheduled learning cycle already running."}

        now = datetime.now(timezone.utc)
        # Window idempotency key for scheduled runs prevents duplicate runs in the same hour
        idem_key = (
            f"sched:{now.strftime('%Y%m%d%H')}"
            if trigger_source == "scheduler" and not existing_job_id
            else None
        )

        if existing_job_id:
            job = self._job_manager.get_job(existing_job_id)
        else:
            job, created = self._job_manager.create_job(
                job_type="scheduled_learning",
                trigger_source=trigger_source,
                scheduled_job_id=sched.id,
                idempotency_key=idem_key,
            )
            if not created and job.status == "completed":
                return {
                    "skipped": True,
                    "reason": "Scheduled window already completed.",
                    "job_id": job.id,
                }

        # Acquire DB-level overlap lock
        sched.is_running = True
        sched.locked_at = now
        sched.last_run_at = now
        self._db.commit()

        self._job_manager.mark_running(job.id)
        learning_service = LearningService(self._db)

        try:
            checkpoint = sched.last_checkpoint_at or (
                now - timedelta(days=sched.lookback_days)
            )

            # Bounded batch of episodes updated since checkpoint
            episodes = (
                self._db.query(EpisodicMemoryModel)
                .filter(EpisodicMemoryModel.updated_at >= checkpoint)
                .order_by(EpisodicMemoryModel.updated_at.asc())
                .limit(sched.batch_size)
                .all()
            )

            # Bounded batch of feedback created since checkpoint
            feedbacks = (
                self._db.query(FeedbackModel)
                .filter(FeedbackModel.created_at >= checkpoint)
                .order_by(FeedbackModel.created_at.asc())
                .limit(sched.batch_size)
                .all()
            )

            cycles_executed = 0
            proposals_created = 0
            for ep in episodes:
                res = learning_service.run_learning_cycle(task_id=ep.task_id)
                if not res.get("skipped"):
                    cycles_executed += 1
                    proposals_created += int(res.get("proposals_created", 0))

            for fb in feedbacks:
                res = learning_service.run_learning_cycle(
                    task_id=fb.task_id, feedback_id=fb.id
                )
                if not res.get("skipped"):
                    cycles_executed += 1
                    proposals_created += int(res.get("proposals_created", 0))

            consolidation_summary: Dict[str, Any] = {"skipped": True}
            if sched.consolidation_enabled:
                consolidator = ExperienceConsolidator(
                    db=self._db,
                    semantic_memory=self._semantic,
                )
                consolidation_summary = consolidator.consolidate_recent(
                    since=checkpoint,
                    lookback_days=sched.lookback_days,
                    batch_size=sched.batch_size,
                )

            optimizer = PostgresStrategyOptimizer(self._db)
            snapshots = optimizer.analyze_strategy_trends(
                window_days=sched.lookback_days,
                limit=max(sched.batch_size * 2, 20),
            )

            # Advance checkpoint to the latest processed timestamp (or now if empty)
            latest_ts = now
            if episodes:
                ep_ts = episodes[-1].updated_at
                latest_ts = ep_ts if ep_ts.tzinfo else ep_ts.replace(tzinfo=timezone.utc)

            result_summary = {
                "episodes_processed": len(episodes),
                "feedback_processed": len(feedbacks),
                "cycles_executed": cycles_executed,
                "proposals_created": proposals_created,
                "consolidation": consolidation_summary,
                "strategy_snapshots_recorded": len(snapshots),
            }

            self._job_manager.mark_completed(job.id, result_summary)
            sched.last_successful_at = now
            sched.last_checkpoint_at = latest_ts
            if sched.enabled:
                sched.next_run_at = now + timedelta(hours=sched.interval_hours)

            return {"skipped": False, "job_id": job.id, "summary": result_summary}

        except Exception as exc:
            self._db.rollback()
            logger.exception("Scheduled learning cycle failed (job_id=%s): %s", job.id, exc)
            self._job_manager.mark_failed(job.id, str(exc))
            return {"skipped": False, "job_id": job.id, "error": str(exc)}

        finally:
            sched_refresh = (
                self._db.query(ScheduledJobModel)
                .filter(ScheduledJobModel.job_key == DEFAULT_SCHEDULED_JOB_KEY)
                .first()
            )
            if sched_refresh:
                sched_refresh.is_running = False
                sched_refresh.locked_at = None
                self._db.commit()


class SchedulerRunner:
    """Single-process daemon runner for periodic scheduled learning with graceful shutdown."""

    def __init__(
        self,
        settings_factory: Callable[[], Settings] = get_settings,
        semantic_memory: Optional[SemanticMemoryStore] = None,
    ) -> None:
        self._settings_factory = settings_factory
        self._semantic = semantic_memory
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return

        # Recover any interrupted jobs from a previous run
        db = SessionLocal()
        try:
            cfg = self._settings_factory()
            BackgroundJobManager(
                db=db,
                max_retries=cfg.learning_max_retries,
                backoff_seconds=cfg.learning_retry_backoff_seconds,
            ).recover_interrupted_jobs()
            sched = ScheduledLearningService(
                db=db, settings=cfg, semantic_memory=self._semantic
            ).get_or_create_schedule()
            if not sched.enabled:
                logger.info("Scheduled learning runner initialized (disabled by config).")
                return
        except Exception as exc:
            logger.warning("Scheduler startup recovery skipped: %s", exc)
            return
        finally:
            db.close()

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, name="evoagent-learning-scheduler", daemon=True
        )
        self._thread.start()
        logger.info("Started background learning scheduler thread.")

    def stop(self, timeout_seconds: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout_seconds)
            logger.info("Stopped background learning scheduler thread.")

    def _loop(self) -> None:
        poll_interval_seconds = 60.0
        while not self._stop_event.wait(timeout=poll_interval_seconds):
            db = SessionLocal()
            try:
                cfg = self._settings_factory()
                svc = ScheduledLearningService(
                    db=db, settings=cfg, semantic_memory=self._semantic
                )
                sched = svc.get_or_create_schedule()
                now = datetime.now(timezone.utc)
                if sched.enabled and sched.next_run_at:
                    next_run = (
                        sched.next_run_at
                        if sched.next_run_at.tzinfo
                        else sched.next_run_at.replace(tzinfo=timezone.utc)
                    )
                    if now >= next_run:
                        svc.run_scheduled_cycle(trigger_source="scheduler")
            except Exception as exc:
                logger.error("Scheduler loop iteration failed: %s", exc)
            finally:
                db.close()
