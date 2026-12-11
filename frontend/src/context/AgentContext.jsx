import React, { createContext, useContext, useState } from "react";
import { setApiBaseUrl, setOperatorApiKey } from "../api/client";
import { generateSessionId } from "../utils/formatters";

const AgentContext = createContext(null);

export function AgentProvider({ children }) {
  const [sessionId, setSessionId] = useState(() => generateSessionId());
  const [modelOverride, setModelOverride] = useState("");
  const [apiBaseUrl, updateApiBaseUrlState] = useState(
    import.meta.env.VITE_API_BASE_URL || "/api/v1"
  );
  const [operatorKey, setOperatorKeyState] = useState("");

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
