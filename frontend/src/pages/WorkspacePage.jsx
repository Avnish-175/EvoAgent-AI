import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { JsonViewer } from "../components/JsonViewer";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

export function WorkspacePage() {
  const [selectedFile, setSelectedFile] = useState(null);
  const [docPreview, setDocPreview] = useState(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResult, setSearchResult] = useState(null);
  const [dataAnalysis, setDataAnalysis] = useState(null);
  const [actionError, setActionError] = useState(null);

  const {
    data: filesData,
    loading: loadingFiles,
    error: filesError,
    refetch: refetchFiles,
  } = useApiQuery(() => agentApi.listWorkspaceFiles(50), []);

  const { data: toolsData } = useApiQuery(() => agentApi.getTools(), []);

  const handleInspect = async (file) => {
    setSelectedFile(file);
    setActionError(null);
    setSearchResult(null);
    setDataAnalysis(null);
    try {
      const res = await agentApi.inspectDocument(file.path, "extract");
      setDocPreview(res.output);
      if (file.extension === ".csv" || file.extension === ".json") {
        const analysis = await agentApi.analyzeStructuredData(file.path, "summary");
        setDataAnalysis(analysis.output);
      }
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleSearch = async (e) => {
    e.preventDefault();
    if (!selectedFile || !searchQuery.trim()) return;
    setActionError(null);
    try {
      const res = await agentApi.searchDocument(selectedFile.path, searchQuery.trim());
      setSearchResult(res.output);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const files = filesData?.files || [];
  const tools = toolsData?.tools || [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Workspace & Local Tools</h1>
          <p>
            User-isolated workspace files, safe document preview, search, CSV/JSON analysis, and registered tools.
          </p>
        </div>
        <button className="btn btn-secondary" onClick={refetchFiles} disabled={loadingFiles}>
          {loadingFiles ? "Refreshing..." : "Refresh Files"}
        </button>
      </div>

      {filesError ? <div className="alert alert-error">{filesError}</div> : null}
      {actionError ? <div className="alert alert-error">{actionError}</div> : null}

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Authorized Workspace Files ({files.length})</div>
          {files.length === 0 ? (
            <p className="muted">
              Your workspace is currently empty. Place .txt, .md, .pdf, .docx, .csv, or .json files in your user workspace directory.
            </p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Path</th>
                    <th>Size</th>
                    <th>Modified</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {files.map((f) => (
                    <tr key={f.path}>
                      <td className="mono">{f.path}</td>
                      <td>{f.size_bytes} B</td>
                      <td className="muted">{formatDateTime(f.modified_at)}</td>
                      <td>
                        <button
                          className="btn btn-secondary"
                          onClick={() => handleInspect(f)}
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
            <span>{selectedFile ? `Document: ${selectedFile.path}` : "Document Preview & Search"}</span>
          </div>
          {!selectedFile ? (
            <p className="muted">Select a file to preview its bounded content, search text, or analyze CSV/JSON data.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <form onSubmit={handleSearch} style={{ display: "flex", gap: 8 }}>
                <input
                  className="input"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search inside document..."
                />
                <button type="submit" className="btn btn-primary">
                  Search
                </button>
              </form>

              {searchResult ? (
                <div>
                  <div className="stat-label" style={{ marginBottom: 4 }}>Search Matches</div>
                  <JsonViewer data={searchResult} />
                </div>
              ) : null}

              {docPreview ? (
                <div>
                  <div className="stat-label" style={{ marginBottom: 4 }}>
                    Plain-Text Preview (Source: {docPreview.source})
                  </div>
                  {/* Render strictly as plain text <pre> to prevent HTML/script execution */}
                  <pre className="code-block" style={{ maxHeight: 280, overflowY: "auto" }}>
                    {docPreview.content}
                  </pre>
                </div>
              ) : null}

              {dataAnalysis ? (
                <div>
                  <div className="stat-label" style={{ marginBottom: 4 }}>Structured Data Summary</div>
                  <JsonViewer data={dataAnalysis} />
                </div>
              ) : null}
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-title">Registered Allowlisted Tools ({tools.length})</div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Tool</th>
                <th>Version</th>
                <th>Permission</th>
                <th>Operations</th>
                <th>Description</th>
              </tr>
            </thead>
            <tbody>
              {tools.map((t) => (
                <tr key={t.name}>
                  <td className="mono">{t.name}</td>
                  <td>v{t.version || "1.0.0"}</td>
                  <td>
                    <StatusBadge status={t.permission || "read"} />
                  </td>
                  <td className="muted">{(t.supported_operations || []).join(", ") || "default"}</td>
                  <td className="muted">{t.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
