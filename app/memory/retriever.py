"""Hybrid Memory Retriever (Phase 7.2): ranked, deduplicated, user-isolated memory retrieval."""

from datetime import datetime, timezone
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.config import Settings
from app.core.logging import get_logger
from app.memory.base import MemoryItem, MemoryQuery
from app.memory.episodic import PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory
from app.memory.semantic import SemanticMemoryStore

logger = get_logger(__name__)

_STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "how", "i", "in", "is", "it", "of", "on", "or", "that", "the",
    "this", "to", "use", "with", "what", "when", "where", "which",
}


def _tokens(text: str) -> Set[str]:
    return {
        w for w in re.findall(r"[a-z0-9]+", text.lower())
        if len(w) >= 3 and w not in _STOPWORDS
    }


def _keyword_score(goal_tokens: Set[str], candidate_text: str) -> float:
    if not goal_tokens:
        return 0.0
    cand_tokens = _tokens(candidate_text)
    if not cand_tokens:
        return 0.0
    return len(goal_tokens & cand_tokens) / max(len(goal_tokens), 1)


def _recency_score(created_at: Optional[datetime]) -> float:
    if created_at is None:
        return 0.5
    now = datetime.now(timezone.utc)
    ts = created_at if created_at.tzinfo else created_at.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (now - ts).total_seconds() / 86400.0)
    return math.exp(-age_days / 14.0)


