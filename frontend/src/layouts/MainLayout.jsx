import React from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { StatusBadge } from "../components/StatusBadge";
import { useAgentContext } from "../context/AgentContext";

const NAV_ITEMS = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/chat", label: "AI Agent Chat" },
  { to: "/approvals", label: "Approvals" },
  { to: "/workspace", label: "Workspace & Tools" },
  { to: "/research", label: "Research" },
  { to: "/workflows", label: "Workflows" },
  { to: "/evaluations", label: "Evaluations" },
  { to: "/benchmarks", label: "Benchmarks" },
  { to: "/memory", label: "Memory Management" },
  { to: "/history", label: "Task History" },
  { to: "/learning", label: "Learning Center" },
  { to: "/settings", label: "Settings" },
];

export function MainLayout() {
  const { user, logout, sessionId, modelOverride } = useAgentContext();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-title">EvoAgent AI</div>
          <div className="brand-subtitle">Phase 6.1 • Multi-User RBAC</div>
        </div>

        <nav className="nav-list">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `nav-link${isActive ? " active" : ""}`
              }
            >
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div>CPU-Only Local Runtime</div>
          <div className="mono" style={{ marginTop: 4 }}>
            Session: {sessionId.slice(0, 8)}
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-title">EvoAgent AI Control Plane</div>
          <div className="topbar-meta">
            <span>
              Model: <strong>{modelOverride || "Backend Default"}</strong>
            </span>
            {user ? (
              <>
                <span>
                  {user.username} <StatusBadge status={user.role} />
                </span>
                <button className="btn btn-secondary" onClick={handleLogout}>
                  Logout
                </button>
              </>
            ) : null}
          </div>
        </header>

        <main className="page-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
