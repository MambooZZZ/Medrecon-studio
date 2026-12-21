import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertCircle,
  Eye,
  Plus,
  Trash2,
} from "lucide-react";
import { apiClient, extractErrorMessage, type RunRead } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { useProject } from "../features/projects/ProjectContext";
import { getStatusMeta } from "../features/pipeline/types";
import { isRunTerminal, NON_TERMINAL_RUN_STATUSES } from "../features/pipeline/useRunPolling";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";

export function RunsPage() {
  const { user } = useAuth();
  const { selectedProjectId } = useProject();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const filterVolumeId = searchParams.get("volumeId") ?? "";
  const [actionError, setActionError] = useState<string | null>(null);

  const canWrite = canWriteRole(user?.role);

  const volumesQuery = useQuery({
    queryKey: ["volumes", "all-for-filter", selectedProjectId || "all"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/volumes", {
        params: {
          query: {
            project_id: selectedProjectId || undefined,
            page: 1,
            size: 100,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载病例列表失败"));
      return data;
    },
  });

  const volumeCodeMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const v of volumesQuery.data?.items ?? []) {
      map.set(v.id, v.code);
    }
    return map;
  }, [volumesQuery.data?.items]);

  const runsQuery = useQuery({
    queryKey: ["runs", selectedProjectId || "all", filterVolumeId || "all"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/runs", {
        params: {
          query: {
            ...(selectedProjectId ? { project_id: selectedProjectId } : {}),
            ...(filterVolumeId ? { volume_id: filterVolumeId } : {}),
            page: 1,
            size: 50,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载运行记录失败"));
      return data;
    },
    refetchInterval: (q) => {
      const items = q.state.data?.items ?? [];
      return items.some((r: RunRead) => NON_TERMINAL_RUN_STATUSES.has(r.status)) ? 3000 : false;
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (runId: string) => {
      const { error } = await apiClient.DELETE("/api/v1/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (error) throw new Error(extractErrorMessage(error, "删除运行记录失败"));
    },
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "删除失败");
    },
  });

  const formatElapsed = (run: RunRead): string => {
    if (!run.started_at || !run.finished_at) return "—";
    const diffMs = new Date(run.finished_at).getTime() - new Date(run.started_at).getTime();
    if (!Number.isFinite(diffMs) || diffMs < 0) return "—";
    return diffMs < 1000 ? `${diffMs} ms` : `${(diffMs / 1000).toFixed(2)} s`;
  };

  return (
    <div className="mx-auto max-w-[1380px] px-6 py-6">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">重建运行记录</h1>
          <p className="mt-1 text-sm text-slate-500">
            共 <span className="tabular-nums font-medium text-slate-700">{runsQuery.data?.total ?? 0}</span> 条任务记录，活跃任务自动刷新状态
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex items-center gap-2 text-xs text-slate-500">
            <span className="font-medium">筛选病例</span>
            <select
              value={filterVolumeId}
              onChange={(e) => {
                const next = e.target.value;
                if (next) {
                  setSearchParams({ volumeId: next });
                } else {
                  setSearchParams({});
                }
              }}
              className="mono rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800 shadow-2xs focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/15"
            >
              <option value="">全部病例</option>
              {(volumesQuery.data?.items ?? []).map((vol) => (
                <option key={vol.id} value={vol.id}>
                  {vol.code}
                </option>
              ))}
            </select>
          </label>

          {canWrite && (
            <Link to={filterVolumeId ? `/workbench?volumeId=${filterVolumeId}` : "/workbench"}>
              <Button variant="primary" size="md">
                <Plus className="h-4 w-4" />
                新建重建编排
              </Button>
            </Link>
          )}
        </div>
      </div>

      {actionError && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}
      {runsQuery.error && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{runsQuery.error.message}</span>
        </div>
      )}

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">Run ID</th>
                <th className="px-4 py-3">目标病例</th>
                <th className="px-4 py-3">状态</th>
                <th className="px-4 py-3">执行进度</th>
                <th className="px-4 py-3">耗时</th>
                <th className="px-4 py-3">创建时间</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runsQuery.isLoading && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载运行记录...
                  </td>
                </tr>
              )}
              {!runsQuery.isLoading && (runsQuery.data?.items.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={7}>
                    <EmptyState
                      icon={<Activity className="h-5 w-5" />}
                      title="暂无重建运行记录"
                      description={
                        canWrite
                          ? "请前往编排工作台选择预设模板发起三维重建任务。"
                          : "当前暂无可阅片的重建任务记录。"
                      }
                    />
                  </td>
                </tr>
              )}
              {(runsQuery.data?.items ?? []).map((run) => {
                const statusMeta = getStatusMeta(run.status);
                const pct = Math.round(Math.max(0, Math.min(1, run.progress)) * 100);
                const isRunning = NON_TERMINAL_RUN_STATUSES.has(run.status);
                const canDelete =
                  isRunTerminal(run.status) &&
                  (user?.role === "ADMIN" ||
                    (user?.role === "RESEARCHER" && run.triggered_by === user.id));

                return (
                  <tr key={run.id} className="transition-colors hover:bg-slate-50/70">
                    <td className="px-4 py-3.5">
                      <Link
                        to={`/runs/${run.id}`}
                        className="mono font-semibold text-sky-700 hover:underline"
                      >
                        {run.id.slice(0, 8)}
                      </Link>
                    </td>
                    <td className="px-4 py-3.5">
                      <Link
                        to={`/volumes/${run.volume_id}`}
                        className="mono text-xs text-slate-700 hover:text-sky-700 hover:underline"
                      >
                        {volumeCodeMap.get(run.volume_id) ?? run.volume_id.slice(0, 8)}
                      </Link>
                    </td>
                    <td className="px-4 py-3.5">
                      <Badge variant={statusMeta.badgeVariant} dot pulse={isRunning}>
                        {statusMeta.label}
                      </Badge>
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200">
                          <div
                            className={`h-full rounded-full transition-all ${
                              run.status === "FAILED"
                                ? "bg-rose-500"
                                : run.status === "SUCCEEDED"
                                ? "bg-emerald-500"
                                : "bg-sky-600"
                            }`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <span className="mono text-xs text-slate-600">{pct}%</span>
                      </div>
                    </td>
                    <td className="mono px-4 py-3.5 text-xs text-slate-600">
                      {formatElapsed(run)}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-500">
                      {new Date(run.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center justify-end gap-1.5">
                        <Link to={`/runs/${run.id}`}>
                          <Button variant="secondary" size="xs">
                            <Eye className="h-3.5 w-3.5" />
                            查看阅片
                          </Button>
                        </Link>
                        {canDelete && (
                          <Button
                            variant="danger"
                            size="xs"
                            disabled={deleteMutation.isPending}
                            onClick={() => deleteMutation.mutate(run.id)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            删除
                          </Button>
                        )}
                      </div>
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
