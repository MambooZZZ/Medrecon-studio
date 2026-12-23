import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ClipboardCheck, Eye, FileText, ShieldCheck } from "lucide-react";
import { apiClient, extractErrorMessage } from "../api/client";
import { useAuth } from "../features/auth/AuthContext";
import { useProject } from "../features/projects/ProjectContext";
import { REVIEW_STATUS_META } from "../features/review/ReviewPanel";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";

export function ReviewsPage() {
  const { user } = useAuth();
  const { selectedProjectId } = useProject();

  const [statusFilter, setStatusFilter] = useState("");
  const [mineOnly, setMineOnly] = useState<boolean>(user?.role === "REVIEWER");
  const [page, setPage] = useState(1);

  const reviewsQuery = useQuery({
    queryKey: ["reviews", selectedProjectId, statusFilter, mineOnly, page],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/reviews", {
        params: {
          query: {
            project_id: selectedProjectId || undefined,
            status: statusFilter || undefined,
            assignee_id: mineOnly ? "me" : undefined,
            page,
            size: 20,
          },
        },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载质控审阅台账失败"));
      return data;
    },
  });

  const items = reviewsQuery.data?.items ?? [];
  const total = reviewsQuery.data?.total ?? 0;

  return (
    <div className="mx-auto max-w-[1380px] space-y-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">质控审阅中心（门禁二）</h1>
          <p className="mt-1 text-sm text-slate-500">
            集中跟踪多轮三维重建质控审阅、RAS 坐标批注、审阅转派与制审分离（SoD）签收定稿
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          <ShieldCheck className="h-4 w-4 text-sky-600" />
          <span>签收定稿自动写入离线 HTML 报告</span>
        </div>
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="筛选审阅状态"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="">全部状态</option>
              <option value="PENDING_REVIEW">待审阅</option>
              <option value="IN_REVIEW">审阅中</option>
              <option value="REWORK_REQUIRED">需返工</option>
              <option value="APPROVED">已签收定稿</option>
            </select>

            {(user?.role === "REVIEWER" || user?.role === "ADMIN") && (
              <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={mineOnly}
                  onChange={(e) => {
                    setMineOnly(e.target.checked);
                    setPage(1);
                  }}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-sky-600"
                />
                <span>仅看指派给我的</span>
              </label>
            )}

            <Button
              variant="ghost"
              size="xs"
              onClick={() => {
                setStatusFilter("");
                setMineOnly(false);
                setPage(1);
              }}
            >
              重置
            </Button>
          </div>
          <span className="text-xs text-slate-400">
            共 <span className="tabular-nums font-medium text-slate-600">{total}</span> 条审阅单
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">轮次 / 病例</th>
                <th className="px-4 py-3">Run / 委托单</th>
                <th className="px-4 py-3">提审人 / 指派审阅员</th>
                <th className="px-4 py-3">批注数</th>
                <th className="px-4 py-3">审阅状态</th>
                <th className="px-4 py-3">提审时间</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {reviewsQuery.isLoading && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载质控审阅台账...
                  </td>
                </tr>
              )}
              {!reviewsQuery.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={7}>
                    <EmptyState
                      icon={<ClipboardCheck className="h-5 w-5" />}
                      title="暂无匹配的质控审阅单"
                      description="重建技师在运行详情页或委托核验台提交审阅后，审阅任务将在此呈现。"
                    />
                  </td>
                </tr>
              )}
              {items.map((item) => {
                const sm = REVIEW_STATUS_META[item.status] ?? REVIEW_STATUS_META.NONE;
                return (
                  <tr key={item.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <span className="mono rounded bg-sky-50 px-1.5 py-0.5 text-[11px] font-semibold text-sky-700">
                          R{item.round_no}
                        </span>
                        <div>
                          <div className="mono font-semibold text-slate-900">
                            {item.volume_code ?? "—"}
                          </div>
                          <div className="text-[11px] text-slate-400">
                            {item.project_name ?? "默认共享项目"}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="space-y-0.5 text-xs">
                        <div>
                          <Link
                            to={`/runs/${item.run_id}`}
                            className="mono font-semibold text-sky-700 hover:underline"
                          >
                            Run {item.run_id.slice(0, 8)}
                          </Link>
                        </div>
                        {item.record_id && item.record_no && (
                          <div>
                            <Link
                              to={`/clinical-records/${item.record_id}`}
                              className="mono text-[11px] text-slate-500 hover:text-sky-700 hover:underline"
                            >
                              {item.record_no}
                            </Link>
                          </div>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-700">
                      <div>提审：{item.submitted_by_name ?? "—"}</div>
                      <div className="text-slate-500">审阅：{item.assignee_name ?? "—"}</div>
                    </td>
                    <td className="px-4 py-3">
                      <span className="mono rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                        {item.comment_count ?? 0}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={sm.variant} dot>
                        {sm.label}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">
                      {new Date(item.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex justify-end gap-1.5">
                        {item.record_id && (
                          <Link to={`/clinical-records/${item.record_id}`}>
                            <Button variant="secondary" size="xs">
                              <FileText className="h-3.5 w-3.5" />
                              委托核验台
                            </Button>
                          </Link>
                        )}
                        <Link to={`/runs/${item.run_id}`}>
                          <Button variant="primary" size="xs">
                            <Eye className="h-3.5 w-3.5" />
                            阅片审阅
                          </Button>
                        </Link>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {total > 20 && (
          <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-xs text-slate-500">
            <span>第 {page} 页</span>
            <div className="flex gap-2">
              <Button
                variant="secondary"
                size="xs"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
              >
                上一页
              </Button>
              <Button
                variant="secondary"
                size="xs"
                disabled={page * 20 >= total}
                onClick={() => setPage((p) => p + 1)}
              >
                下一页
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
