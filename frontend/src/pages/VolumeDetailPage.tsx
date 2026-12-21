import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  Eye,
  Loader2,
  Workflow,
} from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { getStatusMeta } from "../features/pipeline/types";
import { NiiVuePreview } from "../features/viewer/NiiVuePreview";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";

export function VolumeDetailPage() {
  const { volumeId = "" } = useParams<{ volumeId: string }>();
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);

  const { data: volume, isLoading, error } = useQuery({
    queryKey: ["volume", volumeId],
    enabled: Boolean(volumeId),
    queryFn: async () => {
      const { data, error: apiErr } = await apiClient.GET("/api/v1/volumes/{volume_id}", {
        params: { path: { volume_id: volumeId } },
      });
      if (apiErr || !data) {
        throw new Error(extractErrorMessage(apiErr, "加载病例详情失败"));
      }
      return data;
    },
    refetchInterval: (query) => {
      return query.state.data?.status === "INGESTING" ? 2000 : false;
    },
  });

  const runsQuery = useQuery({
    queryKey: ["runs", volumeId],
    enabled: Boolean(volumeId),
    queryFn: async () => {
      const { data, error: apiErr } = await apiClient.GET("/api/v1/runs", {
        params: { query: { volume_id: volumeId, page: 1, size: 20 } },
      });
      if (apiErr || !data) {
        throw new Error(extractErrorMessage(apiErr, "加载关联运行记录失败"));
      }
      return data;
    },
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-20 text-sm text-slate-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin text-sky-600" />
        正在加载病例详情...
      </div>
    );
  }

  if (error || !volume) {
    return (
      <div className="mx-auto max-w-4xl px-6 py-10">
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error?.message ?? "未找到病例"}</span>
        </div>
        <Link to="/volumes">
          <Button variant="secondary" size="sm">
            <ArrowLeft className="h-3.5 w-3.5" />
            返回病例列表
          </Button>
        </Link>
      </div>
    );
  }

  const meta = volume.spatial_meta as
    | {
        shape?: number[];
        spacing_mm?: number[];
        orientation_codes?: string;
        hu_min?: number;
        hu_max?: number;
        hu_valid?: boolean;
      }
    | null
    | undefined;

  return (
    <div className="mx-auto max-w-[1380px] space-y-4 px-6 py-5">
      {/* Summary Header Card */}
      <Card className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <Link to="/volumes">
              <Button variant="ghost" size="sm" className="text-slate-500">
                <ArrowLeft className="h-3.5 w-3.5" />
                返回列表
              </Button>
            </Link>
            <div className="h-5 w-px bg-slate-200" />
            <h1 className="mono m-0 text-lg font-bold text-slate-900">{volume.code}</h1>
            <Badge
              variant={
                volume.status === "READY"
                  ? "success"
                  : volume.status === "INGESTING"
                  ? "info"
                  : "danger"
              }
              dot
              pulse={volume.status === "INGESTING"}
            >
              {volume.status}
            </Badge>
            <span className="mono rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              {volume.source_format}
            </span>
          </div>

          {canWrite && volume.status === "READY" && (
            <Link to={`/workbench?volumeId=${volume.id}`}>
              <Button variant="primary" size="md">
                <Workflow className="h-4 w-4" />
                进入编排重建
              </Button>
            </Link>
          )}
        </div>

        {meta && (
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
            <span className="mono rounded-md bg-slate-50 px-2.5 py-1 text-xs text-slate-600 ring-1 ring-inset ring-slate-200/80">
              方向：{meta.orientation_codes ?? "RAS"}
            </span>
            <span className="mono rounded-md bg-slate-50 px-2.5 py-1 text-xs text-slate-600 ring-1 ring-inset ring-slate-200/80">
              体素尺寸：{meta.shape?.join("×") ?? "—"}
            </span>
            <span className="mono rounded-md bg-slate-50 px-2.5 py-1 text-xs text-slate-600 ring-1 ring-inset ring-slate-200/80">
              物理间距：{meta.spacing_mm?.join(", ") ?? "—"} mm
            </span>
            <span className="mono rounded-md bg-slate-50 px-2.5 py-1 text-xs text-slate-600 ring-1 ring-inset ring-slate-200/80">
              HU 范围：[{meta.hu_min ?? "—"}, {meta.hu_max ?? "—"}]
            </span>
          </div>
        )}
      </Card>

      {volume.status === "FAILED" && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>入库失败：{volume.error_message ?? "未知错误"}</span>
        </div>
      )}

      {meta && meta.hu_valid === false && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <span>
            <strong>HU 刻度警告：</strong>检测到最小体素值高于 -500 HU，当前影像可能为归一化灰阶而非真实 CT HU 值，后续阈值分割预设可能失效。
          </span>
        </div>
      )}

      {volume.status === "INGESTING" && (
        <Card className="flex items-center gap-3 p-6 text-sm text-slate-600">
          <Loader2 className="h-4 w-4 animate-spin text-sky-600" />
          正在后台异步转换为 RAS+ 标准体数据并生成按轴降采样预览，页面每 2 秒自动刷新状态...
        </Card>
      )}

      {/* Dark diagnostic NiiVue viewport */}
      {volume.status === "READY" && volume.raw_artifact_id && (
        <NiiVuePreview rawArtifactId={volume.raw_artifact_id} />
      )}

      {/* Associated Runs Table */}
      <Card className="overflow-hidden">
        <CardHeader>
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-sky-600" />
            <CardTitle>历史重建运行记录</CardTitle>
            <span className="tabular-nums rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              {runsQuery.data?.total ?? 0}
            </span>
          </div>
          {canWrite && volume.status === "READY" && (
            <Link to={`/workbench?volumeId=${volume.id}`}>
              <Button variant="secondary" size="xs">
                <Workflow className="h-3.5 w-3.5" />
                新建重建
              </Button>
            </Link>
          )}
        </CardHeader>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-2.5">Run ID</th>
                <th className="px-4 py-2.5">状态</th>
                <th className="px-4 py-2.5">进度</th>
                <th className="px-4 py-2.5">创建时间</th>
                <th className="px-4 py-2.5 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runsQuery.isLoading && (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-sm text-slate-400">
                    正在加载运行记录...
                  </td>
                </tr>
              )}
              {!runsQuery.isLoading && (runsQuery.data?.items.length ?? 0) === 0 && (
                <tr>
                  <td colSpan={5}>
                    <EmptyState
                      icon={<Activity className="h-5 w-5" />}
                      title="暂无重建运行记录"
                      description="点击右上角「进入编排重建」即可选择骨骼或肺部预设发起异步三维重建。"
                    />
                  </td>
                </tr>
              )}
              {(runsQuery.data?.items ?? []).map((r) => {
                const sm = getStatusMeta(r.status);
                const pct = Math.round(Math.max(0, Math.min(1, r.progress)) * 100);
                return (
                  <tr key={r.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <Link
                        to={`/runs/${r.id}`}
                        className="mono font-semibold text-sky-700 hover:underline"
                      >
                        {r.id.slice(0, 8)}
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={sm.badgeVariant} dot>
                        {sm.label}
                      </Badge>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-200">
                          <div
                            className="h-full rounded-full bg-sky-600 transition-all"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <span className="mono text-xs text-slate-600">{pct}%</span>
                      </div>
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
