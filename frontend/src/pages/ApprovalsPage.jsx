import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { JsonViewer } from "../components/JsonViewer";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

export function ApprovalsPage() {
  const [processingId, setProcessingId] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [actionMessage, setActionMessage] = useState(null);

  const {
    data: pendingPage,
    loading: loadingPending,
    error: pendingError,
    refetch: refetchPending,
  } = useApiQuery(() => agentApi.listPendingApprovals(25), []);

  const {
    data: historyPage,
    loading: loadingHistory,
    refetch: refetchHistory,
  } = useApiQuery(() => agentApi.listApprovalHistory(25), []);

  const {
    data: auditPage,
    refetch: refetchAudit,
  } = useApiQuery(() => agentApi.listAuditLogs(30), []);

  const refreshAll = () => {
    setActionError(null);
    setActionMessage(null);
    refetchPending();
    refetchHistory();
    refetchAudit();
  };

  const handleAction = async (action, item) => {
    const promptMsg =
      action === "approve"
        ? `Approve and execute external/high-impact tool '${item.tool_name}'?`
        : action === "reject"
        ? `Reject tool request '${item.tool_name}'?`
        : `Cancel pending request '${item.tool_name}'?`;

    if (!window.confirm(promptMsg)) return;

    setProcessingId(item.id);
    setActionError(null);
    setActionMessage(null);

    try {
      if (action === "approve") {
        const res = await agentApi.approveToolRequest(item.id);
        setActionMessage(`Tool '${res.tool_name}' status: ${res.status}.`);
      } else if (action === "reject") {
        await agentApi.rejectToolRequest(item.id);
        setActionMessage(`Rejected '${item.tool_name}'.`);
      } else {
        await agentApi.cancelToolRequest(item.id);
        setActionMessage(`Cancelled '${item.tool_name}'.`);
      }
      refetchPending();
      refetchHistory();
      refetchAudit();
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setProcessingId(null);
    }
  };

  const pending = pendingPage?.items || [];
  const history = historyPage?.items || [];
  const auditLogs = auditPage?.items || [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Human-in-the-Loop Approvals</h1>
          <p>
            Review pending external or high-impact tool actions and inspect immutable audit trails.
          </p>
        </div>
        <button
          className="btn btn-secondary"
          onClick={refreshAll}
          disabled={loadingPending || loadingHistory}
        >
          Refresh
        </button>
      </div>

      {pendingError ? <div className="alert alert-error">{pendingError}</div> : null}
      {actionError ? <div className="alert alert-error">{actionError}</div> : null}
      {actionMessage ? <div className="alert alert-info">{actionMessage}</div> : null}

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="card-title">
          <span>Pending Approval Requests ({pending.length})</span>
        </div>

        {pending.length === 0 ? (
          <p className="muted">No pending approval requests.</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {pending.map((item) => (
              <div
                key={item.id}
                style={{
                  padding: "12px 14px",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: "var(--radius-sm)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <strong className="mono">{item.tool_name}</strong>{" "}
                    <StatusBadge status={item.permission_category} />
                  </div>
                  <StatusBadge status={item.status} />
                </div>
                <p style={{ marginTop: 6 }}>{item.action_description}</p>
                <div className="muted" style={{ marginTop: 4 }}>
                  Task: <span className="mono">{item.task_id ? item.task_id.slice(0, 8) : "—"}</span> •
                  Requested: {formatDateTime(item.requested_at)} • Expires:{" "}
                  {formatDateTime(item.expires_at)}
                </div>
                <div style={{ marginTop: 8 }}>
                  <JsonViewer data={item.arguments_json} />
                </div>
                <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                  <button
                    className="btn btn-primary"
                    disabled={processingId === item.id}
                    onClick={() => handleAction("approve", item)}
                  >
                    {processingId === item.id ? "Processing..." : "Approve & Execute"}
                  </button>
                  <button
                    className="btn btn-secondary"
                    disabled={processingId === item.id}
                    onClick={() => handleAction("reject", item)}
                  >
                    Reject
                  </button>
                  <button
                    className="btn btn-secondary"
                    disabled={processingId === item.id}
                    onClick={() => handleAction("cancel", item)}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Approval History</div>
          {history.length === 0 ? (
            <p className="muted">No approval history recorded.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Tool</th>
                    <th>Status</th>
                    <th>Requested</th>
                    <th>Outcome</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((item) => (
                    <tr key={item.id}>
                      <td className="mono">{item.tool_name}</td>
                      <td>
                        <StatusBadge status={item.status} />
                      </td>
                      <td className="muted">{formatDateTime(item.requested_at)}</td>
                      <td className="muted">
                        {item.execution_result_summary || item.failure_reason || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Audit Trail</div>
          {auditLogs.length === 0 ? (
            <p className="muted">No audit events recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Event</th>
                    <th>Outcome</th>
                    <th>Time</th>
                  </tr>
                </thead>
                <tbody>
                  {auditLogs.map((ev) => (
                    <tr key={ev.id}>
                      <td>
                        <div className="mono">{ev.event_type}</div>
                        <div className="muted">
                          {ev.resource_type} ({ev.action})
                        </div>
                      </td>
                      <td>
                        <StatusBadge status={ev.outcome === "success" ? "ok" : "failed"} />
                      </td>
                      <td className="muted">{formatDateTime(ev.created_at)}</td>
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
