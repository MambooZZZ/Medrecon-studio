import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowLeft, CheckCircle2, Eye, RotateCcw } from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { getStatusMeta } from "../features/pipeline/types";
import { REVIEW_STATUS_META } from "../features/review/ReviewPanel";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";

export function BatchDetailPage() {
  const { batchId = "" } = useParams<{ batchId: string }>();
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);
  const queryClient = useQueryClient();

  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const batchQuery = useQuery({
    queryKey: ["batch", batchId],
    enabled: Boolean(batchId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/batches/{batch_id}", {
        params: { path: { batch_id: batchId } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载批量作业详情失败"));
      return data;
    },
    refetchInterval: (q) => ((q.state.data?.running_count ?? 0) > 0 ? 2000 : false),
  });

  const rerunFailedMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/batches/{batch_id}/rerun-failed", {
        params: { path: { batch_id: batchId } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "重跑失败病例出错"));
      return data;
    },
    onSuccess: (res) => {
      setMsg({
        kind: "ok",
        text:
          res.rerun_count > 0
            ? `已重新提交 ${res.rerun_count} 个失败病例，前序已完成节点将自动命中缓存。`
            : "当前批次中没有可重跑的失败病例。",
      });
      void queryClient.invalidateQueries({ queryKey: ["batch", batchId] });
      void queryClient.invalidateQueries({ queryKey: ["batches"] });
    },
    onError: (err) => {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : "重跑失败" });
    },
  });

  const batch = batchQuery.data;

  if (batchQuery.isLoading) {
    return (
      <div className="mx-auto max-w-[1380px] px-6 py-12 text-center text-sm text-slate-400">
        正在加载批量作业详情...
      </div>
    );
  }
  if (batchQuery.error || !batch) {
    return (
      <div className="mx-auto max-w-[1380px] space-y-4 px-6 py-10">
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{batchQuery.error?.message ?? "未找到批量作业"}</span>
        </div>
        <Link to="/batches">
          <Button variant="secondary" size="sm">
            <ArrowLeft className="h-3.5 w-3.5" />
            返回批量作业
          </Button>
        </Link>
      </div>
    );
  }

  const hitRate =
    (batch.total_nodes ?? 0) > 0
      ? Math.round(((batch.cache_hit_nodes ?? 0) / (batch.total_nodes ?? 1)) * 100)
      : 0;

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link to="/batches">
            <Button variant="ghost" size="sm">
              <ArrowLeft className="h-4 w-4" />
              返回批次列表
            </Button>
          </Link>
          <div>
            <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">{batch.name}</h1>
            <p className="mt-0.5 mb-0 text-xs text-slate-500">
              模板：{batch.template_name ?? "—"} · 项目：{batch.project_name ?? "默认共享项目"} · 发起人：{batch.created_by_name ?? "—"}
            </p>
          </div>
        </div>
        {canWrite && (batch.failed_count ?? 0) > 0 && (
          <Button
            variant="primary"
            size="sm"
            loading={rerunFailedMutation.isPending}
            onClick={() => {
              setMsg(null);
              rerunFailedMutation.mutate();
            }}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            一键重跑失败病例
          </Button>
        )}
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

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Card className="p-4">
          <div className="text-xs text-slate-500">运行总数</div>
          <div className="mono mt-1 text-2xl font-bold text-slate-900">{batch.total_count}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-500">成功收敛</div>
          <div className="mono mt-1 text-2xl font-bold text-emerald-600">{batch.succeeded_count ?? 0}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-500">运行/排队中</div>
          <div className="mono mt-1 text-2xl font-bold text-sky-600">{batch.running_count ?? 0}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-500">失败待处理</div>
          <div className="mono mt-1 text-2xl font-bold text-rose-600">{batch.failed_count ?? 0}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-500">节点缓存命中率</div>
          <div className="mono mt-1 text-2xl font-bold text-slate-900">{hitRate}%</div>
        </Card>
      </div>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">Run ID</th>
                <th className="px-4 py-3">影像病例</th>
                <th className="px-4 py-3">执行状态</th>
                <th className="px-4 py-3">质控审阅</th>
                <th className="px-4 py-3">进度 / 缓存</th>
                <th className="px-4 py-3">创建时间</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(batch.runs ?? []).map((r) => {
                const sm = getStatusMeta(r.status);
                const rm = REVIEW_STATUS_META[r.review_status ?? "NONE"] ?? REVIEW_STATUS_META.NONE;
                const pct = Math.round(Math.max(0, Math.min(1, r.progress)) * 100);
                return (
                  <tr key={r.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <Link to={`/runs/${r.id}`} className="mono font-semibold text-sky-700 hover:underline">
                        {r.id.slice(0, 8)}
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      <Link to={`/volumes/${r.volume_id}`} className="mono text-slate-800 hover:text-sky-700 hover:underline">
                        {r.volume_code ?? r.volume_id.slice(0, 8)}
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={sm.badgeVariant} dot>
                        {sm.label}
                      </Badge>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={rm.variant}>{rm.label}</Badge>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      <span className="mono">{pct}%</span>
                      <span className="ml-2 text-slate-400">
                        （缓存 {r.cache_hit_nodes ?? 0}/{r.total_nodes ?? 0}）
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">
                      {new Date(r.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link to={`/runs/${r.id}`}>
                        <Button variant="secondary" size="xs">
                          <Eye className="h-3.5 w-3.5" />
                          查看阅片
                        </Button>
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
