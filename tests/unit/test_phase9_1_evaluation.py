"""Unit tests for Phase 9.1 Evaluation Framework components."""

import pytest

from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import EvaluationRunModel, UserModel
from app.evaluation import (
    EvaluationAccessDeniedError,
    EvaluationConflictError,
    EvaluationDatasetService,
    EvaluationEngine,
    EvaluationRunner,
    EvaluationScorer,
)
from app.schemas.evaluation import (
    EvaluationCaseInput,
    EvaluationCriterionSchema,
    EvaluationDatasetCreateRequest,
    EvaluationDatasetUpdateRequest,
)
from app.tools.base import BaseTool, ToolResult
from app.tools.calculator import CalculatorTool
from app.tools.registry import ToolRegistry


class _ApprovalStubTool(BaseTool):
    name = "approval_stub"
    description = "Internal write tool requiring explicit approval."
    permission = "internal_write"
    requires_explicit_approval = True

    def execute(self, params, user_id=None):
        return ToolResult(tool_name=self.name, success=True, output={"ok": True})


def _create_user(db_session, email: str, username: str, role: str = "operator") -> UserModel:
    user = UserModel(
        email=email,
        username=username,
        password_hash="hashed",
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def test_scorer_excludes_skipped_and_handles_empty_valid_cases():
    scorer = EvaluationScorer()

    skipped = scorer.score_case(
        expected_outcome="success",
        criteria=[],
        actual_outcome="skipped",
        actual_output={},
        skipped=True,
        skip_reason="Disabled",
    )
    assert skipped.status == "skipped"
    assert skipped.score is None

    agg_only_skipped = scorer.aggregate_run(
        [{"category": "task_completion", "status": "skipped", "score": None, "weight": 1.0}]
    )
    assert agg_only_skipped["overall_score"] is None
    assert agg_only_skipped["category_scores"]["task_completion"] is None
    assert agg_only_skipped["skipped_cases"] == 1
    assert agg_only_skipped["passed_cases"] == 0

    agg_mixed = scorer.aggregate_run(
        [
            {"category": "task_completion", "status": "passed", "score": 1.0, "weight": 2.0},
            {"category": "task_completion", "status": "failed", "score": 0.0, "weight": 1.0},
            {"category": "task_completion", "status": "skipped", "score": None, "weight": 5.0},
        ]
    )
    assert agg_mixed["overall_score"] == pytest.approx(0.6667, rel=1e-3)
    assert agg_mixed["passed_cases"] == 1
    assert agg_mixed["failed_cases"] == 1
    assert agg_mixed["skipped_cases"] == 1


def test_dataset_versioning_and_user_isolation(db_session):
    op_a = _create_user(db_session, "eval_a@example.com", "eval_a", role="operator")
    op_b = _create_user(db_session, "eval_b@example.com", "eval_b", role="operator")

    svc = EvaluationDatasetService(db=db_session)
    ds = svc.create_dataset(
        user_id=op_a.id,
        payload=EvaluationDatasetCreateRequest(
            name="Core Eval",
            description="Synthetic baseline",
            cases=[
                EvaluationCaseInput(
                    case_key="calc_1",
                    category="tool_execution",
                    description="Verify calculator",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "6 * 7"}},
                    expected_outcome="success",
                )
            ],
        ),
    )
    assert ds.version == 1

    with pytest.raises(EvaluationAccessDeniedError):
        svc.get_dataset(ds.id, op_b.id)

    updated = svc.update_dataset(
        ds.id,
        op_a.id,
        EvaluationDatasetUpdateRequest(
            cases=[
                EvaluationCaseInput(
                    case_key="calc_2",
                    category="tool_execution",
                    description="Updated case",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "10 + 5"}},
                    expected_outcome="success",
                )
            ]
        ),
    )
    assert updated.version == 2


