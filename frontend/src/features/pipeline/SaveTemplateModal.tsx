import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient, extractErrorMessage, type TemplateRead } from "../../api/client";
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
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <h3 style={{ margin: "0 0 6px" }}>保存为新版本模板</h3>
        <p style={{ fontSize: 12, color: "var(--muted)", margin: "0 0 14px", lineHeight: 1.5 }}>
          模板版本发布后不可变。使用相同的 <code className="mono">template_key</code> 将自动递增发布为下一版本（v+1）；输入新的 key 则创建新模板（v1）。
        </p>

        {errorMsg && <div className="error-banner">{errorMsg}</div>}

        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <label style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13 }}>
            <span>模板标识（template_key）</span>
            <input
              value={templateKey}
              onChange={(e) => setTemplateKey(e.target.value)}
              placeholder="如 ct_bone_custom"
              className="mono"
            />
          </label>

          <label style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13 }}>
            <span>模板中文名称</span>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如 CT 骨骼重建（高平滑定制）"
            />
          </label>
        </div>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 18 }}>
          <button type="button" onClick={onClose} disabled={saveMutation.isPending}>
            取消
          </button>
          <button
            type="button"
            className="primary"
            disabled={saveMutation.isPending}
            onClick={() => saveMutation.mutate()}
          >
            {saveMutation.isPending ? "正在保存..." : "确认保存"}
          </button>
        </div>
      </div>
    </div>
  );
}
