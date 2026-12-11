import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

function formatScore(score) {
  if (score === null || score === undefined) return "N/A";
  return `${Math.round(score * 100)}%`;
}

function formatDelta(delta) {
  if (delta === null || delta === undefined) return "N/A";
  const pct = Math.round(delta * 100);
  return pct > 0 ? `+${pct}%` : `${pct}%`;
}

export function EvaluationPage() {
  const [selectedDatasetId, setSelectedDatasetId] = useState("");
  const [selectedRun, setSelectedRun] = useState(null);
  const [running, setRunning] = useState(false);
  const [baselineRunId, setBaselineRunId] = useState("");
  const [candidateRunId, setCandidateRunId] = useState("");
  const [selectedReport, setSelectedReport] = useState(null);
  const [comparing, setComparing] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [actionSuccess, setActionSuccess] = useState(null);

  const {
    data: metrics,
    loading: loadingMetrics,
    error: metricsError,
    refetch: refetchMetrics,
  } = useApiQuery(() => agentApi.getEvaluationMetrics(), []);

  const {
    data: datasets,
    loading: loadingDatasets,
    error: datasetsError,
  } = useApiQuery(() => agentApi.listEvaluationDatasets(50, 0), []);

  const {
    data: runs,
    loading: loadingRuns,
    error: runsError,
    refetch: refetchRuns,
  } = useApiQuery(() => agentApi.listEvaluationRuns(25, 0), []);

  const {
    data: trends,
    refetch: refetchTrends,
  } = useApiQuery(() => agentApi.getEvaluationTrends({ limit: 20 }), []);

  const {
    data: regressionReports,
    refetch: refetchReports,
  } = useApiQuery(() => agentApi.listRegressionReports(20, 0), []);

  const handleStartRun = async () => {
    const targetId = selectedDatasetId || (datasets && datasets[0]?.id);
    if (!targetId) return;
    if (!window.confirm("Start an evaluation run for the selected dataset?")) {
      return;
    }
    setRunning(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      const run = await agentApi.startEvaluationRun(targetId);
      setSelectedRun(run);
      setActionSuccess(`Evaluation run completed with status: ${run.status}`);
      await Promise.all([refetchRuns(), refetchMetrics(), refetchTrends()]);
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setRunning(false);
    }
  };

  const handleCompareRuns = async () => {
    if (!baselineRunId || !candidateRunId) return;
    setComparing(true);
    setActionError(null);
    try {
      const report = await agentApi.compareEvaluationRuns(baselineRunId, candidateRunId);
      setSelectedReport(report);
      await Promise.all([refetchReports(), refetchTrends()]);
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setComparing(false);
    }
  };

  const handleSelectReport = async (reportId) => {
    setActionError(null);
    try {
      const report = await agentApi.getRegressionReport(reportId);
      setSelectedReport(report);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleSelectRun = async (runId) => {
    setActionError(null);
    try {
      const details = await agentApi.getEvaluationRun(runId);
      setSelectedRun(details);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const categoryEntries = Object.entries(metrics?.category_average_scores || {});

  return (
    <div>
      <div className="page-header">
        <h1>Evaluation Framework</h1>
        <p className="muted">
          Deterministic-first evaluation across task completion, tools, memory, workflows, safety, HITL, and isolation.
        </p>
      </div>

      {actionError && <div className="alert alert-error">{actionError}</div>}
      {actionSuccess && <div className="alert alert-success">{actionSuccess}</div>}
      {metricsError && <div className="alert alert-error">{metricsError}</div>}
      {datasetsError && <div className="alert alert-error">{datasetsError}</div>}
      {runsError && <div className="alert alert-error">{runsError}</div>}

      <div className="stats-grid" style={{ marginBottom: "1rem" }}>
        <div className="card">
          <div className="muted">Overall Score</div>
          <h2>{loadingMetrics ? "..." : formatScore(metrics?.average_overall_score)}</h2>
        </div>
        <div className="card">
          <div className="muted">Passed Cases</div>
          <h2>{loadingMetrics ? "..." : metrics?.total_passed_cases ?? 0}</h2>
        </div>
        <div className="card">
          <div className="muted">Failed Cases</div>
          <h2>{loadingMetrics ? "..." : metrics?.total_failed_cases ?? 0}</h2>
        </div>
        <div className="card">
          <div className="muted">Skipped Cases</div>
          <h2>{loadingMetrics ? "..." : metrics?.total_skipped_cases ?? 0}</h2>
        </div>
      </div>

      <div className="card" style={{ marginBottom: "1rem" }}>
        <h3>Run Evaluation</h3>
        {loadingDatasets ? (
          <p className="muted">Loading datasets...</p>
        ) : !datasets || datasets.length === 0 ? (
          <p className="muted">No evaluation datasets available.</p>
        ) : (
          <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap" }}>
            <select
              value={selectedDatasetId || datasets[0]?.id || ""}
              onChange={(e) => setSelectedDatasetId(e.target.value)}
            >
              {datasets.map((ds) => (
                <option key={ds.id} value={ds.id}>
                  {ds.name} (v{ds.version})
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-primary"
              onClick={handleStartRun}
              disabled={running}
            >
              {running ? "Running Evaluation..." : "Start Evaluation Run"}
            </button>
          </div>
        )}
      </div>

      <div className="card" style={{ marginBottom: "1rem" }}>
        <h3>Scores by Category</h3>
        {categoryEntries.length === 0 ? (
          <p className="muted">No category scores recorded yet.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Category</th>
                <th>Average Score</th>
              </tr>
            </thead>
            <tbody>
              {categoryEntries.map(([category, score]) => (
                <tr key={category}>
                  <td>{category}</td>
                  <td>{formatScore(score)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>Recent Evaluation Runs</h3>
          {loadingRuns ? (
            <p className="muted">Loading runs...</p>
          ) : !runs || runs.length === 0 ? (
            <p className="muted">No evaluation runs recorded yet.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Status</th>
                  <th>Score</th>
                  <th>P / F / S</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr
                    key={run.id}
                    onClick={() => handleSelectRun(run.id)}
                    style={{ cursor: "pointer" }}
                  >
                    <td>
                      <StatusBadge status={run.status} />
                    </td>
                    <td>{formatScore(run.overall_score)}</td>
                    <td>
                      {run.passed_cases} / {run.failed_cases} / {run.skipped_cases}
                    </td>
                    <td>{formatDateTime(run.started_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h3>Run Details & Failure Explanations</h3>
          {!selectedRun ? (
            <p className="muted">Select an evaluation run to inspect per-case results and failure explanations.</p>
          ) : (
            <div>
              <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", marginBottom: "0.75rem" }}>
                <StatusBadge status={selectedRun.status} />
                <span>Overall: {formatScore(selectedRun.overall_score)}</span>
                <span className="muted">
                  Passed: {selectedRun.passed_cases} | Failed: {selectedRun.failed_cases} | Skipped:{" "}
                  {selectedRun.skipped_cases}
                </span>
              </div>
              {!selectedRun.results || selectedRun.results.length === 0 ? (
                <p className="muted">No case results available.</p>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Case</th>
                      <th>Category</th>
                      <th>Status</th>
                      <th>Score</th>
                      <th>Explanation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedRun.results.map((res) => (
                      <tr key={res.id}>
                        <td>{res.case_key}</td>
                        <td>{res.category}</td>
                        <td>
                          <StatusBadge status={res.status} />
                        </td>
                        <td>{formatScore(res.score)}</td>
                        <td>{res.failure_explanation || "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h3>Historical Trends &amp; Regression Frequency</h3>
        {!trends || trends.total_runs === 0 ? (
          <p className="muted">No historical runs recorded yet.</p>
        ) : (
          <div>
            <div className="stats-grid" style={{ marginBottom: "0.75rem" }}>
              <div className="card">
                <div className="muted">Total Reports</div>
                <h2>{trends.regression_frequency?.total_reports ?? 0}</h2>
              </div>
              <div className="card">
                <div className="muted">Regressions</div>
                <h2>{trends.regression_frequency?.regression_count ?? 0}</h2>
              </div>
              <div className="card">
                <div className="muted">Improvements</div>
                <h2>{trends.regression_frequency?.improvement_count ?? 0}</h2>
              </div>
              <div className="card">
                <div className="muted">Version Changes</div>
                <h2>{(trends.version_changes || []).length}</h2>
              </div>
            </div>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Dataset</th>
                  <th>Score</th>
                  <th>P / F / S</th>
                  <th>Agent / Strategy</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {(trends.score_timeline || []).slice(-10).map((pt) => (
                  <tr key={pt.run_id}>
                    <td>{pt.dataset_name} (v{pt.dataset_version})</td>
                    <td>{formatScore(pt.overall_score)}</td>
                    <td>{pt.passed_cases} / {pt.failed_cases} / {pt.skipped_cases}</td>
                    <td className="mono">{pt.agent_version || "-"} / {pt.strategy_version || "-"}</td>
                    <td>{formatDateTime(pt.started_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h3>Regression Detection &amp; Comparative Reports</h3>
        {!runs || runs.length < 2 ? (
          <p className="muted">Run at least two evaluations to detect regressions.</p>
        ) : (
          <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "0.75rem" }}>
            <select value={baselineRunId} onChange={(e) => setBaselineRunId(e.target.value)}>
              <option value="">Select Baseline Run</option>
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.dataset_name || r.dataset_id.slice(0, 8)} v{r.dataset_version} ({formatScore(r.overall_score)}) - {formatDateTime(r.started_at)}
                </option>
              ))}
            </select>
            <select value={candidateRunId} onChange={(e) => setCandidateRunId(e.target.value)}>
              <option value="">Select Candidate Run</option>
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.dataset_name || r.dataset_id.slice(0, 8)} v{r.dataset_version} ({formatScore(r.overall_score)}) - {formatDateTime(r.started_at)}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-primary"
              onClick={handleCompareRuns}
              disabled={comparing || !baselineRunId || !candidateRunId}
            >
              {comparing ? "Detecting Regressions..." : "Detect Regressions"}
            </button>
          </div>
        )}

        <div className="grid-2">
          <div>
            <h4>Saved Regression Reports</h4>
            {!regressionReports || regressionReports.length === 0 ? (
              <p className="muted">No regression reports saved yet.</p>
            ) : (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Dataset</th>
                    <th>Verdict</th>
                    <th>Delta</th>
                    <th>Regressed / Recovered</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {regressionReports.map((rep) => (
                    <tr
                      key={rep.report_id}
                      onClick={() => handleSelectReport(rep.report_id)}
                      style={{ cursor: "pointer" }}
                    >
                      <td>{rep.dataset_name} (v{rep.dataset_version})</td>
                      <td><StatusBadge status={rep.verdict} /></td>
                      <td>{formatDelta(rep.overall_score_delta)}</td>
                      <td>{rep.regressed_count} / {rep.recovered_count}</td>
                      <td>{formatDateTime(rep.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div>
            <h4>Report Details</h4>
            {!selectedReport ? (
              <p className="muted">Select or generate a regression report to inspect case classifications.</p>
            ) : (
              <div>
                <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "0.5rem" }}>
                  <StatusBadge status={selectedReport.verdict} />
                  <span>Compatibility: <strong>{selectedReport.comparability_status}</strong></span>
                  <span>Delta: <strong>{formatDelta(selectedReport.overall_score_delta)}</strong></span>
                </div>
                {selectedReport.comparability_reasons && selectedReport.comparability_reasons.length > 0 && (
                  <div className="alert alert-error" style={{ marginBottom: "0.5rem" }}>
                    {selectedReport.comparability_reasons.join(" ")}
                  </div>
                )}
                <div className="muted" style={{ fontSize: "0.85rem", marginBottom: "0.5rem" }}>
                  Regressed: {(selectedReport.regressed_cases || []).length} | Recovered:{" "}
                  {(selectedReport.recovered_cases || []).length} | Unchanged: {selectedReport.unchanged_count} | Inconclusive:{" "}
                  {selectedReport.inconclusive_count}
                </div>
                {(selectedReport.case_comparisons || []).length > 0 && (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Case</th>
                        <th>Classification</th>
                        <th>Base → Cand</th>
                        <th>Delta</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedReport.case_comparisons.map((c) => (
                        <tr key={c.case_key}>
                          <td className="mono">{c.case_key}</td>
                          <td><StatusBadge status={c.classification} /></td>
                          <td>{c.baseline_status || "-"} → {c.candidate_status || "-"}</td>
                          <td>{formatDelta(c.score_delta)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
