import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Eye,
  Pencil,
  Plus,
  Search,
  ShieldAlert,
  Trash2,
  UserRound,
} from "lucide-react";
import {
  apiClient,
  extractErrorMessage,
  type PatientCreate,
  type PatientRead,
} from "../api/client";
import { useAuth } from "../features/auth/AuthContext";
import { useProject } from "../features/projects/ProjectContext";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { EmptyState } from "../components/ui/EmptyState";
import { Modal } from "../components/ui/Modal";

const GENDER_LABELS: Record<string, string> = { M: "男", F: "女", U: "未注明" };
const CARE_STATUS_LABELS: Record<string, string> = {
  ACTIVE: "处理中",
  COMPLETED: "已完成",
  DISCHARGED: "已归档",
};

export function PatientsPage() {
  const { user } = useAuth();
  const { projects, selectedProjectId } = useProject();
  const queryClient = useQueryClient();

  const [keyword, setKeyword] = useState("");
  const [appliedQ, setAppliedQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const [actionError, setActionError] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<PatientRead | null>(null);
  const [formProjectId, setFormProjectId] = useState("");
  const [anonCode, setAnonCode] = useState("");
  const [displayAlias, setDisplayAlias] = useState("");
  const [gender, setGender] = useState<PatientCreate["gender"]>("U");
  const [ageGroup, setAgeGroup] = useState("");
  const [careStatus, setCareStatus] = useState<PatientCreate["care_status"]>("ACTIVE");
  const [notes, setNotes] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const [detailId, setDetailId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<PatientRead | null>(null);

  const patientsQuery = useQuery({
    queryKey: ["patients", selectedProjectId || "all", statusFilter, appliedQ, page],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/patients", {
        params: {
          query: {
            project_id: selectedProjectId || undefined,
            care_status: statusFilter || undefined,
            q: appliedQ || undefined,
            page,
            size: 20,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载脱敏受试者列表失败"));
      return data;
    },
  });

  const detailQuery = useQuery({
    queryKey: ["patient-detail", detailId],
    enabled: Boolean(detailId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/patients/{patient_id}", {
        params: { path: { patient_id: detailId! } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载受试者详情失败"));
      return data;
    },
  });

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (editing) {
        const { data, error } = await apiClient.PATCH("/api/v1/patients/{patient_id}", {
          params: { path: { patient_id: editing.id } },
          body: {
            display_alias: displayAlias.trim(),
            gender,
            age_group: ageGroup.trim() || null,
            care_status: careStatus,
            notes: notes.trim() || null,
          },
        });
        if (error || !data) throw new Error(extractErrorMessage(error, "保存失败"));
        return data;
      }
      const { data, error } = await apiClient.POST("/api/v1/patients", {
        body: {
          project_id: formProjectId || undefined,
          anon_code: anonCode.trim(),
          display_alias: displayAlias.trim(),
          gender,
          age_group: ageGroup.trim() || null,
          care_status: careStatus,
          notes: notes.trim() || null,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "建档失败"));
      return data;
    },
    onSuccess: () => {
      setModalOpen(false);
      setEditing(null);
      setFormError(null);
      void queryClient.invalidateQueries({ queryKey: ["patients"] });
    },
    onError: (err) => setFormError(err instanceof Error ? err.message : "操作失败"),
  });

  const deleteMutation = useMutation({
    mutationFn: async (patientId: string) => {
      const { error } = await apiClient.DELETE("/api/v1/patients/{patient_id}", {
        params: { path: { patient_id: patientId } },
      });
      if (error) throw new Error(extractErrorMessage(error, "删除失败"));
    },
    onSuccess: () => {
      setDeleteTarget(null);
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["patients"] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "删除失败");
      setDeleteTarget(null);
    },
  });

  const openCreate = () => {
    setEditing(null);
    setFormProjectId(selectedProjectId || projects[0]?.id || "");
    setAnonCode("");
    setDisplayAlias("");
    setGender("U");
    setAgeGroup("");
    setCareStatus("ACTIVE");
    setNotes("");
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (p: PatientRead) => {
    setEditing(p);
    setFormProjectId(p.project_id);
    setAnonCode(p.anon_code);
    setDisplayAlias(p.display_alias);
    setGender((p.gender as PatientCreate["gender"]) || "U");
    setAgeGroup(p.age_group ?? "");
    setCareStatus((p.care_status as PatientCreate["care_status"]) || "ACTIVE");
    setNotes(p.notes ?? "");
    setFormError(null);
    setModalOpen(true);
  };

  const items = patientsQuery.data?.items ?? [];
  const total = patientsQuery.data?.total ?? 0;

  return (
    <div className="mx-auto max-w-[1400px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">脱敏受试者 / 病例主体</h1>
          <p className="mt-1 text-sm text-slate-500">
            统一管理匿名编号与档案状态；后端正则拦截身份证/手机号格式，姓名与住址须人工严格脱敏
          </p>
        </div>
        <Button variant="primary" size="md" onClick={openCreate}>
          <Plus className="h-4 w-4" />
          新增主体
        </Button>
      </div>

      {actionError && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}

      <Card className="overflow-hidden">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setPage(1);
            setAppliedQ(keyword.trim());
          }}
          className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"
        >
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder="搜索匿名编号或代称..."
                className="w-56 rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="">全部状态</option>
              <option value="ACTIVE">处理中</option>
              <option value="COMPLETED">已完成</option>
              <option value="DISCHARGED">已归档</option>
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
                setStatusFilter("");
                setPage(1);
              }}
            >
              重置
            </Button>
          </div>
          <span className="text-xs text-slate-400">
            共 <span className="tabular-nums font-medium text-slate-600">{total}</span> 条档案
          </span>
        </form>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">匿名编号</th>
                <th className="px-4 py-3">显示代称</th>
                <th className="px-4 py-3">所属项目</th>
                <th className="px-4 py-3">性别 / 年龄段</th>
                <th className="px-4 py-3">档案状态</th>
                <th className="px-4 py-3">关联影像 / 申请</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {patientsQuery.isLoading && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载受试者档案...
                  </td>
                </tr>
              )}
              {!patientsQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={7}>
                    <EmptyState
                      icon={<UserRound className="h-5 w-5" />}
                      title="暂无脱敏受试者档案"
                      description="点击右上角「新增主体」建立匿名档案（严禁录入真实姓名、身份证号或手机号）。"
                    />
                  </td>
                </tr>
              )}
              {items.map((p) => {
                const canEdit = user?.role === "ADMIN" || p.created_by === user?.id;
                return (
                  <tr key={p.id} className="hover:bg-slate-50/70">
                    <td className="mono px-4 py-3 font-semibold text-slate-900">{p.anon_code}</td>
                    <td className="px-4 py-3 text-slate-700">{p.display_alias}</td>
                    <td className="px-4 py-3 text-xs text-slate-500">{p.project_name ?? "—"}</td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      {GENDER_LABELS[p.gender] ?? p.gender} · {p.age_group || "未填"}
                    </td>
                    <td className="px-4 py-3">
                      <Badge
                        variant={
                          p.care_status === "COMPLETED"
                            ? "success"
                            : p.care_status === "DISCHARGED"
                            ? "neutral"
                            : "info"
                        }
                      >
                        {CARE_STATUS_LABELS[p.care_status] ?? p.care_status}
                      </Badge>
                    </td>
                    <td className="tabular-nums px-4 py-3 text-xs text-slate-600">
                      影像 {p.volume_count} · 申请 {p.record_count}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <Button variant="ghost" size="xs" onClick={() => setDetailId(p.id)}>
                          <Eye className="h-3.5 w-3.5" />
                          详情
                        </Button>
                        {canEdit && (
                          <>
                            <Button variant="ghost" size="xs" onClick={() => openEdit(p)}>
                              <Pencil className="h-3.5 w-3.5" />
                              编辑
                            </Button>
                            <Button
                              variant="ghost"
                              size="xs"
                              className="text-rose-600 hover:bg-rose-50"
                              onClick={() => setDeleteTarget(p)}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              删除
                            </Button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {total > 20 && (
          <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-xs text-slate-500">
            <span>第 {page} 页</span>
            <div className="flex gap-2">
              <Button variant="secondary" size="xs" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                上一页
              </Button>
              <Button
                variant="secondary"
                size="xs"
                disabled={page * 20 >= total}
                onClick={() => setPage((p) => p + 1)}
              >
                下一页
              </Button>
            </div>
          </div>
        )}
      </Card>

      {/* Create / Edit Modal */}
      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? "编辑脱敏受试者档案" : "新增脱敏受试者档案"}
        description="严格合规：严禁录入真实姓名、住址、18 位身份证号或 11 位手机号。"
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
          <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>请仅填写匿名编号（如 SUBJ-2026-001）与脱敏代称（如 样本-A01）。</span>
          </div>
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          {!editing && (
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              所属项目空间
              <select
                value={formProjectId}
                onChange={(e) => setFormProjectId(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.visibility === "PRIVATE" ? "[私有] " : ""}
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              脱敏匿名编号 *
              <input
                value={anonCode}
                disabled={Boolean(editing)}
                onChange={(e) => setAnonCode(e.target.value)}
                placeholder="如 PAT-2026-A01"
                className="mono w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-50 disabled:text-slate-400 focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              显示代称 *
              <input
                value={displayAlias}
                onChange={(e) => setDisplayAlias(e.target.value)}
                placeholder="如 患者-A01"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              />
            </label>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              性别
              <select
                value={gender}
                onChange={(e) => setGender(e.target.value as PatientCreate["gender"])}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              >
                <option value="U">未注明</option>
                <option value="M">男</option>
                <option value="F">女</option>
              </select>
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              年龄段
              <input
                value={ageGroup}
                onChange={(e) => setAgeGroup(e.target.value)}
                placeholder="如 40-49岁"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              档案状态
              <select
                value={careStatus}
                onChange={(e) => setCareStatus(e.target.value as PatientCreate["care_status"])}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              >
                <option value="ACTIVE">处理中</option>
                <option value="COMPLETED">已完成</option>
                <option value="DISCHARGED">已归档</option>
              </select>
            </label>
          </div>

          <label className="block space-y-1 text-xs font-medium text-slate-700">
            脱敏样本备注
            <textarea
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="可填写采集批次或脱敏备注（严禁真实姓名/住址/身份证/手机号）"
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </label>
        </div>
      </Modal>

      {/* Detail Modal */}
      <Modal
        open={Boolean(detailId)}
        onClose={() => setDetailId(null)}
        title={
          detailQuery.data
            ? `${detailQuery.data.display_alias}（${detailQuery.data.anon_code}）`
            : "受试者档案详情"
        }
        maxWidthClass="max-w-2xl"
      >
        {detailQuery.isLoading ? (
          <div className="py-8 text-center text-sm text-slate-400">加载详情中...</div>
        ) : detailQuery.data ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600 sm:grid-cols-4">
              <div>
                <div className="text-slate-400">项目</div>
                <div className="mt-0.5 font-medium text-slate-800">
                  {detailQuery.data.project_name ?? "—"}
                </div>
              </div>
              <div>
                <div className="text-slate-400">性别 / 年龄段</div>
                <div className="mt-0.5 font-medium text-slate-800">
                  {GENDER_LABELS[detailQuery.data.gender] ?? detailQuery.data.gender} ·{" "}
                  {detailQuery.data.age_group || "未填"}
                </div>
              </div>
              <div>
                <div className="text-slate-400">状态</div>
                <div className="mt-0.5 font-medium text-slate-800">
                  {CARE_STATUS_LABELS[detailQuery.data.care_status] ?? detailQuery.data.care_status}
                </div>
              </div>
              <div>
                <div className="text-slate-400">关联数量</div>
                <div className="mt-0.5 font-medium text-slate-800">
                  影像 {detailQuery.data.volumes?.length ?? 0} / 申请{" "}
                  {detailQuery.data.clinical_records?.length ?? 0}
                </div>
              </div>
            </div>
            {detailQuery.data.notes && (
              <p className="rounded-lg border border-slate-200 bg-white p-3 text-xs leading-relaxed text-slate-600">
                {detailQuery.data.notes}
              </p>
            )}
            <div>
              <h4 className="mb-2 text-xs font-semibold text-slate-700">关联重建委托单</h4>
              {(detailQuery.data.clinical_records?.length ?? 0) === 0 ? (
                <div className="text-xs text-slate-400">暂无关联申请单</div>
              ) : (
                <div className="space-y-1.5">
                  {detailQuery.data.clinical_records?.map((r) => (
                    <Link
                      key={r.id}
                      to={`/clinical-records/${r.id}`}
                      onClick={() => setDetailId(null)}
                      className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-700 no-underline hover:border-sky-300 hover:bg-sky-50/40"
                    >
                      <span>
                        <span className="mono font-semibold text-slate-900">{r.record_no}</span> ·{" "}
                        {r.anatomy_region} · {r.clinical_purpose}
                      </span>
                      <Badge variant="info">{r.status}</Badge>
                    </Link>
                  ))}
                </div>
              )}
            </div>
            <div>
              <h4 className="mb-2 text-xs font-semibold text-slate-700">关联病例影像</h4>
              {(detailQuery.data.volumes?.length ?? 0) === 0 ? (
                <div className="text-xs text-slate-400">暂无关联影像</div>
              ) : (
                <div className="space-y-1.5">
                  {detailQuery.data.volumes?.map((v) => (
                    <Link
                      key={v.id}
                      to={`/volumes/${v.id}`}
                      onClick={() => setDetailId(null)}
                      className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-700 no-underline hover:border-sky-300 hover:bg-sky-50/40"
                    >
                      <span className="mono font-semibold text-slate-900">{v.code}</span>
                      <Badge variant={v.status === "READY" ? "success" : "neutral"}>{v.status}</Badge>
                    </Link>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : null}
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="确认删除脱敏受试者档案"
        description={`将软删除主体「${deleteTarget?.display_alias ?? ""}（${deleteTarget?.anon_code ?? ""}）」。`}
        confirmLabel="确认删除"
        danger
        loading={deleteMutation.isPending}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) deleteMutation.mutate(deleteTarget.id);
        }}
      />
    </div>
  );
}
