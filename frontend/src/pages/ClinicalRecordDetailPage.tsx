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
  Sparkles,
  Workflow,
} from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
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

const FATAL_INJURY_OPTIONS = [
  "气道完全梗阻",
  "张力性气胸",
  "大量血胸/活动性大出血",
  "心脏压塞",
  "连枷胸伴严重呼衰",
];

export function ClinicalRecordDetailPage() {
  const { recordId } = useParams<{ recordId: string }>();
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);
  const queryClient = useQueryClient();

  const [scaleType, setScaleType] = useState<"thoracic_bone_preop" | "trauma_triage">(
    "thoracic_bone_preop",
  );
  // Preop assessment fields
  const [focusArea, setFocusArea] = useState("");
  const [surgicalGoal, setSurgicalGoal] = useState("");
  const [lesionComplexity, setLesionComplexity] = useState("MODERATE");
  const [boneQuality, setBoneQuality] = useState("NORMAL");
  // Trauma triage fields
  const [fatalInjuries, setFatalInjuries] = useState<string[]>([]);
  const [avpu, setAvpu] = useState("A");
  const [sbpMmhg, setSbpMmhg] = useState("");
  const [hrBpm, setHrBpm] = useState("");
  const [rrBpm, setRrBpm] = useState("");

  const [findings, setFindings] = useState("");
  const [bindVolumeId, setBindVolumeId] = useState("");
  const [bindRunId, setBindRunId] = useState("");
  const [statusMsg, setStatusMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const detailQuery = useQuery({
    queryKey: ["clinical-record", recordId],
    enabled: Boolean(recordId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/clinical-records/{record_id}", {
        params: { path: { record_id: recordId! } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载临床记录详情失败"));
      return data;
    },
  });

  const record = detailQuery.data;

  // Populate form once record loads
  useEffect(() => {
    if (!record) return;
    const assess = (record.clinical_assessment ?? {}) as Record<string, unknown>;
    const st =
      assess.scale_type === "trauma_triage" ? "trauma_triage" : "thoracic_bone_preop";
    setScaleType(st);
    setFocusArea(String(assess.focus_area ?? record.anatomy_region ?? ""));
    setSurgicalGoal(String(assess.surgical_goal ?? record.clinical_purpose ?? ""));
    setLesionComplexity(String(assess.lesion_complexity ?? "MODERATE"));
    setBoneQuality(String(assess.bone_quality ?? "NORMAL"));
    setFatalInjuries(Array.isArray(assess.fatal_injuries) ? assess.fatal_injuries.map(String) : []);
    setAvpu(String(assess.avpu ?? "A"));
    setSbpMmhg(assess.sbp_mmhg != null ? String(assess.sbp_mmhg) : "");
    setHrBpm(assess.hr_bpm != null ? String(assess.hr_bpm) : "");
    setRrBpm(assess.rr_bpm != null ? String(assess.rr_bpm) : "");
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
    if (scaleType === "trauma_triage") {
      return {
        scale_type: "trauma_triage",
        fatal_injuries: fatalInjuries,
        avpu,
        sbp_mmhg: sbpMmhg ? Number(sbpMmhg) : null,
        hr_bpm: hrBpm ? Number(hrBpm) : null,
        rr_bpm: rrBpm ? Number(rrBpm) : null,
      };
    }
    return {
      scale_type: "thoracic_bone_preop",
      focus_area: focusArea.trim(),
      surgical_goal: surgicalGoal.trim(),
      lesion_complexity: lesionComplexity,
      bone_quality: boneQuality,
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
      setStatusMsg({ type: "ok", text: "已更新绑定影像与主重建 Run。" });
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
      if (error || !data) throw new Error(extractErrorMessage(error, "生成规则参考建议失败"));
      return data;
    },
    onSuccess: () => {
      setStatusMsg({ type: "ok", text: "临床评估已保存，规则引擎参考建议已持久化入库。" });
      void queryClient.invalidateQueries({ queryKey: ["clinical-record", recordId] });
    },
    onError: (err) =>
      setStatusMsg({ type: "err", text: err instanceof Error ? err.message : "生成建议失败" }),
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
        正在加载一体化诊疗工作台...
      </div>
    );
  }
  if (detailQuery.error || !record) {
    return (
      <div className="mx-auto max-w-[1440px] px-6 py-12">
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{detailQuery.error?.message ?? "未找到该临床记录"}</span>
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
              {record.patient_alias ? `${record.patient_alias} (${record.patient_anon_code})` : "未绑定患者"}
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

      {/* Split Workspace: Left 7 cols Dark Diagnostic Viewport | Right 5 cols Assessment & Rule Plan */}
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

        {/* Right: Structured Assessment + Persistent Rule-Engine Reference Plan */}
        <div className="space-y-4 xl:col-span-5">
          <Card className="space-y-4 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="m-0 text-[15px] font-semibold text-slate-900">结构化临床评估</h2>
              <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setScaleType("thoracic_bone_preop")}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    scaleType === "thoracic_bone_preop"
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-500"
                  }`}
                >
                  胸部术前评估
                </button>
                <button
                  type="button"
                  onClick={() => setScaleType("trauma_triage")}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    scaleType === "trauma_triage"
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-500"
                  }`}
                >
                  创伤急救 Ⅰ~Ⅴ 级
                </button>
              </div>
            </div>

            {scaleType === "thoracic_bone_preop" ? (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    重点关注区域
                    <input
                      value={focusArea}
                      onChange={(e) => setFocusArea(e.target.value)}
                      placeholder="如 右侧第4-6肋"
                      className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    />
                  </label>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    规划目标
                    <input
                      value={surgicalGoal}
                      onChange={(e) => setSurgicalGoal(e.target.value)}
                      placeholder="如 内固定钢板塑形"
                      className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    />
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    病灶/解剖复杂度
                    <select
                      value={lesionComplexity}
                      onChange={(e) => setLesionComplexity(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    >
                      <option value="LOW">常规（LOW）</option>
                      <option value="MODERATE">中等（MODERATE）</option>
                      <option value="HIGH">高复杂度（HIGH）</option>
                    </select>
                  </label>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    骨质评估
                    <select
                      value={boneQuality}
                      onChange={(e) => setBoneQuality(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                    >
                      <option value="NORMAL">正常</option>
                      <option value="OSTEOPENIA">骨量减少</option>
                      <option value="OSTEOPOROSIS">骨质疏松</option>
                    </select>
                  </label>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div>
                  <div className="mb-1.5 text-xs font-medium text-slate-700">
                    即刻致命伤（单项否决 → Ⅰ级）
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {FATAL_INJURY_OPTIONS.map((opt) => {
                      const active = fatalInjuries.includes(opt);
                      return (
                        <button
                          key={opt}
                          type="button"
                          onClick={() =>
                            setFatalInjuries((prev) =>
                              prev.includes(opt) ? prev.filter((x) => x !== opt) : [...prev, opt],
                            )
                          }
                          className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                            active
                              ? "border-rose-300 bg-rose-50 text-rose-700"
                              : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                          }`}
                        >
                          {opt}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    AVPU 意识
                    <select
                      value={avpu}
                      onChange={(e) => setAvpu(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs focus:border-sky-500 focus:outline-none"
                    >
                      <option value="A">A 清醒</option>
                      <option value="V">V 呼应</option>
                      <option value="P">P 痛应</option>
                      <option value="U">U 无应</option>
                    </select>
                  </label>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    SBP (mmHg)
                    <input
                      type="number"
                      value={sbpMmhg}
                      onChange={(e) => setSbpMmhg(e.target.value)}
                      placeholder="120"
                      className="mono w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs focus:border-sky-500 focus:outline-none"
                    />
                  </label>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    HR (bpm)
                    <input
                      type="number"
                      value={hrBpm}
                      onChange={(e) => setHrBpm(e.target.value)}
                      placeholder="80"
                      className="mono w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs focus:border-sky-500 focus:outline-none"
                    />
                  </label>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    RR (次/分)
                    <input
                      type="number"
                      value={rrBpm}
                      onChange={(e) => setRrBpm(e.target.value)}
                      placeholder="16"
                      className="mono w-full rounded-lg border border-slate-200 px-2 py-1.5 text-xs focus:border-sky-500 focus:outline-none"
                    />
                  </label>
                </div>
              </div>
            )}

            <label className="block space-y-1 text-xs font-medium text-slate-700">
              临床分析结论（持久化留存，严禁明文 PHI）
              <textarea
                rows={3}
                value={findings}
                onChange={(e) => setFindings(e.target.value)}
                placeholder="记录影像阅读关键所见、手术入路考量与需技师重点核查的区域..."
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
              <Sparkles className="h-4 w-4" />
              保存评估并生成规则参考建议
            </Button>
          </Card>

          {/* Rule-Engine Reference Plan Card (Phase 5a will add LLM API left channel) */}
          <Card className="space-y-3 p-5">
            <div className="flex items-center justify-between gap-2">
              <h3 className="m-0 text-[15px] font-semibold text-slate-900">规则引擎参考建议</h3>
              <Badge variant={refPlan ? "success" : "neutral"}>
                {refPlan ? "已持久化" : "待生成"}
              </Badge>
            </div>

            {!rulePlan ? (
              <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-4 py-6 text-center text-xs text-slate-400">
                填写上方临床评估并点击「保存评估并生成规则参考建议」，结果将实时持久化入库（Phase 5a 将并行启用 LLM API 深度建议通道）。
              </div>
            ) : (
              <div className="space-y-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-sky-50/80 px-3 py-2 ring-1 ring-inset ring-sky-200/70">
                  <span className="font-semibold text-sky-900">
                    分级结论：{rulePlan.grade_label ?? rulePlan.severity_grade}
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
                      风险与质控预警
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
                    <div className="mb-1 font-semibold text-slate-800">建议核验与处置步骤</div>
                    <ul className="m-0 list-disc space-y-0.5 pl-4 text-slate-600">
                      {rulePlan.action_items.map((a, idx) => (
                        <li key={idx}>{a}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-500">
                  <span>LLM 智能建议通道：预留接口（Phase 5a 启用）</span>
                  <Badge variant="neutral">{refPlan.llm_status ?? "DISABLED"}</Badge>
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
        </div>
      </div>
    </div>
  );
}
