"""Background Job Manager (Phase 5.2): persistent job lifecycle, bounded retries, and restart recovery."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import BackgroundJobModel, ScheduledJobModel

logger = get_logger(__name__)


class JobNotFoundError(Exception):
    """Raised when a background job does not exist."""


class JobStateError(Exception):
    """Raised when a job transition or retry is not permitted."""


class BackgroundJobManager:
    """Manages PostgreSQL-backed background job records, retries, and restart recovery."""

    def __init__(
        self,
        db: Session,
        max_retries: int = 3,
        backoff_seconds: int = 60,
    ) -> None:
        self._db = db
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds

    def create_job(
        self,
        job_type: str,
        trigger_source: str = "scheduler",
        scheduled_job_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Tuple[BackgroundJobModel, bool]:
        """Create a pending job or return an existing job if idempotency_key matches."""
        if idempotency_key:
            existing = (
                self._db.query(BackgroundJobModel)
                .filter(BackgroundJobModel.idempotency_key == idempotency_key)
                .first()
            )
            if existing:
                return existing, False

        job = BackgroundJobModel(
            job_type=job_type,
            scheduled_job_id=scheduled_job_id,
            trigger_source=trigger_source,
            idempotency_key=idempotency_key,
            status="pending",
            attempt_count=0,
            max_retries=self._max_retries,
        )
        self._db.add(job)
        self._db.commit()
        self._db.refresh(job)
        return job, True

    def mark_running(self, job_id: str) -> BackgroundJobModel:
        job = self.get_job(job_id)
        job.status = "running"
        job.attempt_count += 1
        job.started_at = datetime.now(timezone.utc)
        job.error_summary = None
        self._db.commit()
        self._db.refresh(job)
        return job

    def mark_completed(
        self, job_id: str, result_summary: Dict[str, Any]
    ) -> BackgroundJobModel:
        job = self.get_job(job_id)
        now = datetime.now(timezone.utc)
        job.status = "completed"
        job.completed_at = now
        if job.started_at:
            started = (
                job.started_at
                if job.started_at.tzinfo
                else job.started_at.replace(tzinfo=timezone.utc)
            )
            job.duration_seconds = round((now - started).total_seconds(), 3)
        job.result_summary_json = result_summary
        job.next_retry_at = None
        self._db.commit()
        self._db.refresh(job)
        return job

    def mark_failed(self, job_id: str, error_summary: str) -> BackgroundJobModel:
        job = self.get_job(job_id)
        now = datetime.now(timezone.utc)
        job.status = "failed"
        job.completed_at = now
        if job.started_at:
            started = (
                job.started_at
                if job.started_at.tzinfo
                else job.started_at.replace(tzinfo=timezone.utc)
            )
            job.duration_seconds = round((now - started).total_seconds(), 3)
        job.error_summary = error_summary[:2000]

        if job.attempt_count <= job.max_retries:
            delay = self._backoff_seconds * (2 ** max(job.attempt_count - 1, 0))
            job.next_retry_at = now + timedelta(seconds=delay)
        else:
            job.next_retry_at = None

        self._db.commit()
        self._db.refresh(job)
        return job

    def can_retry(self, job: BackgroundJobModel) -> bool:
        return job.status in ("failed", "cancelled") and job.attempt_count < job.max_retries

    def prepare_retry(self, job_id: str) -> BackgroundJobModel:
        """Validate retry eligibility and reset job to pending."""
        job = self.get_job(job_id)
        if not self.can_retry(job):
            raise JobStateError(
                f"Job '{job_id}' is not eligible for retry "
                f"(status={job.status}, attempts={job.attempt_count}/{job.max_retries})."
            )
        job.status = "pending"
        job.trigger_source = "retry"
        job.next_retry_at = None
        self._db.commit()
        self._db.refresh(job)
        return job

    def recover_interrupted_jobs(self) -> int:
        """On startup, mark stale 'running' jobs as failed (retry-eligible) and clear stale locks."""
        stale_jobs = (
            self._db.query(BackgroundJobModel)
            .filter(BackgroundJobModel.status == "running")
            .all()
        )
        now = datetime.now(timezone.utc)
        for job in stale_jobs:
            job.status = "failed"
            job.completed_at = now
            job.error_summary = "Interrupted by application shutdown or restart."
            if job.attempt_count < job.max_retries:
                job.next_retry_at = now + timedelta(seconds=self._backoff_seconds)

        stale_locks = (
            self._db.query(ScheduledJobModel)
            .filter(ScheduledJobModel.is_running.is_(True))
            .all()
        )
        for sched in stale_locks:
            sched.is_running = False
            sched.locked_at = None

        if stale_jobs or stale_locks:
            self._db.commit()
            logger.warning(
                "Recovered %s interrupted background jobs and %s stale scheduler locks.",
                len(stale_jobs),
                len(stale_locks),
            )
        return len(stale_jobs)

    def get_job(self, job_id: str) -> BackgroundJobModel:
        job = (
            self._db.query(BackgroundJobModel)
            .filter(BackgroundJobModel.id == job_id)
            .first()
        )
        if not job:
            raise JobNotFoundError(f"Background job '{job_id}' not found.")
        return job

    def list_jobs(
        self,
        status: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> Tuple[List[BackgroundJobModel], int]:
        q = self._db.query(BackgroundJobModel)
        if status:
            q = q.filter(BackgroundJobModel.status == status)
        total = q.count()
        items = (
            q.order_by(desc(BackgroundJobModel.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        return items, int(total)
