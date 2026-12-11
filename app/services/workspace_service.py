"""User-scoped secure workspace service preventing path traversal, symlink escapes, and oversized reads."""

from datetime import datetime, timezone
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

_SAFE_USER_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")
_BLOCKED_NAMES = {".env", ".git", "alembic.ini", "requirements.txt"}
_BLOCKED_EXTENSIONS = {".db", ".sqlite", ".sqlite3", ".pyc", ".key", ".pem", ".exe", ".dll", ".bat", ".ps1", ".sh"}
_SUPPORTED_TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log"}
_SUPPORTED_DOC_EXTS = {".txt", ".md", ".pdf", ".docx", ".csv", ".json"}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class WorkspaceSecurityError(Exception):
    """Raised when a path escapes the authorized user workspace or targets restricted files."""


class WorkspaceNotFoundError(Exception):
    """Raised when a requested workspace file or directory does not exist."""


class WorkspaceLimitError(Exception):
    """Raised when a file exceeds configured size or row limits."""


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize CSV formula injection (CWE-1236)."""
    text = str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return f"'{text}"
    return text


class WorkspaceService:
    """Manages isolated per-user logical workspaces under an explicit root directory."""

    def __init__(
        self,
        root_directory: str = "./data/workspaces",
        max_file_bytes: int = 5 * 1024 * 1024,
    ) -> None:
        self._root = Path(root_directory).resolve()
        self._max_file_bytes = max_file_bytes

    def get_user_root(self, user_id: str) -> Path:
        if not user_id or not _SAFE_USER_ID_RE.match(user_id):
            raise WorkspaceSecurityError("Invalid user workspace identifier.")
        user_root = (self._root / user_id).resolve()
        if not user_root.is_relative_to(self._root):
            raise WorkspaceSecurityError("Workspace root escape detected.")
        user_root.mkdir(parents=True, exist_ok=True)
        return user_root

    def resolve_safe_path(
        self,
        user_id: str,
        relative_path: str,
        must_exist: bool = True,
    ) -> Path:
        """Resolve a user-relative path safely, blocking traversal, absolute paths, and symlinks."""
        if not relative_path or not isinstance(relative_path, str):
            raise WorkspaceSecurityError("Path must be a non-empty relative path.")
        if "\x00" in relative_path:
            raise WorkspaceSecurityError("Null byte in path is forbidden.")

        cleaned = relative_path.strip().replace("\\", "/")
        if cleaned.startswith("/") or os.path.isabs(cleaned) or (len(cleaned) >= 2 and cleaned[1] == ":"):
            raise WorkspaceSecurityError("Absolute paths are not permitted.")

        parts = [p for p in cleaned.split("/") if p]
        if any(p in (".", "..") for p in parts):
            raise WorkspaceSecurityError("Path traversal segments are not permitted.")

        user_root = self.get_user_root(user_id)
        candidate = user_root.joinpath(*parts)

        # Reject symlinks along any path component
        current = user_root
        for part in parts:
            current = current / part
            if current.exists() and current.is_symlink():
                raise WorkspaceSecurityError("Symbolic links are not permitted in workspace.")

        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(user_root):
            raise WorkspaceSecurityError("Resolved path escapes user workspace.")

        if resolved.name.lower() in _BLOCKED_NAMES or resolved.suffix.lower() in _BLOCKED_EXTENSIONS:
            raise WorkspaceSecurityError(f"Access to restricted file type '{resolved.suffix or resolved.name}' is denied.")

        if must_exist and not resolved.exists():
            raise WorkspaceNotFoundError(f"File '{cleaned}' not found in workspace.")

        return resolved

    def _to_relative(self, user_root: Path, path: Path) -> str:
        return path.relative_to(user_root).as_posix()

    def list_files(
        self,
        user_id: str,
        subpath: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        user_root = self.get_user_root(user_id)
        target_dir = (
            self.resolve_safe_path(user_id, subpath, must_exist=True)
            if subpath.strip()
            else user_root
        )
        if not target_dir.is_dir():
            raise WorkspaceNotFoundError("Target subpath is not a directory.")

        entries: List[Dict[str, Any]] = []
        for root_dir, dirnames, filenames in os.walk(target_dir, followlinks=False):
            # Do not descend into symlinks or hidden dirs
            dirnames[:] = [
                d for d in sorted(dirnames)
                if not d.startswith(".") and not (Path(root_dir) / d).is_symlink()
            ]
            for fname in sorted(filenames):
                fpath = Path(root_dir) / fname
                if fpath.is_symlink() or fname.startswith("."):
                    continue
                if fname.lower() in _BLOCKED_NAMES or fpath.suffix.lower() in _BLOCKED_EXTENSIONS:
                    continue
                stat = fpath.stat()
                entries.append(
                    {
                        "path": self._to_relative(user_root, fpath),
                        "name": fname,
                        "extension": fpath.suffix.lower(),
                        "size_bytes": stat.st_size,
                        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    }
                )

        total = len(entries)
        sliced = entries[offset : offset + limit]
        return {"total": total, "limit": limit, "offset": offset, "files": sliced}

    def get_file_metadata(self, user_id: str, relative_path: str) -> Dict[str, Any]:
        user_root = self.get_user_root(user_id)
        fpath = self.resolve_safe_path(user_id, relative_path, must_exist=True)
        if not fpath.is_file():
            raise WorkspaceNotFoundError("Requested path is not a file.")
        stat = fpath.stat()
        return {
            "path": self._to_relative(user_root, fpath),
            "name": fpath.name,
            "extension": fpath.suffix.lower(),
            "size_bytes": stat.st_size,
            "within_size_limit": stat.st_size <= self._max_file_bytes,
            "supported_document": fpath.suffix.lower() in _SUPPORTED_DOC_EXTS,
            "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        }

    def read_text_excerpt(
        self,
        user_id: str,
        relative_path: str,
        offset: int = 0,
        max_chars: int = 4000,
    ) -> Dict[str, Any]:
        user_root = self.get_user_root(user_id)
        fpath = self.resolve_safe_path(user_id, relative_path, must_exist=True)
        if not fpath.is_file():
            raise WorkspaceNotFoundError("Requested path is not a file.")
        if fpath.suffix.lower() not in _SUPPORTED_TEXT_EXTS:
            raise WorkspaceSecurityError(
                f"Extension '{fpath.suffix}' is not a plain-text format; use document_reader."
            )
        size = fpath.stat().st_size
        if size > self._max_file_bytes:
            raise WorkspaceLimitError(
                f"File size ({size} bytes) exceeds limit ({self._max_file_bytes} bytes)."
            )

        with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
            if offset > 0:
                fh.read(offset)
            content = fh.read(max_chars)

        return {
            "path": self._to_relative(user_root, fpath),
            "offset": offset,
            "max_chars": max_chars,
            "returned_chars": len(content),
            "excerpt": content,
        }

    def search_text(
        self,
        user_id: str,
        query: str,
        subpath: str = "",
        limit: int = 20,
    ) -> Dict[str, Any]:
        needle = query.strip().lower()
        if not needle:
            raise ValueError("Search query must be non-empty.")

        listing = self.list_files(user_id, subpath=subpath, limit=100, offset=0)
        matches: List[Dict[str, Any]] = []
        for entry in listing["files"]:
            if entry["extension"] not in _SUPPORTED_TEXT_EXTS:
                continue
            if entry["size_bytes"] > self._max_file_bytes:
                continue
            fpath = self.resolve_safe_path(user_id, entry["path"], must_exist=True)
            with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                for line_no, line in enumerate(fh, start=1):
                    if needle in line.lower():
                        matches.append(
                            {
                                "path": entry["path"],
                                "line_number": line_no,
                                "snippet": line.strip()[:240],
                            }
                        )
                        if len(matches) >= limit:
                            return {"query": query, "total_matches": len(matches), "matches": matches}

        return {"query": query, "total_matches": len(matches), "matches": matches}

    def write_new_report(
        self,
        user_id: str,
        relative_path: str,
        content: str,
    ) -> Dict[str, Any]:
        """Write a new report file (never overwrites existing files or deletes anything)."""
        user_root = self.get_user_root(user_id)
        target = self.resolve_safe_path(user_id, relative_path, must_exist=False)
        if target.suffix.lower() not in {".md", ".txt", ".json", ".csv"}:
            raise WorkspaceSecurityError(
                "Reports may only be exported as .md, .txt, .json, or .csv."
            )
        if target.exists():
            raise WorkspaceSecurityError(
                "File already exists; overwriting existing files is prohibited."
            )

        encoded = content.encode("utf-8")
        if len(encoded) > self._max_file_bytes:
            raise WorkspaceLimitError("Report content exceeds maximum workspace file size.")

        target.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation ('x') prevents race-condition overwrites
        with open(target, "x", encoding="utf-8") as fh:
            fh.write(content)

        return {
            "path": self._to_relative(user_root, target),
            "size_bytes": len(encoded),
            "created": True,
        }
