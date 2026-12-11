import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { JsonViewer } from "../components/JsonViewer";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime, truncateText } from "../utils/formatters";

export function HistoryPage() {
  const { data: tasks, loading, error, refetch } = useApiQuery(
    () => agentApi.listTasks({ limit: 50 }),
    []
  );
  const [selectedHistory, setSelectedHistory] = useState(null);
  const [detailError, setDetailError] = useState(null);

  const inspectTask = async (taskId) => {
    setDetailError(null);
    try {
      const history = await agentApi.getTaskHistory(taskId);
      setSelectedHistory(history);
    } catch (err) {
      setDetailError(extractApiError(err));
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Task History</h1>
          <p>Inspect previous tasks, execution status, structured plans, and preserved logs.</p>
        </div>
        <button className="btn btn-secondary" onClick={refetch} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error ? <div className="alert alert-error">{error}</div> : null}
      {detailError ? <div className="alert alert-error">{detailError}</div> : null}

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Previous Tasks</div>
          {!tasks || tasks.length === 0 ? (
            <p className="muted">No tasks found.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Goal</th>
                    <th>Status</th>
                    <th>Created</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {tasks.map((t) => (
                    <tr key={t.id}>
                      <td>{truncateText(t.goal, 48)}</td>
                      <td>
                        <StatusBadge status={t.status} />
                      </td>
                      <td className="muted">{formatDateTime(t.created_at)}</td>
                      <td>
                        <button
                          className="btn btn-secondary"
                          onClick={() => inspectTask(t.id)}
                        >
                          Inspect
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">
            <span>Task Details & Execution Logs</span>
            {selectedHistory?.task ? (
              <StatusBadge status={selectedHistory.task.status} />
            ) : null}
          </div>

          {!selectedHistory ? (
            <p className="muted">Select a task from the list to inspect its details and logs.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div>
                <div className="stat-label">Goal</div>
                <p style={{ marginTop: 4 }}>{selectedHistory.task.goal}</p>
              </div>
              <div>
                <div className="stat-label">Final Response</div>
                <div className="code-block" style={{ marginTop: 4 }}>
                  {selectedHistory.task.final_response || "No response recorded."}
                </div>
              </div>
              <div>
                <div className="stat-label">Execution Logs</div>
                <JsonViewer
                  data={selectedHistory.execution_logs}
                  emptyText="No execution logs recorded."
                />
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
