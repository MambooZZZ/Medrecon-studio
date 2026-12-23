import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ClipboardList,
  Database,
  GitCompare,
  Plus,
  UserRound,
  Workflow,
  Zap,
} from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { useProject } from "../features/projects/ProjectContext";
import { EChartCard } from "../components/charts/EChartCard";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";

const STATUS_CN: Record<string, string> = {
  REQUESTED: "待接单",
  IMAGING_READY: "影像就绪",
  RECONSTRUCTING: "重建中",
  IN_REVIEW: "审阅中",
  PENDING_REVIEW: "待审阅",
  PENDING_DEID_REVIEW: "待脱敏复核",
  REWORK_REQUIRED: "需返工",
  APPROVED: "已签收定稿",
  DELIVERED: "已交付",
  CLOSED: "已关闭",
  QUEUED: "排队中",
  RUNNING: "运行中",
  CANCELLING: "取消中",
  SUCCEEDED: "已完成",
  FAILED: "失败",
  CANCELLED: "已取消",
};

const ROLE_SUBTITLE: Record<string, string> = {
  ADMIN: "全局运行态势、项目白名单隔离与质控效能总览",
  RESEARCHER: "待处理重建委托、异步计算进度与节点缓存效率",
  REVIEWER: "待核验重建记录、质控预检状态与统计趋势",
  CLINICIAN: "本课题委托进度、关联病例状态与定稿成果总览",
};

