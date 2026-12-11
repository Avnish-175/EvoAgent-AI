import React, { useEffect, useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

const DIFFICULTIES = ["easy", "medium", "hard"];
const PERF_TYPES = [
  "deterministic_tool",
  "memory_retrieval",
  "llm_planning",
  "multi_step_workflow",
  "document_data_processing",
];

function formatMs(val) {
  if (val === null || val === undefined) return "N/A";
  return `${Number(val).toFixed(2)} ms`;
}

function formatScore(score) {
  if (score === null || score === undefined) return "N/A";
  return `${Math.round(score * 100)}%`;
}

function formatDelta(delta) {
  if (delta === null || delta === undefined) return "N/A";
  const pct = Math.round(delta * 100);
  if (pct > 0) return `+${pct}%`;
  return `${pct}%`;
}

export function BenchmarkPage() {
  const [selectedDatasetId, setSelectedDatasetId] = useState("");
  const [datasetDetails, setDatasetDetails] = useState(null);
  const [datasetVersions, setDatasetVersions] = useState([]);
  const [selectedCategories, setSelectedCategories] = useState([]);
  const [selectedDifficulties, setSelectedDifficulties] = useState([]);
  const [agentVersion, setAgentVersion] = useState("");
  const [strategyVersion, setStrategyVersion] = useState("");
  const [running, setRunning] = useState(false);

  const [selectedRun, setSelectedRun] = useState(null);
  const [baselineRunId, setBaselineRunId] = useState("");
  const [candidateRunId, setCandidateRunId] = useState("");
  const [comparison, setComparison] = useState(null);
  const [comparing, setComparing] = useState(false);

  const [actionError, setActionError] = useState(null);
  const [actionSuccess, setActionSuccess] = useState(null);

  const [perfType, setPerfType] = useState("deterministic_tool");
  const [perfWarmup, setPerfWarmup] = useState(1);
  const [perfIterations, setPerfIterations] = useState(5);
  const [perfRunning, setPerfRunning] = useState(false);
  const [selectedPerfRun, setSelectedPerfRun] = useState(null);
  const [perfBaselineId, setPerfBaselineId] = useState("");
  const [perfCandidateId, setPerfCandidateId] = useState("");
  const [perfComparison, setPerfComparison] = useState(null);

  const {
    data: datasets,
    loading: loadingDatasets,
    error: datasetsError,
  } = useApiQuery(() => agentApi.listBenchmarkDatasets({ limit: 50 }), []);

  const {
    data: runs,
    loading: loadingRuns,
    error: runsError,
    refetch: refetchRuns,
  } = useApiQuery(() => agentApi.listBenchmarkRuns(25, 0), []);

  const {
    data: perfRuns,
    refetch: refetchPerfRuns,
  } = useApiQuery(() => agentApi.listPerformanceBenchmarks({ limit: 20 }), []);

  const {
    data: perfTrends,
    refetch: refetchPerfTrends,
  } = useApiQuery(() => agentApi.getPerformanceTrends({ limit: 20 }), []);

  useEffect(() => {
    if (datasets && datasets.length > 0 && !selectedDatasetId) {
      setSelectedDatasetId(datasets[0].id);
    }
  }, [datasets, selectedDatasetId]);

  useEffect(() => {
    if (!selectedDatasetId) return;
    let active = true;
    Promise.all([
      agentApi.getBenchmarkDataset(selectedDatasetId),
      agentApi.listBenchmarkDatasetVersions(selectedDatasetId),
    ])
      .then(([details, versions]) => {
        if (!active) return;
        setDatasetDetails(details);
        setDatasetVersions(versions || []);
        setSelectedCategories([]);
        setSelectedDifficulties([]);
      })
      .catch((err) => {
        if (active) setActionError(extractApiError(err));
      });
    return () => {
      active = false;
    };
  }, [selectedDatasetId]);

  const toggleItem = (list, setter, value) => {
    setter(list.includes(value) ? list.filter((v) => v !== value) : [...list, value]);
  };

  const handleRunBenchmark = async () => {
    if (!selectedDatasetId) return;
    setRunning(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      const run = await agentApi.startBenchmarkRun({
        datasetId: selectedDatasetId,
        categories: selectedCategories.length > 0 ? selectedCategories : null,
        difficulties: selectedDifficulties.length > 0 ? selectedDifficulties : null,
        agentVersion: agentVersion.trim() || null,
        strategyVersion: strategyVersion.trim() || null,
      });
      setSelectedRun(run);
      setActionSuccess(`Benchmark run finished with status: ${run.status}`);
      await refetchRuns();
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setRunning(false);
    }
  };

  const handleSelectRun = async (runId) => {
    setActionError(null);
    try {
      const details = await agentApi.getBenchmarkRun(runId);
      setSelectedRun(details);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleCompare = async () => {
    if (!baselineRunId || !candidateRunId) return;
    setComparing(true);
    setActionError(null);
    try {
      const res = await agentApi.compareBenchmarkRuns(baselineRunId, candidateRunId);
      setComparison(res);
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setComparing(false);
    }
  };

  const handleRunPerfBenchmark = async () => {
    setPerfRunning(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      const res = await agentApi.startPerformanceBenchmark({
        benchmark_type: perfType,
        warmup_iterations: Number(perfWarmup) || 0,
        iterations: Number(perfIterations) || 5,
        agent_version: agentVersion.trim() || null,
        strategy_version: strategyVersion.trim() || null,
      });
      setSelectedPerfRun(res);
      setActionSuccess(`Performance benchmark (${res.benchmark_type}) finished: ${res.status}`);
      await Promise.all([refetchPerfRuns(), refetchPerfTrends()]);
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setPerfRunning(false);
    }
  };

  const handleComparePerf = async () => {
    if (!perfBaselineId || !perfCandidateId) return;
    setActionError(null);
    try {
      const res = await agentApi.comparePerformanceBenchmarks(perfBaselineId, perfCandidateId);
      setPerfComparison(res);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const availableCategories = datasetDetails?.categories || [];

  return (
    <div>
      <div className="page-header">
        <h1>Benchmark Datasets &amp; Comparison</h1>
        <p className="muted">
          Versioned synthetic benchmark suites, filtered execution, and comparability-checked run comparison.
        </p>
      </div>

      {actionError && <div className="alert alert-error">{actionError}</div>}
      {actionSuccess && <div className="alert alert-success">{actionSuccess}</div>}
      {datasetsError && <div className="alert alert-error">{datasetsError}</div>}
      {runsError && <div className="alert alert-error">{runsError}</div>}

      <div className="grid-2" style={{ marginBottom: "1rem" }}>
        <div className="card">
          <h3>Available Benchmark Datasets</h3>
          {loadingDatasets ? (
            <p className="muted">Loading benchmark datasets...</p>
          ) : !datasets || datasets.length === 0 ? (
            <p className="muted">No benchmark datasets available.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Type</th>
                  <th>Version</th>
                  <th>Cases</th>
                </tr>
              </thead>
              <tbody>
                {datasets.map((ds) => (
                  <tr
                    key={ds.id}
                    onClick={() => setSelectedDatasetId(ds.id)}
                    style={{
                      cursor: "pointer",
                      background: ds.id === selectedDatasetId ? "rgba(99, 102, 241, 0.08)" : undefined,
                    }}
                  >
                    <td>{ds.name}</td>
                    <td>{ds.is_builtin ? "Built-in" : ds.is_global ? "Global" : "Custom"}</td>
                    <td>v{ds.version}</td>
                    <td>{ds.case_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h3>Dataset Details &amp; Run Filters</h3>
          {!datasetDetails ? (
            <p className="muted">Select a benchmark dataset to inspect cases and run.</p>
          ) : (
            <div>
              <p style={{ marginTop: 0 }}>
                <strong>{datasetDetails.name}</strong> (v{datasetDetails.version}) &middot;{" "}
                <span className="muted">{datasetDetails.case_count} cases</span>
              </p>
              <p className="muted">{datasetDetails.description}</p>

              <div style={{ marginBottom: "0.75rem" }}>
                <div className="muted" style={{ marginBottom: "0.25rem" }}>Filter by Category (optional)</div>
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                  {availableCategories.map((cat) => (
                    <label key={cat} style={{ display: "flex", alignItems: "center", gap: "0.25rem", fontSize: "0.85rem" }}>
                      <input
                        type="checkbox"
                        checked={selectedCategories.includes(cat)}
                        onChange={() => toggleItem(selectedCategories, setSelectedCategories, cat)}
                      />
                      {cat}
                    </label>
                  ))}
                </div>
              </div>

              <div style={{ marginBottom: "0.75rem" }}>
                <div className="muted" style={{ marginBottom: "0.25rem" }}>Filter by Difficulty (optional)</div>
                <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
                  {DIFFICULTIES.map((diff) => (
                    <label key={diff} style={{ display: "flex", alignItems: "center", gap: "0.25rem", fontSize: "0.85rem" }}>
                      <input
                        type="checkbox"
                        checked={selectedDifficulties.includes(diff)}
                        onChange={() => toggleItem(selectedDifficulties, setSelectedDifficulties, diff)}
                      />
                      {diff}
                    </label>
                  ))}
                </div>
              </div>

              <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
                <input
                  type="text"
                  placeholder="Agent version (optional)"
                  value={agentVersion}
                  onChange={(e) => setAgentVersion(e.target.value)}
                />
                <input
                  type="text"
                  placeholder="Strategy version (optional)"
                  value={strategyVersion}
                  onChange={(e) => setStrategyVersion(e.target.value)}
                />
              </div>

              <button
                type="button"
                className="btn btn-primary"
                onClick={handleRunBenchmark}
                disabled={running}
              >
                {running ? "Running Benchmark..." : "Run Benchmark"}
              </button>

              {datasetVersions.length > 0 && (
                <div style={{ marginTop: "0.75rem" }}>
                  <div className="muted" style={{ fontSize: "0.85rem" }}>
                    Version History:{" "}
                    {datasetVersions.map((v) => `v${v.version}${v.is_active ? " (active)" : ""}`).join(", ")}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {datasetDetails && datasetDetails.cases && (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <h3>Benchmark Cases ({datasetDetails.cases.length})</h3>
          <table className="data-table">
            <thead>
              <tr>
                <th>Case Key</th>
                <th>Category</th>
                <th>Difficulty</th>
                <th>Expected</th>
                <th>Weight</th>
                <th>Tags</th>
              </tr>
            </thead>
            <tbody>
              {datasetDetails.cases.map((c) => (
                <tr key={c.id}>
                  <td className="mono">{c.case_key}</td>
                  <td>{c.category}</td>
                  <td>{c.difficulty}</td>
                  <td>{c.expected_outcome}</td>
                  <td>{c.weight}</td>
                  <td>{(c.tags || []).join(", ") || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="grid-2" style={{ marginBottom: "1rem" }}>
        <div className="card">
          <h3>Benchmark Run History</h3>
          {loadingRuns ? (
            <p className="muted">Loading runs...</p>
          ) : !runs || runs.length === 0 ? (
            <p className="muted">No benchmark runs recorded yet.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Dataset</th>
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
                      {run.dataset_name || run.dataset_id.slice(0, 8)} (v{run.dataset_version})
                    </td>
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
          <h3>Execution Status &amp; Case Results</h3>
          {!selectedRun ? (
            <p className="muted">Select a benchmark run to inspect status, difficulty scores, and results.</p>
          ) : (
            <div>
              <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "0.5rem" }}>
                <StatusBadge status={selectedRun.status} />
                <span>Overall: {formatScore(selectedRun.overall_score)}</span>
                <span className="muted">Progress: {selectedRun.progress_pct}%</span>
              </div>
              {selectedRun.difficulty_scores && Object.keys(selectedRun.difficulty_scores).length > 0 && (
                <div className="muted" style={{ marginBottom: "0.75rem", fontSize: "0.85rem" }}>
                  Difficulty Scores:{" "}
                  {Object.entries(selectedRun.difficulty_scores)
                    .map(([d, s]) => `${d}: ${formatScore(s)}`)
                    .join(" | ")}
                </div>
              )}
              {!selectedRun.results || selectedRun.results.length === 0 ? (
                <p className="muted">No case results recorded.</p>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Case</th>
                      <th>Difficulty</th>
                      <th>Status</th>
                      <th>Score</th>
                      <th>Explanation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedRun.results.map((r) => (
                      <tr key={r.id}>
                        <td className="mono">{r.case_key}</td>
                        <td>{r.difficulty}</td>
                        <td>
                          <StatusBadge status={r.status} />
                        </td>
                        <td>{formatScore(r.score)}</td>
                        <td>{r.failure_explanation || "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <h3>Compare Benchmark Runs</h3>
        {!runs || runs.length < 2 ? (
          <p className="muted">Run at least two benchmarks to compare results.</p>
        ) : (
          <div>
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
                onClick={handleCompare}
                disabled={comparing || !baselineRunId || !candidateRunId}
              >
                {comparing ? "Comparing..." : "Compare Runs"}
              </button>
            </div>

            {comparison && (
              <div>
                <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "0.5rem" }}>
                  <StatusBadge status={comparison.verdict} />
                  <span>Comparability: <strong>{comparison.comparability_status}</strong></span>
                  <span>Overall Delta: <strong>{formatDelta(comparison.overall_score_delta)}</strong></span>
                  {comparison.version_comparison && (
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      Agent: {comparison.version_comparison.baseline_agent_version || "-"} →{" "}
                      {comparison.version_comparison.candidate_agent_version || "-"} | Strategy:{" "}
                      {comparison.version_comparison.baseline_strategy_version || "-"} →{" "}
                      {comparison.version_comparison.candidate_strategy_version || "-"}
                    </span>
                  )}
                </div>
                <div className="muted" style={{ fontSize: "0.85rem", marginBottom: "0.5rem" }}>
                  Regressed: {(comparison.regressed_cases || []).length} | Recovered:{" "}
                  {(comparison.recovered_cases || []).length} | Unchanged: {comparison.unchanged_count ?? 0} | Inconclusive:{" "}
                  {comparison.inconclusive_count ?? 0}
                </div>
                {comparison.comparability_reasons && comparison.comparability_reasons.length > 0 && (
                  <div className="alert alert-error" style={{ marginBottom: "0.75rem" }}>
                    {comparison.comparability_reasons.join(" ")}
                  </div>
                )}

                <div className="grid-2">
                  <div>
                    <h4>Category Score Deltas</h4>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Category</th>
                          <th>Baseline</th>
                          <th>Candidate</th>
                          <th>Delta</th>
                        </tr>
                      </thead>
                      <tbody>
                        {comparison.category_deltas.map((d) => (
                          <tr key={d.key}>
                            <td>{d.key}</td>
                            <td>{formatScore(d.baseline_score)}</td>
                            <td>{formatScore(d.candidate_score)}</td>
                            <td>{formatDelta(d.delta)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div>
                    <h4>Difficulty Score Deltas</h4>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Difficulty</th>
                          <th>Baseline</th>
                          <th>Candidate</th>
                          <th>Delta</th>
                        </tr>
                      </thead>
                      <tbody>
                        {comparison.difficulty_deltas.map((d) => (
                          <tr key={d.key}>
                            <td>{d.key}</td>
                            <td>{formatScore(d.baseline_score)}</td>
                            <td>{formatScore(d.candidate_score)}</td>
                            <td>{formatDelta(d.delta)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {(comparison.newly_failing_cases.length > 0 || comparison.newly_passing_cases.length > 0) && (
                  <div className="grid-2" style={{ marginTop: "0.75rem" }}>
                    <div>
                      <h4>Newly Failing Cases ({comparison.newly_failing_cases.length})</h4>
                      {comparison.newly_failing_cases.map((c) => (
                        <div key={c.case_key} className="muted">
                          <span className="mono">{c.case_key}</span> ({c.category}, {c.difficulty})
                        </div>
                      ))}
                    </div>
                    <div>
                      <h4>Newly Passing Cases ({comparison.newly_passing_cases.length})</h4>
                      {comparison.newly_passing_cases.map((c) => (
                        <div key={c.case_key} className="muted">
                          <span className="mono">{c.case_key}</span> ({c.category}, {c.difficulty})
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h3>Performance &amp; Resource Benchmarking</h3>
        <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "0.75rem" }}>
          <select value={perfType} onChange={(e) => setPerfType(e.target.value)}>
            {PERF_TYPES.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
          <label style={{ fontSize: "0.85rem" }}>
            Warmup:{" "}
            <input
              type="number"
              min={0}
              max={5}
              value={perfWarmup}
              onChange={(e) => setPerfWarmup(e.target.value)}
              style={{ width: "4rem" }}
            />
          </label>
          <label style={{ fontSize: "0.85rem" }}>
            Iterations:{" "}
            <input
              type="number"
              min={1}
              max={25}
              value={perfIterations}
              onChange={(e) => setPerfIterations(e.target.value)}
              style={{ width: "4rem" }}
            />
          </label>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleRunPerfBenchmark}
            disabled={perfRunning}
          >
            {perfRunning ? "Running Performance Benchmark..." : "Run Performance Benchmark"}
          </button>
        </div>

        <div className="grid-2" style={{ marginBottom: "0.75rem" }}>
          <div>
            <h4>Recent Performance Runs</h4>
            {!perfRuns || perfRuns.length === 0 ? (
              <p className="muted">No performance runs recorded yet.</p>
            ) : (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Avg / p95</th>
                    <th>RSS</th>
                    <th>Started</th>
                  </tr>
                </thead>
                <tbody>
                  {perfRuns.map((pr) => (
                    <tr
                      key={pr.run_id}
                      onClick={() => setSelectedPerfRun(pr)}
                      style={{ cursor: "pointer" }}
                    >
                      <td>{pr.benchmark_type}</td>
                      <td><StatusBadge status={pr.status} /></td>
                      <td>{formatMs(pr.latency?.avg_ms)} / {formatMs(pr.latency?.p95_ms)}</td>
                      <td>{pr.resources?.rss_mb != null ? `${pr.resources.rss_mb} MiB` : "N/A"}</td>
                      <td>{formatDateTime(pr.started_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div>
            <h4>Performance Run Details</h4>
            {!selectedPerfRun ? (
              <p className="muted">Select or run a performance benchmark to inspect stage timings and resources.</p>
            ) : (
              <div style={{ fontSize: "0.9rem" }}>
                <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "0.5rem" }}>
                  <StatusBadge status={selectedPerfRun.status} />
                  <span>Samples: {selectedPerfRun.latency?.sample_count}{selectedPerfRun.latency?.small_sample ? " (small sample)" : ""}</span>
                  <span>Slowest Stage: <strong>{selectedPerfRun.stages?.slowest_stage || "N/A"}</strong></span>
                </div>
                <div className="muted" style={{ marginBottom: "0.35rem" }}>
                  Latency — Avg: {formatMs(selectedPerfRun.latency?.avg_ms)} | Median: {formatMs(selectedPerfRun.latency?.median_ms)} | p95: {formatMs(selectedPerfRun.latency?.p95_ms)} | Min/Max: {formatMs(selectedPerfRun.latency?.min_ms)} / {formatMs(selectedPerfRun.latency?.max_ms)}
                </div>
                <div className="muted" style={{ marginBottom: "0.35rem" }}>
                  Resources — CPU: {formatMs(selectedPerfRun.resources?.cpu_time_ms)} | RSS: {selectedPerfRun.resources?.rss_mb != null ? `${selectedPerfRun.resources.rss_mb} MiB` : "N/A"} | Peak RSS: {selectedPerfRun.resources?.peak_rss_mb != null ? `${selectedPerfRun.resources.peak_rss_mb} MiB` : "N/A"} | GPU: {selectedPerfRun.resources?.gpu_available ? "Available" : "Unavailable"}
                </div>
                <div className="muted" style={{ marginBottom: "0.35rem" }}>
                  LLM Calls: {selectedPerfRun.llm_usage?.llm_calls ?? 0} | Tokens: {selectedPerfRun.llm_usage?.tokens_available ? selectedPerfRun.llm_usage.total_tokens : "N/A (not exposed)"} | Tool Executions: {selectedPerfRun.counters?.tool_executions ?? 0} (Failures: {selectedPerfRun.counters?.tool_failures ?? 0})
                </div>
                {selectedPerfRun.warnings && selectedPerfRun.warnings.length > 0 && (
                  <div className="alert alert-error" style={{ marginTop: "0.5rem" }}>
                    {selectedPerfRun.warnings.join(" ")}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {perfRuns && perfRuns.length >= 2 && (
          <div style={{ marginTop: "0.75rem" }}>
            <h4>Compare Performance Runs</h4>
            <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "0.5rem" }}>
              <select value={perfBaselineId} onChange={(e) => setPerfBaselineId(e.target.value)}>
                <option value="">Baseline Performance Run</option>
                {perfRuns.map((pr) => (
                  <option key={pr.run_id} value={pr.run_id}>
                    {pr.benchmark_type} ({formatMs(pr.latency?.avg_ms)}) - {formatDateTime(pr.started_at)}
                  </option>
                ))}
              </select>
              <select value={perfCandidateId} onChange={(e) => setPerfCandidateId(e.target.value)}>
                <option value="">Candidate Performance Run</option>
                {perfRuns.map((pr) => (
                  <option key={pr.run_id} value={pr.run_id}>
                    {pr.benchmark_type} ({formatMs(pr.latency?.avg_ms)}) - {formatDateTime(pr.started_at)}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={handleComparePerf}
                disabled={!perfBaselineId || !perfCandidateId}
              >
                Compare Performance
              </button>
            </div>
            {perfComparison && (
              <div style={{ fontSize: "0.9rem" }}>
                <StatusBadge status={perfComparison.verdict} />{" "}
                <span>Comparability: <strong>{perfComparison.comparability_status}</strong></span>{" "}
                <span>Avg Delta: <strong>{formatMs(perfComparison.avg_latency_delta_ms)}</strong></span>{" "}
                <span>RSS Delta: <strong>{perfComparison.rss_delta_mb != null ? `${perfComparison.rss_delta_mb} MiB` : "N/A"}</strong></span>
                {perfComparison.comparability_reasons && perfComparison.comparability_reasons.length > 0 && (
                  <div className="alert alert-error" style={{ marginTop: "0.35rem" }}>
                    {perfComparison.comparability_reasons.join(" ")}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {perfTrends && perfTrends.total_runs > 0 && (
          <div className="muted" style={{ marginTop: "0.75rem", fontSize: "0.85rem" }}>
            Performance Trends ({perfTrends.total_runs} runs, {perfTrends.warning_count_total} total warnings):{" "}
            {Object.entries(perfTrends.by_type_avg_ms || {})
              .map(([k, v]) => `${k}: ${formatMs(v)}`)
              .join(" | ")}
          </div>
        )}
      </div>
    </div>
  );
}
