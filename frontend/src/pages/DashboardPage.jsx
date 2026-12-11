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

  const metrics = data?.metrics || {
    total_tasks: 0,
    successful_tasks: 0,
    failed_tasks: 0,
  };
  const agentStatus = data?.agent_status || {};
  const recentActivity = data?.recent_activity || [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Dashboard</h1>
          <p>System overview, task execution metrics, and recent agent activity.</p>
        </div>
        <button className="btn btn-secondary" onClick={refetch} disabled={loading}>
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
