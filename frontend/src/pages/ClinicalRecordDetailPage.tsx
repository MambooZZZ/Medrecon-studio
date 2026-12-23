import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ClipboardList,
  ExternalLink,
  ShieldAlert,
  ShieldCheck,
  Workflow,
} from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { ConsultationPanel } from "../features/consultation/ConsultationPanel";
import { ReviewPanel } from "../features/review/ReviewPanel";
import { NiiVueViewer } from "../features/viewer/NiiVueViewer";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { RECORD_STATUS_LABELS } from "./ClinicalRecordsPage";

interface RulePlanShape {
  severity_grade?: string;
  grade_label?: string;
  summary?: string;
  imaging_highlights?: string[];
  action_items?: string[];
  risk_flags?: string[];
}

interface ReferencePlanShape {
  channel?: string;
  generated_at?: string;
  scale_type?: string;
  rule_plan?: RulePlanShape;
  llm_status?: string;
  disclaimer?: string;
}

type ScaleType = "recon_qc_precheck" | "benchmark_protocol";

function gradeBadgeVariant(grade?: string): "success" | "warning" | "danger" | "info" | "neutral" {
  if (grade === "PASS" || grade === "READY") return "success";
  if (grade === "WARN" || grade === "PARTIAL") return "warning";
  if (grade === "BLOCK" || grade === "INCOMPLETE") return "danger";
  return "info";
}

