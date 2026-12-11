import { apiClient } from "./client";

export const agentApi = {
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

  getLearningOverview: async () => {
    const { data } = await apiClient.get("/learning/overview");
    return data;
  },
};
