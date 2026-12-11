import React from "react";

export function JsonViewer({ data, emptyText = "No data available." }) {
  if (!data || (Array.isArray(data) && data.length === 0)) {
    return <p className="muted">{emptyText}</p>;
  }
  return <pre className="code-block">{JSON.stringify(data, null, 2)}</pre>;
}
