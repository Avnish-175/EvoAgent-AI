"""Working Memory: short-term, session-scoped scratchpad for active task context."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set

from app.memory.base import BaseMemoryStore, MemoryItem, MemoryQuery


class WorkingMemory(BaseMemoryStore):
    """In-memory bounded working memory keyed by session_id."""

    def __init__(self, max_items_per_session: int = 50) -> None:
        self._max_items = max_items_per_session
        self._store: Dict[str, List[MemoryItem]] = defaultdict(list)

    def store(self, item: MemoryItem) -> str:
        key = item.session_id or "global"
        bucket = self._store[key]
        bucket.append(item)
        if len(bucket) > self._max_items:
            self.compact_context(key, max_entries=self._max_items)
        return item.id

    def compact_context(
        self,
        session_id: str,
        max_entries: Optional[int] = None,
        preserve_keys: Optional[Set[str]] = None,
    ) -> int:
        """Trim excess intermediate items while preserving active task and approval continuation state."""
        limit = max_entries or self._max_items
        bucket = self._store.get(session_id, [])
        if len(bucket) <= limit:
            return 0
        protected_ids = set(preserve_keys or set())
        preserved = [
            m for m in bucket
            if m.id in protected_ids or bool((m.metadata or {}).get("preserve_for_approval"))
        ]
        others = [m for m in bucket if m not in preserved]
        keep_others = max(0, limit - len(preserved))
        compacted = (preserved + others[-keep_others:]) if keep_others > 0 else preserved[-limit:]
        removed = len(bucket) - len(compacted)
        self._store[session_id] = compacted
        return max(0, removed)

    def prune_expired(
        self,
        max_age_seconds: int = 3600,
        preserve_keys: Optional[Set[str]] = None,
    ) -> int:
        """Remove expired working memory items without deleting approval-continuation items."""
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=max_age_seconds)
        protected_ids = set(preserve_keys or set())
        removed_total = 0
        for sid, bucket in list(self._store.items()):
            kept: List[MemoryItem] = []
            for m in bucket:
                is_protected = m.id in protected_ids or bool((m.metadata or {}).get("preserve_for_approval"))
                ts = m.created_at if m.created_at.tzinfo else m.created_at.replace(tzinfo=timezone.utc)
                if is_protected or ts >= cutoff:
                    kept.append(m)
                else:
                    removed_total += 1
            if kept:
                self._store[sid] = kept
            else:
                self._store.pop(sid, None)
        return removed_total

    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        key = query.session_id or "global"
        items = self._store.get(key, [])
        if not query.query_text.strip():
            return items[-query.top_k :]

        needle = query.query_text.lower()
        matched = [m for m in items if needle in m.content.lower()]
        return (matched or items)[-query.top_k :]

    def clear(self, session_id: Optional[str] = None) -> int:
        if session_id:
            count = len(self._store.get(session_id, []))
            self._store.pop(session_id, None)
            return count
        count = sum(len(v) for v in self._store.values())
        self._store.clear()
        return count

    def get_stats(self, session_id: Optional[str] = None) -> Dict[str, int]:
        """Return counts of active working memory sessions and items."""
        if session_id:
            return {
                "active_sessions": 1 if session_id in self._store else 0,
                "total_items": len(self._store.get(session_id, [])),
            }
        return {
            "active_sessions": len(self._store),
            "total_items": sum(len(v) for v in self._store.values()),
        }
