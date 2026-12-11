"""Experience Evaluation interface (Phase 2+)."""

from abc import ABC, abstractmethod
from typing import List

from pydantic import BaseModel, Field


class ExperienceScore(BaseModel):
    """Aggregated quality assessment of a completed task episode."""

    task_id: str
    outcome_score: float = Field(ge=0.0, le=1.0)
    efficiency_score: float = Field(ge=0.0, le=1.0)
    reusable_insights: List[str] = Field(default_factory=list)


class ExperienceEvaluatorInterface(ABC):
    """Evaluates historical task episodes to identify candidate improvements."""

    @abstractmethod
    def evaluate_experience(self, task_id: str) -> ExperienceScore:
        """Score an execution episode for learning eligibility (not yet implemented)."""
