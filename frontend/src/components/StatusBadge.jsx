import React from "react";

const VARIANT_MAP = {
  completed: "badge-success",
  success: "badge-success",
  implemented: "badge-success",
  ready: "badge-success",
  ok: "badge-success",
  failed: "badge-danger",
  error: "badge-danger",
  llm_offline: "badge-danger",
  degraded: "badge-warning",
  awaiting_approval: "badge-warning",
  running: "badge-info",
  interface_ready: "badge-info",
  placeholder: "badge-neutral",
  created: "badge-neutral",
};

export function StatusBadge({ status }) {
  const normalized = String(status || "unknown").toLowerCase();
  const cls = VARIANT_MAP[normalized] || "badge-neutral";
  return <span className={`badge ${cls}`}>{normalized.replace(/_/g, " ")}</span>;
}
