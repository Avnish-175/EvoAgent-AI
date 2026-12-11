"""Essential unit checks for Phase 9.3 Regression Detection, Compatibility, and Trends."""

from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import EvaluationResultModel, EvaluationRunModel, UserModel
from app.evaluation import (
    EvaluationDatasetService,
    EvaluationEngine,
    EvaluationRunner,
    EvaluationScorer,
    RegressionReportNotFoundError,
    RegressionService,
)
from app.schemas.evaluation import (
    EvaluationCaseInput,
    EvaluationDatasetCreateRequest,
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


def test_regression_detection_never_flags_skipped_and_persists_report(db_session):
    op_a = _create_user(db_session, "reg_a@example.com", "reg_a")
    op_b = _create_user(db_session, "reg_b@example.com", "reg_b")

    ds_svc = EvaluationDatasetService(db=db_session)
    ds = ds_svc.create_dataset(
        user_id=op_a.id,
        payload=EvaluationDatasetCreateRequest(
            name="Regression Suite",
            description="Synthetic regression check",
            cases=[
                EvaluationCaseInput(
                    case_key="c_pass",
                    category="tool_selection",
                    difficulty="easy",
                    description="Passes",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "2 + 2"}},
                    expected_outcome="success",
                ),
                EvaluationCaseInput(
                    case_key="c_skip",
                    category="tool_selection",
                    difficulty="medium",
                    description="Skipped",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "3 + 3"}},
                    expected_outcome="success",
                    enabled=False,
                ),
            ],
        ),
    )

    safety = SafetyPolicy(allowed_tools=["calculator"])
    registry = ToolRegistry(safety_policy=safety)
    registry.register(CalculatorTool())
    runner = EvaluationRunner(
        db=db_session,
        dataset_service=ds_svc,
        engine=EvaluationEngine(tool_registry=registry, safety_policy=safety, settings=Settings()),
        scorer=EvaluationScorer(),
        settings=Settings(),
    )

    base_run = runner.start_run(dataset_id=ds.id, user_id=op_a.id, agent_version="a1", strategy_version="s1")
    cand_run = runner.start_run(dataset_id=ds.id, user_id=op_a.id, agent_version="a2", strategy_version="s2")

    # Simulate c_pass failing in candidate run while c_skip remains skipped
    for res in cand_run.results:
        if res.case_key == "c_pass":
            res.status = "failed"
            res.score = 0.0
            res.failure_explanation = "Simulated regression"
    cand_run.overall_score = 0.0
    cand_run.passed_cases = 0
    cand_run.failed_cases = 1
    db_session.commit()

    reg_svc = RegressionService(db=db_session)
    report = reg_svc.compare_runs(base_run.id, cand_run.id, op_a.id, persist=True)
    assert report.report_id is not None
    assert report.comparable is True
    assert report.verdict == "regression"
    assert len(report.newly_failing_cases) == 1
    assert report.newly_failing_cases[0].case_key == "c_pass"
    assert report.inconclusive_count == 1  # skipped case must be inconclusive, never regression
    assert report.version_comparison.agent_version_changed is True

    # User isolation: op_b cannot fetch op_a's regression report
    try:
        reg_svc.get_report(report.report_id, op_b.id)
        assert False, "Expected RegressionReportNotFoundError for other user"
    except RegressionReportNotFoundError:
        pass

    trends = reg_svc.get_trends(user_id=op_a.id)
    assert trends.total_runs == 2
    assert trends.regression_frequency.regression_count == 1
    assert len(trends.version_changes) == 1


def test_incompatible_runs_marked_inconclusive(db_session):
    op = _create_user(db_session, "incomp@example.com", "incomp")
    ds_svc = EvaluationDatasetService(db=db_session)
    ds1 = ds_svc.create_dataset(
        user_id=op.id,
        payload=EvaluationDatasetCreateRequest(
            name="Suite One",
            description="v1",
            cases=[
                EvaluationCaseInput(
                    case_key="c1",
                    category="tool_selection",
                    difficulty="easy",
                    description="Case 1",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "1 + 1"}},
                    expected_outcome="success",
                )
            ],
        ),
    )
    ds2 = ds_svc.create_dataset(
        user_id=op.id,
        payload=EvaluationDatasetCreateRequest(
            name="Suite Two",
            description="v1",
            cases=[
                EvaluationCaseInput(
                    case_key="c1",
                    category="tool_selection",
                    difficulty="easy",
                    description="Case 1",
                    input_scenario={"tool_name": "calculator", "params": {"expression": "1 + 1"}},
                    expected_outcome="success",
                )
            ],
        ),
    )

    safety = SafetyPolicy(allowed_tools=["calculator"])
    registry = ToolRegistry(safety_policy=safety)
    registry.register(CalculatorTool())
    runner = EvaluationRunner(
        db=db_session,
        dataset_service=ds_svc,
        engine=EvaluationEngine(tool_registry=registry, safety_policy=safety, settings=Settings()),
        scorer=EvaluationScorer(),
        settings=Settings(),
    )
    r1 = runner.start_run(dataset_id=ds1.id, user_id=op.id)
    r2 = runner.start_run(dataset_id=ds2.id, user_id=op.id)

    report = RegressionService(db=db_session).compare_runs(r1.id, r2.id, op.id, persist=False)
    assert report.comparable is False
    assert report.verdict == "inconclusive"
    assert len(report.comparability_reasons) >= 1
