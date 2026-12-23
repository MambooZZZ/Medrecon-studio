import React from "react";
import { Link, Navigate } from "react-router-dom";
import { Activity, LayoutDashboard, Loader2, ShieldAlert } from "lucide-react";
import type { UserRead } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { useAuth } from "./AuthContext";

const ROLE_LABELS: Record<string, string> = {
  ADMIN: "管理员",
  RESEARCHER: "重建技师",
  REVIEWER: "质控审阅员",
  CLINICIAN: "需求发起方",
};

interface ProtectedRouteProps {
  children: React.ReactNode;
  allowedRoles?: Array<UserRead["role"]>;
}

export function ProtectedRoute({ children, allowedRoles }: ProtectedRouteProps) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f6f8fb] text-sm text-slate-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin text-sky-600" />
        正在验证登录状态...
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  if (allowedRoles && !allowedRoles.includes(user.role)) {
    const roleHint = allowedRoles.join(" / ");
    const isAdminOnly = allowedRoles.length === 1 && allowedRoles[0] === "ADMIN";
    return (
      <div className="mx-auto max-w-6xl px-6 py-16">
        <Card className="mx-auto max-w-lg p-10 text-center">
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-rose-50 text-rose-600 ring-1 ring-rose-200">
            <ShieldAlert className="h-7 w-7" />
          </div>
          <div className="mono mb-2 inline-flex rounded-full bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-700 ring-1 ring-inset ring-rose-600/20">
            403 · 无权访问
          </div>
          <h2 className="m-0 text-xl font-bold text-slate-900">
            {isAdminOnly ? "仅系统管理员可访问该页面" : "当前角色没有编排与写操作权限"}
          </h2>
          <p className="mt-2.5 text-sm leading-relaxed text-slate-500">
            您当前以 <strong className="mono text-slate-800">{user.username}</strong>（角色：
            <span className="font-medium text-slate-700">{ROLE_LABELS[user.role] ?? user.role}</span>）登录。
            此页面仅向 <strong className="mono text-slate-700">{roleHint}</strong> 角色开放。
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <Link to="/dashboard">
              <Button variant="primary" size="md">
                <LayoutDashboard className="h-4 w-4" />
                返回工作台
              </Button>
            </Link>
            <Link to="/runs">
              <Button variant="secondary" size="md">
                <Activity className="h-4 w-4" />
                查看运行记录
              </Button>
            </Link>
          </div>
        </Card>
      </div>
    );
  }
  return <>{children}</>;
}
