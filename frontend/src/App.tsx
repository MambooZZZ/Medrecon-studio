import { BrowserRouter, Link, Navigate, NavLink, Route, Routes } from "react-router-dom";
import { AuthProvider, canWriteRole, useAuth } from "./features/auth/AuthContext";
import { ProtectedRoute } from "./features/auth/ProtectedRoute";
import { LoginPage } from "./pages/LoginPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { RunsPage } from "./pages/RunsPage";
import { VolumeDetailPage } from "./pages/VolumeDetailPage";
import { VolumesPage } from "./pages/VolumesPage";
import { WorkbenchPage } from "./pages/WorkbenchPage";

function AppShell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const canWrite = canWriteRole(user?.role);

  return (
    <>
      <header className="topbar">
        <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Link to="/volumes" className="brand">
              MedRecon Studio
            </Link>
            <span style={{ fontSize: 11, color: "var(--muted)" }} className="mono">
              v1.0-Core
            </span>
          </div>

          {user && (
            <nav className="topnav">
              <NavLink
                to="/volumes"
                className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
              >
                病例中心
              </NavLink>
              <NavLink
                to="/runs"
                className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
              >
                运行记录
              </NavLink>
              {canWrite && (
                <NavLink
                  to="/workbench"
                  className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
                >
                  编排工作台
                </NavLink>
              )}
            </nav>
          )}
        </div>

        {user && (
          <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13 }}>
            <span className="mono">{user.username}</span>
            <span className="badge badge-info">{user.role}</span>
            <button type="button" onClick={logout}>
              退出
            </button>
          </div>
        )}
      </header>
      <main>{children}</main>
    </>
  );
}

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/volumes"
            element={
              <ProtectedRoute>
                <AppShell>
                  <VolumesPage />
                </AppShell>
              </ProtectedRoute>
            }
          />
          <Route
            path="/volumes/:volumeId"
            element={
              <ProtectedRoute>
                <AppShell>
                  <VolumeDetailPage />
                </AppShell>
              </ProtectedRoute>
            }
          />
          <Route
            path="/workbench"
            element={
              <ProtectedRoute allowedRoles={["ADMIN", "RESEARCHER"]}>
                <AppShell>
                  <WorkbenchPage />
                </AppShell>
              </ProtectedRoute>
            }
          />
          <Route
            path="/runs"
            element={
              <ProtectedRoute>
                <AppShell>
                  <RunsPage />
                </AppShell>
              </ProtectedRoute>
            }
          />
          <Route
            path="/runs/:runId"
            element={
              <ProtectedRoute>
                <AppShell>
                  <RunDetailPage />
                </AppShell>
              </ProtectedRoute>
            }
          />
          <Route path="*" element={<Navigate to="/volumes" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
export default App;
