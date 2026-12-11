"""Authenticated user-scoped Workspace, Document Intelligence, and Data Analysis APIs."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import (
    get_current_user,
    get_tool_registry,
    get_workspace_service,
)
from app.db.models import UserModel
from app.schemas.workspace import (
    DataAnalysisRequest,
    DocumentInspectRequest,
    DocumentSearchRequest,
)
from app.services.workspace_service import (
    WorkspaceLimitError,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
    WorkspaceService,
)
from app.tools.registry import ToolRegistry

router = APIRouter(prefix="/workspace", tags=["Workspace"])


def _handle_ws_error(exc: Exception) -> HTTPException:
    if isinstance(exc, WorkspaceSecurityError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, WorkspaceNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, WorkspaceLimitError):
        return HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)
        )
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/overview")
def get_workspace_overview(
    current_user: UserModel = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
) -> Dict[str, Any]:
    """Return user workspace summary without exposing server filesystem paths."""
    listing = ws.list_files(user_id=current_user.id, limit=50, offset=0)
    return {
        "user_id": current_user.id,
        "total_files": listing["total"],
        "recent_files": listing["files"][:10],
    }


@router.get("/files")
def list_workspace_files(
    subpath: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
) -> Dict[str, Any]:
    """List authorized files in the current user's workspace."""
    try:
        return ws.list_files(
            user_id=current_user.id, subpath=subpath, limit=limit, offset=offset
        )
    except Exception as exc:
        raise _handle_ws_error(exc) from exc


@router.get("/files/metadata")
def get_workspace_file_metadata(
    path: str = Query(..., min_length=1),
    current_user: UserModel = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
) -> Dict[str, Any]:
    """Get metadata for a file inside the current user's workspace."""
    try:
        return ws.get_file_metadata(user_id=current_user.id, relative_path=path)
    except Exception as exc:
        raise _handle_ws_error(exc) from exc


@router.get("/files/content")
def get_workspace_file_content(
    path: str = Query(..., min_length=1),
    offset: int = Query(default=0, ge=0),
    max_chars: int = Query(default=4000, ge=100, le=12000),
    current_user: UserModel = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
) -> Dict[str, Any]:
    """Retrieve a bounded plain-text excerpt from an authorized workspace file."""
    try:
        return ws.read_text_excerpt(
            user_id=current_user.id,
            relative_path=path,
            offset=offset,
            max_chars=max_chars,
        )
    except Exception as exc:
        raise _handle_ws_error(exc) from exc


@router.post("/documents/inspect")
def inspect_document(
    payload: DocumentInspectRequest,
    current_user: UserModel = Depends(get_current_user),
    registry: ToolRegistry = Depends(get_tool_registry),
) -> Dict[str, Any]:
    """Inspect or extract bounded text from a supported document via DocumentReaderTool."""
    res = registry.execute_tool(
        tool_name="document_reader",
        params=payload.model_dump(),
        approved=True,
        user_id=current_user.id,
    )
    if not res.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=res.error or "Document inspection failed.",
        )
    return res.model_dump()


@router.post("/documents/search")
def search_document(
    payload: DocumentSearchRequest,
    current_user: UserModel = Depends(get_current_user),
    registry: ToolRegistry = Depends(get_tool_registry),
) -> Dict[str, Any]:
    """Search inside an authorized document via DocumentReaderTool."""
    res = registry.execute_tool(
        tool_name="document_reader",
        params={"operation": "search", "path": payload.path, "query": payload.query},
        approved=True,
        user_id=current_user.id,
    )
    if not res.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=res.error or "Document search failed.",
        )
    return res.model_dump()


@router.post("/data/analyze")
def analyze_structured_data(
    payload: DataAnalysisRequest,
    current_user: UserModel = Depends(get_current_user),
    registry: ToolRegistry = Depends(get_tool_registry),
) -> Dict[str, Any]:
    """Analyze a CSV or JSON file inside the user's workspace via StructuredDataTool."""
    res = registry.execute_tool(
        tool_name="data_analyzer",
        params=payload.model_dump(exclude_none=True),
        approved=True,
        user_id=current_user.id,
    )
    if not res.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=res.error or "Data analysis failed.",
        )
    return res.model_dump()
