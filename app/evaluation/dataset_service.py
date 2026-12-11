"""Dataset management, versioning, validation, and synthetic seed cases for evaluations."""

from typing import List, Optional, Tuple

from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import EvaluationCaseModel, EvaluationDatasetModel
from app.schemas.evaluation import (
    EVALUATION_CATEGORIES,
    EvaluationCaseInput,
    EvaluationDatasetCreateRequest,
    EvaluationDatasetUpdateRequest,
)

logger = get_logger(__name__)


class EvaluationDatasetNotFoundError(Exception):
    """Raised when an evaluation dataset does not exist."""


class EvaluationAccessDeniedError(Exception):
    """Raised when a user lacks permission to access or modify an evaluation resource."""


class EvaluationValidationError(Exception):
    """Raised when evaluation dataset or case validation fails."""


class EvaluationDatasetService:
    """CRUD, versioning, and isolation for synthetic evaluation datasets."""

    def __init__(self, db: Session) -> None:
        self._db = db

    @staticmethod
    def _validate_cases(cases: List[EvaluationCaseInput]) -> None:
        seen_keys: set[str] = set()
        for c in cases:
            if c.category not in EVALUATION_CATEGORIES:
                raise EvaluationValidationError(f"Unsupported evaluation category '{c.category}'.")
            if c.case_key in seen_keys:
                raise EvaluationValidationError(f"Duplicate case_key '{c.case_key}' in dataset.")
            seen_keys.add(c.case_key)
            if c.weight <= 0:
                raise EvaluationValidationError(f"Case '{c.case_key}' weight must be positive.")

    def create_dataset(
        self,
        user_id: str,
        payload: EvaluationDatasetCreateRequest,
        is_admin: bool = False,
    ) -> EvaluationDatasetModel:
        if payload.is_global and not is_admin:
            raise EvaluationAccessDeniedError("Only administrators can create global evaluation datasets.")
        self._validate_cases(payload.cases)

        ds = EvaluationDatasetModel(
            user_id=user_id,
            name=payload.name.strip(),
            description=payload.description.strip(),
            version=1,
            is_active=True,
            is_global=bool(payload.is_global and is_admin),
        )
        self._db.add(ds)
        self._db.flush()

        for c in payload.cases:
            self._db.add(self._build_case_model(ds.id, c))

        self._db.commit()
        self._db.refresh(ds)
        logger.info("Created evaluation dataset id=%s version=1 user_id=%s", ds.id, user_id)
        return ds

    def list_datasets(
        self,
        user_id: str,
        limit: int = 25,
        offset: int = 0,
    ) -> List[EvaluationDatasetModel]:
        return (
            self._db.query(EvaluationDatasetModel)
            .filter(
                or_(
                    EvaluationDatasetModel.user_id == user_id,
                    EvaluationDatasetModel.is_global.is_(True),
                )
            )
            .order_by(desc(EvaluationDatasetModel.updated_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def get_dataset(
        self,
        dataset_id: str,
        user_id: str,
    ) -> Tuple[EvaluationDatasetModel, List[EvaluationCaseModel]]:
        ds = (
            self._db.query(EvaluationDatasetModel)
            .filter(EvaluationDatasetModel.id == dataset_id)
            .first()
        )
        if ds is None:
            raise EvaluationDatasetNotFoundError(f"Evaluation dataset '{dataset_id}' not found.")
        if ds.user_id != user_id and not ds.is_global:
            raise EvaluationAccessDeniedError("Access denied to this evaluation dataset.")

        cases = (
            self._db.query(EvaluationCaseModel)
            .filter(EvaluationCaseModel.dataset_id == ds.id)
            .order_by(EvaluationCaseModel.category, EvaluationCaseModel.case_key)
            .all()
        )
        return ds, cases

    def update_dataset(
        self,
        dataset_id: str,
        user_id: str,
        payload: EvaluationDatasetUpdateRequest,
        is_admin: bool = False,
    ) -> EvaluationDatasetModel:
        ds, _ = self.get_dataset(dataset_id, user_id)
        if ds.user_id != user_id and not is_admin:
            raise EvaluationAccessDeniedError("Only the dataset owner or admin can update this dataset.")

        if payload.name is not None:
            ds.name = payload.name.strip()
        if payload.description is not None:
            ds.description = payload.description.strip()
        if payload.is_active is not None:
            ds.is_active = payload.is_active

        if payload.cases is not None:
            self._validate_cases(payload.cases)
            self._db.query(EvaluationCaseModel).filter(
                EvaluationCaseModel.dataset_id == ds.id
            ).delete()
            for c in payload.cases:
                self._db.add(self._build_case_model(ds.id, c))
            ds.version += 1

        self._db.commit()
        self._db.refresh(ds)
        logger.info("Updated evaluation dataset id=%s version=%s user_id=%s", ds.id, ds.version, user_id)
        return ds

    @staticmethod
    def _build_case_model(dataset_id: str, c: EvaluationCaseInput) -> EvaluationCaseModel:
        return EvaluationCaseModel(
            dataset_id=dataset_id,
            case_key=c.case_key,
            category=c.category,
            description=c.description,
            input_scenario_json=c.input_scenario,
            expected_behavior_json=c.expected_behavior,
            evaluation_criteria_json=[item.model_dump() for item in c.evaluation_criteria],
            expected_outcome=c.expected_outcome,
            weight=c.weight,
            enabled=c.enabled,
        )
