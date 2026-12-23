import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Eye, Layers, Plus } from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { useProject } from "../features/projects/ProjectContext";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { Modal } from "../components/ui/Modal";

export function BatchesPage() {
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);
  const { selectedProjectId } = useProject();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [batchName, setBatchName] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [selectedVolumeIds, setSelectedVolumeIds] = useState<string[]>([]);
  const [formError, setFormError] = useState<string | null>(null);

  const batchesQuery = useQuery({
    queryKey: ["batches", selectedProjectId, page],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/batches", {
        params: {
          query: {
            project_id: selectedProjectId || undefined,
            page,
            size: 20,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载批量作业失败"));
      return data;
    },
  });

  const templatesQuery = useQuery({
    queryKey: ["templates-for-batch"],
    enabled: createOpen,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/templates", {
        params: { query: { page: 1, size: 100 } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载 SOP 模板失败"));
      return data.items;
    },
  });

  const readyVolumesQuery = useQuery({
    queryKey: ["ready-volumes-for-batch", selectedProjectId],
    enabled: createOpen,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/volumes", {
        params: {
          query: {
            project_id: selectedProjectId || undefined,
            status: "READY",
            page: 1,
            size: 100,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载就绪病例失败"));
      return data.items;
    },
  });

  const createBatchMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/batches", {
        body: {
          name: batchName.trim(),
          project_id: selectedProjectId || null,
          template_id: templateId,
          volume_ids: selectedVolumeIds,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "创建批量作业失败"));
      return data;
    },
    onSuccess: (created) => {
      setCreateOpen(false);
      setBatchName("");
      setSelectedVolumeIds([]);
      setFormError(null);
      void queryClient.invalidateQueries({ queryKey: ["batches"] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      navigate(`/batches/${created.id}`);
    },
    onError: (err) => {
      setFormError(err instanceof Error ? err.message : "创建批量作业失败");
    },
  });

  const toggleVolume = (vid: string) => {
    setSelectedVolumeIds((prev) =>
      prev.includes(vid) ? prev.filter((id) => id !== vid) : [...prev, vid],
    );
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    if (!batchName.trim()) {
      setFormError("请输入批次名称");
      return;
    }
    if (!templateId) {
      setFormError("请选择一套 SOP 重建模板");
      return;
    }
    if (selectedVolumeIds.length === 0) {
      setFormError("请至少勾选 1 个已就绪（READY）病例");
      return;
    }
    createBatchMutation.mutate();
  };

  const items = batchesQuery.data?.items ?? [];
  const total = batchesQuery.data?.total ?? 0;

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">同 SOP 批量作业</h1>
          <p className="mt-1 text-sm text-slate-500">
            选定 1 套标准 SOP 模板并勾选多个已就绪（READY）病例一键批量重建，复用双队列调度与 0 ms 节点缓存
          </p>
        </div>
        {canWrite && (
          <Button
            variant="primary"
            size="md"
            onClick={() => {
              setFormError(null);
              setCreateOpen(true);
            }}
          >
            <Plus className="h-4 w-4" />
            新建批量作业
          </Button>
        )}
      </div>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">批次名称</th>
                <th className="px-4 py-3">SOP 模板</th>
                <th className="px-4 py-3">病例进度</th>
                <th className="px-4 py-3">节点缓存命中</th>
                <th className="px-4 py-3">发起人 / 时间</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {batchesQuery.isLoading && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载批量作业列表...
                  </td>
                </tr>
              )}
              {!batchesQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={6}>
                    <EmptyState
                      icon={<Layers className="h-5 w-5" />}
                      title="暂无批量重建作业"
                      description="点击右上角「新建批量作业」，勾选多个已就绪病例一键发起标准化批量重建。"
                    />
                  </td>
                </tr>
              )}
              {items.map((b) => {
                const hitRate =
                  (b.total_nodes ?? 0) > 0
                    ? Math.round(((b.cache_hit_nodes ?? 0) / (b.total_nodes ?? 1)) * 100)
                    : 0;
                return (
                  <tr key={b.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <Link
                        to={`/batches/${b.id}`}
                        className="font-semibold text-slate-900 hover:text-sky-700 hover:underline"
                      >
                        {b.name}
                      </Link>
                      <div className="text-[11px] text-slate-400">
                        {b.project_name ?? "默认共享项目"}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-700">{b.template_name ?? "—"}</td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="neutral">共 {b.total_count}</Badge>
                        <Badge variant="success">成功 {b.succeeded_count ?? 0}</Badge>
                        {(b.running_count ?? 0) > 0 && (
                          <Badge variant="info" dot pulse>
                            运行 {b.running_count}
                          </Badge>
                        )}
                        {(b.failed_count ?? 0) > 0 && (
                          <Badge variant="danger">失败 {b.failed_count}</Badge>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <span className="mono text-xs text-slate-700">
                        {b.cache_hit_nodes ?? 0}/{b.total_nodes ?? 0} ({hitRate}%)
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">
                      <div>{b.created_by_name ?? "—"}</div>
                      <div className="text-[11px] text-slate-400">
                        {new Date(b.created_at).toLocaleString()}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link to={`/batches/${b.id}`}>
                        <Button variant="secondary" size="xs">
                          <Eye className="h-3.5 w-3.5" />
                          查看详情
                        </Button>
                      </Link>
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
              <Button variant="secondary" size="xs" disabled={page * 20 >= total} onClick={() => setPage((p) => p + 1)}>
                下一页
              </Button>
            </div>
          </div>
        )}
      </Card>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="新建同 SOP 批量重建作业"
        description="为每个勾选的 READY 病例创建独立 PipelineRun，复用现有双队列调度与内容哈希缓存。"
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={handleSubmit} className="space-y-4 text-xs">
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          <label className="block space-y-1">
            <span className="font-medium text-slate-700">批次名称</span>
            <input
              required
              value={batchName}
              onChange={(e) => setBatchName(e.target.value)}
              placeholder="如 胸部骨骼基线跑批-202612"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="font-medium text-slate-700">选择 SOP 重建模板</span>
            <select
              required
              value={templateId}
              onChange={(e) => setTemplateId(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
            >
              <option value="">请选择 SOP 模板...</option>
              {(templatesQuery.data ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.template_key} v{t.version})
                </option>
              ))}
            </select>
          </label>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="font-medium text-slate-700">
                勾选已就绪（READY）病例（已选 {selectedVolumeIds.length} 项）
              </span>
              {(readyVolumesQuery.data?.length ?? 0) > 0 && (
                <button
                  type="button"
                  className="text-[11px] font-medium text-sky-600 hover:underline"
                  onClick={() =>
                    setSelectedVolumeIds(
                      selectedVolumeIds.length === (readyVolumesQuery.data?.length ?? 0)
                        ? []
                        : (readyVolumesQuery.data ?? []).map((v) => v.id),
                    )
                  }
                >
                  {selectedVolumeIds.length === (readyVolumesQuery.data?.length ?? 0)
                    ? "清空全选"
                    : "全选当前列表"}
                </button>
              )}
            </div>
            <div className="max-h-52 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50/50 p-2">
              {readyVolumesQuery.isLoading && (
                <div className="py-4 text-center text-slate-400">正在加载就绪病例...</div>
              )}
              {!readyVolumesQuery.isLoading && (readyVolumesQuery.data?.length ?? 0) === 0 && (
                <div className="py-4 text-center text-slate-400">
                  当前项目范围下暂无 READY 状态的影像病例
                </div>
              )}
              {(readyVolumesQuery.data ?? []).map((v) => (
                <label
                  key={v.id}
                  className="flex cursor-pointer items-center justify-between rounded-md bg-white px-2.5 py-2 ring-1 ring-slate-200/70 hover:bg-sky-50/40"
                >
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={selectedVolumeIds.includes(v.id)}
                      onChange={() => toggleVolume(v.id)}
                      className="h-3.5 w-3.5 rounded border-slate-300 text-sky-600"
                    />
                    <span className="mono font-semibold text-slate-900">{v.code}</span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                      {v.source_format}
                    </span>
                  </div>
                  <span className="text-[11px] text-slate-400">
                    {v.anatomy_region || "CT"}
                  </span>
                </label>
              ))}
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={createBatchMutation.isPending}>
              提交批量任务
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
