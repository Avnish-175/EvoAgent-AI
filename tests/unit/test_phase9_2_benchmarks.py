"""Unit tests for Phase 9.2 Benchmark Dataset Management, Versioning, Execution, and Comparison."""

from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import UserModel
from app.evaluation import (
    BenchmarkService,
    EvaluationAccessDeniedError,
    EvaluationDatasetService,
    EvaluationEngine,
    EvaluationRunner,
    EvaluationScorer,
)
from app.schemas.evaluation import (
    EvaluationCaseInput,
    EvaluationDatasetCreateRequest,
    EvaluationDatasetUpdateRequest,
)
from app.tools.calculator import CalculatorTool
from app.tools.registry import ToolRegistry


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


def test_builtin_benchmarks_seeded_and_immutable(db_session):
    op = _create_user(db_session, "bm_op@example.com", "bm_op", role="operator")
    svc = BenchmarkService(db=db_session)
    datasets = svc.list_datasets(user_id=op.id, dataset_type="builtin")
    assert len(datasets) == 2
    names = {d.name for d in datasets}
    assert "EvoAgent Core Benchmark Suite" in names
    assert "EvoAgent Safety & Governance Benchmark" in names

    ds_svc = EvaluationDatasetService(db=db_session)
    core = next(d for d in datasets if d.name == "EvoAgent Core Benchmark Suite")
    try:
        ds_svc.update_dataset(
            core.id,
            op.id,
            EvaluationDatasetUpdateRequest(description="Tamper"),
            is_admin=True,
        )
        assert False, "Expected EvaluationAccessDeniedError for built-in dataset"
    except EvaluationAccessDeniedError:
        pass


def test_immutable_dataset_versioning_preserves_history(db_session):
    op = _create_user(db_session, "ver_op@example.com", "ver_op", role="operator")
    ds_svc = EvaluationDatasetService(db=db_session)
    v1 = ds_svc.create_dataset(
        user_id=op.id,
        payload=EvaluationDatasetCreateRequest(
            name="Custom Suite",
            description="v1",
            cases=[
                EvaluationCaseInput(
                    case_key="c1",
                    category="tool_selection",
                    difficulty="easy",
                    description="Calc 1",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "2 + 2"}},
                    expected_outcome="success",
                )
            ],
        ),
    )
    v2 = ds_svc.update_dataset(
        v1.id,
        op.id,
        EvaluationDatasetUpdateRequest(
            description="v2",
            cases=[
                EvaluationCaseInput(
                    case_key="c1",
                    category="tool_selection",
                    difficulty="medium",
                    description="Calc 2",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "3 * 3"}},
                    expected_outcome="success",
                )
            ],
        ),
    )
    assert v1.id != v2.id
    assert v2.version == 2
    versions = BenchmarkService(db=db_session).get_dataset_versions(v2.id, op.id)
    assert [v.version for v in versions] == [2, 1]


def test_filtered_benchmark_execution_and_comparability_guard(db_session):
    op = _create_user(db_session, "cmp_op@example.com", "cmp_op", role="operator")
    safety = SafetyPolicy(allowed_tools=["calculator"])
    registry = ToolRegistry(safety_policy=safety)
    registry.register(CalculatorTool())

    bm_svc = BenchmarkService(db=db_session)
    datasets = bm_svc.list_datasets(user_id=op.id, dataset_type="builtin")
    core = next(d for d in datasets if d.name == "EvoAgent Core Benchmark Suite")

    runner = EvaluationRunner(
        db=db_session,
        dataset_service=EvaluationDatasetService(db=db_session),
        engine=EvaluationEngine(tool_registry=registry, safety_policy=safety, settings=Settings()),
        scorer=EvaluationScorer(),
        settings=Settings(),
    )

    run_easy_a = runner.start_run(
        dataset_id=core.id,
        user_id=op.id,
        difficulties=["easy"],
        agent_version="v1",
    )
    run_easy_b = runner.start_run(
        dataset_id=core.id,
        user_id=op.id,
        difficulties=["easy"],
        agent_version="v2",
    )
    run_hard = runner.start_run(
        dataset_id=core.id,
        user_id=op.id,
        difficulties=["hard"],
        agent_version="v2",
    )

    comp_same = bm_svc.compare_runs(run_easy_a.id, run_easy_b.id, op.id)
    assert comp_same.comparable is True
    assert comp_same.verdict == "unchanged"

    comp_diff = bm_svc.compare_runs(run_easy_a.id, run_hard.id, op.id)
    assert comp_diff.comparable is False
    assert comp_diff.verdict == "inconclusive"
