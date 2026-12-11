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

export function EvaluationPage() {
  const [selectedDatasetId, setSelectedDatasetId] = useState("");
  const [selectedRun, setSelectedRun] = useState(null);
  const [running, setRunning] = useState(false);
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
      await Promise.all([refetchRuns(), refetchMetrics()]);
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setRunning(false);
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
    </div>
  );
}
