import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, extractErrorMessage, type RunRead } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { getStatusMeta } from "../features/pipeline/types";
import { isRunTerminal, NON_TERMINAL_RUN_STATUSES } from "../features/pipeline/useRunPolling";

export function RunsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const filterVolumeId = searchParams.get("volumeId") ?? "";
  const [actionError, setActionError] = useState<string | null>(null);

  const canWrite = canWriteRole(user?.role);

  const volumesQuery = useQuery({
    queryKey: ["volumes", "all-for-filter"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/volumes", {
        params: { query: { page: 1, size: 100 } },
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
    queryKey: ["runs", filterVolumeId || "all"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/runs", {
        params: {
          query: {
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
    <div className="page">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 12,
          marginBottom: 16,
        }}
      >
        <div>
          <h2 style={{ margin: "0 0 4px" }}>重建运行记录</h2>
          <span style={{ fontSize: 13, color: "var(--muted)" }}>
            共 {runsQuery.data?.total ?? 0} 条记录（活跃任务自动刷新）
          </span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <label className="toolbar-field">
            <span>筛选病例</span>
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
              <button type="button" className="primary">
                + 新建重建编排
              </button>
            </Link>
          )}
        </div>
      </div>

      {actionError && <div className="error-banner">{actionError}</div>}
      {runsQuery.error && <div className="error-banner">{runsQuery.error.message}</div>}

      <div className="card" style={{ padding: 0, overflow: "hidden" }}>
        <table>
          <thead>
            <tr>
              <th>Run ID</th>
              <th>目标病例</th>
              <th>状态</th>
              <th>进度</th>
              <th>耗时</th>
              <th>创建时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {runsQuery.isLoading && (
              <tr>
                <td colSpan={7} style={{ color: "var(--muted)" }}>
                  正在加载运行记录...
                </td>
              </tr>
            )}
            {!runsQuery.isLoading && (runsQuery.data?.items.length ?? 0) === 0 && (
              <tr>
                <td colSpan={7} style={{ color: "var(--muted)" }}>
                  暂无重建运行记录{canWrite ? "，请前往编排工作台发起运行。" : "。"}
                </td>
              </tr>
            )}
            {(runsQuery.data?.items ?? []).map((run) => {
              const statusMeta = getStatusMeta(run.status);
              const pct = Math.round(Math.max(0, Math.min(1, run.progress)) * 100);
              const canDelete =
                isRunTerminal(run.status) &&
                (user?.role === "ADMIN" ||
                  (user?.role === "RESEARCHER" && run.triggered_by === user.id));
              return (
                <tr key={run.id}>
                  <td className="mono">
                    <Link to={`/runs/${run.id}`}>{run.id.slice(0, 8)}</Link>
                  </td>
                  <td className="mono">
                    <Link to={`/volumes/${run.volume_id}`}>
                      {volumeCodeMap.get(run.volume_id) ?? run.volume_id.slice(0, 8)}
                    </Link>
                  </td>
                  <td>
                    <span className={`badge ${statusMeta.badgeClass}`}>{statusMeta.label}</span>
                  </td>
                  <td className="mono">{pct}%</td>
                  <td className="mono">{formatElapsed(run)}</td>
                  <td style={{ fontSize: 12, color: "var(--muted)" }}>
                    {new Date(run.created_at).toLocaleString()}
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: 8 }}>
                      <Link to={`/runs/${run.id}`}>
                        <button type="button">查看阅片</button>
                      </Link>
                      {canDelete && (
                        <button
                          type="button"
                          className="danger"
                          disabled={deleteMutation.isPending}
                          onClick={() => deleteMutation.mutate(run.id)}
                        >
                          删除
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
