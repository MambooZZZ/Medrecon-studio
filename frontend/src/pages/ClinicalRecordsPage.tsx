import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  ClipboardList,
  Eye,
  Plus,
  Search,
} from "lucide-react";
import {
  apiClient,
  extractErrorMessage,
  type ClinicalRecordCreate,
} from "../api/client";
import { useProject } from "../features/projects/ProjectContext";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { Modal } from "../components/ui/Modal";

export const RECORD_STATUS_LABELS: Record<string, string> = {
  REQUESTED: "待接单",
  IMAGING_READY: "影像就绪",
  RECONSTRUCTING: "重建中",
  IN_REVIEW: "待审阅",
  APPROVED: "已签收定稿",
  DELIVERED: "已交付",
  CLOSED: "已关闭",
};

export function ClinicalRecordsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { projects, selectedProjectId } = useProject();

  const [keyword, setKeyword] = useState("");
  const [appliedQ, setAppliedQ] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [page, setPage] = useState(1);

  const [createOpen, setCreateOpen] = useState(false);
  const [formProjectId, setFormProjectId] = useState("");
  const [formPatientId, setFormPatientId] = useState("");
  const [formCategoryId, setFormCategoryId] = useState("");
  const [formVolumeId, setFormVolumeId] = useState("");
  const [anatomyRegion, setAnatomyRegion] = useState("");
  const [clinicalPurpose, setClinicalPurpose] = useState("术前规划");
  const [priority, setPriority] = useState<ClinicalRecordCreate["priority"]>("NORMAL");
  const [findings, setFindings] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const categoriesQuery = useQuery({
    queryKey: ["clinical-categories", "active"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/clinical-categories");
      if (error || !data) throw new Error(extractErrorMessage(error, "加载分类字典失败"));
      return data;
    },
  });

  const recordsQuery = useQuery({
    queryKey: [
      "clinical-records",
      selectedProjectId || "all",
      categoryFilter,
      statusFilter,
      priorityFilter,
      appliedQ,
      page,
    ],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/clinical-records", {
        params: {
          query: {
            project_id: selectedProjectId || undefined,
            category_id: categoryFilter || undefined,
            status: statusFilter || undefined,
            priority: priorityFilter || undefined,
            q: appliedQ || undefined,
            page,
            size: 20,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载申请单列表失败"));
      return data;
    },
  });

  const patientsForFormQuery = useQuery({
    queryKey: ["patients-form", formProjectId],
    enabled: createOpen && Boolean(formProjectId),
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/patients", {
        params: { query: { project_id: formProjectId, page: 1, size: 100 } },
      });
      return data?.items ?? [];
    },
  });

  const volumesForFormQuery = useQuery({
    queryKey: ["volumes-form", formProjectId],
    enabled: createOpen && Boolean(formProjectId),
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/volumes", {
        params: { query: { project_id: formProjectId, page: 1, size: 100 } },
      });
      return data?.items ?? [];
    },
  });

  const createMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/clinical-records", {
        body: {
          project_id: formProjectId || undefined,
          patient_id: formPatientId || null,
          category_id: formCategoryId || null,
          volume_id: formVolumeId || null,
          anatomy_region: anatomyRegion.trim(),
          clinical_purpose: clinicalPurpose.trim(),
          priority,
          findings_markdown: findings.trim() || null,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "发起申请单失败"));
      return data;
    },
    onSuccess: (created) => {
      setCreateOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["clinical-records"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
      navigate(`/clinical-records/${created.id}`);
    },
    onError: (err) => setFormError(err instanceof Error ? err.message : "发起失败"),
  });

  const openCreate = () => {
    const defaultCat = categoriesQuery.data?.[0];
    setFormProjectId(selectedProjectId || projects[0]?.id || "");
    setFormPatientId("");
    setFormCategoryId(defaultCat?.id ?? "");
    setFormVolumeId("");
    setAnatomyRegion(defaultCat?.anatomy_region ?? "胸部骨骼");
    setClinicalPurpose("科研重建与基准验证");
    setPriority("NORMAL");
    setFindings("");
    setFormError(null);
    setCreateOpen(true);
  };

  const items = recordsQuery.data?.items ?? [];
  const total = recordsQuery.data?.total ?? 0;

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">重建委托单与交付记录</h1>
          <p className="mt-1 text-sm text-slate-500">
            发起三维重建委托、绑定脱敏受试者与影像，进入质控核验台完成参数预检与报告归档
          </p>
        </div>
        <Button variant="primary" size="md" onClick={openCreate}>
          <Plus className="h-4 w-4" />
          发起委托单
        </Button>
      </div>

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
                placeholder="搜索单号/部位/目的..."
                className="w-52 rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>

            <select
              value={categoryFilter}
              onChange={(e) => {
                setCategoryFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="">全部分类</option>
              {(categoriesQuery.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>

            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="">全部状态</option>
              {Object.entries(RECORD_STATUS_LABELS).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>

            <select
              value={priorityFilter}
              onChange={(e) => {
                setPriorityFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="">全部优先级</option>
              <option value="URGENT">加急</option>
              <option value="NORMAL">常规</option>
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
                setCategoryFilter("");
                setStatusFilter("");
                setPriorityFilter("");
                setPage(1);
              }}
            >
              重置
            </Button>
          </div>
          <span className="text-xs text-slate-400">
            共 <span className="tabular-nums font-medium text-slate-600">{total}</span> 条申请单
          </span>
        </form>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">委托单号</th>
                <th className="px-4 py-3">优先级</th>
                <th className="px-4 py-3">分类 / 部位</th>
                <th className="px-4 py-3">重建用途</th>
                <th className="px-4 py-3">脱敏受试者 / 影像</th>
                <th className="px-4 py-3">状态</th>
                <th className="px-4 py-3">申请人</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {recordsQuery.isLoading && (
                <tr>
                  <td colSpan={8} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载申请单...
                  </td>
                </tr>
              )}
              {!recordsQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={8}>
                    <EmptyState
                      icon={<ClipboardList className="h-5 w-5" />}
                      title="暂无重建委托单"
                      description="点击右上角「发起委托单」创建第一份三维重建任务委托。"
                    />
                  </td>
                </tr>
              )}
              {items.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50/70">
                  <td className="mono px-4 py-3 font-semibold text-sky-700">
                    <Link to={`/clinical-records/${r.id}`} className="no-underline hover:underline">
                      {r.record_no}
                    </Link>
                  </td>
                  <td className="px-4 py-3">
                    {r.sla_overdue ? (
                      <Badge variant="danger">
                        <AlertTriangle className="h-3 w-3" />
                        SLA 超时
                      </Badge>
                    ) : r.priority === "URGENT" ? (
                      <Badge variant="warning">加急</Badge>
                    ) : (
                      <Badge variant="neutral">常规</Badge>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <div className="font-medium text-slate-800">{r.anatomy_region}</div>
                    <div className="text-[11px] text-slate-400">{r.category_name ?? "未分类"}</div>
                  </td>
                  <td className="px-4 py-3 text-slate-600">{r.clinical_purpose}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    <div>{r.patient_alias ? `${r.patient_alias} (${r.patient_anon_code})` : "未绑定受试者"}</div>
                    <div className="mono text-[11px] text-slate-400">
                      {r.volume_code ?? "未绑定影像"}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <Badge
                      variant={
                        r.status === "APPROVED" || r.status === "DELIVERED"
                          ? "success"
                          : r.status === "IMAGING_READY" || r.status === "RECONSTRUCTING"
                          ? "info"
                          : "neutral"
                      }
                    >
                      {RECORD_STATUS_LABELS[r.status] ?? r.status}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">{r.requester_name ?? "—"}</td>
                  <td className="px-4 py-3 text-right">
                    <Link to={`/clinical-records/${r.id}`}>
                      <Button variant="secondary" size="xs">
                        <Eye className="h-3.5 w-3.5" />
                        质控核验
                      </Button>
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Create Request Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="发起三维重建委托单"
        description="提交后可在质控核验台绑定影像病例/主 Run 并执行离线质控预检。"
        maxWidthClass="max-w-xl"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              loading={createMutation.isPending}
              onClick={() => {
                setFormError(null);
                createMutation.mutate();
              }}
            >
              提交申请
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
              所属项目空间
              <select
                value={formProjectId}
                onChange={(e) => {
                  setFormProjectId(e.target.value);
                  setFormPatientId("");
                  setFormVolumeId("");
                }}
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

            <label className="block space-y-1 text-xs font-medium text-slate-700">
              部位分类
              <select
                value={formCategoryId}
                onChange={(e) => {
                  const id = e.target.value;
                  setFormCategoryId(id);
                  const found = categoriesQuery.data?.find((c) => c.id === id);
                  if (found) setAnatomyRegion(found.anatomy_region);
                }}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              >
                <option value="">暂不指定</option>
                {(categoriesQuery.data ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              关联脱敏受试者（可选）
              <select
                value={formPatientId}
                onChange={(e) => setFormPatientId(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              >
                <option value="">暂不绑定</option>
                {(patientsForFormQuery.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.display_alias} ({p.anon_code})
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1 text-xs font-medium text-slate-700">
              关联已有影像（可选）
              <select
                value={formVolumeId}
                onChange={(e) => setFormVolumeId(e.target.value)}
                className="mono w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              >
                <option value="">暂不绑定</option>
                {(volumesForFormQuery.data ?? []).map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.code} ({v.status})
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              解剖部位 *
              <input
                value={anatomyRegion}
                onChange={(e) => setAnatomyRegion(e.target.value)}
                placeholder="如 胸部骨骼"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              重建用途 *
              <input
                value={clinicalPurpose}
                onChange={(e) => setClinicalPurpose(e.target.value)}
                placeholder="科研基准/3D打印/教学/术前参考"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs font-medium text-slate-700">
              优先级
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as ClinicalRecordCreate["priority"])}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
              >
                <option value="NORMAL">常规</option>
                <option value="URGENT">加急（4h SLA 预警）</option>
              </select>
            </label>
          </div>

          <label className="block space-y-1 text-xs font-medium text-slate-700">
            关注区域与初步说明（严禁明文 PHI）
            <textarea
              rows={3}
              value={findings}
              onChange={(e) => setFindings(e.target.value)}
              placeholder="描述目标区域、3D 打印或定量对比要求、伪影注意点..."
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </label>
        </div>
      </Modal>
    </div>
  );
}
