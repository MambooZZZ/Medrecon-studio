import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  FolderKanban,
  Globe,
  Lock,
  Pencil,
  Plus,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import {
  apiClient,
  extractErrorMessage,
  type ProjectCreate,
  type ProjectRead,
} from "../api/client";
import { useProject } from "../features/projects/ProjectContext";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { Modal } from "../components/ui/Modal";
import { ROLE_LABELS } from "../components/layout/SidebarLayout";

export function AdminProjectsPage() {
  const queryClient = useQueryClient();
  const { refreshProjects } = useProject();

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ProjectRead | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [description, setDescription] = useState("");
  const [visibility, setVisibility] = useState<ProjectCreate["visibility"]>("SHARED");
  const [formError, setFormError] = useState<string | null>(null);

  const [memberProject, setMemberProject] = useState<ProjectRead | null>(null);
  const [addUserId, setAddUserId] = useState("");
  const [memberError, setMemberError] = useState<string | null>(null);

  const projectsQuery = useQuery({
    queryKey: ["admin-projects"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/projects");
      if (error || !data) throw new Error(extractErrorMessage(error, "加载项目列表失败"));
      return data;
    },
  });

  const membersQuery = useQuery({
    queryKey: ["project-members", memberProject?.id],
    enabled: Boolean(memberProject),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/projects/{project_id}/members", {
        params: { path: { project_id: memberProject!.id } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载白名单失败"));
      return data;
    },
  });

  const allUsersQuery = useQuery({
    queryKey: ["admin-users-for-whitelist"],
    enabled: Boolean(memberProject),
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/users", {
        params: { query: { page: 1, size: 100 } },
      });
      return data?.items ?? [];
    },
  });

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (editing) {
        const { data, error } = await apiClient.PATCH("/api/v1/projects/{project_id}", {
          params: { path: { project_id: editing.id } },
          body: {
            name: name.trim(),
            department: department.trim() || null,
            description: description.trim() || null,
            visibility,
          },
        });
        if (error || !data) throw new Error(extractErrorMessage(error, "更新项目失败"));
        return data;
      }
      const { data, error } = await apiClient.POST("/api/v1/projects", {
        body: {
          code: code.trim(),
          name: name.trim(),
          department: department.trim() || null,
          description: description.trim() || null,
          visibility,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "创建项目失败"));
      return data;
    },
    onSuccess: () => {
      setModalOpen(false);
      setEditing(null);
      setFormError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-projects"] });
      refreshProjects();
    },
    onError: (err) => setFormError(err instanceof Error ? err.message : "操作失败"),
  });

  const addMemberMutation = useMutation({
    mutationFn: async () => {
      if (!memberProject || !addUserId) return;
      const { error } = await apiClient.POST("/api/v1/projects/{project_id}/members", {
        params: { path: { project_id: memberProject.id } },
        body: { user_ids: [addUserId] },
      });
      if (error) throw new Error(extractErrorMessage(error, "添加成员失败"));
    },
    onSuccess: () => {
      setAddUserId("");
      setMemberError(null);
      void queryClient.invalidateQueries({ queryKey: ["project-members", memberProject?.id] });
      void queryClient.invalidateQueries({ queryKey: ["admin-projects"] });
    },
    onError: (err) => setMemberError(err instanceof Error ? err.message : "添加失败"),
  });

  const removeMemberMutation = useMutation({
    mutationFn: async (userId: string) => {
      if (!memberProject) return;
      const { error } = await apiClient.DELETE(
        "/api/v1/projects/{project_id}/members/{user_id}",
        { params: { path: { project_id: memberProject.id, user_id: userId } } },
      );
      if (error) throw new Error(extractErrorMessage(error, "移除成员失败"));
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["project-members", memberProject?.id] });
      void queryClient.invalidateQueries({ queryKey: ["admin-projects"] });
    },
    onError: (err) => setMemberError(err instanceof Error ? err.message : "移除失败"),
  });

  const openCreate = () => {
    setEditing(null);
    setCode("");
    setName("");
    setDepartment("");
    setDescription("");
    setVisibility("SHARED");
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (p: ProjectRead) => {
    setEditing(p);
    setCode(p.code);
    setName(p.name);
    setDepartment(p.department ?? "");
    setDescription(p.description ?? "");
    setVisibility((p.visibility as ProjectCreate["visibility"]) || "SHARED");
    setFormError(null);
    setModalOpen(true);
  };

  const items = projectsQuery.data ?? [];
  const memberIds = new Set((membersQuery.data ?? []).map((m) => m.user_id));
  const candidateUsers = (allUsersQuery.data ?? []).filter((u) => !memberIds.has(u.id));

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">科室项目与白名单</h1>
          <p className="mt-1 text-sm text-slate-500">
            管理 SHARED 全员共享空间与 PRIVATE 私有白名单课题（非白名单成员直连返回 403 并记审计）
          </p>
        </div>
        <Button variant="primary" size="md" onClick={openCreate}>
          <Plus className="h-4 w-4" />
          新建项目
        </Button>
      </div>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">项目编码</th>
                <th className="px-4 py-3">项目名称</th>
                <th className="px-4 py-3">所属科室</th>
                <th className="px-4 py-3">可见性模式</th>
                <th className="px-4 py-3">白名单成员</th>
                <th className="px-4 py-3">病例数</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {projectsQuery.isLoading && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载项目列表...
                  </td>
                </tr>
              )}
              {!projectsQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={7}>
                    <EmptyState
                      icon={<FolderKanban className="h-5 w-5" />}
                      title="暂无项目"
                      description="点击右上角「新建项目」创建科室或专病项目。"
                    />
                  </td>
                </tr>
              )}
              {items.map((p) => (
                <tr key={p.id} className="hover:bg-slate-50/70">
                  <td className="mono px-4 py-3 font-semibold text-slate-900">{p.code}</td>
                  <td className="px-4 py-3 font-medium text-slate-800">{p.name}</td>
                  <td className="px-4 py-3 text-xs text-slate-500">{p.department || "—"}</td>
                  <td className="px-4 py-3">
                    {p.visibility === "PRIVATE" ? (
                      <Badge variant="warning">
                        <Lock className="h-3 w-3" />
                        私有白名单
                      </Badge>
                    ) : (
                      <Badge variant="success">
                        <Globe className="h-3 w-3" />
                        全员共享
                      </Badge>
                    )}
                  </td>
                  <td className="tabular-nums px-4 py-3 text-xs text-slate-600">
                    {p.visibility === "PRIVATE" ? `${p.member_count ?? 0} 人` : "全员"}
                  </td>
                  <td className="tabular-nums px-4 py-3 text-xs text-slate-600">
                    {p.volume_count ?? 0}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <Button
                        variant="secondary"
                        size="xs"
                        onClick={() => {
                          setMemberError(null);
                          setMemberProject(p);
                        }}
                      >
                        <Users className="h-3.5 w-3.5" />
                        成员白名单
                      </Button>
                      <Button variant="ghost" size="xs" onClick={() => openEdit(p)}>
                        <Pencil className="h-3.5 w-3.5" />
                        编辑
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Create / Edit Modal */}
      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? "编辑科室/专病项目" : "新建科室/专病项目"}
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => setModalOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              loading={saveMutation.isPending}
              onClick={() => {
                setFormError(null);
                saveMutation.mutate();
              }}
            >
              保存
            </Button>
          </div>
        }
      >
        <div className="space-y-4">
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span>{formError}</span>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              项目编码 *
              <input
                value={code}
                disabled={Boolean(editing)}
                onChange={(e) => setCode(e.target.value)}
                placeholder="如 cardio_priv"
                className="mono w-full rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-50 focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              可见性模式
              <select
                value={visibility}
                disabled={editing?.code === "default"}
                onChange={(e) => setVisibility(e.target.value as ProjectCreate["visibility"])}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm disabled:bg-slate-50 focus:border-sky-500 focus:outline-none"
              >
                <option value="SHARED">SHARED（全员共享）</option>
                <option value="PRIVATE">PRIVATE（白名单隔离）</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              项目名称 *
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 胸外重点课题组"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              所属科室
              <input
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
                placeholder="如 胸外科"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </label>
          </div>
          <label className="block space-y-1 text-xs font-medium text-slate-700">
            项目说明
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
          </label>
        </div>
      </Modal>

      {/* Whitelist Members Modal */}
      <Modal
        open={Boolean(memberProject)}
        onClose={() => setMemberProject(null)}
        title={`白名单成员管理 · ${memberProject?.name ?? ""}`}
        description={
          memberProject?.visibility === "PRIVATE"
            ? "仅下列白名单成员及管理员可访问该私有项目内的全部患者、申请单与影像。"
            : "该项目当前为 SHARED 全员共享模式；预先配置的成员将在切换为 PRIVATE 后生效。"
        }
        maxWidthClass="max-w-lg"
      >
        <div className="space-y-4">
          {memberError && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span>{memberError}</span>
            </div>
          )}

          <div className="flex gap-2">
            <select
              value={addUserId}
              onChange={(e) => setAddUserId(e.target.value)}
              className="flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
            >
              <option value="">选择要加入白名单的账号...</option>
              {candidateUsers.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name || u.username} ({u.username}) · {ROLE_LABELS[u.role] ?? u.role}
                </option>
              ))}
            </select>
            <Button
              variant="primary"
              size="sm"
              disabled={!addUserId}
              loading={addMemberMutation.isPending}
              onClick={() => addMemberMutation.mutate()}
            >
              <UserPlus className="h-3.5 w-3.5" />
              添加
            </Button>
          </div>

          <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
            {(membersQuery.data ?? []).length === 0 ? (
              <div className="px-4 py-6 text-center text-xs text-slate-400">暂无白名单成员</div>
            ) : (
              (membersQuery.data ?? []).map((m) => (
                <div key={m.user_id} className="flex items-center justify-between px-3 py-2.5 text-xs">
                  <div>
                    <span className="font-semibold text-slate-800">
                      {m.display_name || m.username}
                    </span>
                    <span className="mono ml-1.5 text-slate-400">({m.username})</span>
                    <Badge variant="info" className="ml-2">
                      {ROLE_LABELS[m.role] ?? m.role}
                    </Badge>
                  </div>
                  <Button
                    variant="ghost"
                    size="xs"
                    className="text-rose-600 hover:bg-rose-50"
                    onClick={() => removeMemberMutation.mutate(m.user_id)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    移除
                  </Button>
                </div>
              ))
            )}
          </div>
        </div>
      </Modal>
    </div>
  );
}
