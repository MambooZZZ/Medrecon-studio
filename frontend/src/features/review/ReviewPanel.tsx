import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  Crosshair,
  MessageSquarePlus,
  Send,
  ShieldAlert,
  ShieldCheck,
  Undo2,
} from "lucide-react";
import {
  apiClient,
  extractErrorMessage,
  type ReviewTaskRead,
} from "../../api/client";
import { canWriteRole, useAuth } from "../auth/AuthContext";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../../components/ui/Card";
import { Modal } from "../../components/ui/Modal";

export const REVIEW_STATUS_META: Record<
  string,
  { label: string; variant: "neutral" | "info" | "warning" | "success" | "danger" }
> = {
  NONE: { label: "未提审", variant: "neutral" },
  PENDING_REVIEW: { label: "待审阅", variant: "warning" },
  IN_REVIEW: { label: "审阅中", variant: "info" },
  REWORK_REQUIRED: { label: "需返工", variant: "danger" },
  APPROVED: { label: "已签收定稿", variant: "success" },
};

export const DEFECT_TYPE_LABELS: Record<string, string> = {
  TABLE_RESIDUAL: "检查床残留",
  HOLE: "表面孔洞",
  VESSEL_LEAK: "血管/软组织误连",
  OFFSET: "空间偏移",
  OTHER: "其他缺陷",
};

interface ReviewPanelProps {
  runId: string;
  runStatus: string;
  runTriggeredBy?: string | null;
  recordId?: string | null;
  currentRasCoords?: [number, number, number] | null;
  onStatusChanged?: () => void;
}