class HybridMemoryRetriever:
    """Combines semantic, keyword, historical success, and recency signals with strict isolation."""

    def __init__(
        self,
        settings: Settings,
        episodic_memory: PostgresEpisodicMemory,
        semantic_memory: SemanticMemoryStore,
        procedural_memory: PostgresProceduralMemory,
    ) -> None:
        self._settings = settings
        self._episodic = episodic_memory
        self._semantic = semantic_memory
        self._procedural = procedural_memory

    def score_candidate(
        self,
        goal_tokens: Set[str],
        text: str,
        semantic_sim: float,
        success_signal: float,
        created_at: Optional[datetime],
    ) -> float:
        """Compute weighted hybrid relevance score."""
        kw = _keyword_score(goal_tokens, text)
        rec = _recency_score(created_at)
        return round(
            (self._settings.memory_weight_semantic * semantic_sim)
            + (self._settings.memory_weight_keyword * kw)
            + (self._settings.memory_weight_success * success_signal)
            + (self._settings.memory_weight_recency * rec),
            4,
        )

    def retrieve_context(
        self,
        goal: str,
        user_id: Optional[str],
        session_id: Optional[str],
        available_tools: Optional[Set[str]] = None,
    ) -> Tuple[Dict[str, Any], List[str], int]:
        """Retrieve ranked, deduplicated, bounded context across all memory tiers."""
        goal_tokens = _tokens(goal)
        max_chars = self._settings.memory_max_context_chars
        used_chars = 0
        seen_signatures: Set[str] = set()
        retrieval_count = 0
        provenance_summary: List[Dict[str, Any]] = []

        def _is_duplicate(text: str) -> bool:
            sig = " ".join(sorted(list(_tokens(text)))[:8])
            if sig and sig in seen_signatures:
                return True
            if sig:
                seen_signatures.add(sig)
            return False

        # 1. Prioritize approved, reliable global & user-owned procedures
        procedural_entries: List[Dict[str, Any]] = []
        avoided_procedures: List[Dict[str, Any]] = []
        reused_keys: List[str] = []
        try:
            procs = self._procedural.find_matching_procedures(
                goal=goal,
                user_id=user_id,
                available_tools=available_tools,
                limit=self._settings.memory_procedural_top_k,
                exclude_unreliable=True,
            )
            for p in procs:
                procedural_entries.append(
                    {
                        "provenance": "approved_procedure",
                        "procedure_key": p.procedure_key,
                        "version": p.version,
                        "confidence": p.confidence_score,
                        "success_rate": p.success_rate,
                        "description": p.description[:250],
                        "steps_template": p.steps_template[:6],
                    }
                )
                reused_keys.append(p.procedure_key)
                provenance_summary.append(
                    {"tier": "procedural", "key": p.procedure_key, "version": p.version, "confidence": p.confidence_score}
                )
                retrieval_count += 1

            all_procs = self._procedural.find_matching_procedures(
                goal=goal,
                user_id=user_id,
                available_tools=None,
                limit=self._settings.memory_procedural_top_k + 2,
                exclude_unreliable=False,
            )
            for p in all_procs:
                if p.procedure_key not in reused_keys and (
                    p.is_unreliable or p.failure_count > p.success_count or (p.usage_count >= 2 and p.success_rate < 0.4)
                ):
                    avoided_procedures.append(
                        {
                            "procedure_key": p.procedure_key,
                            "version": p.version,
                            "failure_count": p.failure_count,
                            "success_rate": p.success_rate,
                            "reason": "Repeatedly failing or unreliable procedure",
                        }
                    )
        except Exception as exc:
            logger.warning("Procedural memory retrieval failed: %s", exc)

        # 2. Episodic experiences (exclude failed episodes from positive examples)
        episodic_snippets: List[str] = []
        try:
            ep_items = self._episodic.retrieve(
                MemoryQuery(
                    query_text=goal,
                    user_id=user_id,
                    session_id=session_id,
                    top_k=self._settings.memory_episodic_top_k * 2,
                )
            )
            scored_eps: List[Tuple[float, MemoryItem]] = []
            for item in ep_items:
                outcome = (item.metadata or {}).get("outcome", "")
                if outcome in ("failed", "interrupted"):
                    # Never retrieve failed/interrupted experiences as successful examples
                    continue
                eval_json = (item.metadata or {}).get("evaluation_json") or {}
                succeeded = outcome == "completed" and bool(eval_json.get("task_succeeded", False))
                partial = outcome == "partial"
                success_sig = 1.0 if succeeded else (0.5 if partial else 0.3)
                score = self.score_candidate(
                    goal_tokens=goal_tokens,
                    text=item.content,
                    semantic_sim=0.5,
                    success_signal=success_sig,
                    created_at=item.created_at,
                )
                scored_eps.append((score, item))

            scored_eps.sort(key=lambda pair: pair[0], reverse=True)
            for _, item in scored_eps[: self._settings.memory_episodic_top_k]:
                snippet = f"[experience] {item.content[:380]}"
                if _is_duplicate(snippet) or (used_chars + len(snippet) > max_chars):
                    continue
                episodic_snippets.append(snippet)
                used_chars += len(snippet)
                retrieval_count += 1
        except Exception as exc:
            logger.warning("Episodic memory retrieval failed: %s", exc)

        # 3. Semantic memory (ChromaDB) with provenance tagging & offline fallback
        semantic_snippets: List[str] = []
        semantic_available = False
        try:
            semantic_available = self._semantic.health_check()
            if semantic_available:
                sem_items = self._semantic.retrieve(
                    MemoryQuery(
                        query_text=goal,
                        user_id=user_id,
                        top_k=self._settings.memory_semantic_top_k * 2,
                    )
                )
                scored_sem: List[Tuple[float, MemoryItem, str]] = []
                total = max(len(sem_items), 1)
                for rank_idx, item in enumerate(sem_items):
                    meta = item.metadata or {}
                    src = meta.get("source_type", "fact")
                    if src in ("web_research", "document_extract", "untrusted"):
                        prov = "untrusted_observation"
                    elif src == "consolidated_experience":
                        prov = "consolidated_insight"
                    elif src == "task_completion":
                        prov = "fact"
                    else:
                        prov = "unvalidated_observation"
                    sim = 1.0 - (rank_idx / total)
                    score = self.score_candidate(
                        goal_tokens=goal_tokens,
                        text=item.content,
                        semantic_sim=sim,
                        success_signal=0.8 if prov in ("fact", "consolidated_insight") else 0.4,
                        created_at=item.created_at,
                    )
                    scored_sem.append((score, item, prov))

                scored_sem.sort(key=lambda t: t[0], reverse=True)
                for _, item, prov in scored_sem[: self._settings.memory_semantic_top_k]:
                    snippet = f"[{prov}] {item.content[:340]}"
                    if _is_duplicate(snippet) or (used_chars + len(snippet) > max_chars):
                        continue
                    semantic_snippets.append(snippet)
                    used_chars += len(snippet)
                    retrieval_count += 1
        except Exception as exc:
            logger.warning("Semantic memory retrieval failed: %s", exc)
            semantic_available = False

        failure_warnings: List[Dict[str, Any]] = []
        try:
            db_sess = getattr(self._episodic, "_db", None)
            if db_sess is not None and user_id:
                from app.learning.failure_learner import FailureLearner

                failure_warnings = FailureLearner(db_sess).retrieve_relevant_failures(
                    goal=goal,
                    user_id=user_id,
                    limit=3,
                )
        except Exception as exc:
            logger.warning("Failure pattern retrieval failed: %s", exc)

        context = {
            "episodic": episodic_snippets,
            "semantic": semantic_snippets,
            "semantic_available": semantic_available,
            "procedural": procedural_entries,
            "avoided_procedures": avoided_procedures,
            "failure_warnings": failure_warnings,
            "provenance_summary": provenance_summary,
            "retrieval_count": retrieval_count,
        }
        return context, reused_keys, retrieval_count
