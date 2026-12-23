import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Database,
  HardDrive,
  RefreshCw,
  Server,
  Sliders,
} from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardHeader, CardTitle } from "../components/ui/Card";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function AdminOpsPage() {
  const queryClient = useQueryClient();

  const [slaHours, setSlaHours] = useState("4");
  const [orgTitle, setOrgTitle] = useState("");
  const [boneWl, setBoneWl] = useState("400");
  const [boneWw, setBoneWw] = useState("1800");
  const [lungWl, setLungWl] = useState("-600");
  const [lungWw, setLungWw] = useState("1500");
  const [softWl, setSoftWl] = useState("40");
  const [softWw, setSoftWw] = useState("400");
  const [saveMsg, setSaveMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const opsQuery = useQuery({
    queryKey: ["ops-overview"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/ops/overview");
      if (error || !data) throw new Error(extractErrorMessage(error, "加载运维概览失败"));
      return data;
    },
    refetchInterval: 15000,
  });

  const settingsQuery = useQuery({
    queryKey: ["system-settings"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/settings");
      if (error || !data) throw new Error(extractErrorMessage(error, "加载系统参数失败"));
      return data;
    },
  });

  useEffect(() => {
    const list = settingsQuery.data;
    if (!list) return;
    const byKey = new Map(list.map((s) => [s.key, s.value]));
    if (byKey.has("urgent_sla_hours")) {
      setSlaHours(String(byKey.get("urgent_sla_hours")));
    }
    if (byKey.has("report_org_title")) {
      setOrgTitle(String(byKey.get("report_org_title")));
    }
    const presets = byKey.get("default_window_presets") as
      | Record<string, { wl?: number; ww?: number }>
      | undefined;
    if (presets) {
      if (presets.bone) {
        if (presets.bone.wl != null) setBoneWl(String(presets.bone.wl));
        if (presets.bone.ww != null) setBoneWw(String(presets.bone.ww));
      }
      if (presets.lung) {
        if (presets.lung.wl != null) setLungWl(String(presets.lung.wl));
        if (presets.lung.ww != null) setLungWw(String(presets.lung.ww));
      }
      if (presets.soft_tissue) {
        if (presets.soft_tissue.wl != null) setSoftWl(String(presets.soft_tissue.wl));
        if (presets.soft_tissue.ww != null) setSoftWw(String(presets.soft_tissue.ww));
      }
    }
  }, [settingsQuery.data]);

  const saveSettingsMutation = useMutation({
    mutationFn: async () => {
      const parsedSla = Number(slaHours);
      if (!Number.isFinite(parsedSla) || parsedSla <= 0) {
        throw new Error("加急 SLA 小时数必须为正数");
      }
      const { data, error } = await apiClient.PATCH("/api/v1/settings", {
        body: {
          settings: {
            urgent_sla_hours: parsedSla,
            report_org_title: orgTitle.trim(),
            default_window_presets: {
              bone: { wl: Number(boneWl), ww: Number(boneWw), label: "骨窗" },
              lung: { wl: Number(lungWl), ww: Number(lungWw), label: "肺窗" },
              soft_tissue: { wl: Number(softWl), ww: Number(softWw), label: "软组织窗" },
            },
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "保存系统参数失败"));
      return data;
    },
    onSuccess: () => {
      setSaveMsg({ kind: "ok", text: "系统参数字典已保存，加急 SLA 与报告抬头实时生效。" });
      void queryClient.invalidateQueries({ queryKey: ["system-settings"] });
      void queryClient.invalidateQueries({ queryKey: ["ops-overview"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
    onError: (err) => {
      setSaveMsg({ kind: "err", text: err instanceof Error ? err.message : "保存失败" });
    },
  });

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    setSaveMsg(null);
    saveSettingsMutation.mutate();
  };

  const ops = opsQuery.data;

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">运维监控与系统参数字典</h1>
          <p className="mt-1 text-sm text-slate-500">
            实时观测组件健康、Redis 双队列深度、存储空间占用、近 24 小时失败任务，并在线维护平台参数字典
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          loading={opsQuery.isFetching}
          onClick={() => void opsQuery.refetch()}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          刷新状态
        </Button>
      </div>

      {/* Component Health & Queue KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>组件健康检查</span>
            <Server className="h-4 w-4 text-sky-600" />
          </div>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {Object.entries(ops?.checks ?? { postgres: "—", redis: "—", storage: "—" }).map(
              ([k, v]) => (
                <Badge key={k} variant={v === "ok" ? "success" : "danger"} dot>
                  {k}: {v}
                </Badge>
              ),
            )}
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Redis 双队列深度</span>
            <Activity className="h-4 w-4 text-sky-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-4">
            <div>
              <div className="text-[11px] text-slate-400">q_default</div>
              <div className="mono text-xl font-bold text-slate-900">
                {ops?.queues?.q_default ?? "—"}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-slate-400">q_compute</div>
              <div className="mono text-xl font-bold text-slate-900">
                {ops?.queues?.q_compute ?? "—"}
              </div>
            </div>
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>存储目录已用空间</span>
            <HardDrive className="h-4 w-4 text-sky-600" />
          </div>
          <div className="mono mt-1.5 text-xl font-bold text-slate-900">
            {ops ? formatBytes(ops.storage_usage_bytes) : "—"}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-400">
            共 {ops?.storage_file_count ?? 0} 个存储对象
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>门禁与运行积压</span>
            <Database className="h-4 w-4 text-sky-600" />
          </div>
          <div className="mt-2 space-y-1 text-xs text-slate-600">
            <div className="flex justify-between">
              <span>活跃运行任务</span>
              <strong className="mono text-slate-900">{ops?.active_runs_count ?? 0}</strong>
            </div>
            <div className="flex justify-between">
              <span>门禁一待脱敏复核</span>
              <strong className="mono text-amber-700">{ops?.pending_deid_volumes_count ?? 0}</strong>
            </div>
            <div className="flex justify-between">
              <span>门禁二待质控审阅</span>
              <strong className="mono text-sky-700">{ops?.pending_reviews_count ?? 0}</strong>
            </div>
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* System Settings Dictionary */}
        <Card>
          <CardHeader className="px-5 py-3.5">
            <div className="flex items-center gap-2">
              <Sliders className="h-4 w-4 text-sky-600" />
              <CardTitle>系统参数字典</CardTitle>
            </div>
          </CardHeader>
          <form onSubmit={handleSave} className="space-y-4 p-5 text-xs">
            {saveMsg && (
              <div
                className={`flex items-center gap-2 rounded-lg border px-3 py-2 ${
                  saveMsg.kind === "ok"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                    : "border-rose-200 bg-rose-50 text-rose-700"
                }`}
              >
                {saveMsg.kind === "ok" ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                ) : (
                  <AlertCircle className="h-4 w-4 shrink-0" />
                )}
                <span>{saveMsg.text}</span>
              </div>
            )}

            <label className="block space-y-1">
              <span className="font-medium text-slate-700">加急 SLA 超时预警阈值（小时）</span>
              <input
                type="number"
                step="0.5"
                min="0.5"
                max="720"
                required
                value={slaHours}
                onChange={(e) => setSlaHours(e.target.value)}
                className="mono w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
              />
              <span className="text-[11px] text-slate-400">
                委托单列表与工作台实时读取该参数判定 URGENT 委托单是否标红「SLA 超时」。
              </span>
            </label>

            <label className="block space-y-1">
              <span className="font-medium text-slate-700">离线 HTML 报告机构抬头（report_org_title）</span>
              <input
                required
                value={orgTitle}
                onChange={(e) => setOrgTitle(e.target.value)}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
              />
            </label>

            <div className="space-y-2">
              <div className="font-medium text-slate-700">默认 CT 窗宽窗位预设（WL / WW）</div>
              <div className="grid grid-cols-3 gap-2">
                <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5">
                  <div className="mb-1.5 font-semibold text-slate-700">骨窗</div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input value={boneWl} onChange={(e) => setBoneWl(e.target.value)} placeholder="WL" className="mono rounded border border-slate-200 bg-white px-2 py-1 text-xs" />
                    <input value={boneWw} onChange={(e) => setBoneWw(e.target.value)} placeholder="WW" className="mono rounded border border-slate-200 bg-white px-2 py-1 text-xs" />
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5">
                  <div className="mb-1.5 font-semibold text-slate-700">肺窗</div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input value={lungWl} onChange={(e) => setLungWl(e.target.value)} placeholder="WL" className="mono rounded border border-slate-200 bg-white px-2 py-1 text-xs" />
                    <input value={lungWw} onChange={(e) => setLungWw(e.target.value)} placeholder="WW" className="mono rounded border border-slate-200 bg-white px-2 py-1 text-xs" />
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5">
                  <div className="mb-1.5 font-semibold text-slate-700">软组织窗</div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input value={softWl} onChange={(e) => setSoftWl(e.target.value)} placeholder="WL" className="mono rounded border border-slate-200 bg-white px-2 py-1 text-xs" />
                    <input value={softWw} onChange={(e) => setSoftWw(e.target.value)} placeholder="WW" className="mono rounded border border-slate-200 bg-white px-2 py-1 text-xs" />
                  </div>
                </div>
              </div>
            </div>

            <div className="flex justify-end">
              <Button type="submit" variant="primary" size="sm" loading={saveSettingsMutation.isPending}>
                保存系统参数
              </Button>
            </div>
          </form>
        </Card>

        {/* Recent 24h Failed Runs */}
        <Card className="overflow-hidden">
          <CardHeader className="px-5 py-3.5">
            <CardTitle>近 24 小时失败任务集中排查</CardTitle>
            <Badge variant={(ops?.failed_runs_24h?.length ?? 0) > 0 ? "danger" : "success"}>
              {ops?.failed_runs_24h?.length ?? 0} 项
            </Badge>
          </CardHeader>
          <div className="divide-y divide-slate-100 p-4 text-xs">
            {(ops?.failed_runs_24h?.length ?? 0) === 0 ? (
              <div className="py-10 text-center text-slate-400">
                近 24 小时无失败的重建运行任务（入库失败病例：{ops?.failed_volumes_24h ?? 0}）。
              </div>
            ) : (
              (ops?.failed_runs_24h ?? []).map((f) => (
                <div key={f.id} className="flex items-start justify-between gap-3 py-2.5">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <Link to={`/runs/${f.id}`} className="mono font-semibold text-sky-700 hover:underline">
                        Run {f.id.slice(0, 8)}
                      </Link>
                      <span className="mono text-slate-500">{f.volume_code ?? "—"}</span>
                    </div>
                    <div className="text-rose-700">{f.error_summary ?? "执行失败"}</div>
                  </div>
                  <span className="shrink-0 text-[11px] text-slate-400">
                    {new Date(f.created_at).toLocaleString()}
                  </span>
                </div>
              ))
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
