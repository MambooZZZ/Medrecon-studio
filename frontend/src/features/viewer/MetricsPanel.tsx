import { useState } from "react";
import {
  downloadArtifactFile,
  type ArtifactRead,
  type NodeExecutionRead,
  type RunDetailRead,
} from "../../api/client";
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

  // Prefer METRICS_JSON artifact metadata from the final export node when available.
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

  // Build deduplicated download list: selected node artifacts first, then key final outputs.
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
    <aside className="metrics-panel">
      <div className="panel-heading">几何指标与产物下载</div>

      <div className="metrics-grid">
        <div className="metric-card">
          <div className="metric-label">缓存命中统计</div>
          <div className="metric-value mono">
            {cacheHitCount} / {nodes.length}
          </div>
          <div className="metric-hint">命中节点 0 ms 复用结果</div>
        </div>

        <div className="metric-card">
          <div className="metric-label">掩码物理体积</div>
          <div className="metric-value mono">
            {maskVolumeCm3 !== null ? `${maskVolumeCm3.toFixed(2)} cm³` : "—"}
          </div>
          <div className="metric-hint">
            {fgVoxels !== null ? `${fgVoxels.toLocaleString()} 体素` : "未选择掩码层"}
          </div>
        </div>

        <div className="metric-card">
          <div className="metric-label">三角面数变化</div>
          <div className="metric-value mono" style={{ fontSize: 14 }}>
            {faceBefore !== null && faceAfter !== null
              ? `${faceBefore.toLocaleString()} → ${faceAfter.toLocaleString()}`
              : faceAfter !== null
              ? faceAfter.toLocaleString()
              : "—"}
          </div>
          <div className="metric-hint">导出上限默认 300,000 面</div>
        </div>

        <div className="metric-card">
          <div className="metric-label">抽稀前水密体积</div>
          <div className="metric-value mono">
            {preDecimVol !== null ? `${preDecimVol.toFixed(2)} cm³` : "—"}
          </div>
          <div className="metric-hint">
            {preDecimVol !== null ? "抽稀前原始闭合体积" : "未水密或未导出"}
          </div>
        </div>

        <div className="metric-card">
          <div className="metric-label">当前网格体积</div>
          <div className="metric-value mono">
            {meshVolumeCm3 !== null ? `${meshVolumeCm3.toFixed(2)} cm³` : "非水密"}
          </div>
          <div className="metric-hint">
            {meshVolumeCm3 === null && isWatertight === false
              ? "请参考抽稀前水密体积或掩码体积"
              : isWatertight === true
              ? "水密网格体积有效"
              : "—"}
          </div>
        </div>

        <div className="metric-card">
          <div className="metric-label">表面积 / 水密性</div>
          <div className="metric-value mono">
            {surfaceAreaCm2 !== null ? `${surfaceAreaCm2.toFixed(1)} cm²` : "—"}
          </div>
          <div className="metric-hint">
            {isWatertight === true ? (
              <span className="badge badge-ok" style={{ fontSize: 10 }}>水密 (Watertight)</span>
            ) : isWatertight === false ? (
              <span className="badge badge-warn" style={{ fontSize: 10 }}>非水密</span>
            ) : (
              "—"
            )}
          </div>
        </div>
      </div>

      {selectedNode && (
        <div className="metric-card" style={{ marginTop: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span className="metric-label">当前节点：{selectedNode.node_id}</span>
            {selectedNode.cache_hit ? (
              <span className="badge badge-cache" style={{ fontSize: 10 }}>缓存命中 · 0 ms</span>
            ) : selectedDuration ? (
              <span className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>
                耗时 {selectedDuration}
              </span>
            ) : null}
          </div>
          <div className="mono" style={{ fontSize: 11, color: "var(--muted)", marginTop: 4 }}>
            {selectedNode.operator_id} v{selectedNode.operator_version}
          </div>
        </div>
      )}

      <div className="warning-banner" style={{ marginTop: 12, marginBottom: 12, fontSize: 12, lineHeight: 1.5 }}>
        <strong>临床局限提示：</strong>经典无监督 HU 阈值方法仅供辅助规划与教学演示，须经医师人工核验。骨骼阈值可能将造影增强大血管/钙化斑块一并检出；肺部阈值天然包含气管与主支气管。
      </div>

      <div className="panel-heading" style={{ marginTop: 4 }}>鉴权产物下载</div>
      {downloadErr && <div className="error-banner">{downloadErr}</div>}

      {downloadableItems.length === 0 ? (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>暂无可下载产物，请等待运行完成。</div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {downloadableItems.map(({ artifact, nodeId }) => {
            const sizeMb = (artifact.size_bytes / (1024 * 1024)).toFixed(2);
            const sizeText = artifact.size_bytes >= 1024 * 1024
              ? `${sizeMb} MB`
              : `${(artifact.size_bytes / 1024).toFixed(1)} KB`;
            return (
              <div key={artifact.id} className="download-row">
                <div style={{ minWidth: 0 }}>
                  <div className="mono" style={{ fontSize: 12, fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis" }}>
                    {nodeId}.{artifact.output_port}
                  </div>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>
                    {artifact.artifact_type} · {sizeText}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={downloadingId === artifact.id}
                  onClick={() => void handleDownload(artifact, nodeId)}
                >
                  {downloadingId === artifact.id ? "下载中..." : "下载"}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </aside>
  );
}
