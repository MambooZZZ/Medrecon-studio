import React, { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import {
  Activity,
  AlertCircle,
  Box,
  Compass,
  Lock,
  ShieldCheck,
  User,
  Zap,
} from "lucide-react";
import { useAuth } from "../features/auth/AuthContext";
import { Button } from "../components/ui/Button";

export function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) {
    return <Navigate to="/dashboard" replace />;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username.trim(), password);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "登录失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#f6f8fb] lg:grid lg:grid-cols-12">
      {/* Left clinical dark showcase */}
      <div className="relative hidden overflow-hidden bg-[#0b1220] text-white lg:col-span-7 lg:flex lg:flex-col lg:justify-between lg:p-12 medical-grid-bg">
        <div className="pointer-events-none absolute -top-32 -right-32 h-96 w-96 rounded-full bg-sky-500/15 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-24 -left-24 h-80 w-80 rounded-full bg-emerald-500/10 blur-3xl" />

        <div className="relative z-10 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-500/20 ring-1 ring-sky-400/40">
            <Activity className="h-5 w-5 text-sky-300" />
          </div>
          <div>
            <div className="text-base font-bold tracking-tight text-white">MedRecon Studio</div>
            <div className="text-xs text-slate-400">Clinical Imaging & 3D Reconstruction</div>
          </div>
        </div>

        <div className="relative z-10 max-w-xl">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full bg-white/5 px-3 py-1 text-xs font-medium text-sky-300 ring-1 ring-white/10">
            <ShieldCheck className="h-3.5 w-3.5" />
            v3.1 · 可复现三维重建与质控工作台
          </div>
          <h1 className="m-0 text-3xl font-bold leading-snug tracking-tight text-white xl:text-[34px]">
            CT 影像三维重建与
            <br />
            <span className="text-sky-400">可复现质控</span>工作台
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-slate-300">
            面向影像后处理技师、医工科研团队与教学协作，将脱敏入库质检、可视化 DAG 编排、节点级缓存复现与同坐标 2D/3D 核验串联为可审计工程闭环。
          </p>

          <div className="mt-8 grid gap-3">
            <div className="flex items-start gap-3 rounded-xl border border-white/10 bg-white/[0.04] p-3.5 backdrop-blur-xs">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-sky-500/15 text-sky-300">
                <Compass className="h-4 w-4" />
              </div>
              <div>
                <div className="text-sm font-semibold text-white">RAS+ 毫米世界坐标统一</div>
                <div className="mt-0.5 text-xs text-slate-400">
                  体数据、离散标签掩码与 SPACE=RAS 二进制 STL 零转换重合，兼容 3D Slicer 交叉核对。
                </div>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-xl border border-white/10 bg-white/[0.04] p-3.5 backdrop-blur-xs">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-300">
                <Zap className="h-4 w-4" />
              </div>
              <div>
                <div className="text-sm font-semibold text-white">DAG 内容寻址缓存与双队列调度</div>
                <div className="mt-0.5 text-xs text-slate-400">
                  修改后序平滑参数重跑时，前序分割与重建节点 0 ms 复用结果，PostgreSQL 单源状态可恢复。
                </div>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-xl border border-white/10 bg-white/[0.04] p-3.5 backdrop-blur-xs">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-amber-500/15 text-amber-300">
                <Box className="h-4 w-4" />
              </div>
              <div>
                <div className="text-sm font-semibold text-white">NiiVue 2D/3D 一体化同坐标核验</div>
                <div className="mt-0.5 text-xs text-slate-400">
                  放射学视角平滑三视图、离散掩码着色与 2 mm 网格交线投影，指标与产物鉴权导出。
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="relative z-10 text-xs leading-relaxed text-slate-400">
          合规声明：本平台用于影像后处理质控、科研复现、教学与术前规划参考，不构成医疗器械诊断或治疗决策；对外交付前须经具备资质的人员核验。
        </div>
      </div>

      {/* Right clean white login form */}
      <div className="flex min-h-screen items-center justify-center p-6 sm:p-10 lg:col-span-5">
        <div className="w-full max-w-md rounded-2xl border border-slate-200/90 bg-white p-8 shadow-sm">
          <div className="mb-6 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-600 text-white">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-bold text-slate-900">MedRecon Studio</div>
              <div className="text-[11px] text-slate-500">v3.1</div>
            </div>
          </div>

          <div>
            <h2 className="m-0 text-2xl font-bold tracking-tight text-slate-900">登录工作台</h2>
            <p className="mt-1.5 text-sm text-slate-500">
              请输入项目或实验演示账号继续访问
            </p>
          </div>

          {error && (
            <div className="mt-5 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">用户名</span>
              <div className="relative">
                <User className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  name="username"
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="例如 admin / reviewer"
                  required
                  className="w-full rounded-lg border border-slate-200 bg-white py-2.5 pr-3 pl-9 text-sm text-slate-900 placeholder:text-slate-400 transition-colors focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/20"
                />
              </div>
            </label>

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">密码</span>
              <div className="relative">
                <Lock className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="请输入密码"
                  required
                  className="w-full rounded-lg border border-slate-200 bg-white py-2.5 pr-3 pl-9 text-sm text-slate-900 placeholder:text-slate-400 transition-colors focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/20"
                />
              </div>
            </label>

            <Button
              variant="primary"
              size="md"
              type="submit"
              loading={submitting}
              className="mt-2 w-full py-2.5"
            >
              {submitting ? "正在验证身份..." : "登 录"}
            </Button>
          </form>

          <div className="mt-6 rounded-lg border border-slate-100 bg-slate-50/80 px-3.5 py-2.5 text-[11px] leading-relaxed text-slate-500">
            <span className="font-medium text-slate-700">角色说明：</span>
            管理员（ADMIN）与重建技师（RESEARCHER）可执行入库、DAG 编排与对比评测；质控审阅员（REVIEWER）负责核验阅片与后续门禁签收；需求发起方（CLINICIAN）可提交委托单并查看授权结果。
          </div>
        </div>
      </div>
    </div>
  );
}
