import { apiClient } from "./client";

export const agentApi = {
  register: async ({ email, username, password }) => {
    const { data } = await apiClient.post("/auth/register", {
      email,
      username,
      password,
    });
    return data;
  },

  login: async ({ usernameOrEmail, password }) => {
    const { data } = await apiClient.post("/auth/login", {
      username_or_email: usernameOrEmail,
      password,
    });
    return data;
  },

  logout: async () => {
    await apiClient.post("/auth/logout");
  },

  getMe: async () => {
    const { data } = await apiClient.get("/auth/me");
    return data;
  },

  changePassword: async ({ currentPassword, newPassword }) => {
    await apiClient.post("/auth/change-password", {
      current_password: currentPassword,
      new_password: newPassword,
    });
  },

  getHealth: async () => {
    const { data } = await apiClient.get("/health");
    return data;
  },

  getConfig: async () => {
    const { data } = await apiClient.get("/config");
    return data;
  },

  getTools: async () => {
    const { data } = await apiClient.get("/tools");
    return data;
  },

  getDashboardSummary: async () => {
    const { data } = await apiClient.get("/dashboard/summary");
    return data;
  },

  getMetrics: async () => {
    const { data } = await apiClient.get("/metrics");
    return data;
  },

  submitTask: async ({ goal, sessionId, modelOverride }) => {
    const payload = {
      goal,
      session_id: sessionId || null,
    };
    if (modelOverride && modelOverride.trim()) {
      payload.model_override = modelOverride.trim();
    }
    const { data } = await apiClient.post("/tasks/submit", payload);
    return data;
  },

  listTasks: async ({ sessionId, limit = 50 } = {}) => {
    const params = { limit };
    if (sessionId) {
      params.session_id = sessionId;
    }
    const { data } = await apiClient.get("/tasks", { params });
    return data;
  },

  getTaskHistory: async (taskId) => {
    const { data } = await apiClient.get(`/tasks/${taskId}/history`);
    return data;
  },

  getSessionMessages: async (sessionId) => {
    const { data } = await apiClient.get(`/sessions/${sessionId}/messages`);
    return data;
  },

  submitFeedback: async (taskId, feedback) => {
    const { data } = await apiClient.post(`/tasks/${taskId}/feedback`, feedback);
    return data;
  },

  getMemoryOverview: async (sessionId) => {
    const params = sessionId ? { session_id: sessionId } : {};
    const { data } = await apiClient.get("/memory/overview", { params });
    return data;
  },

  listEpisodes: async ({ sessionId, outcome, q, limit = 20, offset = 0 } = {}) => {
    const params = { limit, offset };
    if (sessionId) params.session_id = sessionId;
    if (outcome) params.outcome = outcome;
    if (q) params.q = q;
    const { data } = await apiClient.get("/memory/episodes", { params });
    return data;
  },

  getEpisode: async (episodeId) => {
    const { data } = await apiClient.get(`/memory/episodes/${episodeId}`);
    return data;
  },

  listProcedures: async ({ activeOnly = false } = {}) => {
    const { data } = await apiClient.get("/memory/procedures", {
      params: { active_only: activeOnly },
    });
    return data;
  },

  registerProcedure: async (payload) => {
    const { data } = await apiClient.post("/memory/procedures", payload);
    return data;
  },

  activateProcedure: async (procedureKey, { isActive, version } = {}) => {
    const { data } = await apiClient.post(
      `/memory/procedures/${procedureKey}/activate`,
      { is_active: isActive, version: version ?? null }
    );
    return data;
  },

  rollbackProcedure: async (procedureKey, { targetVersion, reason } = {}) => {
    const { data } = await apiClient.post(
      `/memory/procedures/${procedureKey}/rollback`,
      {
        target_version: targetVersion ?? null,
        reason: reason || "Manual rollback from dashboard",
      }
    );
    return data;
  },

  getLearningOverview: async () => {
    const { data } = await apiClient.get("/learning/overview");
    return data;
  },

  listLearningProposals: async ({ status, artifactType, limit = 50 } = {}) => {
    const params = { limit };
    if (status) params.status = status;
    if (artifactType) params.artifact_type = artifactType;
    const { data } = await apiClient.get("/learning/proposals", { params });
    return data;
  },

  approveProposal: async (proposalId, { reviewedBy = "operator", notes } = {}) => {
    const { data } = await apiClient.post(
      `/learning/proposals/${proposalId}/approve`,
      { reviewed_by: reviewedBy, notes: notes || null }
    );
    return data;
  },

  rejectProposal: async (proposalId, { reviewedBy = "operator", notes } = {}) => {
    const { data } = await apiClient.post(
      `/learning/proposals/${proposalId}/reject`,
      { reviewed_by: reviewedBy, notes: notes || null }
    );
    return data;
  },

  activateProposal: async (proposalId, { activatedBy = "operator" } = {}) => {
    const { data } = await apiClient.post(
      `/learning/proposals/${proposalId}/activate`,
      { activated_by: activatedBy }
    );
    return data;
  },

  listLearningVersions: async ({ artifactType, limit = 50 } = {}) => {
    const params = { limit };
    if (artifactType) params.artifact_type = artifactType;
    const { data } = await apiClient.get("/learning/versions", { params });
    return data;
  },

  rollbackLearningVersion: async (versionId, reason = "Manual rollback from Learning Center") => {
    const { data } = await apiClient.post(
      `/learning/versions/${versionId}/rollback`,
      { reason }
    );
    return data;
  },

  getStrategyMetrics: async () => {
    const { data } = await apiClient.get("/learning/strategies");
    return data;
  },

  getSchedulerStatus: async () => {
    const { data } = await apiClient.get("/learning/scheduler/status");
    return data;
  },

  updateSchedulerConfig: async (payload) => {
    const { data } = await apiClient.put("/learning/scheduler/config", payload);
    return data;
  },

  triggerScheduler: async () => {
    const { data } = await apiClient.post("/learning/scheduler/trigger");
    return data;
  },

  listBackgroundJobs: async ({ status, limit = 25 } = {}) => {
    const params = { limit };
    if (status) params.status = status;
    const { data } = await apiClient.get("/learning/jobs", { params });
    return data;
  },

  retryBackgroundJob: async (jobId) => {
    const { data } = await apiClient.post(`/learning/jobs/${jobId}/retry`);
    return data;
  },

  getConsolidationOverview: async () => {
    const { data } = await apiClient.get("/learning/consolidation/overview");
    return data;
  },

  listConsolidatedInsights: async (limit = 25) => {
    const { data } = await apiClient.get("/learning/consolidation/insights", {
      params: { limit },
    });
    return data;
  },

  getStrategyTrends: async (limit = 30) => {
    const { data } = await apiClient.get("/learning/strategies/trends", {
      params: { limit },
    });
    return data;
  },

  listPendingApprovals: async (limit = 25) => {
    const { data } = await apiClient.get("/approvals/pending", {
      params: { limit },
    });
    return data;
  },

  listApprovalHistory: async (limit = 25) => {
    const { data } = await apiClient.get("/approvals/history", {
      params: { limit },
    });
    return data;
  },

  approveToolRequest: async (approvalId, notes = "") => {
    const { data } = await apiClient.post(`/approvals/${approvalId}/approve`, {
      notes: notes || null,
    });
    return data;
  },

  rejectToolRequest: async (approvalId, notes = "") => {
    const { data } = await apiClient.post(`/approvals/${approvalId}/reject`, {
      notes: notes || null,
    });
    return data;
  },

  cancelToolRequest: async (approvalId) => {
    const { data } = await apiClient.post(`/approvals/${approvalId}/cancel`);
    return data;
  },

  listAuditLogs: async (limit = 50) => {
    const { data } = await apiClient.get("/approvals/audit", {
      params: { limit },
    });
    return data;
  },

  listWorkspaceFiles: async (limit = 50) => {
    const { data } = await apiClient.get("/workspace/files", {
      params: { limit },
    });
    return data;
  },

  inspectDocument: async (path, operation = "extract") => {
    const { data } = await apiClient.post("/workspace/documents/inspect", {
      path,
      operation,
    });
    return data;
  },

  searchDocument: async (path, query) => {
    const { data } = await apiClient.post("/workspace/documents/search", {
      path,
      query,
    });
    return data;
  },

  analyzeStructuredData: async (path, operation = "summary") => {
    const { data } = await apiClient.post("/workspace/data/analyze", {
      path,
      operation,
    });
    return data;
  },

  runResearchSearch: async (query, maxResults = 5, fetchPages = false) => {
    const { data } = await apiClient.post("/research/search", {
      query,
      max_results: maxResults,
      fetch_pages: fetchPages,
    });
    return data;
  },

  getResearchHistory: async (limit = 25, offset = 0) => {
    const { data } = await apiClient.get("/research/history", {
      params: { limit, offset },
    });
    return data;
  },

  getResearchRecord: async (researchId) => {
    const { data } = await apiClient.get(`/research/${researchId}`);
    return data;
  },

  listWorkflows: async (limit = 25, offset = 0) => {
    const { data } = await apiClient.get("/workflows", {
      params: { limit, offset },
    });
    return data;
  },

  createWorkflow: async (payload) => {
    const { data } = await apiClient.post("/workflows", payload);
    return data;
  },

  getWorkflow: async (workflowId) => {
    const { data } = await apiClient.get(`/workflows/${workflowId}`);
    return data;
  },

  updateWorkflow: async (workflowId, payload) => {
    const { data } = await apiClient.put(`/workflows/${workflowId}`, payload);
    return data;
  },

  executeWorkflow: async (workflowId, inputs = {}) => {
    const { data } = await apiClient.post(`/workflows/${workflowId}/execute`, {
      inputs,
    });
    return data;
  },

  getWorkflowHistory: async (workflowId, limit = 25) => {
    const { data } = await apiClient.get(`/workflows/${workflowId}/history`, {
      params: { limit },
    });
    return data;
  },

  rollbackWorkflow: async (workflowId, targetVersion = null, reason = "Manual workflow rollback") => {
    const { data } = await apiClient.post(`/workflows/${workflowId}/rollback`, {
      target_version: targetVersion,
      reason,
    });
    return data;
  },

  listEvaluationDatasets: async (limit = 25, offset = 0) => {
    const { data } = await apiClient.get("/evaluations/datasets", {
      params: { limit, offset },
    });
    return data;
  },

  getEvaluationDataset: async (datasetId) => {
    const { data } = await apiClient.get(`/evaluations/datasets/${datasetId}`);
    return data;
  },

  createEvaluationDataset: async (payload) => {
    const { data } = await apiClient.post("/evaluations/datasets", payload);
    return data;
  },

  startEvaluationRun: async (datasetId, categories = null, maxCases = null) => {
    const { data } = await apiClient.post("/evaluations/runs", {
      dataset_id: datasetId,
      categories,
      max_cases: maxCases,
    });
    return data;
  },

  listEvaluationRuns: async (limit = 25, offset = 0) => {
    const { data } = await apiClient.get("/evaluations/runs", {
      params: { limit, offset },
    });
    return data;
  },

  getEvaluationRun: async (runId) => {
    const { data } = await apiClient.get(`/evaluations/runs/${runId}`);
    return data;
  },

  getEvaluationMetrics: async () => {
    const { data } = await apiClient.get("/evaluations/metrics");
    return data;
  },

  listBenchmarkDatasets: async ({ datasetType = null, includeInactive = false, limit = 50, offset = 0 } = {}) => {
    const params = { include_inactive: includeInactive, limit, offset };
    if (datasetType) params.dataset_type = datasetType;
    const { data } = await apiClient.get("/benchmarks/datasets", { params });
    return data;
  },

  getBenchmarkDataset: async (datasetId) => {
    const { data } = await apiClient.get(`/benchmarks/datasets/${datasetId}`);
    return data;
  },

  createBenchmarkDataset: async (payload) => {
    const { data } = await apiClient.post("/benchmarks/datasets", payload);
    return data;
  },

  listBenchmarkDatasetVersions: async (datasetId) => {
    const { data } = await apiClient.get(`/benchmarks/datasets/${datasetId}/versions`);
    return data;
  },

  startBenchmarkRun: async ({
    datasetId,
    categories = null,
    difficulties = null,
    caseKeys = null,
    maxCases = null,
    agentVersion = null,
    strategyVersion = null,
  }) => {
    const { data } = await apiClient.post("/benchmarks/runs", {
      dataset_id: datasetId,
      categories,
      difficulties,
      case_keys: caseKeys,
      max_cases: maxCases,
      agent_version: agentVersion || null,
      strategy_version: strategyVersion || null,
    });
    return data;
  },

  listBenchmarkRuns: async (limit = 25, offset = 0) => {
    const { data } = await apiClient.get("/benchmarks/runs", {
      params: { limit, offset },
    });
    return data;
  },

  getBenchmarkRun: async (runId) => {
    const { data } = await apiClient.get(`/benchmarks/runs/${runId}`);
    return data;
  },

  compareBenchmarkRuns: async (baselineRunId, candidateRunId) => {
    const { data } = await apiClient.post("/benchmarks/compare", {
      baseline_run_id: baselineRunId,
      candidate_run_id: candidateRunId,
    });
    return data;
  },

  compareEvaluationRuns: async (baselineRunId, candidateRunId) => {
    const { data } = await apiClient.post("/evaluations/compare", {
      baseline_run_id: baselineRunId,
      candidate_run_id: candidateRunId,
    });
    return data;
  },

  listRegressionReports: async (limit = 25, offset = 0) => {
    const { data } = await apiClient.get("/evaluations/regressions", {
      params: { limit, offset },
    });
    return data;
  },

  getRegressionReport: async (reportId) => {
    const { data } = await apiClient.get(`/evaluations/regressions/${reportId}`);
    return data;
  },

  getEvaluationTrends: async ({ datasetId = null, limit = 30 } = {}) => {
    const params = { limit };
    if (datasetId) params.dataset_id = datasetId;
    const { data } = await apiClient.get("/evaluations/trends", { params });
    return data;
  },

  startPerformanceBenchmark: async (payload) => {
    const { data } = await apiClient.post("/benchmarks/performance/runs", payload);
    return data;
  },

  listPerformanceBenchmarks: async ({ benchmarkType = null, limit = 25, offset = 0 } = {}) => {
    const params = { limit, offset };
    if (benchmarkType) params.benchmark_type = benchmarkType;
    const { data } = await apiClient.get("/benchmarks/performance/runs", { params });
    return data;
  },

  getPerformanceBenchmark: async (runId) => {
    const { data } = await apiClient.get(`/benchmarks/performance/runs/${runId}`);
    return data;
  },

  comparePerformanceBenchmarks: async (baselineRunId, candidateRunId) => {
    const { data } = await apiClient.post("/benchmarks/performance/compare", {
      baseline_run_id: baselineRunId,
      candidate_run_id: candidateRunId,
    });
    return data;
  },

  getPerformanceTrends: async ({ benchmarkType = null, limit = 30 } = {}) => {
    const params = { limit };
    if (benchmarkType) params.benchmark_type = benchmarkType;
    const { data } = await apiClient.get("/benchmarks/performance/trends", { params });
    return data;
  },

  getLearningFailures: async (limit = 25) => {
    const { data } = await apiClient.get("/learning/failures", { params: { limit } });
    return data;
  },

  getProcedureDiagnostics: async () => {
    const { data } = await apiClient.get("/learning/procedures/diagnostics");
    return data;
  },

  getLearningLifecycle: async (limit = 25) => {
    const { data } = await apiClient.get("/learning/lifecycle", { params: { limit } });
    return data;
  },
};
