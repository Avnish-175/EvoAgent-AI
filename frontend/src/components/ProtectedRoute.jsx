import React from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAgentContext } from "../context/AgentContext";

export function ProtectedRoute({ children }) {
  const { user, authLoading } = useAgentContext();
  const location = useLocation();

  if (authLoading) {
    return (
      <div className="page-content" style={{ textAlign: "center", paddingTop: 80 }}>
        <p className="muted">Verifying session...</p>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return children;
}
