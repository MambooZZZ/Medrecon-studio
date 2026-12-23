import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Camera,
  Download,
  FileText,
  GitBranch,
  GitCompare,
  ArrowLeft,
  Layers,
  Loader2,
  MousePointerClick,
  RotateCcw,
  SlidersHorizontal,
  StopCircle,
  Zap,
} from "lucide-react";
import {
  apiClient,
  downloadArtifactFile,
  extractErrorMessage,
  uploadRunScreenshot,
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
import { ReviewPanel } from "../features/review/ReviewPanel";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";

interface ArtifactChoice {
  artifact: ArtifactRead;
  nodeId: string;
  label: string;
}

export function RunDetailPage() {
  const { runId = "" } = useParams<{ runId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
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

  const [showLineage, setShowLineage] = useState<boolean>(false);
  const lineageQuery = useQuery({
    queryKey: ["run-lineage", runId],
    enabled: Boolean(runId && showLineage),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/runs/{run_id}/lineage", {
        params: { path: { run_id: runId } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载产物血缘图失败"));
      return data;
    },
  });

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [baseVolumeArtifactId, setBaseVolumeArtifactId] = useState<string | null>(null);
  const [maskArtifactId, setMaskArtifactId] = useState<string | null>(null);
  const [meshArtifactId, setMeshArtifactId] = useState<string | null>(null);
  const [cancelConfirmOpen, setCancelConfirmOpen] = useState<boolean>(false);
  const [actionMsg, setActionMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [capturingShot, setCapturingShot] = useState<boolean>(false);
  const [crosshairRas, setCrosshairRas] = useState<[number, number, number] | null>(null);

  const userTouchedLayersRef = useRef<boolean>(false);

  const cancelMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/runs/{run_id}/cancel", {
        params: { path: { run_id: runId } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "取消运行失败"));
      return data;
    },
    onSuccess: (updated) => {
      setCancelConfirmOpen(false);
      setActionMsg({
        kind: "ok",
        text: updated.status === "CANCELLING" ? "已发送取消信号，正在等待活跃节点安全中止..." : "运行已取消",
      });
      void queryClient.invalidateQueries({ queryKey: ["run", runId] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
    },
    onError: (err) => {
      setCancelConfirmOpen(false);
      setActionMsg({ kind: "err", text: err instanceof Error ? err.message : "取消运行失败" });
    },
  });

  const rerunMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/runs/{run_id}/rerun", {
        params: { path: { run_id: runId } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "重跑失败"));
      return data;
    },
    onSuccess: (newRun) => {
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      navigate(`/runs/${newRun.id}`);
    },
    onError: (err) => {
      setActionMsg({ kind: "err", text: err instanceof Error ? err.message : "重跑失败" });
    },
  });

  const reportMutation = useMutation({
    mutationFn: async (fmt: "html" | "docx") => {
      const { data, error } = await apiClient.POST("/api/v1/runs/{run_id}/report", {
        params: { path: { run_id: runId }, query: { format: fmt } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "生成离线报告失败"));
      return { art: data, fmt };
    },
    onSuccess: async ({ art: reportArt, fmt }) => {
      const ext = fmt === "docx" ? "docx" : "html";
      const label = fmt === "docx" ? "Word (.docx) 质控报告" : "自包含离线 HTML 报告";
      setActionMsg({ kind: "ok", text: `${label}已生成，正在触发下载...` });
      void queryClient.invalidateQueries({ queryKey: ["run", runId] });
      void queryClient.invalidateQueries({ queryKey: ["run-lineage", runId] });
      try {
        await downloadArtifactFile(
          reportArt.id,
          `medrecon_report_${runId.slice(0, 8)}_${reportArt.id.slice(0, 8)}.${ext}`,
        );
      } catch (err) {
        setActionMsg({ kind: "err", text: err instanceof Error ? err.message : "报告下载失败" });
      }
    },
    onError: (err) => {
      setActionMsg({ kind: "err", text: err instanceof Error ? err.message : "生成离线报告失败" });
    },
  });

  const handleCaptureScreenshot = async (pngBlob: Blob, viewMode: string) => {
    setCapturingShot(true);
    setActionMsg(null);
    try {
      const caption = `${volumeQuery.data?.code ?? "CT"} · ${viewMode}`;
      await uploadRunScreenshot(runId, pngBlob, { caption, viewMode });
      setActionMsg({ kind: "ok", text: `阅片截图已存档（${viewMode}），生成离线报告时将自动内联嵌入。` });
      void queryClient.invalidateQueries({ queryKey: ["run", runId] });
      void queryClient.invalidateQueries({ queryKey: ["run-lineage", runId] });
    } catch (err) {
      setActionMsg({ kind: "err", text: err instanceof Error ? err.message : "截图存档失败" });
    } finally {
      setCapturingShot(false);
    }
  };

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

  useEffect(() => {
    userTouchedLayersRef.current = false;
    setSelectedNodeId(null);
    setBaseVolumeArtifactId(null);
    setMaskArtifactId(null);
    setMeshArtifactId(null);
    setActionMsg(null);
  }, [runId]);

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

  const handleSelectNode = (nodeId: string | null) => {
    setSelectedNodeId(nodeId);
    if (!nodeId) return;

    const sourceId = (run?.dag_snapshot as DagDefinition | undefined)?.nodes.find(
      (n) => n.type === "volume_source",
    )?.id;
    if (nodeId === "input_raw" || nodeId === sourceId) {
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
      <div className="flex items-center justify-center py-20 text-sm text-slate-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin text-sky-600" />
        正在加载运行详情...
      </div>
    );
  }

  if (runQuery.error || !run) {
    return (
      <div className="mx-auto max-w-4xl px-6 py-10">
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{runQuery.error?.message ?? "未找到运行记录"}</span>
        </div>
        <Link to="/runs">
          <Button variant="secondary" size="sm">
            <ArrowLeft className="h-3.5 w-3.5" />
            返回运行记录
          </Button>
        </Link>
      </div>
    );
  }

  const isPolling = NON_TERMINAL_RUN_STATUSES.has(run.status);
  const statusMeta = getStatusMeta(run.status);
  const progressPct = Math.round(Math.max(0, Math.min(1, run.progress)) * 100);
  const cacheHitCount = nodes.filter((n) => n.cache_hit).length;
  const selectedNodeExec = selectedNodeId ? execMap.get(selectedNodeId) ?? null : null;
  const selectedNodeSpec = selectedNodeExec ? operatorMap.get(selectedNodeExec.operator_id) : undefined;
  const runArtifacts = run.run_artifacts ?? [];
  const screenshotArts = runArtifacts.filter((a) => a.artifact_type === "SCREENSHOT_PNG");
  const reportArts = runArtifacts.filter(
    (a) => a.artifact_type === "REPORT_HTML" || a.artifact_type === "REPORT_DOCX",
  );

  return (
    <div className="mx-auto max-w-[1520px] space-y-4 px-5 py-4 pb-8">
      {/* Clean white overview header card */}
      <Card className="p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <Link to="/runs">
              <Button variant="ghost" size="sm" className="text-slate-500">
                <ArrowLeft className="h-3.5 w-3.5" />
                运行列表
              </Button>
            </Link>
            <div className="h-5 w-px bg-slate-200" />
            <span className="mono text-base font-bold text-slate-900">
              Run {run.id.slice(0, 8)}
            </span>
            <Badge variant={statusMeta.badgeVariant} dot pulse={isPolling}>
              {statusMeta.label}
            </Badge>
            {isPolling && (
              <Badge variant="info" dot pulse>
                1s 轮询中...
              </Badge>
            )}
            <Badge variant="cache">
              <Zap className="h-3 w-3" />
              缓存命中 {cacheHitCount}/{nodes.length}
            </Badge>
            {run.parent_run_id && (
              <Link
                to={`/runs/${run.parent_run_id}`}
                className="mono rounded-md bg-violet-50 px-2 py-0.5 text-xs text-violet-700 ring-1 ring-inset ring-violet-200 hover:bg-violet-100"
              >
                重跑自：{run.parent_run_id.slice(0, 8)}
              </Link>
            )}
            {volumeQuery.data && (
              <Link
                to={`/volumes/${run.volume_id}`}
                className="mono rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600 hover:bg-sky-50 hover:text-sky-700"
              >
                病例：{volumeQuery.data.code}
              </Link>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="mr-1 flex items-center gap-2">
              <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-200">
                <div
                  className={`h-full rounded-full transition-all ${
                    run.status === "FAILED"
                      ? "bg-rose-500"
                      : run.status === "SUCCEEDED"
                      ? "bg-emerald-500"
                      : run.status === "CANCELLING" || run.status === "CANCELLED"
                      ? "bg-amber-500"
                      : "bg-sky-600"
                  }`}
                  style={{ width: `${progressPct}%` }}
                />
              </div>
              <span className="mono text-xs font-semibold text-slate-700">{progressPct}%</span>
            </div>

            <Button
              variant={showLineage ? "primary" : "secondary"}
              size="sm"
              onClick={() => setShowLineage((v) => !v)}
            >
              <GitBranch className="h-3.5 w-3.5" />
              血缘图
            </Button>

            <Link to={`/evaluations?volumeId=${run.volume_id}`}>
              <Button variant="secondary" size="sm">
                <GitCompare className="h-3.5 w-3.5" />
                对比评测
              </Button>
            </Link>

            <Button
              variant="secondary"
              size="sm"
              loading={reportMutation.isPending && reportMutation.variables === "html"}
              onClick={() => reportMutation.mutate("html")}
            >
              <FileText className="h-3.5 w-3.5" />
              导出 HTML 报告
            </Button>

            <Button
              variant="secondary"
              size="sm"
              loading={reportMutation.isPending && reportMutation.variables === "docx"}
              onClick={() => reportMutation.mutate("docx")}
            >
              <FileText className="h-3.5 w-3.5 text-sky-600" />
              导出 Word 报告 (.docx)
            </Button>

            {canWrite && (run.status === "QUEUED" || run.status === "RUNNING") && (
              <Button
                variant="danger"
                size="sm"
                loading={cancelMutation.isPending}
                onClick={() => setCancelConfirmOpen(true)}
              >
                <StopCircle className="h-3.5 w-3.5" />
                取消运行
              </Button>
            )}

            {canWrite && run.status === "CANCELLING" && (
              <Button variant="secondary" size="sm" disabled>
                <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-500" />
                取消中...
              </Button>
            )}

            {canWrite && (
              <Button
                variant="secondary"
                size="sm"
                loading={rerunMutation.isPending}
                onClick={() => rerunMutation.mutate()}
              >
                <RotateCcw className="h-3.5 w-3.5" />
                一键重跑
              </Button>
            )}

            {canWrite && (
              <Link to={`/workbench?fromRunId=${run.id}`}>
                <Button variant="primary" size="sm">
                  <SlidersHorizontal className="h-3.5 w-3.5" />
                  改参再跑
                </Button>
              </Link>
            )}
          </div>
        </div>
      </Card>

      {actionMsg && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-4 py-2.5 text-xs ${
            actionMsg.kind === "err"
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : "border-emerald-200 bg-emerald-50 text-emerald-700"
          }`}
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{actionMsg.text}</span>
        </div>
      )}

      {/* Optional Lineage View */}
      {showLineage && (
        <Card className="overflow-hidden">
          <CardHeader className="px-4 py-3">
            <div className="flex items-center gap-2">
              <GitBranch className="h-4 w-4 text-sky-600" />
              <CardTitle>产物血缘图（Lineage）</CardTitle>
            </div>
            {lineageQuery.data?.parent_run_id && (
              <Link
                to={`/runs/${lineageQuery.data.parent_run_id}`}
                className="mono text-xs text-violet-700 hover:underline"
              >
                来源 Run: {lineageQuery.data.parent_run_id.slice(0, 8)}
              </Link>
            )}
          </CardHeader>
          <div className="p-4">
            {lineageQuery.isLoading ? (
              <div className="flex items-center gap-2 py-4 text-xs text-slate-500">
                <Loader2 className="h-4 w-4 animate-spin" />
                正在组装有向血缘关系...
              </div>
            ) : lineageQuery.error ? (
              <div className="text-xs text-rose-600">{lineageQuery.error.message}</div>
            ) : (
              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3">
                {(lineageQuery.data?.nodes ?? [])
                  .filter((n) => n.kind === "volume_raw" || n.kind === "operator_node")
                  .map((ln) => {
                    const outArts = (lineageQuery.data?.edges ?? [])
                      .filter((e) => e.source === ln.id)
                      .map((e) => (lineageQuery.data?.nodes ?? []).find((x) => x.id === e.target))
                      .filter((x) => x && x.kind === "artifact");
                    return (
                      <div
                        key={ln.id}
                        className={`rounded-lg border p-3 text-xs ${
                          ln.kind === "volume_raw"
                            ? "border-sky-200 bg-sky-50/70"
                            : ln.cache_hit
                            ? "border-emerald-200 bg-emerald-50/50"
                            : "border-slate-200 bg-slate-50/60"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="mono font-bold text-slate-900">{ln.label}</span>
                          {ln.cache_hit ? (
                            <Badge variant="cache">
                              <Zap className="h-2.5 w-2.5" />
                              缓存 0 ms
                            </Badge>
                          ) : ln.status ? (
                            <Badge variant={getStatusMeta(ln.status).badgeVariant}>
                              {getStatusMeta(ln.status).label}
                            </Badge>
                          ) : null}
                        </div>
                        {ln.operator_id && (
                          <div className="mono mt-1 text-[10px] text-slate-500">{ln.operator_id}</div>
                        )}
                        {ln.cache_source_node_id && (
                          <div className="mt-1.5 rounded bg-emerald-100/70 px-2 py-1 text-[10px] text-emerald-800">
                            缓存根来源：
                            {ln.cache_source_run_id ? (
                              <Link
                                to={`/runs/${ln.cache_source_run_id}`}
                                className="mono font-semibold underline"
                              >
                                Run {ln.cache_source_run_id.slice(0, 8)} · {ln.cache_source_node_key ?? ln.cache_source_node_id.slice(0, 8)}
                              </Link>
                            ) : (
                              <span className="mono">{ln.cache_source_node_id.slice(0, 8)}</span>
                            )}
                          </div>
                        )}
                        {outArts.length > 0 && (
                          <div className="mt-1.5 flex flex-wrap gap-1">
                            {outArts.map((oa) => (
                              <span
                                key={oa!.id}
                                className="mono rounded bg-white px-1.5 py-0.5 text-[10px] text-slate-600 ring-1 ring-slate-200"
                              >
                                {oa!.output_port} ({oa!.artifact_type})
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
              </div>
            )}
          </div>
        </Card>
      )}

      {/* Upper section: dark read-only DAG canvas + light node inspector */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_330px]">
        <div className="overflow-hidden rounded-xl border border-slate-800 bg-[#0b0f17] shadow-sm">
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

        <Card className="thin-scroll max-h-[302px] overflow-y-auto p-4">
          <div className="mb-3 flex items-center gap-1.5 border-b border-slate-100 pb-2 text-xs font-semibold text-slate-900">
            <SlidersHorizontal className="h-3.5 w-3.5 text-sky-600" />
            节点状态与参数
          </div>

          {!selectedNodeExec ? (
            <div className="flex flex-col items-center rounded-xl border border-dashed border-slate-200 bg-slate-50/60 px-4 py-6 text-center text-xs text-slate-500">
              <MousePointerClick className="mb-2 h-6 w-6 text-slate-300" />
              <div className="font-medium text-slate-700">点击左侧 DAG 节点</div>
              <p className="mt-1 m-0 text-[11px] leading-relaxed text-slate-400">
                可查看状态、缓存命中与只读参数，并同步下方阅片器图层。点击无网格节点将自动清空旧 3D 模型。
              </p>
            </div>
          ) : (
            <div>
              <div className="mb-3 flex flex-wrap items-center gap-1.5">
                <Badge variant={getStatusMeta(selectedNodeExec.status).badgeVariant} dot>
                  {getStatusMeta(selectedNodeExec.status).label}
                </Badge>
                {selectedNodeExec.cache_hit ? (
                  <Badge variant="cache">
                    <Zap className="h-3 w-3" />
                    缓存命中 · 0 ms
                  </Badge>
                ) : (
                  formatDurationMs(selectedNodeExec.metrics?.duration_ms) && (
                    <span className="mono rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">
                      {formatDurationMs(selectedNodeExec.metrics?.duration_ms)}
                    </span>
                  )
                )}
              </div>

              {selectedNodeExec.error_message && (
                <div className="mb-3 flex items-start gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-xs text-rose-700">
                  <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>{selectedNodeExec.error_message}</span>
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
        </Card>
      </div>

      {/* Lower section: layer control + dark NiiVue viewport + white MetricsPanel */}
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,1fr)_350px]">
        <div className="min-w-0 space-y-2.5">
          <Card className="flex flex-wrap items-center gap-2 px-3 py-2">
            <Button variant="secondary" size="xs" onClick={applyDefaultOverview}>
              <Layers className="h-3.5 w-3.5 text-sky-600" />
              默认全览
            </Button>

            <div className="hidden h-4 w-px bg-slate-200 sm:block" />

            <label className="flex items-center gap-1.5 text-[11px] text-slate-500">
              <span className="font-medium whitespace-nowrap">背景</span>
              <select
                value={baseVolumeArtifactId ?? ""}
                onChange={(e) => {
                  userTouchedLayersRef.current = true;
                  setBaseVolumeArtifactId(e.target.value || null);
                }}
                className="mono max-w-[200px] rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none"
              >
                <option value="">无</option>
                {ctChoices.map((c) => (
                  <option key={c.artifact.id} value={c.artifact.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex items-center gap-1.5 text-[11px] text-slate-500">
              <span className="font-medium whitespace-nowrap">掩码</span>
              <select
                value={maskArtifactId ?? ""}
                onChange={(e) => {
                  userTouchedLayersRef.current = true;
                  setMaskArtifactId(e.target.value || null);
                }}
                className="mono max-w-[165px] rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none"
              >
                <option value="">不叠加</option>
                {maskChoices.map((c) => (
                  <option key={c.artifact.id} value={c.artifact.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex items-center gap-1.5 text-[11px] text-slate-500">
              <span className="font-medium whitespace-nowrap">网格</span>
              <select
                value={meshArtifactId ?? ""}
                onChange={(e) => {
                  userTouchedLayersRef.current = true;
                  setMeshArtifactId(e.target.value || null);
                }}
                className="mono max-w-[155px] rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none"
              >
                <option value="">清空网格</option>
                {meshChoices.map((c) => (
                  <option key={c.artifact.id} value={c.artifact.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
          </Card>

          <NiiVueViewer
            baseVolumeArtifactId={baseVolumeArtifactId}
            maskArtifactId={maskArtifactId}
            meshArtifactId={meshArtifactId}
            height={580}
            onCaptureScreenshot={handleCaptureScreenshot}
            capturingScreenshot={capturingShot}
            onCrosshairChange={setCrosshairRas}
          />
        </div>

        <div className="space-y-4">
          <MetricsPanel
            run={run}
            activeMaskArtifact={activeMaskArtifact}
            activeMeshArtifact={activeMeshArtifact}
            selectedNode={selectedNodeExec}
          />

          <ReviewPanel
            runId={run.id}
            runStatus={run.status}
            runTriggeredBy={run.triggered_by}
            currentRasCoords={crosshairRas}
          />

          {/* Archived Screenshots & Offline Reports */}
          <Card>
            <CardHeader className="px-4 py-3">
              <div className="flex items-center gap-2">
                <Camera className="h-4 w-4 text-sky-600" />
                <CardTitle>已存档截图与离线报告</CardTitle>
              </div>
              <span className="text-[11px] text-slate-400">
                {screenshotArts.length} 图 / {reportArts.length} 报告
              </span>
            </CardHeader>
            <div className="space-y-2 p-3.5 text-xs">
              {runArtifacts.length === 0 ? (
                <p className="m-0 py-2 text-center text-slate-400">
                  点击阅片器「一键截图存档」或上方「生成并下载离线报告」即可归档。
                </p>
              ) : (
                runArtifacts.map((art) => {
                  const isHtmlReport = art.artifact_type === "REPORT_HTML";
                  const isDocxReport = art.artifact_type === "REPORT_DOCX";
                  const meta = (art.artifact_metadata ?? {}) as { caption?: string };
                  const title = isHtmlReport
                    ? `离线 HTML 报告 (${art.id.slice(0, 8)})`
                    : isDocxReport
                    ? `Word 质控报告 (${art.id.slice(0, 8)})`
                    : meta.caption || `阅片截图 (${art.id.slice(0, 8)})`;
                  const filename = isHtmlReport
                    ? `report_${art.id.slice(0, 8)}.html`
                    : isDocxReport
                    ? `report_${art.id.slice(0, 8)}.docx`
                    : `shot_${art.id.slice(0, 8)}.png`;
                  return (
                    <div
                      key={art.id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-semibold text-slate-800">{title}</div>
                        <div className="mono text-[10px] text-slate-400">
                          {art.artifact_type} · {(art.size_bytes / 1024).toFixed(1)} KB
                        </div>
                      </div>
                      <Button
                        variant="secondary"
                        size="xs"
                        onClick={() => void downloadArtifactFile(art.id, filename)}
                      >
                        <Download className="h-3 w-3" />
                        下载
                      </Button>
                    </div>
                  );
                })
              )}
            </div>
          </Card>
        </div>
      </div>

      <ConfirmDialog
        open={cancelConfirmOpen}
        title="取消重建运行确认"
        description="确定要取消当前重建任务吗？队列中尚未开始的节点将立即取消，运行中的节点将在 2 秒内协作中止并收敛为「已取消」。"
        confirmLabel="确认取消"
        danger={true}
        loading={cancelMutation.isPending}
        onCancel={() => setCancelConfirmOpen(false)}
        onConfirm={() => cancelMutation.mutate()}
      />
    </div>
  );
}
