import axios from "axios";

const DEFAULT_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "/api/v1";

export const apiClient = axios.create({
  baseURL: DEFAULT_BASE_URL,
  timeout: 180000,
  headers: {
    "Content-Type": "application/json",
  },
});

export function setApiBaseUrl(url) {
  if (url && url.trim()) {
    apiClient.defaults.baseURL = url.trim().replace(/\/+$/, "");
  }
}

export function setOperatorApiKey(apiKey) {
  if (apiKey && apiKey.trim()) {
    apiClient.defaults.headers.common["X-API-Key"] = apiKey.trim();
  } else {
    delete apiClient.defaults.headers.common["X-API-Key"];
  }
}

export function extractApiError(err) {
  if (err?.response?.data?.detail) {
    return String(err.response.data.detail);
  }
  if (err?.message) {
    return err.message;
  }
  return "Unknown API error";
}
