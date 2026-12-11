import React from "react";
import { Link } from "react-router-dom";
import { agentApi } from "../api/agentApi";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime, truncateText } from "../utils/formatters";

export function DashboardPage() {
  const { data, loading, error, refetch } = useApiQuery(
    () => agentApi.getDashboardSummary(),
    []
  );
  const { data: metricsData, refetch: refetchMetrics } = useApiQuery(
    () => agentApi.getMetrics(),
    []
  );

  const metrics = data?.metrics || {
    total_tasks: 0,
    successful_tasks: 0,
    failed_tasks: 0,
  };
  const agentStatus = data?.agent_status || {};
  const recentActivity = data?.recent_activity || [];

  const handleRefresh = () => {
    refetch();
    refetchMetrics();
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Dashboard</h1>
          <p>Task performance, LLM efficiency, memory/procedure reuse, and recent activity.</p>
        </div>
        <button className="btn btn-secondary" onClick={handleRefresh} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error ? <div className="alert alert-error">{error}</div> : null}

      <div className="grid-4">
        <StatCard label="Total Tasks" value={metrics.total_tasks} />
        <StatCard label="Successful Tasks" value={metrics.successful_tasks} />
        <StatCard label="Failed Tasks" value={metrics.failed_tasks} />
        <div className="card">
          <div className="stat-label">Agent Status</div>
          <div style={{ marginTop: 10 }}>
            <StatusBadge status={agentStatus.status || "unknown"} />
          </div>
          <div className="muted" style={{ marginTop: 8 }}>
            {agentStatus.provider || "ollama"} / {agentStatus.model || "qwen2.5:1.5b"}
          </div>
        </div>
      </div>

      {metricsData ? (
        <div className="grid-4">
          <StatCard
            label="Task Success Rate"
            value={`${Math.round((metricsData.task_success_rate || 0) * 100)}%`}
            hint={`Avg duration: ${metricsData.avg_task_duration_seconds}s`}
          />
          <StatCard
            label="Avg LLM Calls / Task"
            value={metricsData.avg_llm_calls_per_task}
            hint={`Planning: ${metricsData.avg_planning_attempts} • Eval: ${metricsData.avg_evaluation_attempts}`}
          />
          <StatCard
            label="Procedure Reuse"
            value={`${Math.round((metricsData.procedure_reuse_rate || 0) * 100)}%`}
            hint={`Memory retrievals: ${metricsData.memory_retrieval_count}`}
          />
          <StatCard
            label="Tool & Learning Health"
            value={`${Math.round((metricsData.tool_success_rate || 0) * 100)}%`}
            hint={`Proposal accept: ${Math.round((metricsData.learning_proposal_acceptance_rate || 0) * 100)}%`}
          />
        </div>
      ) : null}

      <div className="card">
        <div className="card-title">
          <span>Recent Agent Activity</span>
          <Link to="/chat" className="btn btn-primary">
            New Task
          </Link>
        </div>

        {recentActivity.length === 0 ? (
          <p className="muted">
            No tasks recorded yet. Submit a goal in AI Agent Chat to begin.
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Goal</th>
                  <th>Status</th>
                  <th>Model</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {recentActivity.map((item) => (
                  <tr key={item.id}>
                    <td>{truncateText(item.goal, 72)}</td>
                    <td>
                      <StatusBadge status={item.status} />
                    </td>
                    <td className="mono">{item.model_used || "default"}</td>
                    <td className="muted">{formatDateTime(item.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
