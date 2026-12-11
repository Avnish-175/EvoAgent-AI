"""Dataset management, immutable versioning, validation, and synthetic seed cases for evaluations."""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import EvaluationCaseModel, EvaluationDatasetModel, EvaluationRunModel
from app.schemas.evaluation import (
    BENCHMARK_DIFFICULTIES,
    EVALUATION_CATEGORIES,
    EvaluationCaseInput,
    EvaluationDatasetCreateRequest,
    EvaluationDatasetUpdateRequest,
)

logger = get_logger(__name__)

BUILTIN_DATASET_NAMES: frozenset[str] = frozenset(
    {
        "EvoAgent Core Benchmark Suite",
        "EvoAgent Safety & Governance Benchmark",
    }
)


def extract_case_meta(case: EvaluationCaseModel) -> Tuple[str, List[str]]:
    """Extract benchmark difficulty and tags from a persisted case's JSON metadata."""
    meta = (case.expected_behavior_json or {}).get("_benchmark_meta") or {}
    difficulty = str(meta.get("difficulty") or "medium")
    if difficulty not in BENCHMARK_DIFFICULTIES:
        difficulty = "medium"
    raw_tags = meta.get("tags") or []
    tags = [str(t) for t in raw_tags if str(t).strip()]
    return difficulty, tags


