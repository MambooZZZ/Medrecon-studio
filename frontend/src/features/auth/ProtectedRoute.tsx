import React from "react";
import { Link, Navigate } from "react-router-dom";
import type { UserRead } from "../../api/client";
import { useAuth } from "./AuthContext";

interface ProtectedRouteProps {
  children: React.ReactNode;
  allowedRoles?: Array<UserRead["role"]>;
}

export function ProtectedRoute({ children, allowedRoles }: ProtectedRouteProps) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="page" style={{ color: "var(--muted)" }}>
        正在验证登录状态...
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return (
      <div className="page">
        <div className="card" style={{ maxWidth: 640, margin: "40px auto", textAlign: "center" }}>
          <div className="badge badge-err" style={{ marginBottom: 12 }}>
            403 · 无权访问
          </div>
          <h2 style={{ margin: "0 0 8px" }}>当前角色没有编排与写操作权限</h2>
          <p style={{ color: "var(--muted)", fontSize: 14, lineHeight: 1.6, margin: "0 0 20px" }}>
            您当前以 <strong className="mono">{user.username}</strong>（角色：
            <span className="mono">{user.role}</span>）登录。<strong>REVIEWER</strong> 仅拥有只读阅片与鉴权下载权限，不能访问 DAG 编排工作台或触发重建任务。
          </p>
          <div style={{ display: "flex", justifyContent: "center", gap: 12 }}>
            <Link to="/volumes">
              <button type="button" className="primary">
                返回病例中心
              </button>
            </Link>
            <Link to="/runs">
              <button type="button">查看运行记录</button>
            </Link>
          </div>
        </div>
      </div>
    );
  }
  return <>{children}</>;
}
