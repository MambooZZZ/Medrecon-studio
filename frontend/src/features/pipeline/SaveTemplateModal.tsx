import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Layers, X } from "lucide-react";
import { apiClient, extractErrorMessage, type TemplateRead } from "../../api/client";
import { Button } from "../../components/ui/Button";
import type { DagDefinition } from "./types";

interface SaveTemplateModalProps {
  open: boolean;
  defaultTemplateKey: string;
  defaultName: string;
  dagDefinition: DagDefinition;
  onClose: () => void;
  onSaved: (template: TemplateRead) => void;
}

export function SaveTemplateModal({
  open,
  defaultTemplateKey,
  defaultName,
  dagDefinition,
  onClose,
  onSaved,
}: SaveTemplateModalProps) {
  const queryClient = useQueryClient();
  const [templateKey, setTemplateKey] = useState<string>(defaultTemplateKey);
  const [name, setName] = useState<string>(defaultName);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const saveMutation = useMutation({
    mutationFn: async () => {
      const cleanKey = templateKey.trim();
      const cleanName = name.trim();
      if (!cleanKey) {
        throw new Error("请填写 template_key（例如 ct_bone_custom）");
      }
      if (!cleanName) {
        throw new Error("请填写模板名称");
      }
      const { data, error } = await apiClient.POST("/api/v1/templates", {
        body: {
          template_key: cleanKey,
          name: cleanName,
          dag_definition: dagDefinition as unknown as Record<string, unknown>,
        },
      });
      if (error || !data) {
        throw new Error(extractErrorMessage(error, "保存模板失败"));
      }
      return data;
    },
    onSuccess: (created) => {
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["templates"] });
      void queryClient.invalidateQueries({ queryKey: ["template-versions", created.template_key] });
      onSaved(created);
      onClose();
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "保存模板失败");
    },
  });

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-50 text-sky-600 ring-1 ring-sky-100">
              <Layers className="h-4.5 w-4.5" />
            </div>
            <div>
              <h3 className="m-0 text-base font-bold text-slate-900">保存为新版本模板</h3>
              <p className="m-0 text-xs text-slate-500">不可变版本化管理</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mb-4 rounded-lg bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-500 ring-1 ring-inset ring-slate-100">
          使用相同的 <code className="mono font-medium text-slate-700">template_key</code> 将自动递增发布为下一版本（v+1）；输入新的 key 则创建新模板（v1）。
        </p>

        {errorMsg && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        <div className="space-y-3.5">
          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-slate-700">模板标识（template_key）</span>
            <input
              value={templateKey}
              onChange={(e) => setTemplateKey(e.target.value)}
              placeholder="如 ct_bone_custom"
              className="mono w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/20"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-slate-700">模板中文名称</span>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如 CT 骨骼重建（高平滑定制）"
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/20"
            />
          </label>
        </div>

        <div className="mt-6 flex items-center justify-end gap-2">
          <Button variant="secondary" size="md" onClick={onClose} disabled={saveMutation.isPending}>
            取消
          </Button>
          <Button
            variant="primary"
            size="md"
            loading={saveMutation.isPending}
            onClick={() => saveMutation.mutate()}
          >
            {saveMutation.isPending ? "正在保存..." : "确认保存"}
          </Button>
        </div>
      </div>
    </div>
  );
}
