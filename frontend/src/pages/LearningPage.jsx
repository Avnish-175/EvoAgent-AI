import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { JsonViewer } from "../components/JsonViewer";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

export function LearningPage() {
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedProposal, setSelectedProposal] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [actionMessage, setActionMessage] = useState(null);

  const {
    data: overview,
    loading: loadingOverview,
    error: overviewError,
    refetch: refetchOverview,
  } = useApiQuery(() => agentApi.getLearningOverview(), []);

  const {
    data: proposalsPage,
    loading: loadingProposals,
    refetch: refetchProposals,
  } = useApiQuery(
    () => agentApi.listLearningProposals({ status: statusFilter || undefined, limit: 50 }),
    [statusFilter]
  );

  const {
    data: versionsPage,
    loading: loadingVersions,
    refetch: refetchVersions,
  } = useApiQuery(() => agentApi.listLearningVersions({ limit: 50 }), []);

  const {
    data: strategies,
    loading: loadingStrategies,
    refetch: refetchStrategies,
  } = useApiQuery(() => agentApi.getStrategyMetrics(), []);

  const refreshAll = () => {
    setActionError(null);
    setActionMessage(null);
    refetchOverview();
    refetchProposals();
    refetchVersions();
    refetchStrategies();
  };

  const handleProposalAction = async (action, proposal) => {
    const confirmText =
      action === "approve"
        ? `Approve proposal '${proposal.artifact_key}'?`
        : action === "reject"
        ? `Reject proposal '${proposal.artifact_key}'?`
        : `Activate approved proposal '${proposal.artifact_key}'? This will make it available to future planning.`;

    if (!window.confirm(confirmText)) return;

    setActionError(null);
    setActionMessage(null);
    try {
      if (action === "approve") {
        await agentApi.approveProposal(proposal.id);
        setActionMessage(`Approved '${proposal.artifact_key}'.`);
      } else if (action === "reject") {
        await agentApi.rejectProposal(proposal.id);
        setActionMessage(`Rejected '${proposal.artifact_key}'.`);
      } else if (action === "activate") {
        await agentApi.activateProposal(proposal.id);
        setActionMessage(`Activated '${proposal.artifact_key}' as a new version.`);
      }
      setSelectedProposal(null);
      refetchOverview();
      refetchProposals();
      refetchVersions();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleRollbackVersion = async (ver) => {
    if (
      !window.confirm(
        `Rollback '${ver.artifact_key}' v${ver.version} and restore its previous version?`
      )
    ) {
      return;
    }
    setActionError(null);
    setActionMessage(null);
    try {
      const restored = await agentApi.rollbackLearningVersion(
        ver.id,
        "Rolled back via Learning Center UI"
      );
      setActionMessage(
        `Rolled back '${ver.artifact_key}' (active version is now v${restored.version}).`
      );
      refetchOverview();
      refetchProposals();
      refetchVersions();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const metrics = overview?.metrics || {
    pending_proposals: 0,
    approved_proposals: 0,
    rejected_proposals: 0,
    total_versions: 0,
  };
  const feedbackHistory = overview?.feedback_history || [];
  const subsystems = overview?.subsystems || {};
  const proposals = proposalsPage?.items || [];
  const versions = versionsPage?.items || [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Learning Center</h1>
          <p>
            Evidence-based skill & strategy proposals, human approval controls, and reversible learning versions.
          </p>
        </div>
        <button
          className="btn btn-secondary"
          onClick={refreshAll}
          disabled={loadingOverview || loadingProposals || loadingVersions || loadingStrategies}
        >
          Refresh All
        </button>
      </div>

      {overviewError ? <div className="alert alert-error">{overviewError}</div> : null}
      {actionError ? <div className="alert alert-error">{actionError}</div> : null}
      {actionMessage ? <div className="alert alert-info">{actionMessage}</div> : null}

      {/* Overview Metrics */}
      <div className="grid-4">
        <StatCard label="Pending Proposals" value={metrics.pending_proposals} />
        <StatCard label="Approved / Active" value={metrics.approved_proposals} />
        <StatCard label="Rejected Proposals" value={metrics.rejected_proposals} />
        <StatCard label="Learning Versions" value={metrics.total_versions} />
      </div>

      {/* Learning Subsystems */}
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
            <div className="code-block">Implementation: {info.interface}</div>
          </div>
        ))}
      </div>

      {/* Proposals & Inspector */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Learning Proposals</span>
            <select
              className="select"
              style={{ width: 160 }}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">All Statuses</option>
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="activated">Activated</option>
              <option value="rejected">Rejected</option>
              <option value="rolled_back">Rolled Back</option>
            </select>
          </div>

          {proposals.length === 0 ? (
            <p className="muted">
              No learning proposals yet. Proposals are generated automatically when sufficient validated evidence exists.
            </p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Proposal</th>
                    <th>Evidence</th>
                    <th>Conf.</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {proposals.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <div>{p.title}</div>
                        <div className="muted mono">
                          {p.artifact_type}: {p.artifact_key} (v{p.proposed_version})
                        </div>
                      </td>
                      <td>{p.evidence_count}</td>
                      <td>{Number(p.confidence_score || 0).toFixed(2)}</td>
                      <td>
                        <StatusBadge status={p.status} />
                      </td>
                      <td style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button
                          className="btn btn-secondary"
                          onClick={() => setSelectedProposal(p)}
                        >
                          Inspect
                        </button>
                        {p.status === "pending" ? (
                          <>
                            <button
                              className="btn btn-primary"
                              onClick={() => handleProposalAction("approve", p)}
                            >
                              Approve
                            </button>
                            <button
                              className="btn btn-secondary"
                              onClick={() => handleProposalAction("reject", p)}
                            >
                              Reject
                            </button>
                          </>
                        ) : null}
                        {p.status === "approved" ? (
                          <button
                            className="btn btn-primary"
                            onClick={() => handleProposalAction("activate", p)}
                          >
                            Activate
                          </button>
                        ) : null}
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
            <span>Proposal Details & Supporting Evidence</span>
            {selectedProposal ? <StatusBadge status={selectedProposal.status} /> : null}
          </div>

          {!selectedProposal ? (
            <p className="muted">
              Select a proposal to inspect its declarative steps, supporting episodic memory IDs, and evidence summary.
            </p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div>
                <strong>{selectedProposal.title}</strong>
                <p className="muted" style={{ marginTop: 4 }}>
                  {selectedProposal.description}
                </p>
              </div>
              <div className="stat-label">Declarative Payload / Steps</div>
              <JsonViewer data={selectedProposal.payload_json} />
              <div className="stat-label">Supporting Episode IDs</div>
              <JsonViewer
                data={selectedProposal.supporting_episode_ids}
                emptyText="No direct episode IDs attached."
              />
              <div className="stat-label">Evidence Summary</div>
              <JsonViewer data={selectedProposal.evidence_summary_json} />
            </div>
          )}
        </div>
      </div>

      {/* Strategy Performance & Version History */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">Strategy Performance & Recommendations</div>
          {!strategies || strategies.length === 0 ? (
            <p className="muted">No completed/failed tasks evaluated for strategy metrics yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Strategy</th>
                    <th>Uses</th>
                    <th>Success Rate</th>
                    <th>Recommendation</th>
                  </tr>
                </thead>
                <tbody>
                  {strategies.map((s) => (
                    <tr key={s.strategy_key}>
                      <td className="mono">{s.strategy_key}</td>
                      <td>{s.total_uses}</td>
                      <td>{Math.round((s.success_rate || 0) * 100)}%</td>
                      <td className="muted">{s.recommendation || "Insufficient evidence"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Learning Version History</div>
          {versions.length === 0 ? (
            <p className="muted">No learning versions recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Artifact</th>
                    <th>Version</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {versions.map((ver) => (
                    <tr key={ver.id}>
                      <td>
                        <div className="mono">
                          {ver.artifact_type}: {ver.artifact_key}
                        </div>
                        <div className="muted">{formatDateTime(ver.created_at)}</div>
                      </td>
                      <td>v{ver.version}</td>
                      <td>
                        <StatusBadge status={ver.is_active ? "ok" : ver.status || "placeholder"} />
                      </td>
                      <td>
                        {ver.is_active ? (
                          <button
                            className="btn btn-secondary"
                            onClick={() => handleRollbackVersion(ver)}
                          >
                            Rollback
                          </button>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Feedback History */}
      <div className="card">
        <div className="card-title">User Feedback History</div>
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
                  <th>Correction</th>
                  <th>Date</th>
                </tr>
              </thead>
              <tbody>
                {feedbackHistory.map((item) => (
                  <tr key={item.id}>
                    <td className="mono">{item.task_id.slice(0, 8)}</td>
                    <td>{item.rating}/5</td>
                    <td>{item.comment || "—"}</td>
                    <td>{item.correction || "—"}</td>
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
