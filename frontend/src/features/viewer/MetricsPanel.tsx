import { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Box,
  Download,
  FileJson,
  FileText,
  Layers,
  Zap,
} from "lucide-react";
import {
  downloadArtifactFile,
  type ArtifactRead,
  type NodeExecutionRead,
  type RunDetailRead,
} from "../../api/client";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../../components/ui/Card";
import { formatDurationMs } from "../pipeline/types";

interface MetricsPanelProps {
  run: RunDetailRead;
  activeMaskArtifact: ArtifactRead | null;
  activeMeshArtifact: ArtifactRead | null;
  selectedNode: NodeExecutionRead | null;
}

function asNumber(val: unknown): number | null {
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function asBoolean(val: unknown): boolean | null {
  return typeof val === "boolean" ? val : null;
}

function getDownloadFilename(artifact: ArtifactRead, nodeId?: string): string {
  const ext =
    artifact.artifact_type === "MESH_STL"
      ? ".stl"
      : artifact.artifact_type === "METRICS_JSON"
      ? ".json"
      : artifact.artifact_type === "MASK_LABEL" || artifact.artifact_type === "CT_VOLUME_HU"
      ? ".nii.gz"
      : artifact.artifact_type === "REPORT_HTML"
      ? ".html"
      : "";
  const prefix = nodeId ? `${nodeId}_` : "";
  return `${prefix}${artifact.output_port}_${artifact.id.slice(0, 8)}${ext}`;
}

function ArtifactIcon({ type }: { type: string }) {
  if (type === "MESH_STL") {
    return (
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-amber-50 text-amber-600 ring-1 ring-amber-100">
        <Box className="h-4 w-4" />
      </span>
    );
  }
  if (type === "METRICS_JSON") {
    return (
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-violet-50 text-violet-600 ring-1 ring-violet-100">
        <FileJson className="h-4 w-4" />
      </span>
    );
  }
  if (type === "MASK_LABEL") {
    return (
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600 ring-1 ring-emerald-100">
        <Layers className="h-4 w-4" />
      </span>
    );
  }
  return (
    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-sky-600 ring-1 ring-sky-100">
      <FileText className="h-4 w-4" />
    </span>
  );
}

export function MetricsPanel({
  run,
  activeMaskArtifact,
  activeMeshArtifact,
  selectedNode,
}: MetricsPanelProps) {
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadErr, setDownloadErr] = useState<string | null>(null);

  const nodes = run.nodes ?? [];
  const cacheHitCount = nodes.filter((n) => n.cache_hit).length;

  let metricsArtifact: ArtifactRead | null = null;
  for (let i = nodes.length - 1; i >= 0; i--) {
    const found = (nodes[i].artifacts ?? []).find((a) => a.artifact_type === "METRICS_JSON");
    if (found) {
      metricsArtifact = found;
      break;
    }
  }

  const maskMeta = (activeMaskArtifact?.artifact_metadata ?? {}) as Record<string, unknown>;
  const meshMeta = (activeMeshArtifact?.artifact_metadata ?? {}) as Record<string, unknown>;
  const expMeta = (metricsArtifact?.artifact_metadata ?? {}) as Record<string, unknown>;

  const fgVoxels = asNumber(maskMeta.foreground_voxels);
  const maskVolumeCm3 = asNumber(maskMeta.mask_volume_cm3);

  const faceBefore = asNumber(expMeta.face_count_before);
  const faceAfter = asNumber(expMeta.face_count_after) ?? asNumber(meshMeta.face_count);
  const preDecimVol = asNumber(expMeta.pre_decimation_volume_cm3);
  const meshVolumeCm3 = asNumber(meshMeta.volume_cm3) ?? asNumber(expMeta.volume_cm3);
  const surfaceAreaCm2 = asNumber(meshMeta.surface_area_cm2) ?? asNumber(expMeta.surface_area_cm2);
  const isWatertight = asBoolean(meshMeta.is_watertight) ?? asBoolean(expMeta.is_watertight);

  const downloadableItems: Array<{ artifact: ArtifactRead; nodeId: string }> = [];
  const seenIds = new Set<string>();
  const pushArtifact = (artifact: ArtifactRead | null | undefined, nodeId: string) => {
    if (!artifact || seenIds.has(artifact.id)) return;
    seenIds.add(artifact.id);
    downloadableItems.push({ artifact, nodeId });
  };

  if (selectedNode) {
    for (const art of selectedNode.artifacts ?? []) {
      pushArtifact(art, selectedNode.node_id);
    }
  }
  if (activeMeshArtifact) {
    const owner = nodes.find((n) => (n.artifacts ?? []).some((a) => a.id === activeMeshArtifact.id));
    pushArtifact(activeMeshArtifact, owner?.node_id ?? "mesh");
  }
  if (metricsArtifact) {
    const owner = nodes.find((n) => (n.artifacts ?? []).some((a) => a.id === metricsArtifact?.id));
    pushArtifact(metricsArtifact, owner?.node_id ?? "export");
  }
  if (activeMaskArtifact) {
    const owner = nodes.find((n) => (n.artifacts ?? []).some((a) => a.id === activeMaskArtifact.id));
    pushArtifact(activeMaskArtifact, owner?.node_id ?? "mask");
  }

  const handleDownload = async (artifact: ArtifactRead, nodeId: string) => {
    setDownloadErr(null);
    setDownloadingId(artifact.id);
    try {
      await downloadArtifactFile(artifact.id, getDownloadFilename(artifact, nodeId));
    } catch (err) {
      setDownloadErr(err instanceof Error ? err.message : "文件下载失败");
    } finally {
      setDownloadingId(null);
    }
  };

  const selectedDuration = selectedNode ? formatDurationMs(selectedNode.metrics?.duration_ms) : null;

  return (
    <aside className="space-y-4">
      <Card>
        <CardHeader className="px-4 py-3">
          <CardTitle>几何计量指标</CardTitle>
          <Badge variant="cache">
            <Zap className="h-3 w-3" />
            {cacheHitCount}/{nodes.length} 缓存
          </Badge>
        </CardHeader>

        <div className="p-4">
          <div className="grid grid-cols-2 gap-2.5">
            <div className="rounded-lg border border-slate-200/80 bg-slate-50/80 p-3">
              <div className="text-[11px] font-medium text-slate-500">掩码物理体积</div>
              <div className="mono mt-1 text-base font-bold text-slate-900">
                {maskVolumeCm3 !== null ? `${maskVolumeCm3.toFixed(2)} cm³` : "—"}
              </div>
              <div className="tabular-nums mt-0.5 text-[10px] text-slate-400">
                {fgVoxels !== null ? `${fgVoxels.toLocaleString()} 体素` : "未选择掩码层"}
              </div>
            </div>

            <div className="rounded-lg border border-slate-200/80 bg-slate-50/80 p-3">
              <div className="text-[11px] font-medium text-slate-500">表面积</div>
              <div className="mono mt-1 text-base font-bold text-slate-900">
                {surfaceAreaCm2 !== null ? `${surfaceAreaCm2.toFixed(1)} cm²` : "—"}
              </div>
              <div className="mt-0.5">
                {isWatertight === true ? (
                  <Badge variant="success" className="px-1.5 py-0 text-[10px]">
                    水密
                  </Badge>
                ) : isWatertight === false ? (
                  <Badge variant="warning" className="px-1.5 py-0 text-[10px]">
                    非水密
                  </Badge>
                ) : (
                  <span className="text-[10px] text-slate-400">—</span>
                )}
              </div>
            </div>

            <div className="col-span-2 rounded-lg border border-slate-200/80 bg-slate-50/80 p-3">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium text-slate-500">三角面数变化</span>
                <span className="text-[10px] text-slate-400">导出上限 300,000 面</span>
              </div>
              <div className="mono mt-1 text-sm font-bold text-slate-900">
                {faceBefore !== null && faceAfter !== null
                  ? `${faceBefore.toLocaleString()} → ${faceAfter.toLocaleString()}`
                  : faceAfter !== null
                  ? faceAfter.toLocaleString()
                  : "—"}
              </div>
            </div>

            <div className="rounded-lg border border-slate-200/80 bg-slate-50/80 p-3">
              <div className="text-[11px] font-medium text-slate-500">抽稀前水密体积</div>
              <div className="mono mt-1 text-sm font-bold text-slate-900">
                {preDecimVol !== null ? `${preDecimVol.toFixed(2)} cm³` : "—"}
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400">
                {preDecimVol !== null ? "原始闭合参考" : "未水密或未导出"}
              </div>
            </div>

            <div className="rounded-lg border border-slate-200/80 bg-slate-50/80 p-3">
              <div className="text-[11px] font-medium text-slate-500">当前网格体积</div>
              <div className="mono mt-1 text-sm font-bold text-slate-900">
                {meshVolumeCm3 !== null ? `${meshVolumeCm3.toFixed(2)} cm³` : "非水密"}
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400">
                {meshVolumeCm3 === null && isWatertight === false
                  ? "请参考掩码体积"
                  : isWatertight === true
                  ? "闭合体积有效"
                  : "—"}
              </div>
            </div>
          </div>

          {selectedNode && (
            <div className="mt-3 rounded-lg border border-sky-100 bg-sky-50/60 p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="mono text-xs font-semibold text-slate-800">
                  {selectedNode.node_id}
                </span>
                {selectedNode.cache_hit ? (
                  <Badge variant="cache">
                    <Zap className="h-2.5 w-2.5" />
                    0 ms
                  </Badge>
                ) : selectedDuration ? (
                  <span className="mono text-[11px] text-slate-500">耗时 {selectedDuration}</span>
                ) : null}
              </div>
              <div className="mono mt-0.5 text-[10px] text-slate-500">
                {selectedNode.operator_id} v{selectedNode.operator_version}
              </div>
            </div>
          )}

          {/* Clinical limitation alert */}
          <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200/90 bg-amber-50/80 p-3 text-[11px] leading-relaxed text-amber-800">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
            <span>
              <strong>临床局限提示：</strong>经典 HU 阈值法仅作辅助参考，须经医师核验。骨骼阈值可能包含造影增强大血管/钙化斑块；肺部阈值天然包含气管与主支气管。
            </span>
          </div>
        </div>
      </Card>

      {/* Authenticated artifact download card */}
      <Card>
        <CardHeader className="px-4 py-3">
          <CardTitle>鉴权产物下载</CardTitle>
          <span className="text-[11px] text-slate-400">{downloadableItems.length} 项</span>
        </CardHeader>

        <div className="p-3.5">
          {downloadErr && (
            <div className="mb-2.5 flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span>{downloadErr}</span>
            </div>
          )}

          {downloadableItems.length === 0 ? (
            <div className="py-4 text-center text-xs text-slate-400">
              暂无可下载产物，请等待运行完成。
            </div>
          ) : (
            <div className="space-y-2">
              {downloadableItems.map(({ artifact, nodeId }) => {
                const sizeText =
                  artifact.size_bytes >= 1024 * 1024
                    ? `${(artifact.size_bytes / (1024 * 1024)).toFixed(2)} MB`
                    : `${(artifact.size_bytes / 1024).toFixed(1)} KB`;
                return (
                  <div
                    key={artifact.id}
                    className="flex items-center justify-between gap-2.5 rounded-lg border border-slate-200/80 bg-slate-50/50 p-2.5 transition-colors hover:bg-slate-50"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <ArtifactIcon type={artifact.artifact_type} />
                      <div className="min-w-0">
                        <div className="mono truncate text-xs font-semibold text-slate-800">
                          {nodeId}.{artifact.output_port}
                        </div>
                        <div className="mono text-[10px] text-slate-400">
                          {artifact.artifact_type} · {sizeText}
                        </div>
                      </div>
                    </div>

                    <Button
                      variant="secondary"
                      size="xs"
                      loading={downloadingId === artifact.id}
                      onClick={() => void handleDownload(artifact, nodeId)}
                    >
                      {downloadingId !== artifact.id && <Download className="h-3 w-3" />}
                      下载
                    </Button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </Card>
    </aside>
  );
}
