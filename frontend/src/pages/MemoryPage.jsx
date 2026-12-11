import React from "react";
import { agentApi } from "../api/agentApi";
import { JsonViewer } from "../components/JsonViewer";
import { StatusBadge } from "../components/StatusBadge";
import { useAgentContext } from "../context/AgentContext";
import { useApiQuery } from "../hooks/useApiQuery";

export function MemoryPage() {
  const { sessionId } = useAgentContext();
  const { data, loading, error, refetch } = useApiQuery(
    () => agentApi.getMemoryOverview(sessionId),
    [sessionId]
  );

  const working = data?.working_memory;
  const semantic = data?.semantic_memory;
  const episodic = data?.episodic_memory;
  const procedural = data?.procedural_memory;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Memory Management</h1>
          <p>
            Overview of active memory stores and Phase 2+ memory interfaces (ChromaDB handles vector storage).
          </p>
        </div>
        <button className="btn btn-secondary" onClick={refetch} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error ? <div className="alert alert-error">{error}</div> : null}

      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Working Memory</span>
            <StatusBadge status={working?.status || "implemented"} />
          </div>
          <p className="muted" style={{ marginBottom: 12 }}>
            {working?.backend || "In-memory session scratchpad"}
          </p>
          <JsonViewer data={working?.stats} emptyText="No working memory stats." />
          <div className="stat-label" style={{ margin: "14px 0 6px" }}>
            Recent Session Items
          </div>
          <JsonViewer
            data={working?.recent_items}
            emptyText="No working memory items for this session yet."
          />
        </div>

        <div className="card">
          <div className="card-title">
            <span>Semantic Memory</span>
            <StatusBadge status={semantic?.status || "implemented"} />
          </div>
          <p className="muted" style={{ marginBottom: 12 }}>
            {semantic?.backend || "ChromaDB (persistent vector store)"}
          </p>
          <JsonViewer data={semantic?.stats} emptyText="ChromaDB stats unavailable." />
        </div>

        <div className="card">
          <div className="card-title">
            <span>Episodic Memory</span>
            <StatusBadge status={episodic?.status || "placeholder"} />
          </div>
          <p className="muted" style={{ marginBottom: 10 }}>
            {episodic?.description ||
              "Structured task episode storage and retrieval (scheduled for Phase 2)."}
          </p>
          <div className="code-block">
            Interface: {episodic?.interface || "EpisodicMemoryInterface / NullEpisodicMemory"}
          </div>
        </div>

        <div className="card">
          <div className="card-title">
            <span>Procedural Memory</span>
            <StatusBadge status={procedural?.status || "placeholder"} />
          </div>
          <p className="muted" style={{ marginBottom: 10 }}>
            {procedural?.description ||
              "Reusable action templates and versioned workflows (scheduled for Phase 2+)."}
          </p>
          <div className="code-block">
            Interface: {procedural?.interface || "ProceduralMemoryInterface / NullProceduralMemory"}
          </div>
        </div>
      </div>
    </div>
  );
}
