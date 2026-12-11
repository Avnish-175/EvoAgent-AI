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

  const { data: failurePatterns } = useApiQuery(() => agentApi.getLearningFailures(20), []);
  const { data: procDiagnostics } = useApiQuery(() => agentApi.getProcedureDiagnostics(), []);

  const {
    data: schedulerStatus,
    refetch: refetchScheduler,
  } = useApiQuery(() => agentApi.getSchedulerStatus(), []);

  const {
    data: jobsPage,
    refetch: refetchJobs,
  } = useApiQuery(() => agentApi.listBackgroundJobs({ limit: 20 }), []);

  const {
    data: consolidationOverview,
    refetch: refetchConsolidationOverview,
  } = useApiQuery(() => agentApi.getConsolidationOverview(), []);

  const {
    data: consolidatedInsights,
    refetch: refetchInsights,
  } = useApiQuery(() => agentApi.listConsolidatedInsights(20), []);

  const {
    data: strategyTrends,
    refetch: refetchTrends,
  } = useApiQuery(() => agentApi.getStrategyTrends(20), []);

  const refreshAll = () => {
    setActionError(null);
    setActionMessage(null);
    refetchOverview();
    refetchProposals();
    refetchVersions();
    refetchStrategies();
    refetchScheduler();
    refetchJobs();
    refetchConsolidationOverview();
    refetchInsights();
    refetchTrends();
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
      refreshAll();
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
      refreshAll();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleToggleScheduler = async () => {
    if (!schedulerStatus) return;
    const nextEnabled = !schedulerStatus.enabled;
    if (
      !window.confirm(
        `${nextEnabled ? "Enable" : "Disable"} the background learning scheduler?`
      )
    ) {
      return;
    }
    setActionError(null);
    setActionMessage(null);
    try {
      await agentApi.updateSchedulerConfig({ enabled: nextEnabled });
      setActionMessage(`Scheduler ${nextEnabled ? "enabled" : "disabled"}.`);
      refetchScheduler();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleTriggerScheduler = async () => {
    if (
      !window.confirm(
        "Manually trigger a bounded scheduled learning and consolidation cycle now?"
      )
    ) {
      return;
    }
    setActionError(null);
    setActionMessage(null);
    try {
      const res = await agentApi.triggerScheduler();
      if (res.skipped) {
        setActionMessage(`Scheduler trigger skipped: ${res.reason}`);
      } else {
        setActionMessage(`Learning job completed (job_id=${res.job_id}).`);
      }
      refreshAll();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleRetryJob = async (job) => {
    if (!window.confirm(`Retry failed background job '${job.id.slice(0, 8)}'?`)) {
      return;
    }
    setActionError(null);
    setActionMessage(null);
    try {
      await agentApi.retryBackgroundJob(job.id);
      setActionMessage(`Retried job '${job.id.slice(0, 8)}'.`);
      refreshAll();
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
  const proposals = proposalsPage?.items || [];
  const versions = versionsPage?.items || [];
  const jobs = jobsPage?.items || [];
  const insights = consolidatedInsights || [];
  const trends = strategyTrends || [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Learning Center</h1>
          <p>
            Scheduled learning, background jobs, consolidated knowledge, strategy trends, and human-approved proposals.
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
        <StatCard label="Consolidated Insights" value={consolidationOverview?.total_insights ?? 0} />
        <StatCard label="Learning Versions" value={metrics.total_versions} />
      </div>

      {/* Phase 5: Scheduler Panel & Background Jobs */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Scheduled Learning Engine</span>
            <StatusBadge
              status={
                schedulerStatus?.is_running
                  ? "running"
                  : schedulerStatus?.enabled
                  ? "ok"
                  : "placeholder"
              }
            />
          </div>
          {!schedulerStatus ? (
            <p className="muted">Loading scheduler status...</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className="muted">
                Interval: <strong>{schedulerStatus.interval_hours}h</strong> • Batch Size:{" "}
                <strong>{schedulerStatus.batch_size}</strong> • Lookback:{" "}
                <strong>{schedulerStatus.lookback_days}d</strong> • Consolidation:{" "}
                <strong>{schedulerStatus.consolidation_enabled ? "On" : "Off"}</strong>
              </div>
              <div className="muted">
                Last Successful Run: {formatDateTime(schedulerStatus.last_successful_at)}
              </div>
              <div className="muted">
                Next Scheduled Run: {formatDateTime(schedulerStatus.next_run_at)}
              </div>
              <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                <button className="btn btn-secondary" onClick={handleToggleScheduler}>
                  {schedulerStatus.enabled ? "Disable Scheduler" : "Enable Scheduler"}
                </button>
                <button
                  className="btn btn-primary"
                  onClick={handleTriggerScheduler}
                  disabled={schedulerStatus.is_running}
                >
                  Trigger Learning Cycle
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Background Jobs</div>
          {jobs.length === 0 ? (
            <p className="muted">No background jobs recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Trigger / Type</th>
                    <th>Status</th>
                    <th>Attempts</th>
                    <th>Duration</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((job) => (
                    <tr key={job.id}>
                      <td>
                        <div>{job.trigger_source}</div>
                        <div className="muted mono">{job.id.slice(0, 8)}</div>
                      </td>
                      <td>
                        <StatusBadge status={job.status} />
                        {job.error_summary ? (
                          <div className="muted" style={{ fontSize: "0.75rem" }}>
                            {job.error_summary.slice(0, 60)}
                          </div>
                        ) : null}
                      </td>
                      <td>
                        {job.attempt_count}/{job.max_retries}
                      </td>
                      <td>
                        {job.duration_seconds != null ? `${job.duration_seconds}s` : "—"}
                      </td>
                      <td>
                        {job.status === "failed" && job.attempt_count < job.max_retries ? (
                          <button
                            className="btn btn-secondary"
                            onClick={() => handleRetryJob(job)}
                          >
                            Retry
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

      {/* Phase 5: Consolidated Knowledge & Strategy Trends */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Consolidated Knowledge</span>
            <span className="muted">
              Verified: {consolidationOverview?.verified_insights ?? 0} • Contradictory:{" "}
              {consolidationOverview?.contradictory_insights ?? 0}
            </span>
          </div>
          {insights.length === 0 ? (
            <p className="muted">No consolidated insights generated yet.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {insights.map((ins) => (
                <div
                  key={ins.id}
                  style={{
                    padding: "10px 12px",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: "var(--radius-sm)",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <strong className="mono">{ins.knowledge_key}</strong>
                    <StatusBadge
                      status={
                        ins.verification_status === "verified"
                          ? "ok"
                          : ins.verification_status === "contradictory"
                          ? "failed"
                          : "awaiting_approval"
                      }
                    />
                  </div>
                  <p style={{ marginTop: 6, fontSize: "0.88rem" }}>{ins.insight_text}</p>
                  <div className="muted" style={{ marginTop: 4 }}>
                    Evidence: {ins.evidence_count} episodes • Confidence:{" "}
                    {Number(ins.confidence_score).toFixed(2)}
                  </div>
                  {ins.contradiction_notes ? (
                    <div className="alert alert-error" style={{ marginTop: 8, marginBottom: 0 }}>
                      Contradiction: {ins.contradiction_notes}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Strategy Performance & Trends</div>
          {!strategies || strategies.length === 0 ? (
            <p className="muted">No strategy metrics available yet.</p>
          ) : (
            <div className="table-wrap" style={{ marginBottom: 14 }}>
              <table>
                <thead>
                  <tr>
                    <th>Strategy</th>
                    <th>Uses</th>
                    <th>Success</th>
                    <th>Recommendation</th>
                  </tr>
                </thead>
                <tbody>
                  {strategies.map((s) => (
                    <tr key={s.strategy_key}>
                      <td className="mono">{s.strategy_key}</td>
                      <td>{s.total_uses}</td>
                      <td>{Math.round((s.success_rate || 0) * 100)}%</td>
                      <td className="muted">{s.recommendation || "Monitoring"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="stat-label" style={{ marginBottom: 6 }}>
            Historical Snapshots ({trends.length})
          </div>
          {trends.length === 0 ? (
            <p className="muted">No historical strategy snapshots recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Strategy</th>
                    <th>Trend</th>
                    <th>Rate</th>
                    <th>Snapshot</th>
                  </tr>
                </thead>
                <tbody>
                  {trends.slice(0, 8).map((tr) => (
                    <tr key={tr.id}>
                      <td className="mono">{tr.strategy_key}</td>
                      <td>
                        <StatusBadge
                          status={tr.degradation_detected ? "failed" : "ok"}
                        />{" "}
                        <span className="muted">{tr.trend_direction}</span>
                      </td>
                      <td>{Math.round((tr.success_rate || 0) * 100)}%</td>
                      <td className="muted">{formatDateTime(tr.snapshot_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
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
            <p className="muted">No learning proposals yet.</p>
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
              Select a proposal to inspect its declarative steps, supporting episode IDs, and evidence summary.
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
            </div>
          )}
        </div>
      </div>

      {/* Version History & Feedback */}
      <div className="grid-2">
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
      </div>

      {/* Phase 10: Failure Learning & Procedure Reliability Diagnostics */}
      <div className="grid-2" style={{ marginTop: "1rem" }}>
        <div className="card">
          <div className="card-title">Failure Patterns &amp; Recovery Recommendations</div>
          {!failurePatterns || failurePatterns.length === 0 ? (
            <p className="muted">No recurring failure patterns recorded.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Category</th>
                    <th>Persistence</th>
                    <th>Count</th>
                    <th>Recovery Action</th>
                  </tr>
                </thead>
                <tbody>
                  {failurePatterns.map((fp, idx) => (
                    <tr key={fp.id || idx}>
                      <td>{fp.failure_category}</td>
                      <td><StatusBadge status={fp.persistence} /></td>
                      <td>{fp.occurrence_count}</td>
                      <td>
                        <div>{fp.recovery_action}</div>
                        <div className="muted" style={{ fontSize: "0.75rem" }}>{fp.recommendation}</div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Procedure Reliability &amp; Diagnostics</div>
          {!procDiagnostics ? (
            <p className="muted">Loading procedure diagnostics...</p>
          ) : (
            <div>
              <div className="muted" style={{ marginBottom: 8 }}>
                Healthy: {(procDiagnostics.healthy || []).length} • Unreliable:{" "}
                {(procDiagnostics.unreliable || []).length} • Conflicting:{" "}
                {(procDiagnostics.conflicting || []).length} • Obsolete:{" "}
                {procDiagnostics.obsolete_count ?? 0}
              </div>
              {((procDiagnostics.unreliable || []).length > 0 || (procDiagnostics.healthy || []).length > 0) ? (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Procedure</th>
                        <th>Ver</th>
                        <th>Success / Fail</th>
                        <th>Confidence</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...(procDiagnostics.unreliable || []), ...(procDiagnostics.healthy || [])].slice(0, 10).map((p) => (
                        <tr key={p.id}>
                          <td className="mono">{p.procedure_key}</td>
                          <td>v{p.version}</td>
                          <td>{p.success_count} / {p.failure_count}</td>
                          <td>{Math.round((p.confidence_score || 0) * 100)}%</td>
                          <td>
                            <StatusBadge status={p.is_unreliable ? "failed" : "completed"} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="muted">No active procedures recorded yet.</p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
