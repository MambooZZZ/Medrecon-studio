import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, RotateCcw, Trash2 } from "lucide-react";
import { apiClient, extractErrorMessage, type RecycleBinItemRead } from "../api/client";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { EmptyState } from "../components/ui/EmptyState";

const TYPE_LABELS: Record<string, string> = {
  volume: "影像病例",
  patient: "脱敏受试者",
  clinical_record: "重建委托单",
  run: "运行记录",
};

export function RecycleBinPage() {
  const queryClient = useQueryClient();
  const [typeFilter, setTypeFilter] = useState<"" | "volume" | "patient" | "clinical_record" | "run">("");
  const [restoreTarget, setRestoreTarget] = useState<RecycleBinItemRead | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const recycleQuery = useQuery({
    queryKey: ["recycle-bin", typeFilter],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/recycle-bin", {
        params: {
          query: {
            resource_type: typeFilter || undefined,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载回收站失败"));
      return data;
    },
  });

  const restoreMutation = useMutation({
    mutationFn: async (item: RecycleBinItemRead) => {
      const { data, error } = await apiClient.POST(
        "/api/v1/recycle-bin/{resource_type}/{resource_id}/restore",
        {
          params: {
            path: {
              resource_type: item.resource_type,
              resource_id: item.id,
            },
          },
        },
      );
      if (error || !data) throw new Error(extractErrorMessage(error, "恢复失败"));
      return data;
    },
    onSuccess: (res) => {
      setRestoreTarget(null);
      setMsg({ kind: "ok", text: res.message });
      void queryClient.invalidateQueries({ queryKey: ["recycle-bin"] });
      void queryClient.invalidateQueries({ queryKey: ["volumes"] });
      void queryClient.invalidateQueries({ queryKey: ["patients"] });
      void queryClient.invalidateQueries({ queryKey: ["clinical-records"] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
    },
    onError: (err) => {
      setRestoreTarget(null);
      setMsg({ kind: "err", text: err instanceof Error ? err.message : "恢复失败" });
    },
  });

  const items = recycleQuery.data?.items ?? [];

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div>
        <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">回收站与误删恢复</h1>
        <p className="mt-1 text-sm text-slate-500">
          统一查看已软删除的影像病例、脱敏受试者、重建委托单与运行记录（技师仅见本人创建项，恢复前自动校验唯一编码冲突）
        </p>
      </div>

      {msg && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-4 py-2.5 text-xs ${
            msg.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : "border-rose-200 bg-rose-50 text-rose-700"
          }`}
        >
          {msg.kind === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{msg.text}</span>
        </div>
      )}

      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="筛选资源类型"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value as typeof typeFilter)}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700"
            >
              <option value="">全部资源类型</option>
              <option value="volume">影像病例</option>
              <option value="patient">脱敏受试者</option>
              <option value="clinical_record">重建委托单</option>
              <option value="run">运行记录</option>
            </select>
            {typeFilter && (
              <Button variant="ghost" size="xs" onClick={() => setTypeFilter("")}>
                重置
              </Button>
            )}
          </div>
          <span className="text-xs text-slate-400">
            共 <span className="tabular-nums font-medium text-slate-600">{items.length}</span> 条已软删除记录
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">资源类型</th>
                <th className="px-4 py-3">标识 / 摘要</th>
                <th className="px-4 py-3">所属项目</th>
                <th className="px-4 py-3">创建/发起人</th>
                <th className="px-4 py-3">删除时间</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {recycleQuery.isLoading && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载回收站...
                  </td>
                </tr>
              )}
              {!recycleQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={6}>
                    <EmptyState
                      icon={<Trash2 className="h-5 w-5" />}
                      title="回收站为空"
                      description="当前没有待恢复的软删除数据。"
                    />
                  </td>
                </tr>
              )}
              {items.map((item) => (
                <tr key={`${item.resource_type}-${item.id}`} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3">
                    <Badge variant="neutral">{TYPE_LABELS[item.resource_type] ?? item.resource_type}</Badge>
                  </td>
                  <td className="px-4 py-3">
                    <div className="mono font-semibold text-slate-900">{item.label}</div>
                    {item.subtitle && <div className="text-[11px] text-slate-500">{item.subtitle}</div>}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">{item.project_name ?? "—"}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">{item.owner_name ?? "—"}</td>
                  <td className="px-4 py-3 text-xs text-slate-500">
                    {new Date(item.deleted_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Button
                      variant="secondary"
                      size="xs"
                      onClick={() => {
                        setMsg(null);
                        setRestoreTarget(item);
                      }}
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      恢复
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <ConfirmDialog
        open={Boolean(restoreTarget)}
        onCancel={() => setRestoreTarget(null)}
        onConfirm={() => {
          if (restoreTarget) restoreMutation.mutate(restoreTarget);
        }}
        loading={restoreMutation.isPending}
        title="确认从回收站恢复"
        description={
          restoreTarget
            ? `确定将「${TYPE_LABELS[restoreTarget.resource_type] ?? restoreTarget.resource_type} · ${restoreTarget.label}」恢复至正常列表吗？`
            : ""
        }
        confirmLabel="确认恢复"
      />
    </div>
  );
}
