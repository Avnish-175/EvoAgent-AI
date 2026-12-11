"""Semantic Memory: ChromaDB-backed vector memory with strict user/global isolation."""

import os
from typing import Any, Dict, List, Optional

from app.core.logging import get_logger
from app.memory.base import BaseMemoryStore, MemoryItem, MemoryQuery

logger = get_logger(__name__)


class SemanticMemoryStore(BaseMemoryStore):
    """Vector-based semantic memory powered by ChromaDB (local persistent mode)."""

    def __init__(
        self,
        persist_directory: str = "./data/chromadb",
        collection_name: str = "evoagent_semantic_memory",
    ) -> None:
        self._persist_directory = persist_directory
        self._collection_name = collection_name
        self._client: Any = None
        self._collection: Any = None

    def _ensure_collection(self) -> Any:
        if self._collection is not None:
            return self._collection
        try:
            import chromadb

            os.makedirs(self._persist_directory, exist_ok=True)
            self._client = chromadb.PersistentClient(path=self._persist_directory)
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name
            )
            return self._collection
        except Exception as exc:
            logger.warning("ChromaDB unavailable (%s); semantic memory disabled.", exc)
            self._collection = None
            return None

    def store(self, item: MemoryItem) -> str:
        collection = self._ensure_collection()
        if collection is None:
            raise RuntimeError("ChromaDB semantic memory is not available.")

        metadata: Dict[str, Any] = dict(item.metadata)
        metadata["memory_type"] = item.memory_type
        metadata["is_global"] = bool(metadata.get("is_global", False))
        if item.user_id:
            metadata["user_id"] = item.user_id
        if item.session_id:
            metadata["session_id"] = item.session_id
        if item.task_id:
            metadata["task_id"] = item.task_id

        collection.upsert(
            ids=[item.id],
            documents=[item.content],
            metadatas=[metadata],
        )
        return item.id

    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        collection = self._ensure_collection()
        if collection is None:
            return []

        try:
            total_docs = int(collection.count())
            if total_docs <= 0:
                return []

            # Enforce user-specific vs global isolation: never return another user's private memories
            if query.user_id:
                user_scope: Dict[str, Any] = {
                    "$or": [
                        {"user_id": query.user_id},
                        {"is_global": True},
                    ]
                }
            else:
                user_scope = {"is_global": True}

            if query.session_id:
                where_filter: Dict[str, Any] = {
                    "$and": [user_scope, {"session_id": query.session_id}]
                }
            else:
                where_filter = user_scope

            n_results = max(1, min(query.top_k, total_docs))
            results = collection.query(
                query_texts=[query.query_text],
                n_results=n_results,
                where=where_filter,
            )
        except Exception as exc:
            logger.warning("ChromaDB retrieval failed safely: %s", exc)
            return []

        ids = (results.get("ids") or [[]])[0]
        docs = (results.get("documents") or [[]])[0]
        metas = (results.get("metadatas") or [[]])[0]

        items: List[MemoryItem] = []
        for idx, doc in enumerate(docs):
            meta = metas[idx] if idx < len(metas) and metas[idx] else {}
            items.append(
                MemoryItem(
                    id=ids[idx],
                    memory_type="semantic",
                    content=doc,
                    user_id=meta.get("user_id"),
                    session_id=meta.get("session_id"),
                    task_id=meta.get("task_id"),
                    metadata=meta,
                )
            )
        return items

    def clear(self, session_id: Optional[str] = None) -> int:
        collection = self._ensure_collection()
        if collection is None:
            return 0
        try:
            if session_id:
                existing = collection.get(where={"session_id": session_id})
                ids = existing.get("ids") or []
                if ids:
                    collection.delete(ids=ids)
                return len(ids)
            count = collection.count()
            self._client.delete_collection(self._collection_name)
            self._collection = None
            return int(count)
        except Exception as exc:
            logger.warning("ChromaDB clear failed safely: %s", exc)
            return 0

    def health_check(self) -> bool:
        return self._ensure_collection() is not None

    def get_stats(self) -> dict:
        """Return ChromaDB collection status and item count."""
        collection = self._ensure_collection()
        if collection is None:
            return {
                "available": False,
                "collection_name": self._collection_name,
                "persist_directory": self._persist_directory,
                "document_count": 0,
            }
        try:
            doc_count = int(collection.count())
        except Exception:
            doc_count = 0
        return {
            "available": True,
            "collection_name": self._collection_name,
            "persist_directory": self._persist_directory,
            "document_count": doc_count,
        }