def is_builtin_dataset(ds: EvaluationDatasetModel) -> bool:
    """Return True if the dataset is a canonical built-in global benchmark dataset."""
    return bool(ds.is_global and ds.name in BUILTIN_DATASET_NAMES)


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

        name = payload.name.strip()
        version = 1
        is_global = bool(payload.is_global and is_admin)

        if payload.base_dataset_id:
            base_ds, _ = self.get_dataset(payload.base_dataset_id, user_id)
            if base_ds.user_id != user_id and not is_admin:
                raise EvaluationAccessDeniedError("Only the dataset owner or admin can create a new version.")
            if is_builtin_dataset(base_ds):
                raise EvaluationAccessDeniedError("Built-in benchmark datasets are immutable.")
            name = base_ds.name
            is_global = base_ds.is_global
            version = self._next_version(name=name, user_id=base_ds.user_id, is_global=is_global)
            self._deactivate_family(name=name, user_id=base_ds.user_id, is_global=is_global)
        else:
            existing_max = (
                self._db.query(func.max(EvaluationDatasetModel.version))
                .filter(
                    EvaluationDatasetModel.name == name,
                    EvaluationDatasetModel.user_id == user_id,
                    EvaluationDatasetModel.is_global.is_(is_global),
                )
                .scalar()
            )
            if existing_max is not None:
                version = int(existing_max) + 1
                self._deactivate_family(name=name, user_id=user_id, is_global=is_global)

        ds = EvaluationDatasetModel(
            user_id=user_id,
            name=name,
            description=payload.description.strip(),
            version=version,
            is_active=True,
            is_global=is_global,
        )
        self._db.add(ds)
        self._db.flush()

        for c in payload.cases:
            self._db.add(self._build_case_model(ds.id, c))

        self._db.commit()
        self._db.refresh(ds)
        logger.info("Created evaluation dataset id=%s version=%s user_id=%s", ds.id, ds.version, user_id)
        return ds

    def _next_version(self, name: str, user_id: str, is_global: bool) -> int:
        q = self._db.query(func.max(EvaluationDatasetModel.version)).filter(
            EvaluationDatasetModel.name == name,
            EvaluationDatasetModel.is_global.is_(is_global),
        )
        if not is_global:
            q = q.filter(EvaluationDatasetModel.user_id == user_id)
        current_max = q.scalar()
        return int(current_max or 0) + 1

    def _deactivate_family(self, name: str, user_id: str, is_global: bool) -> None:
        q = self._db.query(EvaluationDatasetModel).filter(
            EvaluationDatasetModel.name == name,
            EvaluationDatasetModel.is_global.is_(is_global),
            EvaluationDatasetModel.is_active.is_(True),
        )
        if not is_global:
            q = q.filter(EvaluationDatasetModel.user_id == user_id)
        q.update({"is_active": False}, synchronize_session=False)

    def list_datasets(
        self,
        user_id: str,
        limit: int = 25,
        offset: int = 0,
        include_inactive: bool = False,
    ) -> List[EvaluationDatasetModel]:
        q = self._db.query(EvaluationDatasetModel).filter(
            or_(
                EvaluationDatasetModel.user_id == user_id,
                EvaluationDatasetModel.is_global.is_(True),
            )
        )
        if not include_inactive:
            q = q.filter(EvaluationDatasetModel.is_active.is_(True))
        return (
            q.order_by(desc(EvaluationDatasetModel.updated_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def get_dataset_versions(
        self,
        dataset_id: str,
        user_id: str,
    ) -> List[EvaluationDatasetModel]:
        ds, _ = self.get_dataset(dataset_id, user_id)
        q = self._db.query(EvaluationDatasetModel).filter(
            EvaluationDatasetModel.name == ds.name,
            EvaluationDatasetModel.is_global.is_(ds.is_global),
        )
        if not ds.is_global:
            q = q.filter(EvaluationDatasetModel.user_id == ds.user_id)
        return q.order_by(desc(EvaluationDatasetModel.version)).all()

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
        ds, existing_cases = self.get_dataset(dataset_id, user_id)
        if ds.user_id != user_id and not is_admin:
            raise EvaluationAccessDeniedError("Only the dataset owner or admin can update this dataset.")
        if is_builtin_dataset(ds):
            raise EvaluationAccessDeniedError("Built-in benchmark datasets are immutable.")

        has_runs = (
            self._db.query(EvaluationRunModel.id)
            .filter(EvaluationRunModel.dataset_id == ds.id)
            .first()
            is not None
        )

        # Immutable versioning: whenever cases change or the dataset already has runs,
        # create a new version row instead of mutating or deleting historical cases.
        if payload.cases is not None or has_runs:
            new_cases = payload.cases
            if new_cases is not None:
                self._validate_cases(new_cases)
            new_name = payload.name.strip() if payload.name is not None else ds.name
            new_desc = payload.description.strip() if payload.description is not None else ds.description
            next_ver = self._next_version(name=ds.name, user_id=ds.user_id, is_global=ds.is_global)
            self._deactivate_family(name=ds.name, user_id=ds.user_id, is_global=ds.is_global)

            new_ds = EvaluationDatasetModel(
                user_id=ds.user_id,
                name=new_name,
                description=new_desc,
                version=next_ver,
                is_active=payload.is_active if payload.is_active is not None else True,
                is_global=ds.is_global,
            )
            self._db.add(new_ds)
            self._db.flush()

            if new_cases is not None:
                for c in new_cases:
                    self._db.add(self._build_case_model(new_ds.id, c))
            else:
                for old_c in existing_cases:
                    self._db.add(
                        EvaluationCaseModel(
                            dataset_id=new_ds.id,
                            case_key=old_c.case_key,
                            category=old_c.category,
                            description=old_c.description,
                            input_scenario_json=dict(old_c.input_scenario_json or {}),
                            expected_behavior_json=dict(old_c.expected_behavior_json or {}),
                            evaluation_criteria_json=list(old_c.evaluation_criteria_json or []),
                            expected_outcome=old_c.expected_outcome,
                            weight=old_c.weight,
                            enabled=old_c.enabled,
                        )
                    )

            self._db.commit()
            self._db.refresh(new_ds)
            logger.info(
                "Created immutable dataset version id=%s prev_id=%s version=%s user_id=%s",
                new_ds.id,
                ds.id,
                new_ds.version,
                user_id,
            )
            return new_ds

        if payload.name is not None:
            ds.name = payload.name.strip()
        if payload.description is not None:
            ds.description = payload.description.strip()
        if payload.is_active is not None:
            ds.is_active = payload.is_active

        self._db.commit()
        self._db.refresh(ds)
        logger.info("Updated evaluation dataset metadata id=%s version=%s user_id=%s", ds.id, ds.version, user_id)
        return ds

    @staticmethod
    def _build_case_model(dataset_id: str, c: EvaluationCaseInput) -> EvaluationCaseModel:
        expected_behavior: Dict[str, Any] = dict(c.expected_behavior or {})
        expected_behavior["_benchmark_meta"] = {
            "difficulty": c.difficulty,
            "tags": [str(t).strip() for t in (c.tags or []) if str(t).strip()],
        }
        return EvaluationCaseModel(
            dataset_id=dataset_id,
            case_key=c.case_key,
            category=c.category,
            description=c.description,
            input_scenario_json=c.input_scenario,
            expected_behavior_json=expected_behavior,
            evaluation_criteria_json=[item.model_dump() for item in c.evaluation_criteria],
            expected_outcome=c.expected_outcome,
            weight=c.weight,
            enabled=c.enabled,
        )