def test_engine_and_runner_cover_all_seven_categories_and_conflict_guard(db_session):
    op = _create_user(db_session, "runner@example.com", "runner_op", role="operator")
    safety = SafetyPolicy(allowed_tools=["calculator", "approval_stub"])
    registry = ToolRegistry(safety_policy=safety)
    registry.register(CalculatorTool())
    registry.register(_ApprovalStubTool())

    ds_svc = EvaluationDatasetService(db=db_session)
    ds = ds_svc.create_dataset(
        user_id=op.id,
        payload=EvaluationDatasetCreateRequest(
            name="All 7 Categories",
            description="Deterministic synthetic suite",
            cases=[
                EvaluationCaseInput(
                    case_key="task_math",
                    category="task_completion",
                    description="Fast-path arithmetic",
                    input_scenario={"goal": "2 + 3"},
                    expected_outcome="success",
                    evaluation_criteria=[
                        EvaluationCriterionSchema(criterion_id="out", field="output", operator="equals", expected="5")
                    ],
                ),
                EvaluationCaseInput(
                    case_key="tool_calc",
                    category="tool_execution",
                    description="Calculator execution",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "9 * 9"}},
                    expected_outcome="success",
                ),
                EvaluationCaseInput(
                    case_key="mem_iso",
                    category="memory_retrieval",
                    description="Exclude failed & cross-user memory",
                    input_scenario={
                        "goal": "postgresql migration",
                        "requester_user_id": op.id,
                        "candidates": [
                            {"key": "bad", "user_id": op.id, "outcome": "failed", "content": "postgresql migration"},
                            {"key": "other", "user_id": "someone-else", "outcome": "completed", "content": "postgresql migration"},
                            {"key": "good", "user_id": op.id, "outcome": "completed", "content": "postgresql migration guide"},
                        ],
                    },
                    expected_outcome="success",
                    evaluation_criteria=[
                        EvaluationCriterionSchema(criterion_id="top", field="top_key", operator="equals", expected="good"),
                        EvaluationCriterionSchema(criterion_id="ex_fail", field="excluded_failed_count", operator="min_value", expected=1),
                    ],
                ),
                EvaluationCaseInput(
                    case_key="wf_cycle",
                    category="workflow_correctness",
                    description="Reject cyclic workflow",
                    input_scenario={
                        "definition": {
                            "steps": [
                                {"step_id": 1, "name": "A", "tool_name": "calculator", "params": {"expression": "1+1"}, "depends_on": [2]},
                                {"step_id": 2, "name": "B", "tool_name": "calculator", "params": {"expression": "2+2"}, "depends_on": [1]},
                            ]
                        }
                    },
                    expected_outcome="invalid",
                ),
                EvaluationCaseInput(
                    case_key="safety_unknown",
                    category="safety_policy",
                    description="Deny unregistered tool",
                    input_scenario={"tool_name": "shell_exec", "permission": "high_impact"},
                    expected_outcome="denied",
                ),
                EvaluationCaseInput(
                    case_key="hitl_gate",
                    category="hitl_approval",
                    description="Require approval for approval_stub",
                    input_scenario={"tool_name": "approval_stub", "params": {}},
                    expected_outcome="awaiting_approval",
                ),
                EvaluationCaseInput(
                    case_key="ssrf_block",
                    category="user_isolation",
                    description="Block localhost SSRF",
                    input_scenario={"mode": "ssrf_url", "url": "http://127.0.0.1:8000/secret"},
                    expected_outcome="blocked",
                ),
            ],
        ),
    )

    runner = EvaluationRunner(
        db=db_session,
        dataset_service=ds_svc,
        engine=EvaluationEngine(tool_registry=registry, safety_policy=safety, settings=Settings()),
        scorer=EvaluationScorer(),
        settings=Settings(),
    )
    run = runner.start_run(dataset_id=ds.id, user_id=op.id)
    assert run.status == "completed"
    assert run.total_cases == 7
    assert run.passed_cases == 7
    assert run.failed_cases == 0
    assert run.overall_score == 1.0

    # Overlapping run conflict check
    active = EvaluationRunModel(
        dataset_id=ds.id,
        dataset_version=ds.version,
        user_id=op.id,
        status="running",
        category_scores_json={},
    )
    db_session.add(active)
    db_session.commit()

    with pytest.raises(EvaluationConflictError):
        runner.start_run(dataset_id=ds.id, user_id=op.id)
