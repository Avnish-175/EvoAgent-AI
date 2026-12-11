"""Working Memory: short-term, session-scoped scratchpad for active task context."""

from collections import defaultdict
from typing import Dict, List, Optional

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
            self._store[key] = bucket[-self._max_items :]
        return item.id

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
