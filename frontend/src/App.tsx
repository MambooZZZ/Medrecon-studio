import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./features/auth/AuthContext";
import { ProtectedRoute } from "./features/auth/ProtectedRoute";
import { LoginPage } from "./pages/LoginPage";
import { VolumeDetailPage } from "./pages/VolumeDetailPage";
import { VolumesPage } from "./pages/VolumesPage";

function AppShell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  return (
    <>
      <header className="topbar">
        <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
          <Link to="/volumes" className="brand">
            MedRecon Studio
          </Link>
          <span style={{ fontSize: 12, color: "var(--muted)" }}>Week 1 Backbone</span>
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
          <Route path="*" element={<Navigate to="/volumes" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
export default App;
