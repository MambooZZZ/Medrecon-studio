import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, Download, FileSearch, ChevronDown, ChevronRight } from "lucide-react";
import { apiClient, extractErrorMessage, type AuditLogRead } from "../api/client";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";

const ACTION_VARIANT: Record<string, "success" | "info" | "warning" | "danger" | "neutral"> = {
  EXPORT_STL: "warning",
  EXPORT_REPORT_HTML: "warning",
  EXPORT_DICOM_ZIP: "warning",
  AUTH_LOGIN_SUCCEEDED: "success",
  AUTH_LOGIN_FAILED: "danger",
  USER_DISABLED: "danger",
  VOLUME_DELETED: "danger",
  RUN_DELETED: "danger",
  RUN_CANCELLED: "warning",
  RUN_TRIGGERED: "info",
  RUN_RERUN_TRIGGERED: "info",
};

export function AdminAuditPage() {
  const [actionFilter, setActionFilter] = useState("");
  const [exportOnly, setExportOnly] = useState(false);
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [appliedFilters, setAppliedFilters] = useState({
    action: "",
    actionPrefix: "",
    fromTime: "",
    toTime: "",
  });
  const [page, setPage] = useState(1);
  const [expandedId, setExpandedId] = useState<number | null>(null);

  const logsQuery = useQuery({
    queryKey: ["admin-audit-logs", appliedFilters, page],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/audit-logs", {
        params: {
          query: {
            action: appliedFilters.action || undefined,
            action_prefix: appliedFilters.actionPrefix || undefined,
            from_time: appliedFilters.fromTime || undefined,
            to_time: appliedFilters.toTime || undefined,
            page,
            size: 20,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载审计日志失败"));
      return data;
    },
  });

  const handleApply = (e?: React.FormEvent) => {
    e?.preventDefault();
    setPage(1);
    setAppliedFilters({
      action: actionFilter.trim(),
      actionPrefix: exportOnly ? "EXPORT_" : "",
      fromTime: fromDate ? new Date(`${fromDate}T00:00:00`).toISOString() : "",
      toTime: toDate ? new Date(`${toDate}T23:59:59`).toISOString() : "",
    });
  };

  const handleReset = () => {
    setActionFilter("");
    setExportOnly(false);
    setFromDate("");
    setToDate("");
    setPage(1);
    setAppliedFilters({ action: "", actionPrefix: "", fromTime: "", toTime: "" });
  };

  const toggleExportQuick = () => {
    const next = !exportOnly;
    setExportOnly(next);
    setPage(1);
    setAppliedFilters((prev) => ({
      ...prev,
      actionPrefix: next ? "EXPORT_" : "",
    }));
  };

  const items: AuditLogRead[] = logsQuery.data?.items ?? [];
  const total = logsQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / 20));

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">全局审计与导出台账</h1>
          <p className="mt-1 text-sm text-slate-500">
            追溯登录、病例上传、重建取消/重跑、GT 绑定、用户启停以及 STL / HTML 报告 / DICOM 导出记录
          </p>
        </div>

        <Button
          variant={exportOnly ? "primary" : "secondary"}
          size="sm"
          onClick={toggleExportQuick}
        >
          <Download className="h-3.5 w-3.5" />
          {exportOnly ? "已筛选：仅导出台账 (EXPORT_*)" : "仅看导出台账 (EXPORT_*)"}
        </Button>
      </div>

      {logsQuery.error && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{logsQuery.error.message}</span>
        </div>
      )}

      <Card className="overflow-hidden">
        <form
          onSubmit={handleApply}
          className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"
        >
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
              placeholder="精确操作码，如 EXPORT_STL"
              className="mono w-56 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sky-500 focus:bg-white focus:outline-none"
            />
            <input
              type="date"
              value={fromDate}
              onChange={(e) => setFromDate(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700"
            />
            <span className="text-xs text-slate-400">至</span>
            <input
              type="date"
              value={toDate}
              onChange={(e) => setToDate(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700"
            />
            <Button type="submit" variant="secondary" size="xs">
              查询
            </Button>
            <Button type="button" variant="ghost" size="xs" onClick={handleReset}>
              重置
            </Button>
          </div>
          <span className="text-xs text-slate-400">
            共 <span className="tabular-nums font-medium text-slate-600">{total}</span> 条日志
          </span>
        </form>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="w-10 px-3 py-3" />
                <th className="px-4 py-3">时间</th>
                <th className="px-4 py-3">操作人</th>
                <th className="px-4 py-3">操作码</th>
                <th className="px-4 py-3">资源类型 / ID</th>
                <th className="px-4 py-3">来源 IP</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logsQuery.isLoading && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载审计日志...
                  </td>
                </tr>
              )}
              {!logsQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={6}>
                    <EmptyState
                      icon={<FileSearch className="h-5 w-5" />}
                      title="暂无匹配的审计日志"
                      description="请尝试放宽时间范围或取消导出前缀筛选。"
                    />
                  </td>
                </tr>
              )}
              {items.map((log) => {
                const isExpanded = expandedId === log.id;
                const variant = ACTION_VARIANT[log.action] ?? "neutral";
                return (
                  <React.Fragment key={log.id}>
                    <tr
                      className="cursor-pointer hover:bg-slate-50/70"
                      onClick={() => setExpandedId(isExpanded ? null : log.id)}
                    >
                      <td className="px-3 py-3 text-slate-400">
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5" />
                        )}
                      </td>
                      <td className="mono px-4 py-3 text-xs text-slate-600">
                        {new Date(log.created_at).toLocaleString()}
                      </td>
                      <td className="mono px-4 py-3 text-xs font-medium text-slate-800">
                        {log.username ?? (log.user_id ? log.user_id.slice(0, 8) : "系统/匿名")}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={variant} className="mono">
                          {log.action}
                        </Badge>
                      </td>
                      <td className="mono px-4 py-3 text-xs text-slate-600">
                        {log.resource_type}
                        {log.resource_id ? ` · ${log.resource_id.slice(0, 12)}` : ""}
                      </td>
                      <td className="mono px-4 py-3 text-xs text-slate-500">
                        {log.ip_address ?? "—"}
                      </td>
                    </tr>
                    {isExpanded && (
                      <tr className="bg-slate-50/80">
                        <td colSpan={6} className="px-10 py-3">
                          <div className="mb-1 text-[11px] font-semibold text-slate-500">
                            脱敏审计详情（JSON）
                          </div>
                          <pre className="mono m-0 overflow-x-auto rounded-lg border border-slate-200 bg-white p-3 text-[11px] text-slate-700">
                            {JSON.stringify(log.detail ?? {}, null, 2)}
                          </pre>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
          <span>
            第 <strong className="mono">{page}</strong> / <strong className="mono">{totalPages}</strong> 页
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="xs"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              上一页
            </Button>
            <Button
              variant="secondary"
              size="xs"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            >
              下一页
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
