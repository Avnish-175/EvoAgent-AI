import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { JsonViewer } from "../components/JsonViewer";
import { StatusBadge } from "../components/StatusBadge";
import { useApiQuery } from "../hooks/useApiQuery";
import { formatDateTime } from "../utils/formatters";

const DEFAULT_WORKFLOW_DEFINITION = JSON.stringify(
  {
    input_schema: { expression: "string" },
    steps: [
      {
        step_id: 1,
        name: "Calculate",
        tool_name: "calculator",
        operation: null,
        params: { expression: "2 + 2" },
        depends_on: [],
        required: true,
      },
    ],
    output_mapping: { result: "step_1" },
    max_steps: 8,
    max_duration_seconds: 60,
  },
  null,
  2
);

export function WorkflowsPage() {
  const [selectedWorkflow, setSelectedWorkflow] = useState(null);
  const [executions, setExecutions] = useState([]);
  const [inputsText, setInputsText] = useState("{}");
  const [lastExecution, setLastExecution] = useState(null);
  const [executing, setExecuting] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [actionSuccess, setActionSuccess] = useState(null);

  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [newDefinitionText, setNewDefinitionText] = useState(DEFAULT_WORKFLOW_DEFINITION);
  const [creating, setCreating] = useState(false);

  const {
    data: workflows,
    loading: loadingWorkflows,
    error: workflowsError,
    refetch: refetchWorkflows,
  } = useApiQuery(() => agentApi.listWorkflows(50, 0), []);

  const handleSelectWorkflow = async (wf) => {
    setSelectedWorkflow(wf);
    setActionError(null);
    setActionSuccess(null);
    setLastExecution(null);
    try {
      const history = await agentApi.getWorkflowHistory(wf.id, 25);
      setExecutions(history);
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  const handleCreateWorkflow = async (e) => {
    e.preventDefault();
    setActionError(null);
    setActionSuccess(null);
    setCreating(true);
    try {
      const parsedDef = JSON.parse(newDefinitionText);
      const created = await agentApi.createWorkflow({
        name: newName.trim(),
        description: newDescription.trim(),
        definition: parsedDef,
      });
      setNewName("");
      setNewDescription("");
      setActionSuccess(`Created workflow "${created.name}" (v${created.current_version}).`);
      await refetchWorkflows();
      await handleSelectWorkflow(created);
    } catch (err) {
      setActionError(err instanceof SyntaxError ? `Invalid JSON definition: ${err.message}` : extractApiError(err));
    } finally {
      setCreating(false);
    }
  };

  const handleExecute = async () => {
    if (!selectedWorkflow) return;
    setActionError(null);
    setActionSuccess(null);
    setExecuting(true);
    try {
      const parsedInputs = inputsText.trim() ? JSON.parse(inputsText) : {};
      const res = await agentApi.executeWorkflow(selectedWorkflow.id, parsedInputs);
      setLastExecution(res);
      setActionSuccess(`Workflow execution finished with status: ${res.status}`);
      const history = await agentApi.getWorkflowHistory(selectedWorkflow.id, 25);
      setExecutions(history);
    } catch (err) {
      setActionError(err instanceof SyntaxError ? `Invalid JSON inputs: ${err.message}` : extractApiError(err));
    } finally {
      setExecuting(false);
    }
  };

  const handleRollback = async () => {
    if (!selectedWorkflow) return;
    if (!window.confirm(`Roll back workflow "${selectedWorkflow.name}" to the previous version?`)) {
      return;
    }
    setActionError(null);
    setActionSuccess(null);
    try {
      const updated = await agentApi.rollbackWorkflow(selectedWorkflow.id, null, "Manual UI rollback");
      setSelectedWorkflow(updated);
      setActionSuccess(`Rolled back "${updated.name}" to version ${updated.current_version}.`);
      await refetchWorkflows();
    } catch (err) {
      setActionError(extractApiError(err));
    }
  };

  return (
    <div>
      <div className="page-header">
        <h1>Reusable Workflows</h1>
        <p className="muted">
          Declarative, versioned, user-owned tool workflows with DAG validation and HITL safety.
        </p>
      </div>

      {actionError && <div className="alert alert-error">{actionError}</div>}
      {actionSuccess && <div className="alert alert-success">{actionSuccess}</div>}
      {workflowsError && <div className="alert alert-error">{workflowsError}</div>}

      <div className="grid-2" style={{ marginBottom: "1rem" }}>
        <div className="card">
          <h3>Your Workflows</h3>
          {loadingWorkflows ? (
            <p className="muted">Loading workflows...</p>
          ) : !workflows || workflows.length === 0 ? (
            <p className="muted">No workflows created yet.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Version</th>
                  <th>Origin</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {workflows.map((wf) => (
                  <tr
                    key={wf.id}
                    onClick={() => handleSelectWorkflow(wf)}
                    style={{ cursor: "pointer" }}
                  >
                    <td>{wf.name}</td>
                    <td>v{wf.current_version}</td>
                    <td>{wf.is_learned ? "Learned" : "Manual"}</td>
                    <td>
                      <StatusBadge status={wf.is_active && wf.is_approved ? "active" : "pending"} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h3>Workflow Details & Execution</h3>
          {!selectedWorkflow ? (
            <p className="muted">Select a workflow to inspect its steps, run it, or view history.</p>
          ) : (
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h4>
                  {selectedWorkflow.name} (v{selectedWorkflow.current_version})
                </h4>
                {selectedWorkflow.current_version > 1 && (
                  <button type="button" className="btn btn-secondary" onClick={handleRollback}>
                    Rollback Version
                  </button>
                )}
              </div>
              <p className="muted">{selectedWorkflow.description}</p>

              <div style={{ marginBottom: "0.75rem" }}>
                <strong>Definition</strong>
                <JsonViewer data={selectedWorkflow.active_definition} />
              </div>

              <div className="form-group" style={{ marginBottom: "0.75rem" }}>
                <label htmlFor="workflow-inputs">Execution Inputs (JSON)</label>
                <textarea
                  id="workflow-inputs"
                  rows={3}
                  value={inputsText}
                  onChange={(e) => setInputsText(e.target.value)}
                />
              </div>
              <button
                type="button"
                className="btn btn-primary"
                onClick={handleExecute}
                disabled={executing}
              >
                {executing ? "Executing..." : "Execute Workflow"}
              </button>

              {lastExecution && (
                <div style={{ marginTop: "1rem" }}>
                  <strong>Latest Run</strong>
                  <JsonViewer data={lastExecution} />
                </div>
              )}

              <div style={{ marginTop: "1rem" }}>
                <strong>Execution History ({executions.length})</strong>
                {executions.length === 0 ? (
                  <p className="muted">No executions yet.</p>
                ) : (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Version</th>
                        <th>Status</th>
                        <th>Duration</th>
                        <th>Started</th>
                      </tr>
                    </thead>
                    <tbody>
                      {executions.map((ex) => (
                        <tr key={ex.id}>
                          <td>v{ex.workflow_version}</td>
                          <td>
                            <StatusBadge status={ex.status} />
                          </td>
                          <td>{ex.duration_seconds != null ? `${ex.duration_seconds}s` : "-"}</td>
                          <td>{formatDateTime(ex.started_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <h3>Create Declarative Workflow</h3>
        <form onSubmit={handleCreateWorkflow} className="form-grid">
          <div className="form-group">
            <label htmlFor="wf-name">Workflow Name</label>
            <input
              id="wf-name"
              type="text"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              required
              minLength={2}
              maxLength={128}
            />
          </div>
          <div className="form-group">
            <label htmlFor="wf-desc">Description</label>
            <input
              id="wf-desc"
              type="text"
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              required
              minLength={2}
              maxLength={500}
            />
          </div>
          <div className="form-group">
            <label htmlFor="wf-def">Declarative Definition (JSON)</label>
            <textarea
              id="wf-def"
              rows={10}
              value={newDefinitionText}
              onChange={(e) => setNewDefinitionText(e.target.value)}
              required
            />
          </div>
          <button type="submit" className="btn btn-primary" disabled={creating}>
            {creating ? "Creating..." : "Create Workflow"}
          </button>
        </form>
      </div>
    </div>
  );
}
