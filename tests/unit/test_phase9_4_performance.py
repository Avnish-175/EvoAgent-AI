"""Essential unit checks for Phase 9.4 Performance & Resource Benchmarking."""

from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import UserModel
from app.evaluation import PerformanceBenchmarkService, PerformanceRunNotFoundError
from app.schemas.evaluation import PerformanceBenchmarkStartRequest
from app.tools.calculator import CalculatorTool
from app.tools.registry import ToolRegistry


def _create_user(db_session, email: str, username: str) -> UserModel:
    user = UserModel(
        email=email,
        username=username,
        password_hash="hashed",
        role="operator",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def test_performance_benchmark_metrics_honest_reporting_and_isolation(db_session):
    op_a = _create_user(db_session, "perf_a@example.com", "perf_a")
    op_b = _create_user(db_session, "perf_b@example.com", "perf_b")

    safety = SafetyPolicy(allowed_tools=["calculator"])
    registry = ToolRegistry(safety_policy=safety)
    registry.register(CalculatorTool())
    svc = PerformanceBenchmarkService(
        db=db_session,
        tool_registry=registry,
        safety_policy=safety,
        settings=Settings(),
    )

    run_small = svc.run_benchmark(
        user_id=op_a.id,
        payload=PerformanceBenchmarkStartRequest(
            benchmark_type="deterministic_tool",
            warmup_iterations=1,
            iterations=3,
            latency_warn_ms=0.001,  # force threshold warning check
        ),
    )
    assert run_small.status == "completed"
    assert run_small.latency.sample_count == 3
    assert run_small.latency.small_sample is True
    assert run_small.latency.avg_ms is not None
    assert run_small.resources.gpu_available is False
    assert run_small.llm_usage.tokens_available is False
    assert run_small.llm_usage.total_tokens is None
    assert len(run_small.warnings) >= 1

    # User isolation
    try:
        svc.get_run(run_small.run_id, op_b.id)
        assert False, "Expected PerformanceRunNotFoundError for other user"
    except PerformanceRunNotFoundError:
        pass


def test_performance_comparison_compatibility_guard(db_session):
    op = _create_user(db_session, "perf_cmp@example.com", "perf_cmp")
    safety = SafetyPolicy(allowed_tools=["calculator"])
    registry = ToolRegistry(safety_policy=safety)
    registry.register(CalculatorTool())
    svc = PerformanceBenchmarkService(
        db=db_session,
        tool_registry=registry,
        safety_policy=safety,
        settings=Settings(),
    )

    r_tool = svc.run_benchmark(
        user_id=op.id,
        payload=PerformanceBenchmarkStartRequest(benchmark_type="deterministic_tool", warmup_iterations=0, iterations=2),
    )
    r_mem = svc.run_benchmark(
        user_id=op.id,
        payload=PerformanceBenchmarkStartRequest(benchmark_type="memory_retrieval", warmup_iterations=0, iterations=2),
    )

    incomp = svc.compare_runs(r_tool.run_id, r_mem.run_id, op.id)
    assert incomp.comparable is False
    assert incomp.verdict == "inconclusive"
    assert len(incomp.comparability_reasons) >= 1

    trends = svc.get_trends(user_id=op.id)
    assert trends.total_runs == 2
