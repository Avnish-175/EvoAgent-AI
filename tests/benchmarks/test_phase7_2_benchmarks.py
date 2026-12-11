"""Reproducible mocked benchmarks for Phase 7.2 latency, LLM call count, and concurrency."""

from concurrent.futures import ThreadPoolExecutor
import time

from app.agent.planner import TaskPlanner
from app.core.config import Settings
from app.db.models import EpisodicMemoryModel, SessionModel, TaskModel, UserModel
from app.memory.episodic import EpisodeRecord, PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory, ProcedureTemplate
from app.memory.retriever import HybridMemoryRetriever
from app.memory.working import WorkingMemory
from app.services.learning_service import LearningService
from app.services.task_service import TaskService
from app.tools.registry import build_default_tool_registry
from tests.conftest import MockLLMProvider, MockSemanticMemory


def test_phase7_2_reproducible_benchmarks(db_session, monkeypatch):
    user = UserModel(
        id="bench-u1",
        email="bench@test.local",
        username="bench_user",
        password_hash="x",
        role="user",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(SessionModel(id="bench-s1", user_id=user.id))
    db_session.commit()

    # Seed 15 episodes and 5 procedures
    ep_mem = PostgresEpisodicMemory(db_session)
    for i in range(15):
        tid = f"bench-t-{i}"
        db_session.add(
            TaskModel(
                id=tid,
                user_id=user.id,
                session_id="bench-s1",
                goal=f"Calculate budget metric {i}",
                status="completed",
            )
        )
        db_session.flush()
        ep_mem.record_episode(
            EpisodeRecord(
                user_id=user.id,
                task_id=tid,
                session_id="bench-s1",
                goal=f"Calculate budget metric {i}",
                plan_summary="Use calculator",
                outcome="completed",
                evaluation_json={"task_succeeded": True},
            )
        )

    proc_mem = PostgresProceduralMemory(db_session)
    for i in range(5):
        proc_mem.register_procedure(
            ProcedureTemplate(
                user_id=user.id,
                is_global=False,
                procedure_key=f"bench_proc_{i}",
                description=f"Calculate budget metric {i}",
                steps_template=["Use calculator"],
                is_active=True,
                is_approved=True,
            )
        )

    settings = Settings()
    sem_mem = MockSemanticMemory(available=True)
    retriever = HybridMemoryRetriever(settings, ep_mem, sem_mem, proc_mem)

    # 1. Memory retrieval latency benchmark
    t0 = time.perf_counter()
    _, _, retrieved = retriever.retrieve_context(
        "Calculate budget metric 1", user_id=user.id, session_id="bench-s1"
    )
    retrieval_ms = (time.perf_counter() - t0) * 1000.0
    assert retrieved >= 1

    # 2. Simple task planning latency & LLM call count (deterministic fast path = 0 LLM calls)
    mock_llm = MockLLMProvider()
    planner = TaskPlanner(mock_llm, max_steps=6, max_attempts=2)
    t1 = time.perf_counter()
    planner.create_plan("12 * 8", [{"name": "calculator", "description": "math"}], [])
    fast_plan_ms = (time.perf_counter() - t1) * 1000.0
    assert planner.last_llm_calls == 0

    # 3. Full mocked task execution + learning cycle duration
    monkeypatch.setattr(
        "app.services.task_service.get_llm_provider",
        lambda settings=None, model_override=None: mock_llm,
    )
    svc = TaskService(
        db=db_session,
        settings=settings,
        tool_registry=build_default_tool_registry(settings),
        working_memory=WorkingMemory(),
        semantic_memory=sem_mem,
        episodic_memory=ep_mem,
        procedural_memory=proc_mem,
        learning_service=LearningService(db_session),
    )

    t2 = time.perf_counter()
    task = svc.create_task("Calculate 25 * 4", session_id="bench-s1", user_id=user.id)
    done = svc.submit_task(task.id, user_id=user.id)
    task_ms = (time.perf_counter() - t2) * 1000.0
    assert done.status == "completed"
    rm = (done.evaluation_json or {}).get("runtime_metrics") or {}
    assert rm.get("llm_calls", 0) <= 1  # Fast paths keep LLM calls minimal

    # 4. Concurrent planning calls benchmark (thread-safe stateless planner)
    t3 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda expr: TaskPlanner(mock_llm).create_plan(
                    expr, [{"name": "calculator", "description": "math"}], []
                ),
                ["2+2", "3*4", "10-5", "8/2"],
            )
        )
    concurrent_ms = (time.perf_counter() - t3) * 1000.0
    assert len(results) == 4

    print(
        f"\n[BENCHMARK] retrieval={retrieval_ms:.2f}ms | fast_plan={fast_plan_ms:.2f}ms | "
        f"full_mocked_task={task_ms:.2f}ms (llm_calls={rm.get('llm_calls')}) | "
        f"concurrent_4_plans={concurrent_ms:.2f}ms"
    )
