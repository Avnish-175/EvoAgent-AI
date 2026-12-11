"""Unit tests for Phase 7.2: HybridMemoryRetriever, Planner, Evaluator, Strategy, and Metrics isolation."""

from datetime import datetime, timezone

from app.agent.evaluator import ResultEvaluator
from app.agent.planner import TaskPlanner
from app.agent.state import StepExecutionRecord
from app.core.config import Settings
from app.db.models import (
    ConsolidatedKnowledgeModel,
    EpisodicMemoryModel,
    SessionModel,
    TaskModel,
    UserModel,
)
from app.learning.consolidator import ExperienceConsolidator
from app.learning.strategy_optimizer import PostgresStrategyOptimizer
from app.llm.base import BaseLLMProvider, LLMMessage, LLMResponse
from app.memory.base import MemoryItem
from app.memory.episodic import EpisodeRecord, PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory, ProcedureTemplate
from app.memory.retriever import HybridMemoryRetriever
from app.services.metrics_service import MetricsService
from tests.conftest import MockLLMProvider, MockSemanticMemory


def _seed_user(db, uid: str, name: str) -> UserModel:
    u = UserModel(
        id=uid,
        email=f"{name}@test.local",
        username=name,
        password_hash="x",
        role="user",
        is_active=True,
    )
    db.add(u)
    db.commit()
    return u


def test_hybrid_retriever_excludes_failed_and_enforces_isolation(db_session):
    alice = _seed_user(db_session, "u-a", "alice72")
    bob = _seed_user(db_session, "u-b", "bob72")

    db_session.add_all([SessionModel(id="s-a", user_id=alice.id), SessionModel(id="s-b", user_id=bob.id)])
    db_session.add_all(
        [
            TaskModel(id="t-a-ok", user_id=alice.id, session_id="s-a", goal="Calculate tax rate", status="completed"),
            TaskModel(id="t-a-fail", user_id=alice.id, session_id="s-a", goal="Calculate tax rate", status="failed"),
            TaskModel(id="t-b-ok", user_id=bob.id, session_id="s-b", goal="Calculate tax rate", status="completed"),
        ]
    )
    db_session.commit()

    ep_mem = PostgresEpisodicMemory(db_session)
    ep_mem.record_episode(
        EpisodeRecord(
            user_id=alice.id,
            task_id="t-a-ok",
            session_id="s-a",
            goal="Calculate tax rate",
            plan_summary="Use calculator",
            outcome="completed",
            evaluation_json={"task_succeeded": True},
        )
    )
    ep_mem.record_episode(
        EpisodeRecord(
            user_id=alice.id,
            task_id="t-a-fail",
            session_id="s-a",
            goal="Calculate tax rate",
            plan_summary="Bad plan",
            outcome="failed",
            evaluation_json={"task_succeeded": False},
        )
    )
    ep_mem.record_episode(
        EpisodeRecord(
            user_id=bob.id,
            task_id="t-b-ok",
            session_id="s-b",
            goal="Calculate tax rate",
            plan_summary="Bob secret plan",
            outcome="completed",
            evaluation_json={"task_succeeded": True},
        )
    )

    proc_mem = PostgresProceduralMemory(db_session)
    proc_mem.register_procedure(
        ProcedureTemplate(
            user_id=alice.id,
            is_global=False,
            procedure_key="alice_tax_proc",
            description="Calculate tax rate accurately",
            steps_template=["Use calculator"],
            is_active=True,
            is_approved=True,
        )
    )

    sem_mem = MockSemanticMemory(available=True)
    sem_mem.store(
        MemoryItem(
            id="sem-1",
            memory_type="semantic",
            content="Tax rate formula note",
            user_id=alice.id,
            metadata={"source_type": "consolidated_experience"},
        )
    )

    retriever = HybridMemoryRetriever(Settings(), ep_mem, sem_mem, proc_mem)
    ctx, reused_keys, count = retriever.retrieve_context(
        goal="Calculate tax rate", user_id=alice.id, session_id="s-a"
    )

    assert "alice_tax_proc" in reused_keys
    assert len(ctx["episodic"]) == 1
    assert "Bad plan" not in ctx["episodic"][0]
    assert "Bob secret plan" not in ctx["episodic"][0]
    assert "[consolidated_insight]" in ctx["semantic"][0]
    assert count >= 3


