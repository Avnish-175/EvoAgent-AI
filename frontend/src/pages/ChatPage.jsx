import React, { useState } from "react";
import { agentApi } from "../api/agentApi";
import { extractApiError } from "../api/client";
import { JsonViewer } from "../components/JsonViewer";
import { StatusBadge } from "../components/StatusBadge";
import { useAgentContext } from "../context/AgentContext";
import { useApiQuery } from "../hooks/useApiQuery";

export function ChatPage() {
  const { sessionId, resetSession, modelOverride } = useAgentContext();
  const [goalInput, setGoalInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [activeTaskHistory, setActiveTaskHistory] = useState(null);
  const [feedbackRating, setFeedbackRating] = useState(5);
  const [feedbackComment, setFeedbackComment] = useState("");
  const [feedbackSent, setFeedbackSent] = useState(false);

  const {
    data: messages,
    loading: loadingMessages,
    refetch: refetchMessages,
  } = useApiQuery(() => agentApi.getSessionMessages(sessionId), [sessionId]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const goal = goalInput.trim();
    if (!goal || submitting) return;

    setSubmitting(true);
    setSubmitError(null);
    setFeedbackSent(false);

    try {
      const task = await agentApi.submitTask({
        goal,
        sessionId,
        modelOverride,
      });
      setGoalInput("");
      await refetchMessages();
      const history = await agentApi.getTaskHistory(task.id);
      setActiveTaskHistory(history);
    } catch (err) {
      setSubmitError(extractApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleFeedback = async (e) => {
    e.preventDefault();
    if (!activeTaskHistory?.task?.id) return;
    try {
      await agentApi.submitFeedback(activeTaskHistory.task.id, {
        rating: Number(feedbackRating),
        is_helpful: Number(feedbackRating) >= 4,
        comment: feedbackComment.trim() || null,
      });
      setFeedbackSent(true);
      setFeedbackComment("");
    } catch (err) {
      setSubmitError(extractApiError(err));
    }
  };

  const task = activeTaskHistory?.task;
  const logs = activeTaskHistory?.execution_logs || [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>AI Agent Chat</h1>
          <p>Submit natural-language goals and inspect live planning and execution traces.</p>
        </div>
        <button className="btn btn-secondary" onClick={resetSession}>
          New Session
        </button>
      </div>

      {submitError ? <div className="alert alert-error">{submitError}</div> : null}

      <div className="chat-layout">
        <div className="card">
          <div className="card-title">
            <span>Conversation</span>
            <span className="mono muted">{sessionId.slice(0, 12)}</span>
          </div>

          <div className="chat-messages">
            {loadingMessages ? (
              <p className="muted">Loading session messages...</p>
            ) : !messages || messages.length === 0 ? (
              <p className="muted">
                No messages in this session yet. Ask EvoAgent AI to solve a task or run a calculation.
              </p>
            ) : (
              messages.map((msg) => (
                <div key={msg.id} className={`chat-bubble ${msg.role}`}>
                  <div className="chat-role">{msg.role}</div>
                  <div>{msg.content}</div>
                </div>
              ))
            )}
          </div>

          <form onSubmit={handleSubmit} style={{ display: "flex", gap: 10 }}>
            <input
              className="input"
              value={goalInput}
              onChange={(e) => setGoalInput(e.target.value)}
              placeholder="Enter a goal or task for EvoAgent AI..."
              disabled={submitting}
            />
            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting || !goalInput.trim()}
            >
              {submitting ? "Running..." : "Send"}
            </button>
          </form>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card">
            <div className="card-title">
              <span>Execution Status & Trace</span>
              {task ? <StatusBadge status={task.status} /> : null}
            </div>

            {!task ? (
              <p className="muted">
                Submit a task to view its structured plan, step execution trace, evaluation, and reflection.
              </p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div className="muted">
                  Model: <strong className="mono">{task.model_used || "default"}</strong>
                </div>

                {task.error_message ? (
                  <div className="alert alert-error">{task.error_message}</div>
                ) : null}

                <div>
                  <div className="stat-label" style={{ marginBottom: 6 }}>
                    Execution Trace ({logs.length} steps)
                  </div>
                  {logs.map((entry) => (
                    <div
                      key={entry.id}
                      style={{
                        padding: "8px 10px",
                        borderBottom: "1px solid var(--border-subtle)",
                        fontSize: "0.84rem",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                        <strong>{entry.phase}</strong>
                        <StatusBadge status={entry.status} />
                      </div>
                      <div className="muted" style={{ marginTop: 4 }}>
                        {entry.summary}
                      </div>
                    </div>
                  ))}
                </div>

                <div>
                  <div className="stat-label" style={{ marginBottom: 6 }}>
                    Structured Plan
                  </div>
                  <JsonViewer data={task.plan_json} />
                </div>

                {task.evaluation_json?.adaptive_intelligence ? (
                  <div>
                    <div className="stat-label" style={{ marginBottom: 6 }}>
                      Adaptive Planning Rationale &amp; Provenance
                    </div>
                    <div className="muted" style={{ fontSize: "0.85rem", marginBottom: 6 }}>
                      Strategy:{" "}
                      <strong>
                        {task.evaluation_json.adaptive_intelligence.planning_rationale?.selected_strategy || "standard"}
                      </strong>{" "}
                      ({task.evaluation_json.adaptive_intelligence.planning_rationale?.task_category || "general"},{" "}
                      {task.evaluation_json.adaptive_intelligence.planning_rationale?.complexity || "low"})
                      {" — "}
                      {task.evaluation_json.adaptive_intelligence.planning_rationale?.reason || ""}
                    </div>
                    <JsonViewer data={task.evaluation_json.adaptive_intelligence} />
                  </div>
                ) : null}

                <div>
                  <div className="stat-label" style={{ marginBottom: 6 }}>
                    Evaluation & Reflection
                  </div>
                  <JsonViewer
                    data={{
                      evaluation: task.evaluation_json,
                      reflection: task.reflection_json,
                    }}
                  />
                </div>
              </div>
            )}
          </div>

          {task ? (
            <div className="card">
              <div className="card-title">Task Feedback</div>
              {feedbackSent ? (
                <div className="alert alert-info">Feedback recorded for learning Phase 2+.</div>
              ) : null}
              <form onSubmit={handleFeedback} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <label className="muted">
                  Rating (1–5)
                  <select
                    className="select"
                    value={feedbackRating}
                    onChange={(e) => setFeedbackRating(e.target.value)}
                    style={{ marginTop: 4 }}
                  >
                    {[5, 4, 3, 2, 1].map((n) => (
                      <option key={n} value={n}>
                        {n}
                      </option>
                    ))}
                  </select>
                </label>
                <textarea
                  className="textarea"
                  rows={2}
                  placeholder="Optional comment or correction..."
                  value={feedbackComment}
                  onChange={(e) => setFeedbackComment(e.target.value)}
                />
                <button type="submit" className="btn btn-secondary">
                  Submit Feedback
                </button>
              </form>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