export function ClinicalRecordDetailPage() {
  const { recordId } = useParams<{ recordId: string }>();
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);
  const queryClient = useQueryClient();

  const [scaleType, setScaleType] = useState<ScaleType>("recon_qc_precheck");
  // Reconstruction QC precheck fields
  const [focusArea, setFocusArea] = useState("");
  const [reconstructionGoal, setReconstructionGoal] = useState("RESEARCH_BENCHMARK");
  const [artifactRisk, setArtifactRisk] = useState("NONE");
  const [expectedWatertight, setExpectedWatertight] = useState(false);
  const [targetMaxFaces, setTargetMaxFaces] = useState("300000");
  // Benchmark reproducibility fields
  const [datasetSource, setDatasetSource] = useState("PUBLIC_OPEN");
  const [hasGroundTruth, setHasGroundTruth] = useState(false);
  const [requireDeidAudit, setRequireDeidAudit] = useState(false);
  const [reproNote, setReproNote] = useState("");

  const [findings, setFindings] = useState("");
  const [bindVolumeId, setBindVolumeId] = useState("");
  const [bindRunId, setBindRunId] = useState("");
  const [statusMsg, setStatusMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [crosshairRas, setCrosshairRas] = useState<[number, number, number] | null>(null);

  const detailQuery = useQuery({
    queryKey: ["clinical-record", recordId],
    enabled: Boolean(recordId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/clinical-records/{record_id}", {
        params: { path: { record_id: recordId! } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载委托记录详情失败"));
      return data;
    },
  });

  const record = detailQuery.data;

  // Populate form once record loads
  useEffect(() => {
    if (!record) return;
    const assess = (record.clinical_assessment ?? {}) as Record<string, unknown>;
    const st: ScaleType =
      assess.scale_type === "benchmark_protocol" ? "benchmark_protocol" : "recon_qc_precheck";
    setScaleType(st);
    setFocusArea(String(assess.focus_area ?? record.anatomy_region ?? ""));
    setReconstructionGoal(String(assess.reconstruction_goal ?? "RESEARCH_BENCHMARK"));
    setArtifactRisk(String(assess.artifact_risk ?? "NONE"));
    setExpectedWatertight(Boolean(assess.expected_watertight ?? false));
    setTargetMaxFaces(
      assess.target_max_faces != null ? String(assess.target_max_faces) : "300000",
    );
    setDatasetSource(String(assess.dataset_source ?? "PUBLIC_OPEN"));
    setHasGroundTruth(Boolean(assess.has_ground_truth ?? false));
    setRequireDeidAudit(Boolean(assess.require_deid_audit ?? false));
    setReproNote(String(assess.reproducibility_note ?? ""));
    setFindings(record.findings_markdown ?? "");
    setBindVolumeId(record.volume_id ?? "");
    setBindRunId(record.primary_run_id ?? "");
  }, [record?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const volumesQuery = useQuery({
    queryKey: ["volumes-for-record", record?.project_id],
    enabled: Boolean(record?.project_id),
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/volumes", {
        params: { query: { project_id: record!.project_id, page: 1, size: 100 } },
      });
      return data?.items ?? [];
    },
  });

  const runsQuery = useQuery({
    queryKey: ["runs-for-record", bindVolumeId],
    enabled: Boolean(bindVolumeId),
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/runs", {
        params: { query: { volume_id: bindVolumeId, page: 1, size: 30 } },
      });
      return data?.items ?? [];
    },
  });

  const buildAssessmentPayload = (): Record<string, unknown> => {
    if (scaleType === "benchmark_protocol") {
      return {
        scale_type: "benchmark_protocol",
        dataset_source: datasetSource,
        has_ground_truth: hasGroundTruth,
        require_deid_audit: requireDeidAudit,
        reproducibility_note: reproNote.trim(),
      };
    }
    return {
      scale_type: "recon_qc_precheck",
      focus_area: focusArea.trim(),
      reconstruction_goal: reconstructionGoal,
      artifact_risk: artifactRisk,
      expected_watertight: expectedWatertight,
      target_max_faces: targetMaxFaces ? Number(targetMaxFaces) : 300000,
    };
  };

  const bindMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.PATCH("/api/v1/clinical-records/{record_id}", {
        params: { path: { record_id: recordId! } },
        body: {
          volume_id: bindVolumeId || null,
          primary_run_id: bindRunId || null,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "绑定失败"));
      return data;
    },
    onSuccess: () => {
      setStatusMsg({ type: "ok", text: "已更新绑定影像病例与主重建 Run。" });
      void queryClient.invalidateQueries({ queryKey: ["clinical-record", recordId] });
    },
    onError: (err) =>
      setStatusMsg({ type: "err", text: err instanceof Error ? err.message : "绑定失败" }),
  });

  const generatePlanMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST(
        "/api/v1/clinical-records/{record_id}/generate-plan",
        {
          params: { path: { record_id: recordId! } },
          body: {
            channel: "rule",
            scale_type: scaleType,
            clinical_assessment: buildAssessmentPayload(),
            findings_markdown: findings.trim() || null,
          },
        },
      );
      if (error || !data) throw new Error(extractErrorMessage(error, "执行质控预检失败"));
      return data;
    },
    onSuccess: () => {
      setStatusMsg({ type: "ok", text: "评估配置已保存，质控预检结果已持久化入库。" });
      void queryClient.invalidateQueries({ queryKey: ["clinical-record", recordId] });
    },
    onError: (err) =>
      setStatusMsg({ type: "err", text: err instanceof Error ? err.message : "执行预检失败" }),
  });

  // Extract latest mask & mesh artifact IDs from bound primary run (immutable IDs only)
  const viewerIds = useMemo(() => {
    const baseId = record?.volume_detail?.raw_artifact_id ?? null;
    let maskId: string | null = record?.volume_detail?.gt_artifact_id ?? null;
    let meshId: string | null = null;
    const nodes = record?.primary_run_detail?.nodes ?? [];
    for (const n of nodes) {
      for (const a of n.artifacts ?? []) {
        if (a.artifact_type === "MASK_LABEL" && a.preview_storage_key) maskId = a.id;
        if (a.artifact_type === "MESH_STL") meshId = a.id;
      }
    }
    return { baseId, maskId, meshId };
  }, [record?.volume_detail, record?.primary_run_detail]);

  const refPlan = (record?.reference_plan ?? null) as ReferencePlanShape | null;
  const rulePlan = refPlan?.rule_plan;

  if (detailQuery.isLoading) {
    return (
      <div className="mx-auto max-w-[1440px] px-6 py-12 text-center text-sm text-slate-400">
        正在加载重建交付与质控核验台...
      </div>
    );
  }
  if (detailQuery.error || !record) {
    return (
      <div className="mx-auto max-w-[1440px] px-6 py-12">
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{detailQuery.error?.message ?? "未找到该重建委托记录"}</span>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1480px] space-y-5 px-6 py-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link to="/clinical-records">
            <Button variant="ghost" size="sm">
              <ArrowLeft className="h-4 w-4" />
              返回列表
            </Button>
          </Link>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="mono m-0 text-lg font-bold text-slate-900">{record.record_no}</h1>
              {record.sla_overdue && (
                <Badge variant="danger">
                  <AlertTriangle className="h-3 w-3" />
                  SLA 超时
                </Badge>
              )}
              {record.priority === "URGENT" && !record.sla_overdue && (
                <Badge variant="warning">加急</Badge>
              )}
              <Badge variant="info">{RECORD_STATUS_LABELS[record.status] ?? record.status}</Badge>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              {record.project_name ?? "—"} · {record.anatomy_region} · {record.clinical_purpose} ·{" "}
              {record.patient_alias ? `${record.patient_alias} (${record.patient_anon_code})` : "未绑定受试者"}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {record.volume_id && canWrite && (
            <Link to={`/workbench?volumeId=${record.volume_id}`}>
              <Button variant="secondary" size="sm">
                <Workflow className="h-3.5 w-3.5" />
                进入编排重建
              </Button>
            </Link>
          )}
          {record.primary_run_id && (
            <Link to={`/runs/${record.primary_run_id}`}>
              <Button variant="secondary" size="sm">
                <ExternalLink className="h-3.5 w-3.5" />
                打开完整 Run 阅片
              </Button>
            </Link>
          )}
        </div>
      </div>

      {statusMsg && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-4 py-2.5 text-xs ${
            statusMsg.type === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : "border-rose-200 bg-rose-50 text-rose-700"
          }`}
        >
          {statusMsg.type === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{statusMsg.text}</span>
        </div>
      )}

      {/* Split Workspace: Left 7 cols Dark Diagnostic Viewport | Right 5 cols QC Precheck */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <div className="space-y-4 xl:col-span-7">
          {/* Binding Strip */}
          <Card className="p-4">
            <div className="flex flex-wrap items-end gap-3">
              <label className="min-w-[180px] flex-1 space-y-1 text-xs font-medium text-slate-600">
                绑定影像病例
                <select
                  value={bindVolumeId}
                  onChange={(e) => {
                    setBindVolumeId(e.target.value);
                    setBindRunId("");
                  }}
                  className="mono w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                >
                  <option value="">暂未绑定</option>
                  {(volumesQuery.data ?? []).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.code} ({v.status})
                    </option>
                  ))}
                </select>
              </label>

              <label className="min-w-[180px] flex-1 space-y-1 text-xs font-medium text-slate-600">
                绑定主重建 Run
                <select
                  value={bindRunId}
                  disabled={!bindVolumeId}
                  onChange={(e) => setBindRunId(e.target.value)}
                  className="mono w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 disabled:bg-slate-50 focus:border-sky-500 focus:outline-none"
                >
                  <option value="">暂未绑定</option>
                  {(runsQuery.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.id.slice(0, 8)} · {r.status}
                    </option>
                  ))}
                </select>
              </label>

              <Button
                variant="secondary"
                size="sm"
                loading={bindMutation.isPending}
                onClick={() => bindMutation.mutate()}
              >
                保存绑定
              </Button>
            </div>
          </Card>

          {/* Dark Diagnostic Viewport */}
          <Card className="overflow-hidden border-slate-800 bg-[#070a10] p-0">
            {viewerIds.baseId ? (
              <NiiVueViewer
                baseVolumeArtifactId={viewerIds.baseId}
                maskArtifactId={viewerIds.maskId}
                meshArtifactId={viewerIds.meshId}
                height={500}
                onCrosshairChange={setCrosshairRas}
              />
            ) : (
              <div className="flex h-[420px] flex-col items-center justify-center gap-2 text-center text-slate-400">
                <ClipboardList className="h-8 w-8 text-slate-600" />
                <p className="text-sm font-medium text-slate-300">尚未绑定已就绪影像病例</p>
                <p className="text-xs text-slate-500">
                  在上方下拉选择 READY 病例与主重建 Run 并点击「保存绑定」，即可在此同屏核验 2D/3D 影像。
                </p>
              </div>
            )}
          </Card>
        </div>

        {/* Right: Structured QC Precheck + Persistent Rule Engine Result */}
        <div className="space-y-4 xl:col-span-5">
          <Card className="space-y-4 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="m-0 text-[15px] font-semibold text-slate-900">重建质控预检配置</h2>
              <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setScaleType("recon_qc_precheck")}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    scaleType === "recon_qc_precheck"
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-500"
                  }`}
                >
                  交付质控预检
                </button>
                <button
                  type="button"
                  onClick={() => setScaleType("benchmark_protocol")}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    scaleType === "benchmark_protocol"
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-500"
                  }`}
                >
                  科研复现预检
                </button>
              </div>
            </div>

            {scaleType === "recon_qc_precheck" ? (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    重点核查区域
                    <input
                      value={focusArea}
                      onChange={(e) => setFocusArea(e.target.value)}
                      placeholder="如 右侧第4-6肋"
                      className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    />
                  </label>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    重建交付用途
                    <select
                      value={reconstructionGoal}
                      onChange={(e) => setReconstructionGoal(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    >
                      <option value="RESEARCH_BENCHMARK">科研基准与定量分析</option>
                      <option value="PRINT_3D">3D 打印切片交付</option>
                      <option value="TEACHING_MODEL">医学教学三维模型</option>
                      <option value="PREOP_REFERENCE">择期术前规划参考</option>
                    </select>
                  </label>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    影像伪影 / 分割难点
                    <select
                      value={artifactRisk}
                      onChange={(e) => setArtifactRisk(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    >
                      <option value="NONE">无明显伪影</option>
                      <option value="METAL">金属高亮伪影</option>
                      <option value="MOTION">呼吸/运动伪影</option>
                      <option value="LOW_CONTRAST">低对比度/薄皮质断裂</option>
                    </select>
                  </label>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    目标面数上限（tris）
                    <input
                      type="number"
                      min={10000}
                      max={5000000}
                      step={10000}
                      value={targetMaxFaces}
                      onChange={(e) => setTargetMaxFaces(e.target.value)}
                      className="mono w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    />
                  </label>
                </div>

                <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={expectedWatertight}
                    onChange={(e) => setExpectedWatertight(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                  />
                  <span>强制要求水密网格（non-watertight 将触发 BLOCK 阻断预警）</span>
                </label>
              </div>
            ) : (
              <div className="space-y-3">
                <label className="block space-y-1 text-xs font-medium text-slate-700">
                  数据来源类型
                  <select
                    value={datasetSource}
                    onChange={(e) => setDatasetSource(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                  >
                    <option value="PUBLIC_OPEN">公开基准数据集</option>
                    <option value="DEID_INTERNAL">脱敏内部课题数据</option>
                    <option value="SYNTHETIC">合成黄金体模</option>
                  </select>
                </label>

                <div className="space-y-2">
                  <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={hasGroundTruth}
                      onChange={(e) => setHasGroundTruth(e.target.checked)}
                      className="h-3.5 w-3.5 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                    />
                    <span>具备专家参考掩码（GT），需核查 3D Dice/IoU 对比记录</span>
                  </label>
                  <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={requireDeidAudit}
                      onChange={(e) => setRequireDeidAudit(e.target.checked)}
                      className="h-3.5 w-3.5 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                    />
                    <span>要求校验 DICOM 脱敏报告（deid_report）留痕</span>
                  </label>
                </div>

                <label className="block space-y-1 text-xs font-medium text-slate-700">
                  复现基线说明
                  <input
                    value={reproNote}
                    onChange={(e) => setReproNote(e.target.value)}
                    placeholder="如 冻结 ct_bone_recon v1 参数作为对照组"
                    className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                  />
                </label>
              </div>
            )}

            <label className="block space-y-1 text-xs font-medium text-slate-700">
              核验与参数复核备注（持久化留存，严禁明文 PHI）
              <textarea
                rows={3}
                value={findings}
                onChange={(e) => setFindings(e.target.value)}
                placeholder="记录去床残留、孔洞位置、阈值微调依据或交接说明..."
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
              />
            </label>

            <Button
              variant="primary"
              size="md"
              className="w-full"
              loading={generatePlanMutation.isPending}
              onClick={() => {
                setStatusMsg(null);
                generatePlanMutation.mutate();
              }}
            >
              <ShieldCheck className="h-4 w-4" />
              保存并执行质控预检
            </Button>
          </Card>

          {/* Rule Engine QC Output Card */}
          <Card className="space-y-3 p-5">
            <div className="flex items-center justify-between gap-2">
              <h3 className="m-0 text-[15px] font-semibold text-slate-900">离线质控预检结论</h3>
              <Badge variant={refPlan ? gradeBadgeVariant(rulePlan?.severity_grade) : "neutral"}>
                {rulePlan?.severity_grade ?? "待执行"}
              </Badge>
            </div>

            {!rulePlan ? (
              <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-4 py-6 text-center text-xs text-slate-400">
                点击「保存并执行质控预检」，系统将基于真实的体素间距、HU 有效性、水密性、面数与对比评测记录生成确定性检查结果。
              </div>
            ) : (
              <div className="space-y-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-sky-50/80 px-3 py-2 ring-1 ring-inset ring-sky-200/70">
                  <span className="font-semibold text-sky-900">
                    判定：{rulePlan.grade_label ?? rulePlan.severity_grade}
                  </span>
                  <span className="mono text-[10px] text-sky-700">
                    {refPlan.generated_at ? new Date(refPlan.generated_at).toLocaleString() : ""}
                  </span>
                </div>

                {rulePlan.summary && (
                  <p className="m-0 leading-relaxed text-slate-700">{rulePlan.summary}</p>
                )}

                {rulePlan.risk_flags && rulePlan.risk_flags.length > 0 && (
                  <div className="space-y-1 rounded-lg border border-amber-200 bg-amber-50/80 p-3">
                    <div className="flex items-center gap-1.5 font-semibold text-amber-800">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      质控预警与阻断项
                    </div>
                    <ul className="m-0 list-disc space-y-0.5 pl-4 text-amber-900">
                      {rulePlan.risk_flags.map((f, idx) => (
                        <li key={idx}>{f}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {rulePlan.imaging_highlights && rulePlan.imaging_highlights.length > 0 && (
                  <div>
                    <div className="mb-1 font-semibold text-slate-800">影像与几何指标摘要</div>
                    <ul className="m-0 list-disc space-y-0.5 pl-4 text-slate-600">
                      {rulePlan.imaging_highlights.map((h, idx) => (
                        <li key={idx}>{h}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {rulePlan.action_items && rulePlan.action_items.length > 0 && (
                  <div>
                    <div className="mb-1 font-semibold text-slate-800">建议排查与复核动作</div>
                    <ul className="m-0 list-disc space-y-0.5 pl-4 text-slate-600">
                      {rulePlan.action_items.map((a, idx) => (
                        <li key={idx}>{a}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-500">
                  <span>执行方式：离线确定性规则引擎（零外部大模型依赖）</span>
                  <Badge variant="neutral">RULE</Badge>
                </div>

                {refPlan.disclaimer && (
                  <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 text-[11px] leading-relaxed text-slate-500">
                    <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <span>{refPlan.disclaimer}</span>
                  </div>
                )}
              </div>
            )}
          </Card>
          {/* Gate 2 QC Review Panel bound to Primary Run */}
          {record.primary_run_detail && (
            <ReviewPanel
              runId={record.primary_run_detail.id}
              runStatus={record.primary_run_detail.status}
              runTriggeredBy={record.primary_run_detail.triggered_by}
              recordId={record.id}
              currentRasCoords={crosshairRas}
              onStatusChanged={() => {
                void queryClient.invalidateQueries({ queryKey: ["clinical-record", recordId] });
              }}
            />
          )}

          {/* Record-scoped QC Consultation Thread (3s polling) */}
          <ConsultationPanel
            scopeType="RECORD"
            scopeId={record.id}
            screenshotArtifacts={(record.primary_run_detail?.run_artifacts ?? []).filter(
              (a) => a.artifact_type === "SCREENSHOT_PNG",
            )}
          />
        </div>
      </div>
    </div>
  );
}
