import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { agentApi } from "../api/agentApi";
import {
  setApiBaseUrl,
  setAuthToken,
  setOperatorApiKey,
  setUnauthorizedHandler,
} from "../api/client";
import { generateSessionId } from "../utils/formatters";

const AgentContext = createContext(null);

export function AgentProvider({ children }) {
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [sessionId, setSessionId] = useState(() => generateSessionId());
  const [modelOverride, setModelOverride] = useState("");
  const [apiBaseUrl, updateApiBaseUrlState] = useState(
    import.meta.env.VITE_API_BASE_URL || "/api/v1"
  );
  const [operatorKey, setOperatorKeyState] = useState("");

  const clearAuthState = useCallback(() => {
    setAuthToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(clearAuthState);
    // Attempt to hydrate session from HttpOnly cookie on load
    agentApi
      .getMe()
      .then((profile) => setUser(profile))
      .catch(() => setUser(null))
      .finally(() => setAuthLoading(false));
  }, [clearAuthState]);

  const login = async ({ usernameOrEmail, password }) => {
    const res = await agentApi.login({ usernameOrEmail, password });
    setAuthToken(res.access_token);
    setUser(res.user);
    setSessionId(generateSessionId());
    return res.user;
  };

  const register = async ({ email, username, password }) => {
    const res = await agentApi.register({ email, username, password });
    setAuthToken(res.access_token);
    setUser(res.user);
    setSessionId(generateSessionId());
    return res.user;
  };

  const logout = async () => {
    try {
      await agentApi.logout();
    } finally {
      clearAuthState();
      setSessionId(generateSessionId());
    }
  };

  const updateApiUrl = (nextUrl) => {
    updateApiBaseUrlState(nextUrl);
    setApiBaseUrl(nextUrl);
  };

  const updateOperatorKey = (nextKey) => {
    setOperatorKeyState(nextKey);
    setOperatorApiKey(nextKey);
  };

  const resetSession = () => {
    setSessionId(generateSessionId());
  };

  return (
    <AgentContext.Provider
      value={{
        user,
        authLoading,
        login,
        register,
        logout,
        sessionId,
        setSessionId,
        resetSession,
        modelOverride,
        setModelOverride,
        apiBaseUrl,
        updateApiUrl,
        operatorKey,
        updateOperatorKey,
      }}
    >
      {children}
    </AgentContext.Provider>
  );
}

export function useAgentContext() {
  const ctx = useContext(AgentContext);
  if (!ctx) {
    throw new Error("useAgentContext must be used inside AgentProvider");
  }
  return ctx;
}
