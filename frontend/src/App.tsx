import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import { Compass, LayoutDashboard } from "lucide-react";
import { AuthProvider } from "./features/auth/AuthContext";
import { ProtectedRoute } from "./features/auth/ProtectedRoute";
import { ProjectProvider } from "./features/projects/ProjectContext";
import { SidebarLayout } from "./components/layout/SidebarLayout";
import { Button } from "./components/ui/Button";
import { Card } from "./components/ui/Card";
import { AdminAuditPage } from "./pages/AdminAuditPage";
import { AdminCategoriesPage } from "./pages/AdminCategoriesPage";
import { AdminOpsPage } from "./pages/AdminOpsPage";
import { AdminProjectsPage } from "./pages/AdminProjectsPage";
import { AdminUsersPage } from "./pages/AdminUsersPage";
import { BatchDetailPage } from "./pages/BatchDetailPage";
import { BatchesPage } from "./pages/BatchesPage";
import { ClinicalRecordDetailPage } from "./pages/ClinicalRecordDetailPage";
import { ClinicalRecordsPage } from "./pages/ClinicalRecordsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { EvaluationsPage } from "./pages/EvaluationsPage";
import { HelpPage } from "./pages/HelpPage";
import { LoginPage } from "./pages/LoginPage";
import { PatientsPage } from "./pages/PatientsPage";
import { RecycleBinPage } from "./pages/RecycleBinPage";
import { ReviewsPage } from "./pages/ReviewsPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { RunsPage } from "./pages/RunsPage";
import { VolumeDetailPage } from "./pages/VolumeDetailPage";
import { VolumesPage } from "./pages/VolumesPage";
import { WorkbenchPage } from "./pages/WorkbenchPage";

function NotFoundPage() {
  return (
    <div className="mx-auto max-w-4xl px-6 py-16">
      <Card className="mx-auto max-w-lg p-10 text-center">
        <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-slate-100 text-slate-500">
          <Compass className="h-7 w-7" />
        </div>
        <div className="mono mb-2 inline-flex rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-600">
          404 · 页面不存在
        </div>
        <h2 className="m-0 text-xl font-bold text-slate-900">未找到您访问的页面</h2>
        <p className="mt-2 text-sm text-slate-500">
          请检查地址是否正确，或返回临床工作台继续操作。
        </p>
        <div className="mt-6">
          <Link to="/dashboard">
            <Button variant="primary" size="md">
              <LayoutDashboard className="h-4 w-4" />
              返回临床工作台
            </Button>
          </Link>
        </div>
      </Card>
    </div>
  );
}

export function App() {
  return (
    <AuthProvider>
      <ProjectProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route
              path="/dashboard"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <DashboardPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/patients"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <PatientsPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/clinical-records"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <ClinicalRecordsPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/clinical-records/:recordId"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <ClinicalRecordDetailPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/volumes"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <VolumesPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/volumes/:volumeId"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <VolumeDetailPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/workbench"
              element={
                <ProtectedRoute allowedRoles={["ADMIN", "RESEARCHER"]}>
                  <SidebarLayout>
                    <WorkbenchPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/runs"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <RunsPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/runs/:runId"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <RunDetailPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/evaluations"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <EvaluationsPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/reviews"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <ReviewsPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/batches"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <BatchesPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/batches/:batchId"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <BatchDetailPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/recycle-bin"
              element={
                <ProtectedRoute allowedRoles={["ADMIN", "RESEARCHER"]}>
                  <SidebarLayout>
                    <RecycleBinPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/help"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <HelpPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/admin/ops"
              element={
                <ProtectedRoute allowedRoles={["ADMIN"]}>
                  <SidebarLayout>
                    <AdminOpsPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/admin/projects"
              element={
                <ProtectedRoute allowedRoles={["ADMIN"]}>
                  <SidebarLayout>
                    <AdminProjectsPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/admin/categories"
              element={
                <ProtectedRoute allowedRoles={["ADMIN"]}>
                  <SidebarLayout>
                    <AdminCategoriesPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/admin/users"
              element={
                <ProtectedRoute allowedRoles={["ADMIN"]}>
                  <SidebarLayout>
                    <AdminUsersPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="/admin/audit"
              element={
                <ProtectedRoute allowedRoles={["ADMIN"]}>
                  <SidebarLayout>
                    <AdminAuditPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
            <Route
              path="*"
              element={
                <ProtectedRoute>
                  <SidebarLayout>
                    <NotFoundPage />
                  </SidebarLayout>
                </ProtectedRoute>
              }
            />
          </Routes>
        </BrowserRouter>
      </ProjectProvider>
    </AuthProvider>
  );
}
export default App;
