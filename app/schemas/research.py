"""Pydantic schemas for controlled read-only web research and provenance."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class ResearchSearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    max_results: int = Field(default=5, ge=1, le=10)
    fetch_pages: bool = False


class ResearchSource(BaseModel):
    source_id: str
    title: str
    url: str
    provider: str
    retrieved_at: datetime
    extracted_text: str = ""
    excerpts: List[str] = Field(default_factory=list)
    extraction_status: str = "snippet_only"  # snippet_only | fetched | failed | blocked
    relevance_score: Optional[float] = None


class ResearchResponse(BaseModel):
    id: str
    query: str
    provider: str
    status: str  # completed | unavailable | failed
    sources: List[ResearchSource] = Field(default_factory=list)
    summary: Optional[str] = None
    conflicts: List[str] = Field(default_factory=list)
    evidence_sufficient: bool = False
    error_message: Optional[str] = None
    created_at: datetime


class ResearchHistoryItem(BaseModel):
    id: str
    query: str
    provider: str
    status: str
    source_count: int
    created_at: datetime
