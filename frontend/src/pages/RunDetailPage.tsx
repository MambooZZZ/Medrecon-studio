import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  apiClient,
  extractErrorMessage,
  type ArtifactRead,
  type NodeExecutionRead,
  type OperatorSpecRead,
} from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { DagCanvas } from "../features/pipeline/DagCanvas";
import { dagToFlow } from "../features/pipeline/dagValidation";
import { NodeParamForm } from "../features/pipeline/NodeParamForm";
import {
  formatDurationMs,
  getStatusMeta,
  type DagDefinition,
} from "../features/pipeline/types";
import {
  isRunTerminal,
  NON_TERMINAL_RUN_STATUSES,
  useRunDetailQuery,
} from "../features/pipeline/useRunPolling";
import { MetricsPanel } from "../features/viewer/MetricsPanel";
import { NiiVueViewer } from "../features/viewer/NiiVueViewer";

interface ArtifactChoice {
  artifact: ArtifactRead;
  nodeId: string;
  label: string;
}

export function RunDetailPage() {
  const { runId = "" } = useParams<{ runId: string }>();
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);

  const runQuery = useRunDetailQuery(runId);
  const run = runQuery.data;

  const operatorsQuery = useQuery({
    queryKey: ["operators"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/operators");
      if (error || !data) throw new Error(extractErrorMessage(error, "加载算子目录失败"));
      return data;
    },
  });

  const volumeQuery = useQuery({
    queryKey: ["volume", run?.volume_id ?? ""],
    enabled: Boolean(run?.volume_id),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/volumes/{volume_id}", {
        params: { path: { volume_id: run!.volume_id } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载关联病例失败"));
      return data;
    },
  });

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [baseVolumeArtifactId, setBaseVolumeArtifactId] = useState<string | null>(null);
  const [maskArtifactId, setMaskArtifactId] = useState<string | null>(null);
  const [meshArtifactId, setMeshArtifactId] = useState<string | null>(null);

  // Track whether user has manually chosen layers so 1s polling never overrides user choice.
  const userTouchedLayersRef = useRef<boolean>(false);

  const operatorMap = useMemo(() => {
    const map = new Map<string, OperatorSpecRead>();
    for (const op of operatorsQuery.data ?? []) {
      map.set(op.operator_id, op);
    }
    return map;
  }, [operatorsQuery.data]);

  const nodes = run?.nodes ?? [];
  const execMap = useMemo(() => {
    const map = new Map<string, NodeExecutionRead>();
    for (const n of nodes) {
      map.set(n.node_id, n);
    }
    return map;
  }, [nodes]);

  const ctChoices: ArtifactChoice[] = useMemo(() => {
    const list: ArtifactChoice[] = [];
    if (volumeQuery.data?.raw_artifact_id) {
      const rawArt = (volumeQuery.data.artifacts ?? []).find(
        (a) => a.id === volumeQuery.data?.raw_artifact_id,
      );
      if (rawArt) {
        list.push({
          artifact: rawArt,
          nodeId: "input_raw",
          label: `原始 CT (${volumeQuery.data.code})`,
        });
      }
    }
    for (const n of nodes) {
      for (const a of n.artifacts ?? []) {
        if (a.artifact_type === "CT_VOLUME_HU" && a.preview_storage_key) {
          list.push({
            artifact: a,
            nodeId: n.node_id,
            label: `${n.node_id}.${a.output_port} (CT)`,
          });
        }
      }
    }
    return list;
  }, [nodes, volumeQuery.data]);

  const maskChoices: ArtifactChoice[] = useMemo(() => {
    const list: ArtifactChoice[] = [];
    for (const n of nodes) {
      for (const a of n.artifacts ?? []) {
        if (a.artifact_type === "MASK_LABEL" && a.preview_storage_key) {
          list.push({
            artifact: a,
            nodeId: n.node_id,
            label: `${n.node_id}.${a.output_port}`,
          });
        }
      }
    }
    return list;
  }, [nodes]);

  const meshChoices: ArtifactChoice[] = useMemo(() => {
    const list: ArtifactChoice[] = [];
    for (const n of nodes) {
      for (const a of n.artifacts ?? []) {
        if (a.artifact_type === "MESH_STL") {
          list.push({
            artifact: a,
            nodeId: n.node_id,
            label: `${n.node_id}.${a.output_port}`,
          });
        }
      }
    }
    return list;
  }, [nodes]);

  const rawArtifactId = volumeQuery.data?.raw_artifact_id ?? null;

  // Reset manual override state when switching to a different runId.
  useEffect(() => {
    userTouchedLayersRef.current = false;
    setSelectedNodeId(null);
    setBaseVolumeArtifactId(null);
    setMaskArtifactId(null);
    setMeshArtifactId(null);
  }, [runId]);

  // Auto-populate background CT immediately, and pick final mask/mesh once the run reaches
  // a terminal state so intermediate polling steps never lock in air_thresh / mc_1 or trigger
  // redundant preview/STL downloads.
  useEffect(() => {
    if (userTouchedLayersRef.current) return;
    if (!baseVolumeArtifactId && rawArtifactId) {
      setBaseVolumeArtifactId(rawArtifactId);
    }
    if (!isRunTerminal(run?.status)) return;

    const lastMask = maskChoices[maskChoices.length - 1]?.artifact.id ?? null;
    const lastMesh = meshChoices[meshChoices.length - 1]?.artifact.id ?? null;
    if (lastMask && maskArtifactId !== lastMask) {
      setMaskArtifactId(lastMask);
    }
    if (lastMesh && meshArtifactId !== lastMesh) {
      setMeshArtifactId(lastMesh);
    }
  }, [run?.status, rawArtifactId, maskChoices, meshChoices, baseVolumeArtifactId, maskArtifactId, meshArtifactId]);

  const applyDefaultOverview = () => {
    userTouchedLayersRef.current = false;
    setBaseVolumeArtifactId(rawArtifactId);
    setMaskArtifactId(maskChoices[maskChoices.length - 1]?.artifact.id ?? null);
    setMeshArtifactId(meshChoices[meshChoices.length - 1]?.artifact.id ?? null);
  };

  // Clicking a DAG node syncs the viewer layers immediately:
  // - volume_source / CT_VOLUME_HU node => show CT, clear mask & mesh (explicit loadMeshes([]))
  // - MASK_LABEL node => keep raw CT + show this mask, clear mesh so non-mesh node leaves no stale STL
  // - MESH_STL node => keep raw CT + last mask? clear mask or keep current; set mesh to this node's STL
  const handleSelectNode = (nodeId: string | null) => {
    setSelectedNodeId(nodeId);
    if (!nodeId) return;

    if (nodeId === "input_raw" || nodeId === (run?.dag_snapshot as DagDefinition | undefined)?.nodes.find((n) => n.type === "volume_source")?.id) {
      userTouchedLayersRef.current = true;
      setBaseVolumeArtifactId(rawArtifactId);
      setMaskArtifactId(null);
      setMeshArtifactId(null);
      return;
    }

    const exec = execMap.get(nodeId);
    if (!exec || exec.status !== "SUCCEEDED") return;
    const arts = exec.artifacts ?? [];
    const ctArt = arts.find((a) => a.artifact_type === "CT_VOLUME_HU" && a.preview_storage_key);
    const maskArt = arts.find((a) => a.artifact_type === "MASK_LABEL" && a.preview_storage_key);
    const meshArt = arts.find((a) => a.artifact_type === "MESH_STL");

    userTouchedLayersRef.current = true;
    if (meshArt) {
      setBaseVolumeArtifactId((prev) => prev ?? rawArtifactId);
      setMeshArtifactId(meshArt.id);
    } else if (maskArt) {
      setBaseVolumeArtifactId(rawArtifactId ?? baseVolumeArtifactId);
      setMaskArtifactId(maskArt.id);
      setMeshArtifactId(null);
    } else if (ctArt) {
      setBaseVolumeArtifactId(ctArt.id);
      setMaskArtifactId(null);
      setMeshArtifactId(null);
    }
  };

  const flowData = useMemo(() => {
    if (!run?.dag_snapshot) return { nodes: [], edges: [] };
    return dagToFlow(
      run.dag_snapshot as unknown as DagDefinition,
      operatorMap,
      execMap,
      selectedNodeId,
    );
  }, [run?.dag_snapshot, operatorMap, execMap, selectedNodeId]);

  const activeMaskArtifact = useMemo(
    () => maskChoices.find((c) => c.artifact.id === maskArtifactId)?.artifact ?? null,
    [maskChoices, maskArtifactId],
  );
  const activeMeshArtifact = useMemo(
    () => meshChoices.find((c) => c.artifact.id === meshArtifactId)?.artifact ?? null,
    [meshChoices, meshArtifactId],
  );

  if (runQuery.isLoading) {
    return (
      <div className="page" style={{ color: "var(--muted)" }}>
        正在加载运行详情...
      </div>
    );
  }

  if (runQuery.error || !run) {
    return (
      <div className="page">
        <div className="error-banner">{runQuery.error?.message ?? "未找到运行记录"}</div>
        <Link to="/runs">← 返回运行记录</Link>
      </div>
    );
  }

  const isPolling = NON_TERMINAL_RUN_STATUSES.has(run.status);
  const statusMeta = getStatusMeta(run.status);
  const progressPct = Math.round(Math.max(0, Math.min(1, run.progress)) * 100);
  const cacheHitCount = nodes.filter((n) => n.cache_hit).length;
  const selectedNodeExec = selectedNodeId ? execMap.get(selectedNodeId) ?? null : null;
  const selectedNodeSpec = selectedNodeExec ? operatorMap.get(selectedNodeExec.operator_id) : undefined;

  return (
    <div className="run-detail-page">
      <div className="run-detail-header">
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <Link to="/runs" style={{ fontSize: 13 }}>
            ← 返回运行列表
          </Link>
          <span className="mono" style={{ fontWeight: 700, fontSize: 16 }}>
            Run {run.id.slice(0, 8)}
          </span>
          <span className={`badge ${statusMeta.badgeClass}`}>{statusMeta.label}</span>
          {isPolling && (
            <span className="badge badge-info" style={{ fontSize: 11 }}>
              1s 轮询中...
            </span>
          )}
          <span className="badge badge-cache" style={{ fontSize: 11 }}>
            缓存命中 {cacheHitCount}/{nodes.length}
          </span>
          {volumeQuery.data && (
            <Link to={`/volumes/${run.volume_id}`} className="mono" style={{ fontSize: 12 }}>
              病例：{volumeQuery.data.code}
            </Link>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <div className="dag-progress-track" style={{ width: 120, margin: 0 }}>
              <div className="dag-progress-fill" style={{ width: `${progressPct}%` }} />
            </div>
            <span className="mono" style={{ fontSize: 12 }}>
              {progressPct}%
            </span>
          </div>

          {canWrite && (
            <Link to={`/workbench?fromRunId=${run.id}`}>
              <button type="button" className="primary">
                载入工作台改参再跑
              </button>
            </Link>
          )}
        </div>
      </div>

      {/* Upper section: Read-only DAG status canvas + selected node inspector */}
      <div className="run-dag-section">
        <div className="run-dag-canvas-card">
          <DagCanvas
            nodes={flowData.nodes}
            edges={flowData.edges}
            operatorMap={operatorMap}
            editable={false}
            onSelectNode={handleSelectNode}
            height={300}
            showMiniMap={false}
          />
        </div>

        <aside className="run-node-inspector">
          <div className="panel-heading">节点状态与参数</div>
          {!selectedNodeExec ? (
            <div style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.6 }}>
              点击左侧 DAG 节点可查看其执行状态、缓存命中、只读参数，并自动同步下方阅片器图层。
              <div style={{ marginTop: 8 }}>
                <strong>提示：</strong>点击无网格节点（如 <code className="mono">denoise_1</code>）将自动清空旧 3D 模型。
              </div>
            </div>
          ) : (
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8, flexWrap: "wrap" }}>
                <span className={`badge ${getStatusMeta(selectedNodeExec.status).badgeClass}`}>
                  {getStatusMeta(selectedNodeExec.status).label}
                </span>
                {selectedNodeExec.cache_hit ? (
                  <span className="badge badge-cache">⚡ 缓存命中 · 0 ms</span>
                ) : (
                  formatDurationMs(selectedNodeExec.metrics?.duration_ms) && (
                    <span className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>
                      {formatDurationMs(selectedNodeExec.metrics?.duration_ms)}
                    </span>
                  )
                )}
              </div>

              {selectedNodeExec.error_message && (
                <div className="error-banner" style={{ fontSize: 12 }}>
                  {selectedNodeExec.error_message}
                </div>
              )}

              {selectedNodeSpec && (
                <NodeParamForm
                  nodeId={selectedNodeExec.node_id}
                  operatorSpec={selectedNodeSpec}
                  params={selectedNodeExec.params}
                  readonly={true}
                />
              )}
            </div>
          )}
        </aside>
      </div>

      {/* Lower section: NiiVue 2D/3D synchronized viewer + Metrics & downloads panel */}
      <div className="run-viewer-section">
        <div className="run-viewer-main">
          <div className="layer-selector-bar">
            <button type="button" onClick={applyDefaultOverview}>
              默认全览（CT + 最终掩码 + STL）
            </button>

            <label className="toolbar-field">
              <span>背景 CT</span>
              <select
                value={baseVolumeArtifactId ?? ""}
                onChange={(e) => {
                  userTouchedLayersRef.current = true;
                  setBaseVolumeArtifactId(e.target.value || null);
                }}
              >
                <option value="">无</option>
                {ctChoices.map((c) => (
                  <option key={c.artifact.id} value={c.artifact.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="toolbar-field">
              <span>掩码层</span>
              <select
                value={maskArtifactId ?? ""}
                onChange={(e) => {
                  userTouchedLayersRef.current = true;
                  setMaskArtifactId(e.target.value || null);
                }}
              >
                <option value="">不叠加掩码</option>
                {maskChoices.map((c) => (
                  <option key={c.artifact.id} value={c.artifact.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="toolbar-field">
              <span>STL 网格</span>
              <select
                value={meshArtifactId ?? ""}
                onChange={(e) => {
                  userTouchedLayersRef.current = true;
                  setMeshArtifactId(e.target.value || null);
                }}
              >
                <option value="">不叠加网格（清空）</option>
                {meshChoices.map((c) => (
                  <option key={c.artifact.id} value={c.artifact.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <NiiVueViewer
            baseVolumeArtifactId={baseVolumeArtifactId}
            maskArtifactId={maskArtifactId}
            meshArtifactId={meshArtifactId}
            height={580}
          />
        </div>

        <MetricsPanel
          run={run}
          activeMaskArtifact={activeMaskArtifact}
          activeMeshArtifact={activeMeshArtifact}
          selectedNode={selectedNodeExec}
        />
      </div>
    </div>
  );
}
