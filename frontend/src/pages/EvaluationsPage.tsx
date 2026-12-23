import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Download,
  GitCompare,
  Loader2,
  Play,
} from "lucide-react";
import {
  apiClient,
  downloadEvaluationsCsv,
  extractErrorMessage,
  type EvaluationRead,
} from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { useProject } from "../features/projects/ProjectContext";
import { getStatusMeta } from "../features/pipeline/types";
import { NiiVueViewer } from "../features/viewer/NiiVueViewer";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";

interface CandidateOption {
  id: string;
  type: "MASK_LABEL" | "MESH_STL";
  label: string;
  hasPreview: boolean;
}

function parseLabels(input: string): number[] | null {
  const tokens = input
    .split(/[,，\s]+/)
    .map((t) => t.trim())
    .filter(Boolean);
  if (tokens.length === 0) return null;
  const nums = tokens.map((t) => Number(t)).filter((n) => Number.isInteger(n) && n > 0);
  return nums.length > 0 ? nums : null;
}

export function EvaluationsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { user } = useAuth();
  const { selectedProjectId } = useProject();
  const canWrite = canWriteRole(user?.role);
  const queryClient = useQueryClient();

  const initialVolId = searchParams.get("volumeId") ?? "";
  const [volumeId, setVolumeId] = useState<string>(initialVolId);
  const [name, setName] = useState<string>("掩码定量对比");
  const [baselineId, setBaselineId] = useState<string>("");
  const [candidateId, setCandidateId] = useState<string>("");
  const [baseLabelsInput, setBaseLabelsInput] = useState<string>("");
  const [candLabelsInput, setCandLabelsInput] = useState<string>("");
  const [selectedEvalId, setSelectedEvalId] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [exportingCsv, setExportingCsv] = useState<boolean>(false);

  const volumesQuery = useQuery({
    queryKey: ["volumes-ready-list", selectedProjectId || "all"],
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
      return data.items.filter((v) => v.status === "READY");
    },
  });

  useEffect(() => {
    if (!volumeId && volumesQuery.data && volumesQuery.data.length > 0) {
      setVolumeId(volumesQuery.data[0].id);
    }
  }, [volumeId, volumesQuery.data]);

  const volumeDetailQuery = useQuery({
    queryKey: ["volume", volumeId],
    enabled: Boolean(volumeId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/volumes/{volume_id}", {
        params: { path: { volume_id: volumeId } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载病例详情失败"));
      return data;
    },
  });

  const runsQuery = useQuery({
    queryKey: ["runs-for-eval", volumeId],
    enabled: Boolean(volumeId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/runs", {
        params: { query: { volume_id: volumeId, page: 1, size: 30 } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载运行列表失败"));
      return data.items.filter((r) => r.status === "SUCCEEDED");
    },
  });

  const runDetailsQuery = useQuery({
    queryKey: ["run-details-for-eval", volumeId, (runsQuery.data ?? []).map((r) => r.id).join(",")],
    enabled: Boolean(volumeId && runsQuery.data && runsQuery.data.length > 0),
    queryFn: async () => {
      const list = runsQuery.data ?? [];
      const results = await Promise.all(
        list.slice(0, 12).map(async (r) => {
          const { data } = await apiClient.GET("/api/v1/runs/{run_id}", {
            params: { path: { run_id: r.id } },
          });
          return data ?? null;
        }),
      );
      return results.filter((x): x is NonNullable<typeof x> => Boolean(x));
    },
  });

  const evalsQuery = useQuery({
    queryKey: ["evaluations", volumeId],
    enabled: Boolean(volumeId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/evaluations", {
        params: { query: { volume_id: volumeId, page: 1, size: 50 } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载对比记录失败"));
      return data;
    },
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some((e: EvaluationRead) => e.status === "QUEUED" || e.status === "RUNNING")
        ? 1500
        : false;
    },
  });

  const options: CandidateOption[] = useMemo(() => {
    const out: CandidateOption[] = [];
    const vol = volumeDetailQuery.data;
    if (vol?.gt_artifact_id) {
      out.push({
        id: vol.gt_artifact_id,
        type: "MASK_LABEL",
        label: `参考掩码 (GT) · ${vol.code}`,
        hasPreview: true,
      });
    }
    for (const run of runDetailsQuery.data ?? []) {
      const tag = `Run ${run.id.slice(0, 8)}`;
      for (const node of run.nodes ?? []) {
        for (const art of node.artifacts ?? []) {
          if (art.artifact_type === "MASK_LABEL") {
            out.push({
              id: art.id,
              type: "MASK_LABEL",
              label: `${tag} · ${node.node_id}.${art.output_port} (掩码)`,
              hasPreview: Boolean(art.preview_storage_key),
            });
          } else if (art.artifact_type === "MESH_STL") {
            out.push({
              id: art.id,
              type: "MESH_STL",
              label: `${tag} · ${node.node_id}.${art.output_port} (STL)`,
              hasPreview: false,
            });
          }
        }
      }
    }
    return out;
  }, [volumeDetailQuery.data, runDetailsQuery.data]);

  const selectedBaselineOpt = options.find((o) => o.id === baselineId) ?? null;
  const compatibleCandidates = useMemo(() => {
    if (!selectedBaselineOpt) return options;
    return options.filter((o) => o.type === selectedBaselineOpt.type && o.id !== selectedBaselineOpt.id);
  }, [options, selectedBaselineOpt]);

  useEffect(() => {
    if (!baselineId && options.length > 0) {
      setBaselineId(options[0].id);
    }
  }, [baselineId, options]);

  useEffect(() => {
    if (compatibleCandidates.length > 0 && !compatibleCandidates.some((c) => c.id === candidateId)) {
      setCandidateId(compatibleCandidates[0].id);
    }
  }, [compatibleCandidates, candidateId]);

  const evalItems = evalsQuery.data?.items ?? [];
  useEffect(() => {
    if (!selectedEvalId && evalItems.length > 0) {
      setSelectedEvalId(evalItems[0].id);
    }
  }, [evalItems, selectedEvalId]);

  const activeEval = evalItems.find((e) => e.id === selectedEvalId) ?? null;

  const createMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/evaluations", {
        body: {
          volume_id: volumeId,
          name: name.trim() || "定量对比评测",
          baseline_artifact_id: baselineId,
          candidate_artifact_id: candidateId,
          baseline_labels: parseLabels(baseLabelsInput),
          candidate_labels: parseLabels(candLabelsInput),
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "发起对比评测失败"));
      return data;
    },
    onSuccess: (created) => {
      setFormError(null);
      setSelectedEvalId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["evaluations", volumeId] });
    },
    onError: (err) => setFormError(err instanceof Error ? err.message : "发起对比评测失败"),
  });

  const handleVolumeChange = (nextId: string) => {
    setVolumeId(nextId);
    setBaselineId("");
    setCandidateId("");
    setSelectedEvalId(null);
    setSearchParams(nextId ? { volumeId: nextId } : {});
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    if (!volumeId || !baselineId || !candidateId) {
      setFormError("请选择病例及同类型的基线与候选产物");
      return;
    }
    createMutation.mutate();
  };

  const activeBaseType = activeEval?.baseline_artifact?.artifact_type;
  const activeMetrics = (activeEval?.metrics ?? {}) as Record<string, unknown>;
  const rawArtifactId = volumeDetailQuery.data?.raw_artifact_id ?? null;

  const viewerMask1 =
    activeEval && activeBaseType === "MASK_LABEL" ? activeEval.candidate_artifact_id : null;
  const viewerMask2 =
    activeEval && activeBaseType === "MASK_LABEL" ? activeEval.baseline_artifact_id : null;
  const viewerMesh1 =
    activeEval && activeBaseType === "MESH_STL" ? activeEval.candidate_artifact_id : null;
  const viewerMesh2 =
    activeEval && activeBaseType === "MESH_STL" ? activeEval.baseline_artifact_id : null;

  return (
    <div className="mx-auto max-w-[1480px] space-y-4 px-6 py-5 pb-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">3D 量化对比评测中心</h1>
          <p className="mt-1 text-sm text-slate-500">
            支持同病例双掩码（GT vs 重建、多 Run 对比）Dice / IoU / 物理体积差及双 STL 网格对比与叠色核验
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            variant="secondary"
            size="sm"
            loading={exportingCsv}
            onClick={async () => {
              setExportingCsv(true);
              setFormError(null);
              try {
                await downloadEvaluationsCsv({
                  projectId: selectedProjectId || undefined,
                  volumeId: volumeId || undefined,
                });
              } catch (err) {
                setFormError(err instanceof Error ? err.message : "导出 CSV 失败");
              } finally {
                setExportingCsv(false);
              }
            }}
          >
            <Download className="h-3.5 w-3.5" />
            导出 CSV 汇总
          </Button>
          <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
            <span>当前病例</span>
            <select
              value={volumeId}
            onChange={(e) => handleVolumeChange(e.target.value)}
            className="mono rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 shadow-2xs focus:border-sky-500 focus:outline-none"
          >
            {(volumesQuery.data ?? []).map((v) => (
              <option key={v.id} value={v.id}>
                {v.code} ({v.source_format})
              </option>
            ))}
          </select>
          </label>
        </div>
      </div>

      {/* Create comparison bar */}
      {canWrite && (
        <Card className="p-4">
          <form onSubmit={handleSubmit} className="grid grid-cols-1 gap-3 lg:grid-cols-12 lg:items-end">
            <div className="lg:col-span-2">
              <label className="mb-1 block text-[11px] font-semibold text-slate-600">对比名称</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-sky-500 focus:outline-none"
              />
            </div>

            <div className="lg:col-span-3">
              <label className="mb-1 block text-[11px] font-semibold text-slate-600">
                基线产物（翠绿 / 天蓝）
              </label>
              <select
                value={baselineId}
                onChange={(e) => setBaselineId(e.target.value)}
                className="mono w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-800"
              >
                <option value="">请选择...</option>
                {options.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="lg:col-span-3">
              <label className="mb-1 block text-[11px] font-semibold text-slate-600">
                候选产物（红膜 / 琥珀）
              </label>
              <select
                value={candidateId}
                onChange={(e) => setCandidateId(e.target.value)}
                className="mono w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-800"
              >
                <option value="">请选择...</option>
                {compatibleCandidates.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>

            {selectedBaselineOpt?.type === "MASK_LABEL" ? (
              <div className="grid grid-cols-2 gap-2 lg:col-span-2">
                <div>
                  <label className="mb-1 block text-[10px] font-medium text-slate-500">基线标签(可选)</label>
                  <input
                    value={baseLabelsInput}
                    onChange={(e) => setBaseLabelsInput(e.target.value)}
                    placeholder="默认>0如1,2"
                    className="mono w-full rounded-lg border border-slate-200 px-2 py-1.5 text-[11px]"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[10px] font-medium text-slate-500">候选标签(可选)</label>
                  <input
                    value={candLabelsInput}
                    onChange={(e) => setCandLabelsInput(e.target.value)}
                    placeholder="默认>0"
                    className="mono w-full rounded-lg border border-slate-200 px-2 py-1.5 text-[11px]"
                  />
                </div>
              </div>
            ) : (
              <div className="lg:col-span-2 text-[11px] text-slate-400">
                网格模式自动对比体积 / 表面积 / 面数差
              </div>
            )}

            <div className="lg:col-span-2">
              <Button
                type="submit"
                variant="primary"
                size="sm"
                className="w-full"
                loading={createMutation.isPending}
                disabled={!baselineId || !candidateId}
              >
                <Play className="h-3.5 w-3.5" />
                发起对比评测
              </Button>
            </div>
          </form>

          {formError && (
            <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              <span>{formError}</span>
            </div>
          )}
        </Card>
      )}

      {/* Main split: Dual-color NiiVue overlay + metrics & history */}
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,1fr)_400px]">
        <div className="min-w-0 space-y-3">
          <NiiVueViewer
            baseVolumeArtifactId={rawArtifactId}
            maskArtifactId={viewerMask1}
            secondaryMaskArtifactId={viewerMask2}
            secondaryMaskColor="green"
            meshArtifactId={viewerMesh1}
            secondaryMeshArtifactId={viewerMesh2}
            meshRgba255={[245, 158, 11, 220]}
            secondaryMeshRgba255={[56, 189, 248, 180]}
            defaultSliceMode={activeBaseType === "MESH_STL" ? "render" : "multiplanar"}
            height={540}
          />
          <div className="flex flex-wrap items-center gap-4 px-1 text-xs text-slate-500">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" />
              掩码基线（翠绿）/ 网格基线（天蓝）
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-rose-500" />
              掩码候选（红膜）/ 网格候选（琥珀）
            </span>
          </div>
        </div>

        <div className="space-y-4">
          {/* Active comparison KPI card */}
          <Card>
            <CardHeader className="px-4 py-3">
              <CardTitle>量化指标结果</CardTitle>
              {activeEval && (
                <Badge variant={getStatusMeta(activeEval.status).badgeVariant} dot>
                  {getStatusMeta(activeEval.status).label}
                </Badge>
              )}
            </CardHeader>
            <div className="p-4">
              {!activeEval ? (
                <div className="py-6 text-center text-xs text-slate-400">
                  请选择或发起一条对比评测以查看指标
                </div>
              ) : activeEval.status === "QUEUED" || activeEval.status === "RUNNING" ? (
                <div className="flex items-center justify-center gap-2 py-8 text-xs text-sky-700">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  后台计算中（1.5 s 自动刷新）...
                </div>
              ) : activeEval.status === "FAILED" ? (
                <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                  {activeEval.error_message ?? "评测失败"}
                </div>
              ) : activeMetrics.comparison_type === "MASK_LABEL" ? (
                <div className="grid grid-cols-2 gap-2.5">
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">3D Dice</div>
                    <div className="mono mt-1 text-lg font-bold text-sky-700">
                      {typeof activeMetrics.dice === "number" ? activeMetrics.dice.toFixed(4) : "—"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">3D IoU</div>
                    <div className="mono mt-1 text-lg font-bold text-slate-900">
                      {typeof activeMetrics.iou === "number" ? activeMetrics.iou.toFixed(4) : "—"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">基线体积</div>
                    <div className="mono mt-1 text-sm font-bold text-slate-800">
                      {String(activeMetrics.baseline_volume_cm3 ?? "—")} cm³
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">候选体积</div>
                    <div className="mono mt-1 text-sm font-bold text-slate-800">
                      {String(activeMetrics.candidate_volume_cm3 ?? "—")} cm³
                    </div>
                  </div>
                  <div className="col-span-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="flex items-center justify-between text-[11px] text-slate-500">
                      <span>体积差（候选 - 基线）</span>
                      {activeMetrics.resampled ? (
                        <Badge variant="info">已按最近邻对齐网格</Badge>
                      ) : (
                        <Badge variant="success">同网格直算</Badge>
                      )}
                    </div>
                    <div className="mono mt-1 text-sm font-bold text-slate-900">
                      {String(activeMetrics.volume_diff_cm3 ?? "—")} cm³
                      {typeof activeMetrics.volume_rel_diff_pct === "number" && (
                        <span className="ml-2 text-xs text-slate-500">
                          ({activeMetrics.volume_rel_diff_pct > 0 ? "+" : ""}
                          {activeMetrics.volume_rel_diff_pct}%)
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-2.5">
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">表面积差</div>
                    <div className="mono mt-1 text-sm font-bold text-sky-700">
                      {String(activeMetrics.surface_area_diff_cm2 ?? "—")} cm²
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">三角面数差</div>
                    <div className="mono mt-1 text-sm font-bold text-slate-900">
                      {String(activeMetrics.face_count_diff ?? "—")}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">基线 / 候选体积</div>
                    <div className="mono mt-1 text-xs font-bold text-slate-800">
                      {activeMetrics.baseline_volume_cm3 != null ? String(activeMetrics.baseline_volume_cm3) : "非水密"} /{" "}
                      {activeMetrics.candidate_volume_cm3 != null ? String(activeMetrics.candidate_volume_cm3) : "非水密"} cm³
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="text-[11px] text-slate-500">体积差</div>
                    <div className="mono mt-1 text-sm font-bold text-slate-800">
                      {activeMetrics.volume_diff_cm3 !== null && activeMetrics.volume_diff_cm3 !== undefined
                        ? `${activeMetrics.volume_diff_cm3} cm³`
                        : "非水密"}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </Card>

          {/* Persisted comparison history */}
          <Card className="overflow-hidden">
            <CardHeader className="px-4 py-3">
              <div className="flex items-center gap-2">
                <GitCompare className="h-4 w-4 text-sky-600" />
                <CardTitle>历史对比记录</CardTitle>
              </div>
              <span className="text-[11px] text-slate-400">{evalItems.length} 条</span>
            </CardHeader>
            <div className="thin-scroll max-h-[300px] divide-y divide-slate-100 overflow-y-auto">
              {evalItems.length === 0 ? (
                <EmptyState
                  icon={<GitCompare className="h-5 w-5" />}
                  title="暂无对比评测"
                  description="选择同类型基线与候选产物发起对比后，刷新页面也可随时恢复查看。"
                />
              ) : (
                evalItems.map((ev) => {
                  const isSel = ev.id === selectedEvalId;
                  const sm = getStatusMeta(ev.status);
                  const diceVal = (ev.metrics as { dice?: number } | null)?.dice;
                  return (
                    <button
                      key={ev.id}
                      type="button"
                      onClick={() => setSelectedEvalId(ev.id)}
                      className={`w-full px-4 py-3 text-left transition-colors ${
                        isSel ? "bg-sky-50/80 ring-1 ring-inset ring-sky-200" : "hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-xs font-semibold text-slate-900">
                          {ev.name}
                        </span>
                        <Badge variant={sm.badgeVariant} className="shrink-0 text-[10px]">
                          {sm.label}
                        </Badge>
                      </div>
                      <div className="mono mt-1 truncate text-[10px] text-slate-500">
                        {ev.baseline_artifact?.label ?? ev.baseline_artifact_id.slice(0, 8)} vs{" "}
                        {ev.candidate_artifact?.label ?? ev.candidate_artifact_id.slice(0, 8)}
                      </div>
                      {typeof diceVal === "number" && (
                        <div className="mono mt-1 text-[11px] font-semibold text-emerald-700">
                          Dice: {diceVal.toFixed(4)}
                        </div>
                      )}
                    </button>
                  );
                })
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
