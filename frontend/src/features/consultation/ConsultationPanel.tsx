import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Download,
  Image as ImageIcon,
  MessageSquare,
  Send,
} from "lucide-react";
import {
  apiClient,
  downloadArtifactFile,
  extractErrorMessage,
  type ArtifactRead,
} from "../../api/client";
import { ROLE_LABELS } from "../../components/layout/SidebarLayout";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../../components/ui/Card";

interface ConsultationPanelProps {
  scopeType: "RECORD" | "PROJECT";
  scopeId: string;
  screenshotArtifacts?: ArtifactRead[];
}

export function ConsultationPanel({
  scopeType,
  scopeId,
  screenshotArtifacts = [],
}: ConsultationPanelProps) {
  const queryClient = useQueryClient();
  const [content, setContent] = useState("");
  const [selectedShotId, setSelectedShotId] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  // 3s polling while panel is active; automatically pauses when tab is hidden.
  const messagesQuery = useQuery({
    queryKey: ["consultation-messages", scopeType, scopeId],
    enabled: Boolean(scopeId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/consultations/messages", {
        params: {
          query: {
            scope_type: scopeType,
            scope_id: scopeId,
            limit: 100,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载质控讨论记录失败"));
      return data;
    },
    refetchInterval: 3000,
    refetchIntervalInBackground: false,
  });

  const sendMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/consultations/messages", {
        body: {
          scope_type: scopeType,
          scope_id: scopeId,
          msg_type: selectedShotId ? "SNAPSHOT_REF" : "TEXT",
          content: content.trim(),
          attachment_artifact_id: selectedShotId || null,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "发送讨论失败"));
      return data;
    },
    onSuccess: () => {
      setContent("");
      setSelectedShotId("");
      setErrMsg(null);
      void queryClient.invalidateQueries({
        queryKey: ["consultation-messages", scopeType, scopeId],
      });
      void queryClient.invalidateQueries({ queryKey: ["notifications-unread"] });
    },
    onError: (err) => {
      setErrMsg(err instanceof Error ? err.message : "发送讨论失败");
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim()) return;
    setErrMsg(null);
    sendMutation.mutate();
  };

  const items = messagesQuery.data?.items ?? [];

  return (
    <Card>
      <CardHeader className="px-4 py-3">
        <div className="flex items-center gap-2">
          <MessageSquare className="h-4 w-4 text-sky-600" />
          <CardTitle>质控协同讨论流</CardTitle>
          <span className="mono rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
            {messagesQuery.data?.total ?? 0}
          </span>
        </div>
        <span className="text-[11px] text-slate-400">3s 增量同步 · 严禁明文 PHI</span>
      </CardHeader>

      <div className="space-y-3 p-4 text-xs">
        {errMsg && (
          <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-700">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            <span>{errMsg}</span>
          </div>
        )}

        <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
          {messagesQuery.isLoading && (
            <div className="py-6 text-center text-slate-400">正在加载讨论记录...</div>
          )}
          {!messagesQuery.isLoading && items.length === 0 && (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-3 py-5 text-center text-slate-400">
              暂无质控讨论记录。围绕本委托单的阈值调整、返工说明或截图核验可在此留痕。
            </div>
          )}
          {items.map((m) => (
            <div
              key={m.id}
              className="rounded-lg border border-slate-200 bg-slate-50/60 p-2.5"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5">
                  <span className="font-semibold text-slate-900">
                    {m.sender_name ?? "成员"}
                  </span>
                  {m.sender_role && (
                    <Badge variant="neutral">
                      {ROLE_LABELS[m.sender_role] ?? m.sender_role}
                    </Badge>
                  )}
                </div>
                <span className="text-[10px] text-slate-400">
                  {new Date(m.created_at).toLocaleString()}
                </span>
              </div>
              <p className="mt-1.5 mb-0 whitespace-pre-wrap leading-relaxed text-slate-700">
                {m.content}
              </p>
              {m.attachment_artifact_id && (
                <div className="mt-2 flex items-center justify-between gap-2 rounded-md border border-sky-200/80 bg-sky-50/60 px-2.5 py-1.5 text-[11px] text-sky-900">
                  <span className="flex items-center gap-1.5 truncate">
                    <ImageIcon className="h-3.5 w-3.5 shrink-0 text-sky-600" />
                    <span className="truncate">
                      引用快照：{m.attachment_caption ?? m.attachment_artifact_id.slice(0, 8)}
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      void downloadArtifactFile(
                        m.attachment_artifact_id!,
                        `snapshot_${m.attachment_artifact_id!.slice(0, 8)}.png`,
                      )
                    }
                    className="inline-flex shrink-0 items-center gap-1 font-medium text-sky-700 hover:underline"
                  >
                    <Download className="h-3 w-3" />
                    查看
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="space-y-2 border-t border-slate-100 pt-3">
          {screenshotArtifacts.length > 0 && (
            <select
              aria-label="引用已存档截图"
              value={selectedShotId}
              onChange={(e) => setSelectedShotId(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700"
            >
              <option value="">不附带截图快照（纯文本）</option>
              {screenshotArtifacts.map((s) => {
                const meta = (s.artifact_metadata ?? {}) as { caption?: string };
                return (
                  <option key={s.id} value={s.id}>
                    引用截图：{meta.caption || s.id.slice(0, 8)}
                  </option>
                );
              })}
            </select>
          )}
          <div className="flex gap-2">
            <input
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="输入质控复核沟通、返工确认或参数说明..."
              className="flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
            />
            <Button
              type="submit"
              variant="primary"
              size="xs"
              loading={sendMutation.isPending}
              disabled={!content.trim()}
            >
              <Send className="h-3.5 w-3.5" />
              发送
            </Button>
          </div>
        </form>
      </div>
    </Card>
  );
}