def test_planner_fast_path_malformed_retry_and_unregistered_tool_rejection():
    # 1. Deterministic fast path uses 0 LLM calls for simple arithmetic
    mock_llm = MockLLMProvider()
    planner = TaskPlanner(mock_llm, max_steps=6, max_attempts=2)
    fast = planner.create_plan(
        "Calculate 12 * 5",
        available_tools=[{"name": "calculator", "description": "math"}],
        conversation_context=[],
    )
    assert len(fast) == 1
    assert fast[0].tool_name == "calculator"
    assert planner.last_llm_calls == 0

    # 2. Malformed LLM output + invented tool -> bounded retries then safe fallback
    class _BadPlannerLLM(BaseLLMProvider):
        provider_name = "bad"
        model_name = "bad"

        def __init__(self):
            self.calls = 0

        def generate(self, prompt, system_prompt=None, temperature=None, json_mode=False):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(content="not json at all", model="bad", provider="bad")
            return LLMResponse(
                content='{"steps": [{"step_id": 1, "description": "Hack", "action_type": "tool", "tool_name": "unrestricted_shell"}]}',
                model="bad",
                provider="bad",
            )

        def chat(self, messages, temperature=None, json_mode=False):
            return self.generate("")

        def health_check(self):
            return {"reachable": True}

    bad_llm = _BadPlannerLLM()
    bounded_planner = TaskPlanner(bad_llm, max_steps=6, max_attempts=2)
    fallback = bounded_planner.create_plan(
        "Explain quantum computing",
        available_tools=[{"name": "calculator", "description": "math"}],
        conversation_context=[],
    )
    assert bad_llm.calls == 2
    assert len(fallback) == 1
    assert fallback[0].action_type == "reasoning"
    assert fallback[0].tool_name is None


def test_evaluator_never_allows_success_when_step_failed():
    evaluator = ResultEvaluator(MockLLMProvider(), max_attempts=1)
    res = evaluator.evaluate(
        goal="Compute result",
        step_results=[
            StepExecutionRecord(
                step_id=1,
                description="Tool step",
                action_type="tool",
                tool_name="calculator",
                success=False,
                error="Division by zero",
            )
        ],
        final_response="It succeeded!",
    )
    assert res.task_succeeded is False
    assert res.recommended_action in ("retry", "stop")


def test_consolidation_privacy_and_metrics_isolation(db_session):
    alice = _seed_user(db_session, "u-m1", "alice_m")
    bob = _seed_user(db_session, "u-m2", "bob_m")

    db_session.add_all([SessionModel(id="sm-1", user_id=alice.id), SessionModel(id="sm-2", user_id=bob.id)])
    db_session.add_all(
        [
            TaskModel(id="tm-1", user_id=alice.id, session_id="sm-1", goal="Alpha", status="completed"),
            TaskModel(id="tm-2", user_id=alice.id, session_id="sm-1", goal="Alpha", status="completed"),
            TaskModel(id="tm-3", user_id=bob.id, session_id="sm-2", goal="Beta", status="failed"),
        ]
    )
    db_session.add_all(
        [
            EpisodicMemoryModel(
                user_id=alice.id,
                task_id="tm-1",
                session_id="sm-1",
                goal="Alpha budget calculation",
                plan_summary="Calc",
                outcome="completed",
                evaluation_json={"task_succeeded": True},
            ),
            EpisodicMemoryModel(
                user_id=alice.id,
                task_id="tm-2",
                session_id="sm-1",
                goal="Alpha budget calculation",
                plan_summary="Calc",
                outcome="completed",
                evaluation_json={"task_succeeded": True},
            ),
        ]
    )
    db_session.commit()

    ExperienceConsolidator(db_session, min_evidence=2).consolidate_recent(lookback_days=7)
    insight = db_session.query(ConsolidatedKnowledgeModel).first()
    assert insight is not None
    assert insight.is_global is False
    assert insight.user_id == alice.id

    metrics_svc = MetricsService(db_session)
    alice_m = metrics_svc.get_metrics(user_id=alice.id)
    bob_m = metrics_svc.get_metrics(user_id=bob.id)
    assert alice_m["sample_size"] == 2
    assert alice_m["task_success_rate"] == 1.0
    assert bob_m["sample_size"] == 1
    assert bob_m["task_success_rate"] == 0.0

    # Strategy selection requires sufficient evidence (3 tasks < min_evidence=5)
    strat = PostgresStrategyOptimizer(db_session, min_evidence=5).select_strategy_for_goal("Beta")
    assert strat["evidence_sufficient"] is False
