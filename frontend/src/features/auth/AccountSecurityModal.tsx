import React, { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { apiClient, extractErrorMessage } from "../../api/client";
import { useAuth } from "./AuthContext";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";

interface AccountSecurityModalProps {
  open: boolean;
  onClose: () => void;
}

export function AccountSecurityModal({ open, onClose }: AccountSecurityModalProps) {
  const { user, logout } = useAuth();
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [successText, setSuccessText] = useState<string | null>(null);

  const changePwdMutation = useMutation({
    mutationFn: async () => {
      if (newPassword.length < 8) {
        throw new Error("新密码长度至少需要 8 位");
      }
      if (newPassword !== confirmPassword) {
        throw new Error("两次输入的新密码不一致");
      }
      const { data, error } = await apiClient.POST("/api/v1/auth/change-password", {
        body: {
          old_password: oldPassword,
          new_password: newPassword,
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "修改密码失败"));
      return data;
    },
    onSuccess: (res) => {
      setErrorText(null);
      setSuccessText(res.message);
      setOldPassword("");
      setNewPassword("");
      setConfirmPassword("");
      window.setTimeout(() => {
        onClose();
        logout();
      }, 900);
    },
    onError: (err) => {
      setSuccessText(null);
      setErrorText(err instanceof Error ? err.message : "修改密码失败");
    },
  });

  const logoutAllMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/auth/logout-all");
      if (error || !data) throw new Error(extractErrorMessage(error, "退出所有设备失败"));
      return data;
    },
    onSuccess: (res) => {
      setErrorText(null);
      setSuccessText(res.message);
      window.setTimeout(() => {
        onClose();
        logout();
      }, 700);
    },
    onError: (err) => {
      setSuccessText(null);
      setErrorText(err instanceof Error ? err.message : "操作失败");
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setErrorText(null);
    setSuccessText(null);
    changePwdMutation.mutate();
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="账户安全设置"
      description={`${user?.display_name || user?.username || ""}（${user?.username || ""}）· 仅支持自主改密与注销全部活跃会话`}
    >
      <div className="space-y-5">
        {errorText && (
          <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{errorText}</span>
          </div>
        )}
        {successText && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{successText}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
            <KeyRound className="h-3.5 w-3.5 text-sky-600" />
            自主修改密码
          </div>
          <label className="block space-y-1 text-xs text-slate-600">
            <span>当前密码</span>
            <input
              type="password"
              required
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="block space-y-1 text-xs text-slate-600">
            <span>新密码（至少 8 位）</span>
            <input
              type="password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="block space-y-1 text-xs text-slate-600">
            <span>确认新密码</span>
            <input
              type="password"
              required
              minLength={8}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <div className="flex justify-end pt-1">
            <Button type="submit" variant="primary" size="sm" loading={changePwdMutation.isPending}>
              <ShieldCheck className="h-3.5 w-3.5" />
              保存新密码
            </Button>
          </div>
        </form>

        <div className="border-t border-slate-200 pt-4">
          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="text-xs font-semibold text-slate-800">退出所有设备</div>
              <p className="mt-0.5 mb-0 text-[11px] text-slate-500">
                刷新会话有效时间戳，立即吊销所有已签发的浏览器 JWT 凭证。
              </p>
            </div>
            <Button
              type="button"
              variant="danger"
              size="sm"
              loading={logoutAllMutation.isPending}
              onClick={() => logoutAllMutation.mutate()}
            >
              <LogOut className="h-3.5 w-3.5" />
              全部下线
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