export function DashboardPage() {
  const { user } = useAuth();
  const { selectedProjectId, selectedProject } = useProject();
  const canWrite = canWriteRole(user?.role);
  const [days, setDays] = useState<7 | 14 | 30>(14);

  const summaryQuery = useQuery({
    queryKey: ["dashboard-summary", selectedProjectId || "all"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/dashboard/summary", {
        params: {
          query: selectedProjectId ? { project_id: selectedProjectId } : {},
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载工作台汇总失败"));
      return data;
    },
  });

  const analyticsQuery = useQuery({
    queryKey: ["dashboard-analytics", selectedProjectId || "all", days],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/dashboard/analytics", {
        params: {
          query: {
            ...(selectedProjectId ? { project_id: selectedProjectId } : {}),
            days,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载统计看板失败"));
      return data;
    },
  });

  const summary = summaryQuery.data;
  const analytics = analyticsQuery.data;

  const categoryOption: EChartsOption = useMemo(() => {
    const rows = analytics?.category_distribution ?? [];
    return {
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      grid: { left: 16, right: 20, top: 20, bottom: 28, containLabel: true },
      xAxis: {
        type: "category",
        data: rows.map((r) => r.name),
        axisLabel: { color: "#475569", fontSize: 11 },
        axisLine: { lineStyle: { color: "#cbd5e1" } },
      },
      yAxis: {
        type: "value",
        minInterval: 1,
        axisLabel: { color: "#64748b", fontSize: 11 },
        splitLine: { lineStyle: { color: "#f1f5f9" } },
      },
      series: [
        {
          name: "记录/病例数",
          type: "bar",
          barMaxWidth: 36,
          data: rows.map((r) => r.count),
          itemStyle: { color: "#0284c7", borderRadius: [6, 6, 0, 0] },
        },
      ],
    };
  }, [analytics?.category_distribution]);

  const trendOption: EChartsOption = useMemo(() => {
    const pts = analytics?.daily_trend ?? [];
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0, textStyle: { color: "#475569", fontSize: 11 } },
      grid: { left: 16, right: 16, top: 18, bottom: 38, containLabel: true },
      xAxis: {
        type: "category",
        data: pts.map((p) => p.date.slice(5)),
        axisLabel: { color: "#64748b", fontSize: 11 },
        axisLine: { lineStyle: { color: "#cbd5e1" } },
      },
      yAxis: {
        type: "value",
        minInterval: 1,
        axisLabel: { color: "#64748b", fontSize: 11 },
        splitLine: { lineStyle: { color: "#f1f5f9" } },
      },
      series: [
        {
          name: "新增病例",
          type: "line",
          smooth: true,
          data: pts.map((p) => p.volumes),
          itemStyle: { color: "#0284c7" },
          areaStyle: { color: "rgba(2,132,199,0.08)" },
        },
        {
          name: "重建运行",
          type: "line",
          smooth: true,
          data: pts.map((p) => p.runs),
          itemStyle: { color: "#059669" },
          areaStyle: { color: "rgba(5,150,105,0.08)" },
        },
      ],
    };
  }, [analytics?.daily_trend]);

  const statusOption: EChartsOption = useMemo(() => {
    const recs = analytics?.record_statuses ?? [];
    const runs = analytics?.run_statuses ?? [];
    const useRecs = recs.length > 0;
    const src = useRecs ? recs : runs;
    return {
      tooltip: { trigger: "item" },
      legend: { orient: "vertical", right: 8, top: "center", textStyle: { color: "#475569", fontSize: 11 } },
      series: [
        {
          name: useRecs ? "申请单状态" : "运行任务状态",
          type: "pie",
          radius: ["48%", "74%"],
          center: ["36%", "50%"],
          avoidLabelOverlap: true,
          label: { show: false },
          itemStyle: { borderRadius: 4, borderColor: "#fff", borderWidth: 2 },
          data: src.map((s) => ({
            name: STATUS_CN[s.status] ?? s.status,
            value: s.count,
          })),
        },
      ],
      color: ["#0284c7", "#059669", "#d97706", "#6366f1", "#e11d48", "#64748b"],
    };
  }, [analytics?.record_statuses, analytics?.run_statuses]);

  const cacheOption: EChartsOption = useMemo(() => {
    const ops = analytics?.by_operator ?? [];
    if (ops.length === 0) {
      return {
        tooltip: { trigger: "item" },
        series: [
          {
            type: "pie",
            radius: ["50%", "75%"],
            data: [
              { name: "缓存命中", value: analytics?.cache_hit_nodes ?? 0 },
              { name: "实际计算", value: analytics?.computed_nodes ?? 0 },
            ],
          },
        ],
        color: ["#059669", "#0284c7"],
      };
    }
    return {
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      legend: { bottom: 0, textStyle: { color: "#475569", fontSize: 11 } },
      grid: { left: 16, right: 16, top: 18, bottom: 38, containLabel: true },
      xAxis: {
        type: "category",
        data: ops.map((o) => o.operator_id.split(".").pop() ?? o.operator_id),
        axisLabel: { color: "#475569", fontSize: 10, rotate: 18 },
        axisLine: { lineStyle: { color: "#cbd5e1" } },
      },
      yAxis: {
        type: "value",
        minInterval: 1,
        axisLabel: { color: "#64748b", fontSize: 11 },
        splitLine: { lineStyle: { color: "#f1f5f9" } },
      },
      series: [
        {
          name: "缓存命中",
          type: "bar",
          stack: "nodes",
          data: ops.map((o) => o.cache_hits),
          itemStyle: { color: "#059669" },
        },
        {
          name: "实际计算",
          type: "bar",
          stack: "nodes",
          data: ops.map((o) => o.computed),
          itemStyle: { color: "#0284c7", borderRadius: [4, 4, 0, 0] },
        },
      ],
    };
  }, [analytics?.by_operator, analytics?.cache_hit_nodes, analytics?.computed_nodes]);

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 px-6 py-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">
            工作台
            {selectedProject && (
              <span className="ml-2 text-sm font-medium text-sky-700">
                · {selectedProject.name}
              </span>
            )}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {ROLE_SUBTITLE[user?.role ?? ""] ?? "授权项目实时运行态势与临床待办"}
          </p>
        </div>

        <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-0.5 shadow-2xs">
          {([7, 14, 30] as const).map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setDays(d)}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                days === d ? "bg-sky-600 text-white" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              近 {d} 天
            </button>
          ))}
        </div>
      </div>

      {(summaryQuery.error || analyticsQuery.error) && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{summaryQuery.error?.message || analyticsQuery.error?.message}</span>
        </div>
      )}

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card className="flex items-center gap-4 p-5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-600 ring-1 ring-sky-100">
            <Database className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">授权病例总数</div>
            <div className="tabular-nums text-2xl font-bold text-slate-900">
              {summary?.accessible_volumes ?? "—"}
            </div>
            <div className="text-[11px] text-slate-400">
              委托记录 {summary?.total_records ?? 0} 份
            </div>
          </div>
        </Card>

        <Card className="flex items-center gap-4 p-5">
          <div
            className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ring-1 ${
              (summary?.urgent_overdue_count ?? 0) > 0
                ? "bg-rose-50 text-rose-600 ring-rose-100"
                : "bg-amber-50 text-amber-600 ring-amber-100"
            }`}
          >
            <ClipboardList className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">待处理委托/任务</div>
            <div className="tabular-nums text-2xl font-bold text-slate-900">
              {summary?.pending_tasks_count ?? "—"}
            </div>
            <div className="text-[11px] text-slate-400">
              {(summary?.urgent_overdue_count ?? 0) > 0 ? (
                <span className="font-semibold text-rose-600">
                  加急 SLA 超时 {summary?.urgent_overdue_count} 单
                </span>
              ) : (
                "无加急超时预警"
              )}
            </div>
          </div>
        </Card>

        <Card className="flex items-center gap-4 p-5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 ring-1 ring-emerald-100">
            <CheckCircle2 className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">重建任务成功率</div>
            <div className="tabular-nums text-2xl font-bold text-slate-900">
              {summary ? `${summary.run_success_rate.toFixed(1)}%` : "—"}
            </div>
            <div className="text-[11px] text-slate-400">
              累计运行 {summary?.total_runs ?? 0} 次
            </div>
          </div>
        </Card>

        <Card className="flex items-center gap-4 p-5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100">
            <Zap className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">平均节点缓存命中率</div>
            <div className="tabular-nums text-2xl font-bold text-slate-900">
              {summary ? `${summary.avg_cache_hit_rate.toFixed(1)}%` : "—"}
            </div>
            <div className="text-[11px] text-slate-400">
              预估节省 {analytics ? `${analytics.estimated_saved_seconds.toFixed(1)} s` : "—"}
            </div>
          </div>
        </Card>
      </div>

      {/* Middle: Role Todos + Quick Actions */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <Card className="p-5 lg:col-span-8">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <h2 className="m-0 text-[15px] font-semibold text-slate-900">角色待办清单</h2>
              <Badge variant="info">{summary?.todos?.length ?? 0}</Badge>
            </div>
            <Link
              to="/clinical-records"
              className="inline-flex items-center gap-1 text-xs font-medium text-sky-700 no-underline hover:underline"
            >
              查看全部委托单
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          {!summary || (summary.todos?.length ?? 0) === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-4 py-8 text-center text-xs text-slate-400">
              当前授权项目下暂无待办事项，可点击右侧快捷入口发起申请或上传病例。
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {(summary.todos ?? []).map((item) => (
                <Link
                  key={`${item.kind}-${item.id}`}
                  to={item.link_path}
                  className="flex items-center justify-between gap-3 py-3 text-slate-800 no-underline transition-colors hover:bg-slate-50/80"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      {item.sla_overdue && (
                        <Badge variant="danger">
                          <AlertTriangle className="h-3 w-3" />
                          SLA 超时
                        </Badge>
                      )}
                      {item.priority === "URGENT" && !item.sla_overdue && (
                        <Badge variant="warning">加急</Badge>
                      )}
                      <span className="truncate text-sm font-semibold text-slate-900">
                        {item.title}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-slate-500">{item.subtitle}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge variant={item.status === "RUNNING" ? "info" : "neutral"}>
                      {STATUS_CN[item.status] ?? item.status}
                    </Badge>
                    <ArrowRight className="h-4 w-4 text-slate-400" />
                  </div>
                </Link>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-5 lg:col-span-4">
          <h2 className="m-0 mb-3 text-[15px] font-semibold text-slate-900">快捷工作入口</h2>
          <div className="grid grid-cols-1 gap-2.5">
            <Link to="/clinical-records" className="no-underline">
              <Button variant="primary" size="md" className="w-full justify-between">
                <span className="inline-flex items-center gap-2">
                  <Plus className="h-4 w-4" />
                  发起重建委托单
                </span>
                <ArrowRight className="h-4 w-4" />
              </Button>
            </Link>
            <Link to="/patients" className="no-underline">
              <Button variant="secondary" size="md" className="w-full justify-between">
                <span className="inline-flex items-center gap-2">
                  <UserRound className="h-4 w-4 text-sky-600" />
                  管理脱敏受试者
                </span>
                <ArrowRight className="h-4 w-4 text-slate-400" />
              </Button>
            </Link>
            <Link to="/volumes" className="no-underline">
              <Button variant="secondary" size="md" className="w-full justify-between">
                <span className="inline-flex items-center gap-2">
                  <Database className="h-4 w-4 text-emerald-600" />
                  {canWrite ? "上传与查看病例影像" : "浏览授权病例影像"}
                </span>
                <ArrowRight className="h-4 w-4 text-slate-400" />
              </Button>
            </Link>
            {canWrite && (
              <Link to="/workbench" className="no-underline">
                <Button variant="secondary" size="md" className="w-full justify-between">
                  <span className="inline-flex items-center gap-2">
                    <Workflow className="h-4 w-4 text-indigo-600" />
                    进入 DAG 重建工坊
                  </span>
                  <ArrowRight className="h-4 w-4 text-slate-400" />
                </Button>
              </Link>
            )}
            <Link to="/evaluations" className="no-underline">
              <Button variant="secondary" size="md" className="w-full justify-between">
                <span className="inline-flex items-center gap-2">
                  <GitCompare className="h-4 w-4 text-amber-600" />
                  3D 量化对比评测
                </span>
                <ArrowRight className="h-4 w-4 text-slate-400" />
              </Button>
            </Link>
          </div>
          {summary && (summary.recent_runs?.length ?? 0) > 0 && (
            <div className="mt-4 border-t border-slate-100 pt-3">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-slate-500">
                <Activity className="h-3.5 w-3.5" />
                最近重建运行
              </div>
              <div className="space-y-1.5">
                {(summary.recent_runs ?? []).slice(0, 3).map((r) => (
                  <Link
                    key={String(r.id)}
                    to={`/runs/${String(r.id)}`}
                    className="flex items-center justify-between rounded-md bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700 no-underline hover:bg-sky-50"
                  >
                    <span className="mono truncate">{String(r.volume_code)}</span>
                    <span className="text-[11px] font-medium text-slate-500">
                      {STATUS_CN[String(r.status)] ?? String(r.status)}
                    </span>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </Card>
      </div>

      {/* Bottom: 2×2 ECharts Analytics */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <EChartCard
          title="部位分类 / 解剖区域分布"
          subtitle="按授权项目统计委托分类（无委托时回退显示病例部位）"
          option={categoryOption}
          empty={(analytics?.category_distribution?.length ?? 0) === 0}
        />
        <EChartCard
          title={`近 ${days} 天新增病例与重建趋势`}
          subtitle="每日新增影像与流水线运行数量"
          option={trendOption}
          empty={(analytics?.daily_trend ?? []).every((p) => p.volumes === 0 && p.runs === 0)}
        />
        <EChartCard
          title="委托单与任务状态分布"
          subtitle="实时反映流程流转进度（后续接入质控缺陷分布）"
          option={statusOption}
          empty={
            (analytics?.record_statuses?.length ?? 0) === 0 &&
            (analytics?.run_statuses?.length ?? 0) === 0
          }
        />
        <EChartCard
          title="算子缓存命中与耗时节省"
          subtitle={`累计命中 ${analytics?.cache_hit_nodes ?? 0} 节点 · 实算 ${analytics?.computed_nodes ?? 0} 节点 · 预估节省 ${analytics?.estimated_saved_seconds.toFixed(1) ?? "0.0"} s`}
          option={cacheOption}
          empty={(analytics?.cache_hit_nodes ?? 0) === 0 && (analytics?.computed_nodes ?? 0) === 0}
        />
      </div>
    </div>
  );
}
