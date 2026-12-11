import React from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { AgentProvider } from "./context/AgentContext";
import { MainLayout } from "./layouts/MainLayout";
import { ApprovalsPage } from "./pages/ApprovalsPage";
import { ChatPage } from "./pages/ChatPage";
import { DashboardPage } from "./pages/DashboardPage";
import { HistoryPage } from "./pages/HistoryPage";
import { LearningPage } from "./pages/LearningPage";
import { LoginPage } from "./pages/LoginPage";
import { MemoryPage } from "./pages/MemoryPage";
import { RegisterPage } from "./pages/RegisterPage";
import { SettingsPage } from "./pages/SettingsPage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { ResearchPage } from "./pages/ResearchPage";
import { WorkflowsPage } from "./pages/WorkflowsPage";
import { EvaluationPage } from "./pages/EvaluationPage";
import { BenchmarkPage } from "./pages/BenchmarkPage";

export default function App() {
  return (
    <AgentProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route
            path="/"
            element={
              <ProtectedRoute>
                <MainLayout />
              </ProtectedRoute>
            }
          >
            <Route index element={<DashboardPage />} />
            <Route path="chat" element={<ChatPage />} />
            <Route path="approvals" element={<ApprovalsPage />} />
            <Route path="workspace" element={<WorkspacePage />} />
            <Route path="research" element={<ResearchPage />} />
            <Route path="workflows" element={<WorkflowsPage />} />
            <Route path="evaluations" element={<EvaluationPage />} />
            <Route path="benchmarks" element={<BenchmarkPage />} />
            <Route path="memory" element={<MemoryPage />} />
            <Route path="history" element={<HistoryPage />} />
            <Route path="learning" element={<LearningPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AgentProvider>
  );
}
