import React, { useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  Eye,
  GitCompare,
  Loader2,
  ShieldCheck,
  ShieldX,
  Upload,
  Workflow,
} from "lucide-react";
import {
  apiClient,
  downloadArtifactFile,
  extractErrorMessage,
  uploadGroundTruthFile,
} from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { getStatusMeta } from "../features/pipeline/types";
import { NiiVuePreview } from "../features/viewer/NiiVuePreview";
import { NiiVueViewer } from "../features/viewer/NiiVueViewer";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { Modal } from "../components/ui/Modal";

export function VolumeDetailPage() {
  const { volumeId = "" } = useParams<{ volumeId: string }>();
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);
  const queryClient = useQueryClient();
  const gtInputRef = useRef<HTMLInputElement | null>(null);

  const [gtError, setGtError] = useState<string | null>(null);
  const [gtSuccess, setGtSuccess] = useState<string | null>(null);
  const [showGtOverlay, setShowGtOverlay] = useState<boolean>(true);
  const [downloadingDeid, setDownloadingDeid] = useState<boolean>(false);
  const [deidApproveNote, setDeidApproveNote] = useState<string>("");
  const [rejectModalOpen, setRejectModalOpen] = useState<boolean>(false);
  const [deidRejectReason, setDeidRejectReason] = useState<string>("");
  const [deidMsg, setDeidMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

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

  const gtMutation = useMutation({
    mutationFn: async (file: File) => uploadGroundTruthFile(volumeId, file),
    onSuccess: (art) => {
      setGtError(null);
      setGtSuccess(`参考掩码（GT）已绑定：${art.id.slice(0, 8)}`);
      setShowGtOverlay(true);
      if (gtInputRef.current) gtInputRef.current.value = "";
      void queryClient.invalidateQueries({ queryKey: ["volume", volumeId] });
    },
    onError: (err) => {
      setGtSuccess(null);
      setGtError(err instanceof Error ? err.message : "参考掩码上传失败");
      if (gtInputRef.current) gtInputRef.current.value = "";
    },
  });

  const approveDeidMutation = useMutation({
    mutationFn: async () => {
      const { data, error: apiErr } = await apiClient.POST("/api/v1/volumes/{volume_id}/approve-deid", {
        params: { path: { volume_id: volumeId } },
        body: { note: deidApproveNote.trim() || null },
      });
      if (apiErr || !data) throw new Error(extractErrorMessage(apiErr, "门禁一脱敏放行失败"));
      return data;
    },
    onSuccess: () => {
      setDeidApproveNote("");
      setDeidMsg({ kind: "ok", text: "已通过门禁一脱敏复核放行，病例已转为「已就绪（READY）」，可立即发起三维重建。" });
      void queryClient.invalidateQueries({ queryKey: ["volume", volumeId] });
      void queryClient.invalidateQueries({ queryKey: ["volumes"] });
      void queryClient.invalidateQueries({ queryKey: ["notifications-unread"] });
    },
    onError: (err) => {
      setDeidMsg({ kind: "err", text: err instanceof Error ? err.message : "放行失败" });
    },
  });

  const rejectDeidMutation = useMutation({
    mutationFn: async () => {
      const { data, error: apiErr } = await apiClient.POST("/api/v1/volumes/{volume_id}/reject-deid", {
        params: { path: { volume_id: volumeId } },
        body: { reason: deidRejectReason.trim() },
      });
      if (apiErr || !data) throw new Error(extractErrorMessage(apiErr, "拒绝放行失败"));
      return data;
    },
    onSuccess: () => {
      setRejectModalOpen(false);
      setDeidRejectReason("");
      setDeidMsg({ kind: "ok", text: "已拒绝放行该 DICOM 病例并置为「脱敏未通过（REJECTED）」。" });
      void queryClient.invalidateQueries({ queryKey: ["volume", volumeId] });
      void queryClient.invalidateQueries({ queryKey: ["volumes"] });
    },
    onError: (err) => {
      setDeidMsg({ kind: "err", text: err instanceof Error ? err.message : "拒绝放行失败" });
    },
  });

  const handleGtFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setGtError(null);
    setGtSuccess(null);
    gtMutation.mutate(file);
  };

  const handleDownloadDeidZip = async (artifactId: string, code: string) => {
    setDownloadingDeid(true);
    try {
      await downloadArtifactFile(artifactId, `${code}_dicom_deid.zip`);
    } catch (err) {
      setGtError(err instanceof Error ? err.message : "脱敏 DICOM 下载失败");
    } finally {
      setDownloadingDeid(false);
    }
  };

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
        thick_slice_warning?: boolean;
      }
    | null
    | undefined;

  const deid = (volume.deid_report ?? {}) as {
    profile?: string;
    primary_series_slice_count?: number;
    skipped_series?: Array<{ index?: number; modality?: string; slice_count?: number; reason?: string }>;
    date_shift_days?: number;
    stripped_header_field_count?: number;
    stripped_file_meta_tags?: string[];
    private_tags_removed_total?: number;
    uid_remapped_unique_count?: number;
    warnings?: string[];
  };

  const gtArtifact = (volume.artifacts ?? []).find((a) => a.output_port === "gt") ?? null;
  const gtMeta = (gtArtifact?.artifact_metadata ?? {}) as {
    labels?: number[];
    mask_volume_cm3?: number;
    foreground_voxels?: number;
  };

  return (
    <div className="mx-auto max-w-[1380px] space-y-4 px-6 py-5 pb-10">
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
                  : volume.status === "PENDING_DEID_REVIEW"
                  ? "warning"
                  : "danger"
              }
              dot
              pulse={volume.status === "INGESTING"}
            >
              {volume.status === "READY"
                ? "已就绪"
                : volume.status === "INGESTING"
                ? "入库中"
                : volume.status === "PENDING_DEID_REVIEW"
                ? "待脱敏复核"
                : volume.status === "REJECTED"
                ? "脱敏未通过"
                : volume.status}
            </Badge>
            <span className="mono rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              {volume.source_format}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {(volume.status === "READY" || volume.status === "PENDING_DEID_REVIEW") && (
              <Link to={`/evaluations?volumeId=${volume.id}`}>
                <Button variant="secondary" size="sm">
                  <GitCompare className="h-3.5 w-3.5" />
                  量化对比
                </Button>
              </Link>
            )}
            {canWrite && volume.status === "READY" && (
              <Link to={`/workbench?volumeId=${volume.id}`}>
                <Button variant="primary" size="md">
                  <Workflow className="h-4 w-4" />
                  进入编排重建
                </Button>
              </Link>
            )}
          </div>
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

      {(volume.status === "FAILED" || volume.status === "REJECTED") && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>
            {volume.status === "REJECTED" ? "门禁一脱敏未通过：" : "入库失败："}
            {volume.error_message ?? "未知错误"}
          </span>
        </div>
      )}

      {deidMsg && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-sm ${
            deidMsg.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : "border-rose-200 bg-rose-50 text-rose-700"
          }`}
        >
          {deidMsg.kind === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{deidMsg.text}</span>
        </div>
      )}

      {/* Gate 1: DICOM De-identification Review & Release Banner */}
      {volume.status === "PENDING_DEID_REVIEW" && (
        <Card className="border-amber-200 bg-amber-50/70 p-4">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
                <ShieldCheck className="h-4 w-4 text-amber-600" />
                门禁一：DICOM 脱敏复核放行
              </div>
              <p className="m-0 text-xs leading-relaxed text-amber-800">
                该病例为 DICOM 压缩包入库，已完成 PS3.15 字段清理与 RAS+ 转换，但在人工核验确认无明文 PHI 残留并放行前，系统将拦截任何重建任务（409 DEID_REVIEW_REQUIRED）。
              </p>
            </div>
            {canWrite && (
              <div className="flex flex-wrap items-center gap-2">
                <input
                  value={deidApproveNote}
                  onChange={(e) => setDeidApproveNote(e.target.value)}
                  placeholder="复核备注（可选）"
                  className="w-48 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                />
                <Button
                  variant="primary"
                  size="sm"
                  loading={approveDeidMutation.isPending}
                  onClick={() => {
                    setDeidMsg(null);
                    approveDeidMutation.mutate();
                  }}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  确认放行（READY）
                </Button>
                <Button
                  variant="danger"
                  size="sm"
                  onClick={() => {
                    setDeidMsg(null);
                    setRejectModalOpen(true);
                  }}
                >
                  <ShieldX className="h-3.5 w-3.5" />
                  拒绝放行
                </Button>
              </div>
            )}
          </div>
        </Card>
      )}

      {meta && meta.hu_valid === false && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <span>
            <strong>HU 刻度警告：</strong>检测到最小体素值高于 -500 HU，当前影像可能为归一化灰阶而非真实 CT HU 值，后续阈值分割预设可能失效。
          </span>
        </div>
      )}

      {meta && meta.thick_slice_warning === true && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <span>
            <strong>厚层扫描提示：</strong>Z 轴物理间距大于 3.0 mm，三维表面重建可能出现阶梯伪影。
          </span>
        </div>
      )}

      {(volume.status === "READY" || volume.status === "PENDING_DEID_REVIEW") && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* Ground Truth binding card */}
          <Card>
            <CardHeader className="px-4 py-3">
              <div className="flex items-center gap-2">
                <GitCompare className="h-4 w-4 text-emerald-600" />
                <CardTitle>参考掩码（Ground Truth）</CardTitle>
              </div>
              {canWrite && (
                <div>
                  <input
                    ref={gtInputRef}
                    type="file"
                    accept=".nrrd,.nii,.nii.gz"
                    className="hidden"
                    onChange={handleGtFileChange}
                  />
                  <Button
                    variant="secondary"
                    size="xs"
                    loading={gtMutation.isPending}
                    onClick={() => gtInputRef.current?.click()}
                  >
                    <Upload className="h-3.5 w-3.5" />
                    {gtArtifact ? "替换 GT" : "上传 GT"}
                  </Button>
                </div>
              )}
            </CardHeader>
            <div className="space-y-2.5 p-4 text-xs">
              {gtError && (
                <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-700">
                  <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                  <span>{gtError}</span>
                </div>
              )}
              {gtSuccess && (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-emerald-700">
                  {gtSuccess}
                </div>
              )}
              {gtArtifact ? (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="space-y-1 text-slate-600">
                    <div>
                      已绑定标签：<strong className="mono text-slate-900">{gtMeta.labels?.join(", ") || "1"}</strong>
                    </div>
                    <div>
                      物理体积：<strong className="mono text-slate-900">{gtMeta.mask_volume_cm3?.toFixed(2) ?? "—"} cm³</strong>{" "}
                      <span className="text-slate-400">
                        （{gtMeta.foreground_voxels?.toLocaleString() ?? "—"} 体素）
                      </span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="ghost"
                      size="xs"
                      onClick={() => setShowGtOverlay((v) => !v)}
                    >
                      {showGtOverlay ? "隐藏叠图" : "叠加查看 GT"}
                    </Button>
                    <Link to={`/evaluations?volumeId=${volume.id}`}>
                      <Button variant="primary" size="xs">
                        去对比评测
                      </Button>
                    </Link>
                  </div>
                </div>
              ) : (
                <p className="m-0 text-slate-500">
                  尚未绑定参考掩码（GT）。上传后将自动校验 RAS+ 包围盒重叠并保留离散多标签（如肺部 1/2）。
                </p>
              )}
            </div>
          </Card>

          {/* De-identification report card */}
          <Card>
            <CardHeader className="px-4 py-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-sky-600" />
                <CardTitle>脱敏质检报告（零明文 PHI）</CardTitle>
              </div>
              {volume.deid_dicom_artifact_id && (
                <Button
                  variant="secondary"
                  size="xs"
                  loading={downloadingDeid}
                  onClick={() => void handleDownloadDeidZip(volume.deid_dicom_artifact_id!, volume.code)}
                >
                  <Download className="h-3.5 w-3.5" />
                  下载脱敏 DICOM Zip
                </Button>
              )}
            </CardHeader>
            <div className="space-y-1.5 p-4 text-xs text-slate-600">
              <div>
                脱敏策略：<strong className="text-slate-900">{deid.profile ?? "头字段清理与 RAS+ 规范化"}</strong>
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                <span>
                  清理字段：<strong className="mono text-slate-900">{deid.stripped_header_field_count ?? 0}</strong> 项
                </span>
                {typeof deid.private_tags_removed_total === "number" && (
                  <span>
                    清除私有标签：<strong className="mono text-slate-900">{deid.private_tags_removed_total}</strong> 个
                  </span>
                )}
                {typeof deid.date_shift_days === "number" && (
                  <span>
                    日期偏移：<strong className="mono text-slate-900">{deid.date_shift_days}</strong> 天
                  </span>
                )}
                {typeof deid.uid_remapped_unique_count === "number" && (
                  <span>
                    重映射 UID：<strong className="mono text-slate-900">{deid.uid_remapped_unique_count}</strong> 个
                  </span>
                )}
              </div>
              {typeof deid.primary_series_slice_count === "number" && (
                <div>
                  主 CT 序列：<strong className="mono text-slate-900">{deid.primary_series_slice_count}</strong> 层
                  {Array.isArray(deid.skipped_series) && deid.skipped_series.length > 0 && (
                    <span className="ml-2 text-slate-500">
                      （已忽略 {deid.skipped_series.length} 个辅助/非 CT 序列）
                    </span>
                  )}
                </div>
              )}
            </div>
          </Card>
        </div>
      )}

      {volume.status === "INGESTING" && (
        <Card className="flex items-center gap-3 p-6 text-sm text-slate-600">
          <Loader2 className="h-4 w-4 animate-spin text-sky-600" />
          正在后台异步脱敏转换为 RAS+ 标准体数据并生成按轴降采样预览，页面每 2 秒自动刷新状态...
        </Card>
      )}

      {/* Dark diagnostic NiiVue viewport */}
      {(volume.status === "READY" || volume.status === "PENDING_DEID_REVIEW") && volume.raw_artifact_id && (
        gtArtifact && showGtOverlay ? (
          <NiiVueViewer
            baseVolumeArtifactId={volume.raw_artifact_id}
            maskArtifactId={gtArtifact.id}
            height={520}
          />
        ) : (
          <NiiVuePreview rawArtifactId={volume.raw_artifact_id} />
        )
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
      <Modal
        open={rejectModalOpen}
        onClose={() => setRejectModalOpen(false)}
        title="拒绝 DICOM 脱敏放行"
        description="拒绝后病例将标记为「脱敏未通过（REJECTED）」，不可发起三维重建，并通知上传者与关联委托人。"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setRejectModalOpen(false)}>
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              loading={rejectDeidMutation.isPending}
              disabled={deidRejectReason.trim().length < 2}
              onClick={() => rejectDeidMutation.mutate()}
            >
              确认拒绝放行
            </Button>
          </>
        }
      >
        <label className="block space-y-1 text-xs">
          <span className="font-medium text-slate-700">拒绝原因（必填）</span>
          <textarea
            rows={3}
            value={deidRejectReason}
            onChange={(e) => setDeidRejectReason(e.target.value)}
            placeholder="请说明存在的问题（如疑似像素烧录文字、扫描序列错误等）..."
            className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
          />
        </label>
      </Modal>
    </div>
  );
}
