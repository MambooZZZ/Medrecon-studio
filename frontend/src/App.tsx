import { BrowserRouter, Link, Navigate, NavLink, Route, Routes } from "react-router-dom";
import {
  Activity,
  Database,
  FileSearch,
  GitCompare,
  LogOut,
  Users,
  Workflow,
} from "lucide-react";
import { AuthProvider, canWriteRole, useAuth } from "./features/auth/AuthContext";
import { ProtectedRoute } from "./features/auth/ProtectedRoute";
import { Badge } from "./components/ui/Badge";
import { Button } from "./components/ui/Button";
import { AdminAuditPage } from "./pages/AdminAuditPage";
import { AdminUsersPage } from "./pages/AdminUsersPage";
import { EvaluationsPage } from "./pages/EvaluationsPage";
import { LoginPage } from "./pages/LoginPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { RunsPage } from "./pages/RunsPage";
import { VolumeDetailPage } from "./pages/VolumeDetailPage";
import { VolumesPage } from "./pages/VolumesPage";
import { WorkbenchPage } from "./pages/WorkbenchPage";

const ROLE_LABELS: Record<string, string> = {
  ADMIN: "管理员",
  RESEARCHER: "技师",
  REVIEWER: "质控医师",
};

function AppShell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const canWrite = canWriteRole(user?.role);

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-medium transition-colors ${
      isActive
        ? "bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/15"
        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
    }`;

  return (
    <div className="min-h-screen bg-[#f6f8fb]">
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-slate-200 bg-white/95 px-5 backdrop-blur-sm">
        <div className="flex items-center gap-6">
          <Link to="/volumes" className="flex items-center gap-2.5 text-slate-900 no-underline">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-600 text-white shadow-xs">
              <Activity className="h-4 w-4" />
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[15px] font-bold tracking-tight">MedRecon Studio</span>
              <span className="mono rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                v1.0-Core
              </span>
            </div>
          </Link>

          {user && (
            <nav className="flex items-center gap-1">
              <NavLink to="/volumes" className={navLinkClass}>
                <Database className="h-3.5 w-3.5" />
                病例中心
              </NavLink>
              <NavLink to="/runs" className={navLinkClass}>
                <Activity className="h-3.5 w-3.5" />
                运行记录
              </NavLink>
              {canWrite && (
                <NavLink to="/workbench" className={navLinkClass}>
                  <Workflow className="h-3.5 w-3.5" />
                  编排工作台
                </NavLink>
              )}
              <NavLink to="/evaluations" className={navLinkClass}>
                <GitCompare className="h-3.5 w-3.5" />
                对比
              </NavLink>
              {user.role === "ADMIN" && (
                <>
                  <NavLink to="/admin/users" className={navLinkClass}>
                    <Users className="h-3.5 w-3.5" />
                    用户
                  </NavLink>
                  <NavLink to="/admin/audit" className={navLinkClass}>
                    <FileSearch className="h-3.5 w-3.5" />
                    审计
                  </NavLink>
                </>
              )}
            </nav>
          )}
        </div>

        {user && (
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-900 text-xs font-semibold text-white">
                {user.username.slice(0, 1).toUpperCase()}
              </div>
              <span className="mono text-[13px] font-medium text-slate-700">{user.username}</span>
              <Badge variant={user.role === "REVIEWER" ? "warning" : "info"}>
                {ROLE_LABELS[user.role] ?? user.role}
              </Badge>
            </div>
            <div className="h-4 w-px bg-slate-200" />
            <Button variant="ghost" size="sm" onClick={logout} className="text-slate-500">
              <LogOut className="h-3.5 w-3.5" />
              退出
            </Button>
          </div>
        )}
      </header>
      <main>{children}</main>
    </div>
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
          <Route
            path="/evaluations"
            element={
              <ProtectedRoute>
                <AppShell>
                  <EvaluationsPage />
                </AppShell>
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/users"
            element={
              <ProtectedRoute allowedRoles={["ADMIN"]}>
                <AppShell>
                  <AdminUsersPage />
                </AppShell>
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/audit"
            element={
              <ProtectedRoute allowedRoles={["ADMIN"]}>
                <AppShell>
                  <AdminAuditPage />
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
