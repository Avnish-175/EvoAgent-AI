import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { JsonViewer } from "../components/JsonViewer";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { useAgentContext } from "../context/AgentContext";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime, truncateText } from "../utils/formatters";

export function MemoryPage() {
  const { sessionId } = useAgentContext();
  const [selectedEpisode, setSelectedEpisode] = useState(null);
  const [selectedProcedure, setSelectedProcedure] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [actionMessage, setActionMessage] = useState(null);

  // New procedure registration form state
  const [procKey, setProcKey] = useState("");
  const [procDesc, setProcDesc] = useState("");
  const [procSteps, setProcSteps] = useState("");

  const {
    data: overview,
    loading: loadingOverview,
    error: overviewError,
    refetch: refetchOverview,
  } = useApiQuery(() => agentApi.getMemoryOverview(sessionId), [sessionId]);

  const {
    data: episodesPage,
    loading: loadingEpisodes,
    refetch: refetchEpisodes,
  } = useApiQuery(() => agentApi.listEpisodes({ limit: 15 }), []);

  const {
    data: procedures,
    loading: loadingProcedures,
    refetch: refetchProcedures,
  } = useApiQuery(() => agentApi.listProcedures(), []);

  const refreshAll = () => {
    setActionError(null);
    setActionMessage(null);
    refetchOverview();
    refetchEpisodes();
    refetchProcedures();
  };

  const handleInspectEpisode = async (episodeId) => {
    setActionError(null);
    try {
      const ep = await agentApi.getEpisode(episodeId);
      setSelectedEpisode(ep);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleToggleProcedure = async (proc) => {
    setActionError(null);
    setActionMessage(null);
    try {
      await agentApi.activateProcedure(proc.procedure_key, {
        isActive: !proc.is_active,
        version: proc.version,
      });
      setActionMessage(
        `Procedure '${proc.procedure_key}' v${proc.version} ${
          !proc.is_active ? "activated" : "deactivated"
        }.`
      );
      refetchProcedures();
      refetchOverview();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleRollbackProcedure = async (proc) => {
    setActionError(null);
    setActionMessage(null);
    try {
      const rolled = await agentApi.rollbackProcedure(proc.procedure_key, {
        reason: "Rolled back via Memory Management dashboard",
      });
      setActionMessage(
        `Rolled back '${proc.procedure_key}' to v${rolled.version}.`
      );
      refetchProcedures();
      refetchOverview();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleRegisterProcedure = async (e) => {
    e.preventDefault();
    setActionError(null);
    setActionMessage(null);
    const stepsList = procSteps
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
    if (!procKey.trim() || !procDesc.trim() || stepsList.length === 0) {
      setActionError("Procedure key, description, and at least one step template are required.");
      return;
    }
    try {
      const created = await agentApi.registerProcedure({
        procedure_key: procKey.trim(),
        description: procDesc.trim(),
        steps_template: stepsList,
        is_active: true,
        is_approved: true,
      });
      setActionMessage(
        `Registered '${created.procedure_key}' v${created.version}.`
      );
      setProcKey("");
      setProcDesc("");
      setProcSteps("");
      refetchProcedures();
      refetchOverview();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const working = overview?.working_memory;
  const semantic = overview?.semantic_memory;
  const episodicStats = overview?.episodic_memory?.stats || {
    total_episodes: 0,
    successful_episodes: 0,
    failed_episodes: 0,
  };
  const episodes = episodesPage?.items || [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Memory Management</h1>
          <p>
            PostgreSQL episodic & procedural memory, ChromaDB semantic memory, and session working memory.
          </p>
        </div>
        <button
          className="btn btn-secondary"
          onClick={refreshAll}
          disabled={loadingOverview || loadingEpisodes || loadingProcedures}
        >
          Refresh All
        </button>
      </div>

      {overviewError ? <div className="alert alert-error">{overviewError}</div> : null}
      {actionError ? <div className="alert alert-error">{actionError}</div> : null}
      {actionMessage ? <div className="alert alert-info">{actionMessage}</div> : null}

      {/* Episodic Memory Stats */}
      <div className="grid-4">
        <StatCard
          label="Total Episodes"
          value={episodicStats.total_episodes}
          hint="PostgreSQL episodic_memories"
        />
        <StatCard
          label="Successful Episodes"
          value={episodicStats.successful_episodes}
        />
        <StatCard
          label="Failed Episodes"
          value={episodicStats.failed_episodes}
        />
        <StatCard
          label="Semantic Vectors"
          value={semantic?.stats?.document_count ?? 0}
          hint={semantic?.stats?.available ? "ChromaDB online" : "ChromaDB offline"}
        />
      </div>

      {/* Episodic Memory Section */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Episodic Memory (Recent Experiences)</span>
            <StatusBadge status={overview?.episodic_memory?.status || "implemented"} />
          </div>

          {episodes.length === 0 ? (
            <p className="muted">No episodic memories recorded yet. Run a task in AI Agent Chat.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Goal</th>
                    <th>Outcome</th>
                    <th>Session</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {episodes.map((ep) => (
                    <tr key={ep.id}>
                      <td>{truncateText(ep.goal, 44)}</td>
                      <td>
                        <StatusBadge status={ep.outcome} />
                      </td>
                      <td className="mono">{ep.session_id.slice(0, 8)}</td>
                      <td>
                        <button
                          className="btn btn-secondary"
                          onClick={() => handleInspectEpisode(ep.id)}
                        >
                          Inspect
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">
            <span>Episode Details</span>
            {selectedEpisode ? <StatusBadge status={selectedEpisode.outcome} /> : null}
          </div>
          {!selectedEpisode ? (
            <p className="muted">Select an episode to inspect its plan, evaluation, and reflection.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div>
                <div className="stat-label">Goal</div>
                <p style={{ marginTop: 4 }}>{selectedEpisode.goal}</p>
              </div>
              <div className="muted">
                Session: <span className="mono">{selectedEpisode.session_id}</span> • Updated:{" "}
                {formatDateTime(selectedEpisode.updated_at)}
              </div>
              <div>
                <div className="stat-label">Plan Summary</div>
                <div className="code-block" style={{ marginTop: 4 }}>
                  {selectedEpisode.plan_summary}
                </div>
              </div>
              <div>
                <div className="stat-label">Evaluation & Reflection</div>
                <JsonViewer
                  data={{
                    evaluation: selectedEpisode.evaluation_json,
                    reflection: selectedEpisode.reflection_json,
                    feedback_summary: selectedEpisode.feedback_summary,
                  }}
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Procedural Memory Section */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Procedural Memory (Versioned Templates)</span>
            <StatusBadge status={overview?.procedural_memory?.status || "implemented"} />
          </div>

          {!procedures || procedures.length === 0 ? (
            <p className="muted">No procedural templates registered yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Key / Version</th>
                    <th>Uses</th>
                    <th>Success</th>
                    <th>Conf.</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {procedures.map((proc) => (
                    <tr key={proc.id}>
                      <td>
                        <div className="mono">{proc.procedure_key}</div>
                        <div className="muted">v{proc.version}</div>
                      </td>
                      <td>{proc.usage_count}</td>
                      <td>{Math.round((proc.success_rate || 0) * 100)}%</td>
                      <td>{Number(proc.confidence_score || 0).toFixed(2)}</td>
                      <td>
                        <StatusBadge status={proc.is_active ? "ok" : "placeholder"} />
                      </td>
                      <td style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button
                          className="btn btn-secondary"
                          onClick={() => setSelectedProcedure(proc)}
                        >
                          View
                        </button>
                        <button
                          className="btn btn-secondary"
                          onClick={() => handleToggleProcedure(proc)}
                        >
                          {proc.is_active ? "Deactivate" : "Activate"}
                        </button>
                        {proc.version > 1 && proc.is_active ? (
                          <button
                            className="btn btn-secondary"
                            onClick={() => handleRollbackProcedure(proc)}
                          >
                            Rollback
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">
            <span>{selectedProcedure ? `Procedure: ${selectedProcedure.procedure_key}` : "Register Declarative Procedure"}</span>
            {selectedProcedure ? (
              <button
                className="btn btn-secondary"
                onClick={() => setSelectedProcedure(null)}
              >
                + New Procedure
              </button>
            ) : null}
          </div>

          {selectedProcedure ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className="muted">
                Version v{selectedProcedure.version} • Approved:{" "}
                {String(selectedProcedure.is_approved)} • Active:{" "}
                {String(selectedProcedure.is_active)}
              </div>
              <p>{selectedProcedure.description}</p>
              <div className="stat-label">Declarative Step Templates</div>
              <JsonViewer data={selectedProcedure.steps_template} />
              {selectedProcedure.rollback_reason ? (
                <div className="alert alert-info">
                  Rollback Reason: {selectedProcedure.rollback_reason}
                </div>
              ) : null}
            </div>
          ) : (
            <form onSubmit={handleRegisterProcedure} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <input
                className="input"
                placeholder="procedure_key (e.g. arithmetic_verification)"
                value={procKey}
                onChange={(e) => setProcKey(e.target.value)}
              />
              <input
                className="input"
                placeholder="Description of when to apply this procedure"
                value={procDesc}
                onChange={(e) => setProcDesc(e.target.value)}
              />
              <textarea
                className="textarea"
                rows={4}
                placeholder="Declarative step templates (one per line)"
                value={procSteps}
                onChange={(e) => setProcSteps(e.target.value)}
              />
              <button type="submit" className="btn btn-primary">
                Register Approved Procedure
              </button>
            </form>
          )}
        </div>
      </div>

      {/* Working & Semantic Memory Section */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Working Memory</span>
            <StatusBadge status={working?.status || "implemented"} />
          </div>
          <p className="muted" style={{ marginBottom: 10 }}>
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
            <span>Semantic Memory (ChromaDB)</span>
            <StatusBadge status={semantic?.status || "implemented"} />
          </div>
          <p className="muted" style={{ marginBottom: 10 }}>
            {semantic?.backend || "ChromaDB (persistent vector store)"}
          </p>
          <JsonViewer data={semantic?.stats} emptyText="ChromaDB stats unavailable." />
        </div>
      </div>
    </div>
  );
}