export function ReviewPanel({
  runId,
  runStatus,
  runTriggeredBy,
  recordId,
  currentRasCoords,
  onStatusChanged,
}: ReviewPanelProps) {
  const { user } = useAuth();
  const canSubmit = canWriteRole(user?.role);
  const queryClient = useQueryClient();

  const [submitAssigneeId, setSubmitAssigneeId] = useState("");
  const [submitNote, setSubmitNote] = useState("");

  const [defectType, setDefectType] = useState<
    "TABLE_RESIDUAL" | "HOLE" | "VESSEL_LEAK" | "OFFSET" | "OTHER"
  >("TABLE_RESIDUAL");
  const [severity, setSeverity] = useState<"MINOR" | "MAJOR_REWORK">("MAJOR_REWORK");
  const [rasX, setRasX] = useState("");
  const [rasY, setRasY] = useState("");
  const [rasZ, setRasZ] = useState("");
  const [commentContent, setCommentContent] = useState("");

  const [decisionNote, setDecisionNote] = useState("");
  const [transferOpen, setTransferOpen] = useState(false);
  const [transferAssigneeId, setTransferAssigneeId] = useState("");
  const [transferReason, setTransferReason] = useState("");

  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const reviewsQuery = useQuery({
    queryKey: ["reviews-by-run", runId],
    enabled: Boolean(runId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/reviews", {
        params: { query: { run_id: runId, page: 1, size: 20 } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载质控审阅记录失败"));
      return data.items;
    },
  });

  const latestTask: ReviewTaskRead | null = reviewsQuery.data?.[0] ?? null;

  const taskDetailQuery = useQuery({
    queryKey: ["review-detail", latestTask?.id ?? ""],
    enabled: Boolean(latestTask?.id),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/reviews/{review_id}", {
        params: { path: { review_id: latestTask!.id } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载审阅批注详情失败"));
      return data;
    },
  });

  const canFetchReviewers =
    user?.role === "ADMIN" || user?.role === "RESEARCHER" || user?.role === "REVIEWER";

  const reviewersQuery = useQuery({
    queryKey: ["assignable-reviewers"],
    enabled: canFetchReviewers,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/reviews/reviewers");
      if (error || !data) throw new Error(extractErrorMessage(error, "加载可指派审阅员失败"));
      return data;
    },
  });

  useEffect(() => {
    const list = reviewersQuery.data ?? [];
    if (!submitAssigneeId && list.length > 0) {
      const preferred = list.find((r) => r.role === "REVIEWER") ?? list[0];
      setSubmitAssigneeId(preferred.id);
    }
  }, [reviewersQuery.data, submitAssigneeId]);

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["reviews-by-run", runId] });
    void queryClient.invalidateQueries({ queryKey: ["review-detail"] });
    void queryClient.invalidateQueries({ queryKey: ["reviews"] });
    void queryClient.invalidateQueries({ queryKey: ["run", runId] });
    if (recordId) {
      void queryClient.invalidateQueries({ queryKey: ["clinical-record", recordId] });
    }
    void queryClient.invalidateQueries({ queryKey: ["notifications-unread"] });
    onStatusChanged?.();
  };

  const submitReviewMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/reviews", {
        body: {
          run_id: runId,
          assignee_id: submitAssigneeId,
          record_id: recordId || null,
          note: submitNote.trim() || null,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "提交质控审阅失败"));
      return data;
    },
    onSuccess: () => {
      setSubmitNote("");
      setFeedback({ kind: "ok", text: "已提交质控审阅并通知指派审阅员。" });
      invalidateAll();
    },
    onError: (err) => {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "提交质控审阅失败" });
    },
  });

  const addCommentMutation = useMutation({
    mutationFn: async () => {
      if (!latestTask) throw new Error("暂无进行中的审阅单");
      let coords: number[] | null = null;
      if (rasX.trim() !== "" || rasY.trim() !== "" || rasZ.trim() !== "") {
        const parsed = [Number(rasX), Number(rasY), Number(rasZ)];
        if (parsed.some((n) => !Number.isFinite(n))) {
          throw new Error("RAS 坐标需填写完整的 3 个数字 [x, y, z]");
        }
        coords = parsed;
      }
      const { data, error } = await apiClient.POST("/api/v1/reviews/{review_id}/comments", {
        params: { path: { review_id: latestTask.id } },
        body: {
          defect_type: defectType,
          severity,
          ras_coords: coords,
          content: commentContent.trim(),
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "登记批注失败"));
      return data;
    },
    onSuccess: () => {
      setCommentContent("");
      setFeedback({ kind: "ok", text: "已登记带空间坐标的缺陷批注。" });
      invalidateAll();
    },
    onError: (err) => {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "登记批注失败" });
    },
  });

  const decideMutation = useMutation({
    mutationFn: async (decision: "APPROVED" | "REWORK_REQUIRED") => {
      if (!latestTask) throw new Error("暂无进行中的审阅单");
      const { data, error } = await apiClient.POST("/api/v1/reviews/{review_id}/decide", {
        params: { path: { review_id: latestTask.id } },
        body: {
          decision,
          decision_note: decisionNote.trim() || null,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "提交审阅决定失败"));
      return data;
    },
    onSuccess: (updated) => {
      setDecisionNote("");
      setFeedback({
        kind: "ok",
        text:
          updated.status === "APPROVED"
            ? "已签收定稿，签核结论将自动写入离线 HTML 报告。"
            : "已打回返工并推送站内通知给重建技师。",
      });
      invalidateAll();
    },
    onError: (err) => {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "提交决定失败" });
    },
  });

  const transferMutation = useMutation({
    mutationFn: async () => {
      if (!latestTask) throw new Error("暂无进行中的审阅单");
      const { data, error } = await apiClient.POST("/api/v1/reviews/{review_id}/transfer", {
        params: { path: { review_id: latestTask.id } },
        body: {
          new_assignee_id: transferAssigneeId,
          reason: transferReason.trim() || null,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "转派失败"));
      return data;
    },
    onSuccess: () => {
      setTransferOpen(false);
      setTransferReason("");
      setFeedback({ kind: "ok", text: "审阅单已成功转派并通知新审阅员。" });
      invalidateAll();
    },
    onError: (err) => {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "转派失败" });
    },
  });

  const handlePickCrosshair = () => {
    if (!currentRasCoords) {
      setFeedback({
        kind: "err",
        text: "请先在左侧 NiiVue 阅片画布上点击移动十字线以获取 RAS (x, y, z) 坐标。",
      });
      return;
    }
    setRasX(currentRasCoords[0].toFixed(2));
    setRasY(currentRasCoords[1].toFixed(2));
    setRasZ(currentRasCoords[2].toFixed(2));
    setFeedback(null);
  };

  const isOpen =
    latestTask?.status === "PENDING_REVIEW" || latestTask?.status === "IN_REVIEW";
  const isAssignedReviewer =
    Boolean(latestTask && user) &&
    (user!.role === "ADMIN" ||
      (user!.role === "REVIEWER" && latestTask!.assignee_id === user!.id));
  const effectiveTriggerer = latestTask?.run_triggered_by ?? runTriggeredBy ?? null;
  const violatesSod =
    Boolean(user && effectiveTriggerer && user.id === effectiveTriggerer && user.role !== "ADMIN");

  const statusMeta =
    REVIEW_STATUS_META[latestTask?.status ?? "NONE"] ?? REVIEW_STATUS_META.NONE;
  const comments = taskDetailQuery.data?.comments ?? [];

  return (
    <Card>
      <CardHeader className="px-4 py-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-sky-600" />
          <CardTitle>门禁二：质控审阅与 RAS 批注</CardTitle>
          <Badge variant={statusMeta.variant} dot>
            {statusMeta.label}
          </Badge>
          {latestTask && (
            <span className="mono rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
              第 {latestTask.round_no} 轮
            </span>
          )}
        </div>
        {isOpen && isAssignedReviewer && (
          <Button
            variant="ghost"
            size="xs"
            onClick={() => {
              const others = (reviewersQuery.data ?? []).filter(
                (r) => r.id !== latestTask?.assignee_id,
              );
              setTransferAssigneeId(others[0]?.id ?? "");
              setTransferOpen(true);
            }}
          >
            <ArrowRightLeft className="h-3.5 w-3.5" />
            转派审阅员
          </Button>
        )}
      </CardHeader>

      <div className="space-y-3.5 p-4 text-xs">
        {feedback && (
          <div
            className={`flex items-center gap-2 rounded-lg border px-3 py-2 ${
              feedback.kind === "ok"
                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                : "border-rose-200 bg-rose-50 text-rose-700"
            }`}
          >
            {feedback.kind === "ok" ? (
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            ) : (
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
        )}

        {/* Submission Form when SUCCEEDED and no open review */}
        {!isOpen && canSubmit && runStatus === "SUCCEEDED" && latestTask?.status !== "APPROVED" && (
          <div className="space-y-2.5 rounded-lg border border-sky-200/80 bg-sky-50/50 p-3">
            <div className="font-semibold text-sky-900">
              {latestTask?.status === "REWORK_REQUIRED"
                ? "返工重跑后重新提交质控审阅"
                : "提交本次重建结果进行门禁二质控审阅"}
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <label className="space-y-1 text-slate-600">
                <span>指派质控审阅员</span>
                <select
                  aria-label="指派质控审阅员"
                  value={submitAssigneeId}
                  onChange={(e) => setSubmitAssigneeId(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                >
                  {(reviewersQuery.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.display_name || r.username} ({r.role === "ADMIN" ? "管理员" : "质控审阅员"})
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-slate-600">
                <span>提审说明（可选）</span>
                <input
                  value={submitNote}
                  onChange={(e) => setSubmitNote(e.target.value)}
                  placeholder="如 已完成骨骼阈值清理，请复核"
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                />
              </label>
            </div>
            <Button
              variant="primary"
              size="xs"
              loading={submitReviewMutation.isPending}
              disabled={!submitAssigneeId}
              onClick={() => {
                setFeedback(null);
                submitReviewMutation.mutate();
              }}
            >
              <Send className="h-3.5 w-3.5" />
              提交质控审阅
            </Button>
          </div>
        )}

        {!latestTask && runStatus !== "SUCCEEDED" && (
          <p className="m-0 text-slate-500">
            运行任务收敛为「已完成」后，技师可在此指派质控审阅员发起门禁二审阅。
          </p>
        )}

        {latestTask && (
          <>
            <div className="grid grid-cols-2 gap-2 rounded-lg bg-slate-50 p-2.5 text-[11px] text-slate-600">
              <div>
                提审人：<strong className="text-slate-900">{latestTask.submitted_by_name ?? "—"}</strong>
              </div>
              <div>
                指派审阅员：<strong className="text-slate-900">{latestTask.assignee_name ?? "—"}</strong>
              </div>
              <div>
                执行人：<strong className="text-slate-900">{latestTask.run_triggered_by_name ?? "—"}</strong>
              </div>
              <div>
                签核人：<strong className="text-slate-900">{latestTask.reviewed_by_name ?? "待签核"}</strong>
              </div>
              {latestTask.decision_note && (
                <div className="col-span-2 border-t border-slate-200/70 pt-1.5 text-slate-700">
                  结论意见：<strong>{latestTask.decision_note}</strong>
                </div>
              )}
            </div>

            {/* RAS Comments List */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-slate-800">
                  缺陷批注记录（{comments.length}）
                </span>
                {currentRasCoords && (
                  <span className="mono text-[11px] text-slate-500">
                    当前十字线：({currentRasCoords.map((v) => v.toFixed(2)).join(", ")}) mm
                  </span>
                )}
              </div>
              {comments.length === 0 ? (
                <div className="rounded-lg border border-dashed border-slate-200 px-3 py-3 text-center text-slate-400">
                  暂无缺陷批注
                </div>
              ) : (
                <div className="space-y-2">
                  {comments.map((c) => (
                    <div
                      key={c.id}
                      className="rounded-lg border border-slate-200 bg-white p-2.5 shadow-2xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <Badge variant={c.severity === "MAJOR_REWORK" ? "danger" : "info"}>
                            {c.severity === "MAJOR_REWORK" ? "必须返工" : "轻微提示"}
                          </Badge>
                          <span className="font-semibold text-slate-800">
                            {DEFECT_TYPE_LABELS[c.defect_type] ?? c.defect_type}
                          </span>
                          {c.ras_coords && c.ras_coords.length === 3 && (
                            <span className="mono rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-sky-700">
                              RAS ({c.ras_coords.map((v) => v.toFixed(2)).join(", ")}) mm
                            </span>
                          )}
                        </div>
                        <span className="text-[10px] text-slate-400">
                          {c.author_name ?? "—"} · {new Date(c.created_at).toLocaleString()}
                        </span>
                      </div>
                      <p className="mt-1.5 mb-0 text-slate-700">{c.content}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Add RAS Comment Form (for assigned reviewer / admin when open) */}
            {isOpen && isAssignedReviewer && (
              <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-slate-800">登记带 RAS 坐标的缺陷批注</span>
                  <Button
                    type="button"
                    variant="secondary"
                    size="xs"
                    onClick={handlePickCrosshair}
                  >
                    <Crosshair className="h-3.5 w-3.5 text-sky-600" />
                    拾取当前十字线 RAS 坐标
                  </Button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <select
                    aria-label="缺陷分类"
                    value={defectType}
                    onChange={(e) => setDefectType(e.target.value as typeof defectType)}
                    className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs text-slate-800"
                  >
                    <option value="TABLE_RESIDUAL">检查床残留</option>
                    <option value="HOLE">表面孔洞</option>
                    <option value="VESSEL_LEAK">血管/软组织误连</option>
                    <option value="OFFSET">空间偏移</option>
                    <option value="OTHER">其他缺陷</option>
                  </select>
                  <select
                    aria-label="严重度"
                    value={severity}
                    onChange={(e) => setSeverity(e.target.value as typeof severity)}
                    className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs text-slate-800"
                  >
                    <option value="MAJOR_REWORK">必须返工</option>
                    <option value="MINOR">轻微提示</option>
                  </select>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <input
                    aria-label="RAS X"
                    value={rasX}
                    onChange={(e) => setRasX(e.target.value)}
                    placeholder="RAS X (mm)"
                    className="mono rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs"
                  />
                  <input
                    aria-label="RAS Y"
                    value={rasY}
                    onChange={(e) => setRasY(e.target.value)}
                    placeholder="RAS Y (mm)"
                    className="mono rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs"
                  />
                  <input
                    aria-label="RAS Z"
                    value={rasZ}
                    onChange={(e) => setRasZ(e.target.value)}
                    placeholder="RAS Z (mm)"
                    className="mono rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs"
                  />
                </div>
                <textarea
                  rows={2}
                  value={commentContent}
                  onChange={(e) => setCommentContent(e.target.value)}
                  placeholder="描述缺陷位置、伪影表现或参数调整建议..."
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                />
                <Button
                  type="button"
                  variant="secondary"
                  size="xs"
                  loading={addCommentMutation.isPending}
                  disabled={!commentContent.trim()}
                  onClick={() => {
                    setFeedback(null);
                    addCommentMutation.mutate();
                  }}
                >
                  <MessageSquarePlus className="h-3.5 w-3.5" />
                  添加缺陷批注
                </Button>
              </div>
            )}

            {/* Decision Section */}
            {isOpen && (isAssignedReviewer || violatesSod) && (
              <div className="space-y-2.5 rounded-lg border border-slate-200 bg-white p-3">
                <div className="font-semibold text-slate-900">门禁二审阅决定</div>
                {violatesSod && (
                  <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-800">
                    <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                    <span>
                      当前账号为本重建任务执行人，受制审分离（SoD）红线约束，不可自行签收定稿（后端将拦截返回 409 SOD_VIOLATION）。
                    </span>
                  </div>
                )}
                <textarea
                  rows={2}
                  value={decisionNote}
                  onChange={(e) => setDecisionNote(e.target.value)}
                  placeholder="填写签核意见（打回返工时必填整改原因）..."
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                />
                <div className="flex flex-wrap items-center gap-2">
                  {isAssignedReviewer && (
                    <Button
                      variant="danger"
                      size="xs"
                      loading={decideMutation.isPending}
                      onClick={() => {
                        setFeedback(null);
                        decideMutation.mutate("REWORK_REQUIRED");
                      }}
                    >
                      <Undo2 className="h-3.5 w-3.5" />
                      打回返工
                    </Button>
                  )}
                  <Button
                    variant="primary"
                    size="xs"
                    loading={decideMutation.isPending}
                    disabled={violatesSod && user?.role === "REVIEWER"}
                    title={violatesSod ? "制审分离（SoD）：任务执行人不可自审签收" : undefined}
                    onClick={() => {
                      setFeedback(null);
                      decideMutation.mutate("APPROVED");
                    }}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    签收定稿
                  </Button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Transfer Modal */}
      <Modal
        open={transferOpen}
        onClose={() => setTransferOpen(false)}
        title="转派质控审阅单"
        description="将当前待审阅单移交给另一位启用中的质控审阅员，系统将自动发送站内通知。"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setTransferOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              loading={transferMutation.isPending}
              disabled={!transferAssigneeId}
              onClick={() => transferMutation.mutate()}
            >
              确认转派
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="font-medium text-slate-700">目标质控审阅员</span>
            <select
              value={transferAssigneeId}
              onChange={(e) => setTransferAssigneeId(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-800"
            >
              {(reviewersQuery.data ?? [])
                .filter((r) => r.id !== latestTask?.assignee_id)
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.display_name || r.username} ({r.role === "ADMIN" ? "管理员" : "质控审阅员"})
                  </option>
                ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="font-medium text-slate-700">转派原因（可选）</span>
            <input
              value={transferReason}
              onChange={(e) => setTransferReason(e.target.value)}
              placeholder="如 交接班或专科复核"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-800"
            />
          </label>
          {(reviewersQuery.data ?? []).filter((r) => r.id !== latestTask?.assignee_id).length ===
            0 && (
            <div className="flex items-center gap-1.5 text-amber-700">
              <AlertTriangle className="h-3.5 w-3.5" />
              <span>当前暂无其他可转派的启用审阅员。</span>
            </div>
          )}
        </div>
      </Modal>
    </Card>
  );
}
