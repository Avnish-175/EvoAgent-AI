import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { JsonViewer } from "../components/JsonViewer";
import { StatusBadge } from "../components/StatusBadge";
import { useAgentContext } from "../context/AgentContext";
import { useApiQuery } from "../hooks/useApiQuery";

export function SettingsPage() {
  const {
    apiBaseUrl,
    updateApiUrl,
    modelOverride,
    setModelOverride,
    operatorKey,
    updateOperatorKey,
  } = useAgentContext();
  const [urlInput, setUrlInput] = useState(apiBaseUrl);
  const [keyInput, setKeyInput] = useState(operatorKey);

  const {
    data: health,
    loading: loadingHealth,
    error: healthError,
    refetch: refetchHealth,
  } = useApiQuery(() => agentApi.getHealth(), [apiBaseUrl]);

  const { data: config } = useApiQuery(() => agentApi.getConfig(), [apiBaseUrl]);
  const { data: toolsData } = useApiQuery(() => agentApi.getTools(), [apiBaseUrl]);

  const handleApplyUrl = (e) => {
    e.preventDefault();
    updateApiUrl(urlInput);
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Settings</h1>
          <p>LLM provider configuration, backend health, and agent autonomy policies.</p>
        </div>
        <button className="btn btn-secondary" onClick={refetchHealth} disabled={loadingHealth}>
          {loadingHealth ? "Checking..." : "Check Connection"}
        </button>
      </div>

      {healthError ? <div className="alert alert-error">{healthError}</div> : null}

      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Backend & Ollama Connection</span>
            <StatusBadge status={health?.status || "unknown"} />
          </div>
          <form onSubmit={handleApplyUrl} style={{ display: "flex", gap: 8, marginBottom: 14 }}>
            <input
              className="input"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              placeholder="/api/v1 or http://localhost:8000/api/v1"
            />
            <button type="submit" className="btn btn-primary">
              Apply
            </button>
          </form>
          <label className="muted" style={{ display: "block", marginBottom: 14 }}>
            Operator API Key (for Scheduler & Job Controls)
            <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
              <input
                type="password"
                className="input"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                placeholder="Matches OPERATOR_API_KEY"
              />
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => updateOperatorKey(keyInput)}
              >
                Set Key
              </button>
            </div>
          </label>
          <JsonViewer data={health} emptyText="Health status unavailable." />
        </div>

        <div className="card">
          <div className="card-title">Ollama Model & Autonomy Configuration</div>
          <label className="muted" style={{ display: "block", marginBottom: 14 }}>
            Session Model Override (optional)
            <input
              className="input"
              style={{ marginTop: 6 }}
              value={modelOverride}
              onChange={(e) => setModelOverride(e.target.value)}
              placeholder={config?.ollama_model || "qwen2.5:1.5b"}
            />
          </label>
          <JsonViewer data={config} emptyText="Backend configuration unavailable." />
        </div>
      </div>

      <div className="card">
        <div className="card-title">Explicitly Allowlisted Tools</div>
        <JsonViewer
          data={toolsData?.tools}
          emptyText="No tools registered or backend unreachable."
        />
      </div>
    </div>
  );
}
