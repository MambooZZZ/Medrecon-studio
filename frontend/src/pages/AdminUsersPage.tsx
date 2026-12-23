import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  KeyRound,
  LogOut,
  Plus,
  Search,
  ShieldCheck,
  UserCheck,
  UserX,
  Users,
} from "lucide-react";
import {
  apiClient,
  extractErrorMessage,
  type UserCreate,
  type UserRead,
} from "../api/client";
import { useAuth } from "../features/auth/AuthContext";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { EmptyState } from "../components/ui/EmptyState";
import { Modal } from "../components/ui/Modal";

const ROLE_LABELS: Record<string, string> = {
  ADMIN: "管理员",
  RESEARCHER: "重建技师",
  REVIEWER: "质控审阅员",
  CLINICIAN: "需求发起方",
};

export function AdminUsersPage() {
  const { user: me } = useAuth();
  const queryClient = useQueryClient();

  const [keyword, setKeyword] = useState("");
  const [appliedQ, setAppliedQ] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [page, setPage] = useState(1);

  const [createOpen, setCreateOpen] = useState(false);
  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newDisplayName, setNewDisplayName] = useState("");
  const [newDepartment, setNewDepartment] = useState("");
  const [newRole, setNewRole] = useState<UserCreate["role"]>("RESEARCHER");
  const [formError, setFormError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  const [toggleTarget, setToggleTarget] = useState<UserRead | null>(null);
  const [resetTarget, setResetTarget] = useState<UserRead | null>(null);
  const [resetPasswordVal, setResetPasswordVal] = useState("");
  const [forceLogoutTarget, setForceLogoutTarget] = useState<UserRead | null>(null);

  const usersQuery = useQuery({
    queryKey: ["admin-users", appliedQ, roleFilter, activeFilter, page],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/users", {
        params: {
          query: {
            q: appliedQ || undefined,
            role: roleFilter || undefined,
            is_active:
              activeFilter === "true"
                ? true
                : activeFilter === "false"
                ? false
                : undefined,
            page,
            size: 20,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载用户列表失败"));
      return data;
    },
  });

  const createMutation = useMutation({
    mutationFn: async (payload: UserCreate) => {
      const { data, error } = await apiClient.POST("/api/v1/users", { body: payload });
      if (error || !data) throw new Error(extractErrorMessage(error, "创建用户失败"));
      return data;
    },
    onSuccess: () => {
      setCreateOpen(false);
      setNewUsername("");
      setNewPassword("");
      setNewDisplayName("");
      setNewDepartment("");
      setNewRole("RESEARCHER");
      setFormError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) => setFormError(err instanceof Error ? err.message : "创建用户失败"),
  });

  const updateMutation = useMutation({
    mutationFn: async (args: { id: string; role?: UserCreate["role"]; is_active?: boolean }) => {
      const { data, error } = await apiClient.PATCH("/api/v1/users/{user_id}", {
        params: { path: { user_id: args.id } },
        body: { role: args.role, is_active: args.is_active },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "更新用户失败"));
      return data;
    },
    onSuccess: () => {
      setActionError(null);
      setToggleTarget(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "更新用户失败");
      setToggleTarget(null);
    },
  });

  const resetPwdMutation = useMutation({
    mutationFn: async (args: { id: string; newPassword: string }) => {
      const { data, error } = await apiClient.POST("/api/v1/users/{user_id}/reset-password", {
        params: { path: { user_id: args.id } },
        body: { new_password: args.newPassword },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "重置密码失败"));
      return data;
    },
    onSuccess: (res) => {
      setResetTarget(null);
      setResetPasswordVal("");
      setActionError(null);
      setActionSuccess(res.message);
    },
    onError: (err) => {
      setActionSuccess(null);
      setActionError(err instanceof Error ? err.message : "重置密码失败");
    },
  });

  const forceLogoutMutation = useMutation({
    mutationFn: async (id: string) => {
      const { data, error } = await apiClient.POST("/api/v1/users/{user_id}/force-logout", {
        params: { path: { user_id: id } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "强制下线失败"));
      return data;
    },
    onSuccess: (res) => {
      setForceLogoutTarget(null);
      setActionError(null);
      setActionSuccess(res.message);
    },
    onError: (err) => {
      setForceLogoutTarget(null);
      setActionSuccess(null);
      setActionError(err instanceof Error ? err.message : "强制下线失败");
    },
  });

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    setAppliedQ(keyword.trim());
  };

  const handleCreateSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    createMutation.mutate({
      username: newUsername.trim(),
      password: newPassword,
      display_name: newDisplayName.trim() || null,
      department: newDepartment.trim() || null,
      role: newRole,
      is_active: true,
    });
  };

  const items = usersQuery.data?.items ?? [];
  const total = usersQuery.data?.total ?? 0;

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">用户与权限管理</h1>
          <p className="mt-1 text-sm text-slate-500">
            管理系统账号、角色授权与实时启停（停用或改角色立即查库生效）
          </p>
        </div>
        <Button
          variant="primary"
          size="md"
          onClick={() => {
            setFormError(null);
            setCreateOpen(true);
          }}
        >
          <Plus className="h-4 w-4" />
          新增用户
        </Button>
      </div>

      {actionError && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}
      {actionSuccess && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{actionSuccess}</span>
        </div>
      )}

      <Card className="overflow-hidden">
        <form
          onSubmit={handleSearch}
          className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"
        >
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder="搜索用户名..."
                className="w-52 rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>

            <select
              value={roleFilter}
              onChange={(e) => {
                setRoleFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="">全部角色</option>
              <option value="ADMIN">管理员</option>
              <option value="RESEARCHER">重建技师</option>
              <option value="REVIEWER">质控审阅员</option>
              <option value="CLINICIAN">需求发起方</option>
            </select>

            <select
              value={activeFilter}
              onChange={(e) => {
                setActiveFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="">全部状态</option>
              <option value="true">启用中</option>
              <option value="false">已停用</option>
            </select>

            <Button type="submit" variant="secondary" size="xs">
              查询
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => {
                setKeyword("");
                setAppliedQ("");
                setRoleFilter("");
                setActiveFilter("");
                setPage(1);
              }}
            >
              重置
            </Button>
          </div>
          <span className="text-xs text-slate-400">
            共 <span className="tabular-nums font-medium text-slate-600">{total}</span> 个账号
          </span>
        </form>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">用户名</th>
                <th className="px-4 py-3">当前角色</th>
                <th className="px-4 py-3">账号状态</th>
                <th className="px-4 py-3">创建时间</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {usersQuery.isLoading && (
                <tr>
                  <td colSpan={5} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载用户列表...
                  </td>
                </tr>
              )}
              {!usersQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={5}>
                    <EmptyState
                      icon={<Users className="h-5 w-5" />}
                      title="暂无匹配的用户账号"
                      description="可点击右上角「新增用户」创建技师或质控医师账号。"
                    />
                  </td>
                </tr>
              )}
              {items.map((u) => {
                const isSelf = me?.id === u.id;
                return (
                  <tr key={u.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2">
                        <span className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-900 text-xs font-semibold text-white">
                          {(u.display_name || u.username).slice(0, 1).toUpperCase()}
                        </span>
                        <div className="flex flex-col leading-tight">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-slate-900">
                              {u.display_name || u.username}
                            </span>
                            {isSelf && <Badge variant="info">当前登录</Badge>}
                          </div>
                          <span className="mono text-[11px] text-slate-400">
                            {u.username}
                            {u.department ? ` · ${u.department}` : ""}
                          </span>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <select
                        value={u.role}
                        disabled={isSelf || updateMutation.isPending}
                        onChange={(e) =>
                          updateMutation.mutate({
                            id: u.id,
                            role: e.target.value as UserCreate["role"],
                          })
                        }
                        className="rounded-md border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-700 disabled:bg-slate-50 disabled:text-slate-400"
                      >
                        <option value="ADMIN">{ROLE_LABELS.ADMIN}</option>
                        <option value="RESEARCHER">{ROLE_LABELS.RESEARCHER}</option>
                        <option value="REVIEWER">{ROLE_LABELS.REVIEWER}</option>
                        <option value="CLINICIAN">{ROLE_LABELS.CLINICIAN}</option>
                      </select>
                    </td>
                    <td className="px-4 py-3.5">
                      {u.is_active ? (
                        <Badge variant="success" dot>
                          启用中
                        </Badge>
                      ) : (
                        <Badge variant="danger" dot>
                          已停用
                        </Badge>
                      )}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-500">
                      {new Date(u.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      {isSelf ? (
                        <span className="inline-flex items-center gap-1 text-xs text-slate-400">
                          <ShieldCheck className="h-3.5 w-3.5" />
                          受保护
                        </span>
                      ) : (
                        <div className="flex flex-wrap justify-end gap-1.5">
                          <Button
                            variant="secondary"
                            size="xs"
                            onClick={() => {
                              setActionError(null);
                              setActionSuccess(null);
                              setResetPasswordVal("");
                              setResetTarget(u);
                            }}
                          >
                            <KeyRound className="h-3.5 w-3.5" />
                            重置密码
                          </Button>
                          <Button
                            variant="ghost"
                            size="xs"
                            onClick={() => {
                              setActionError(null);
                              setActionSuccess(null);
                              setForceLogoutTarget(u);
                            }}
                          >
                            <LogOut className="h-3.5 w-3.5" />
                            强制下线
                          </Button>
                          {u.is_active ? (
                            <Button
                              variant="danger"
                              size="xs"
                              onClick={() => setToggleTarget(u)}
                            >
                              <UserX className="h-3.5 w-3.5" />
                              停用
                            </Button>
                          ) : (
                            <Button
                              variant="secondary"
                              size="xs"
                              onClick={() => setToggleTarget(u)}
                            >
                              <UserCheck className="h-3.5 w-3.5 text-emerald-600" />
                              启用
                            </Button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Modal
        open={createOpen}
        title="新增系统账号"
        onClose={() => setCreateOpen(false)}
        maxWidthClass="max-w-md"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              loading={createMutation.isPending}
              onClick={handleCreateSubmit}
            >
              保存
            </Button>
          </>
        }
      >
        <form onSubmit={handleCreateSubmit} className="space-y-3.5">
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span>{formError}</span>
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">用户名</label>
            <input
              required
              minLength={2}
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              placeholder="例如：tech_zhang"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">初始密码（≥ 8 位）</label>
            <input
              required
              minLength={8}
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="请输入强密码"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">姓名/显示名</label>
              <input
                value={newDisplayName}
                onChange={(e) => setNewDisplayName(e.target.value)}
                placeholder="例如：张医师"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">所属科室</label>
              <input
                value={newDepartment}
                onChange={(e) => setNewDepartment(e.target.value)}
                placeholder="例如：胸外科"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">授权角色</label>
            <select
              value={newRole}
              onChange={(e) => setNewRole(e.target.value as UserCreate["role"])}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            >
              <option value="RESEARCHER">重建技师（上传/编排/重建/对比）</option>
              <option value="REVIEWER">质控审阅员（核验阅片/截图/审阅）</option>
              <option value="CLINICIAN">需求发起方（主体建档/委托单/查看）</option>
              <option value="ADMIN">管理员（全部权限）</option>
            </select>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(toggleTarget)}
        title={toggleTarget?.is_active ? "停用账号确认" : "启用账号确认"}
        description={
          toggleTarget?.is_active
            ? `确定要停用账号「${toggleTarget.username}」吗？停用后该用户已签发的登录凭证将立即失效，所有后续请求均会返回 401。`
            : `确定要重新启用账号「${toggleTarget?.username}」吗？`
        }
        confirmLabel={toggleTarget?.is_active ? "确认停用" : "确认启用"}
        danger={Boolean(toggleTarget?.is_active)}
        loading={updateMutation.isPending}
        onCancel={() => setToggleTarget(null)}
        onConfirm={() => {
          if (!toggleTarget) return;
          updateMutation.mutate({
            id: toggleTarget.id,
            is_active: !toggleTarget.is_active,
          });
        }}
      />

      <Modal
        open={Boolean(resetTarget)}
        title={`重置用户密码 · ${resetTarget?.username ?? ""}`}
        description="重置密码后将同时刷新 token_valid_after，令该账号所有旧设备会话立即失效。"
        onClose={() => setResetTarget(null)}
        maxWidthClass="max-w-md"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setResetTarget(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              loading={resetPwdMutation.isPending}
              disabled={resetPasswordVal.length < 8}
              onClick={() => {
                if (resetTarget) {
                  resetPwdMutation.mutate({ id: resetTarget.id, newPassword: resetPasswordVal });
                }
              }}
            >
              确认重置
            </Button>
          </>
        }
      >
        <label className="block space-y-1 text-xs">
          <span className="font-medium text-slate-700">新密码（至少 8 位）</span>
          <input
            type="password"
            minLength={8}
            value={resetPasswordVal}
            onChange={(e) => setResetPasswordVal(e.target.value)}
            placeholder="请输入新密码"
            className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
          />
        </label>
      </Modal>

      <ConfirmDialog
        open={Boolean(forceLogoutTarget)}
        title="强制下线确认"
        description={
          forceLogoutTarget
            ? `确定强制账号「${forceLogoutTarget.username}」在所有设备立即下线吗？该操作将吊销其全部现有登录凭证。`
            : ""
        }
        confirmLabel="确认强制下线"
        danger={true}
        loading={forceLogoutMutation.isPending}
        onCancel={() => setForceLogoutTarget(null)}
        onConfirm={() => {
          if (forceLogoutTarget) {
            forceLogoutMutation.mutate(forceLogoutTarget.id);
          }
        }}
      />
    </div>
  );
}
