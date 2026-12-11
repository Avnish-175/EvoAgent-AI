import React from "react";
import { agentApi } from "../api/agentApi";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

export function LearningPage() {
  const { data, loading, error, refetch } = useApiQuery(
    () => agentApi.getLearningOverview(),
    []
  );

  const feedbackHistory = data?.feedback_history || [];
  const learningVersions = data?.learning_versions || [];
  const subsystems = data?.subsystems || {};

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Learning Center</h1>
          <p>
            User feedback history, versioned learning records, and Phase 2+ self-improvement interfaces.
          </p>
        </div>
        <button className="btn btn-secondary" onClick={refetch} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error ? <div className="alert alert-error">{error}</div> : null}

      <div className="grid-2">
        {Object.entries(subsystems).map(([key, info]) => (
          <div className="card" key={key}>
            <div className="card-title">
              <span style={{ textTransform: "capitalize" }}>
                {key.replace(/_/g, " ")}
              </span>
              <StatusBadge status={info.status} />
            </div>
            <p className="muted" style={{ marginBottom: 8 }}>
              {info.description}
            </p>
            <div className="code-block">Interface: {info.interface}</div>
          </div>
        ))}
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Feedback History</div>
          {feedbackHistory.length === 0 ? (
            <p className="muted">No user feedback submitted yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Task</th>
                    <th>Rating</th>
                    <th>Comment</th>
                    <th>Date</th>
                  </tr>
                </thead>
                <tbody>
                  {feedbackHistory.map((item) => (
                    <tr key={item.id}>
                      <td className="mono">{item.task_id.slice(0, 8)}</td>
                      <td>{item.rating}/5</td>
                      <td>{item.comment || "—"}</td>
                      <td className="muted">{formatDateTime(item.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Learning Versions</div>
          {learningVersions.length === 0 ? (
            <p className="muted">
              No versioned skill or strategy updates recorded yet (Phase 2+).
            </p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Artifact</th>
                    <th>Version</th>
                    <th>Active</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {learningVersions.map((ver) => (
                    <tr key={ver.id}>
                      <td>
                        {ver.artifact_type}: {ver.artifact_key}
                      </td>
                      <td>v{ver.version}</td>
                      <td>
                        <StatusBadge status={ver.is_active ? "ok" : "placeholder"} />
                      </td>
                      <td className="muted">{formatDateTime(ver.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
