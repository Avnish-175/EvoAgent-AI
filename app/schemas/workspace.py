"""Pydantic schemas for user-scoped Workspace, Document Intelligence, and CSV/JSON Analysis."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class DocumentInspectRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    operation: Literal["extract", "metadata", "summarize_section"] = "extract"
    page_start: int = Field(default=1, ge=1)
    page_end: Optional[int] = Field(default=None, ge=1)
    max_chars: int = Field(default=4000, ge=100, le=12000)


class DocumentSearchRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    query: str = Field(..., min_length=1, max_length=255)


class DataAnalysisRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    operation: Literal[
        "inspect", "summary", "describe", "filter", "sort", "group_aggregate"
    ] = "inspect"
    column: Optional[str] = None
    operator: Optional[Literal["eq", "ne", "gt", "lt", "gte", "lte", "contains"]] = None
    value: Optional[Any] = None
    ascending: bool = True
    group_by: Optional[str] = None
    agg_column: Optional[str] = None
    agg_func: Literal["count", "sum", "mean", "min", "max"] = "count"
    limit: int = Field(default=20, ge=1, le=100)
