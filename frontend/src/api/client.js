import axios from "axios";

const DEFAULT_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "/api/v1";

export const apiClient = axios.create({
  baseURL: DEFAULT_BASE_URL,
  timeout: 180000,
  withCredentials: true, // Send HttpOnly session cookies automatically
  headers: {
    "Content-Type": "application/json",
  },
});

let unauthorizedHandler = null;

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

function getCookie(name) {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

apiClient.interceptors.request.use((config) => {
  const method = (config.method || "get").toLowerCase();
  if (["post", "put", "patch", "delete"].includes(method)) {
    const csrf = getCookie("evoagent_csrf_token");
    if (csrf && !config.headers["X-CSRF-Token"]) {
      config.headers["X-CSRF-Token"] = csrf;
    }
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.status === 401 && unauthorizedHandler) {
      unauthorizedHandler();
    }
    return Promise.reject(error);
  }
);

export function setApiBaseUrl(url) {
  if (url && url.trim()) {
    apiClient.defaults.baseURL = url.trim().replace(/\/+$/, "");
  }
}

export function setAuthToken(token) {
  if (token && token.trim()) {
    apiClient.defaults.headers.common["Authorization"] = `Bearer ${token.trim()}`;
  } else {
    delete apiClient.defaults.headers.common["Authorization"];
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
