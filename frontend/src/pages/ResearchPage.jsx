import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

export function ResearchPage() {
  const [query, setQuery] = useState("");
  const [maxResults, setMaxResults] = useState(5);
  const [fetchPages, setFetchPages] = useState(false);
  const [searching, setSearching] = useState(false);
  const [activeResult, setActiveResult] = useState(null);
  const [actionError, setActionError] = useState(null);

  const {
    data: history,
    loading: loadingHistory,
    error: historyError,
    refetch: refetchHistory,
  } = useApiQuery(() => agentApi.getResearchHistory(25, 0), []);

  const handleSearch = async (e) => {
    e.preventDefault();
    if (!query.trim()) return;
    setSearching(true);
    setActionError(null);
    try {
      const res = await agentApi.runResearchSearch(query.trim(), maxResults, fetchPages);
      setActiveResult(res);
      await refetchHistory();
    } catch (err) {
      setActionError(extractApiError(err));
    } finally {
      setSearching(false);
    }
  };

  const handleSelectHistory = async (researchId) => {
    setActionError(null);
    try {
      const res = await agentApi.getResearchRecord(researchId);
      setActiveResult(res);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  return (
    <div>
      <div className="page-header">
        <h1>Controlled Web Research</h1>
        <p className="muted">
          Read-only research with source provenance, untrusted content isolation, and SSRF protection.
        </p>
      </div>

      {actionError && <div className="alert alert-error">{actionError}</div>}
      {historyError && <div className="alert alert-error">{historyError}</div>}

      <div className="card" style={{ marginBottom: "1rem" }}>
        <h3>New Research Query</h3>
        <form onSubmit={handleSearch} className="form-grid">
          <div className="form-group">
            <label htmlFor="research-query">Query</label>
            <input
              id="research-query"
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Enter a research topic..."
              minLength={2}
              maxLength={500}
              required
            />
          </div>
          <div style={{ display: "flex", gap: "1rem", alignItems: "center", flexWrap: "wrap" }}>
            <label>
              Max results:{" "}
              <input
                type="number"
                min={1}
                max={10}
                value={maxResults}
                onChange={(e) => setMaxResults(Number(e.target.value) || 5)}
                style={{ width: "70px" }}
              />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
              <input
                type="checkbox"
                checked={fetchPages}
                onChange={(e) => setFetchPages(e.target.checked)}
              />
              Fetch page excerpts (read-only)
            </label>
            <button type="submit" className="btn btn-primary" disabled={searching}>
              {searching ? "Researching..." : "Run Research"}
            </button>
          </div>
        </form>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>Research History</h3>
          {loadingHistory ? (
            <p className="muted">Loading history...</p>
          ) : !history || history.length === 0 ? (
            <p className="muted">No research runs recorded yet.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Query</th>
                  <th>Status</th>
                  <th>Sources</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {history.map((item) => (
                  <tr
                    key={item.id}
                    onClick={() => handleSelectHistory(item.id)}
                    style={{ cursor: "pointer" }}
                  >
                    <td>{item.query}</td>
                    <td>
                      <StatusBadge status={item.status} />
                    </td>
                    <td>{item.source_count}</td>
                    <td>{formatDateTime(item.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h3>Research Details & Provenance</h3>
          {!activeResult ? (
            <p className="muted">Run a query or select a history item to inspect sources.</p>
          ) : (
            <div>
              <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", marginBottom: "0.75rem" }}>
                <StatusBadge status={activeResult.status} />
                <span className="muted">Provider: {activeResult.provider}</span>
                <span className="muted">
                  Evidence sufficient: {activeResult.evidence_sufficient ? "Yes" : "No"}
                </span>
              </div>

              {activeResult.error_message && (
                <div className="alert alert-warning">{activeResult.error_message}</div>
              )}

              {activeResult.summary && (
                <div style={{ marginBottom: "0.75rem" }}>
                  <strong>Summary (Retrieved Content — Verify Before Treating as Fact)</strong>
                  <p>{activeResult.summary}</p>
                </div>
              )}

              {activeResult.conflicts && activeResult.conflicts.length > 0 && (
                <div className="alert alert-warning" style={{ marginBottom: "0.75rem" }}>
                  <strong>Potential Conflicts / Caveats:</strong>
                  <ul>
                    {activeResult.conflicts.map((conflict, idx) => (
                      <li key={idx}>{conflict}</li>
                    ))}
                  </ul>
                </div>
              )}

              <strong>Sources ({activeResult.sources?.length || 0})</strong>
              {!activeResult.sources || activeResult.sources.length === 0 ? (
                <p className="muted">No sources retrieved.</p>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem", marginTop: "0.5rem" }}>
                  {activeResult.sources.map((src) => (
                    <div key={src.source_id} className="card" style={{ padding: "0.75rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                        <strong>{src.title}</strong>
                        <StatusBadge status={src.extraction_status} />
                      </div>
                      <div className="muted" style={{ fontSize: "0.85rem", wordBreak: "break-all" }}>
                        {src.url}
                      </div>
                      {src.extracted_text && (
                        <p style={{ marginTop: "0.4rem", fontSize: "0.9rem", whiteSpace: "pre-wrap" }}>
                          {src.extracted_text}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
