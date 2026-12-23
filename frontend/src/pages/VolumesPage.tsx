import React, { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Database,
  Eye,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
  Workflow,
} from "lucide-react";
import { apiClient, extractErrorMessage, uploadVolumeFile, type VolumeRead } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { useProject } from "../features/projects/ProjectContext";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";

function StatusBadge({ status }: { status: string }) {
  if (status === "READY") {
    return (
      <Badge variant="success" dot>
        已就绪
      </Badge>
    );
  }
  if (status === "INGESTING") {
    return (
      <Badge variant="info" dot pulse>
        入库中
      </Badge>
    );
  }
  if (status === "PENDING_DEID_REVIEW") {
    return (
      <Badge variant="warning" dot>
        待脱敏复核
      </Badge>
    );
  }
  if (status === "REJECTED") {
    return (
      <Badge variant="danger" dot>
        脱敏未通过
      </Badge>
    );
  }
  return (
    <Badge variant="danger" dot>
      {status === "FAILED" ? "失败" : status}
    </Badge>
  );
}

export function VolumesPage() {
  const { user } = useAuth();
  const { selectedProjectId } = useProject();
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");

  const canWrite = canWriteRole(user?.role);

  const { data, isLoading, error } = useQuery({
    queryKey: ["volumes", selectedProjectId || "all"],
    queryFn: async () => {
      const { data: resp, error: apiErr } = await apiClient.GET("/api/v1/volumes", {
        params: {
          query: {
            project_id: selectedProjectId || undefined,
            page: 1,
            size: 50,
          },
        },
      });
      if (apiErr || !resp) {
        throw new Error(extractErrorMessage(apiErr, "加载病例列表失败"));
      }
      return resp;
    },
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some((item: VolumeRead) => item.status === "INGESTING") ? 2000 : false;
    },
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) =>
      uploadVolumeFile(file, { projectId: selectedProjectId || undefined }),
    onSuccess: () => {
      setUploadError(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      void queryClient.invalidateQueries({ queryKey: ["volumes"] });
    },
    onError: (err) => {
      setUploadError(err instanceof Error ? err.message : "上传失败");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (volumeId: string) => {
      const { error: apiErr } = await apiClient.DELETE("/api/v1/volumes/{volume_id}", {
        params: { path: { volume_id: volumeId } },
      });
      if (apiErr) {
        throw new Error(extractErrorMessage(apiErr, "删除失败"));
      }
    },
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["volumes"] });
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : "删除失败");
    },
  });

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadError(null);
    uploadMutation.mutate(file);
  };

  const allItems = data?.items ?? [];
  const readyCount = allItems.filter((v) => v.status === "READY").length;
  const huValidCount = allItems.filter((v) => {
    const meta = v.spatial_meta as { hu_valid?: boolean } | null | undefined;
    return meta?.hu_valid === true;
  }).length;

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allItems.filter((v) => {
      if (statusFilter !== "ALL" && v.status !== statusFilter) return false;
      if (!q) return true;
      return (
        v.code.toLowerCase().includes(q) ||
        v.dataset_source.toLowerCase().includes(q) ||
        v.source_format.toLowerCase().includes(q)
      );
    });
  }, [allItems, searchQuery, statusFilter]);

  return (
    <div className="mx-auto max-w-[1380px] px-6 py-6">
      {/* Header */}
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="m-0 text-xl font-bold tracking-tight text-slate-900">病例体数据中心</h1>
          <p className="mt-1 text-sm text-slate-500">
            统一管理已入库 CT 序列，支持 NRRD / NIfTI / DICOM Zip 自动脱敏并重定向至 RAS+ 毫米坐标
          </p>
        </div>

        {canWrite && (
          <div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".nrrd,.nii,.nii.gz,.zip"
              className="hidden"
              onChange={handleFileChange}
            />
            <Button
              variant="primary"
              size="md"
              loading={uploadMutation.isPending}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload className="h-4 w-4" />
              {uploadMutation.isPending ? "正在上传..." : "上传 CT (.nrrd / .nii.gz / .zip)"}
            </Button>
          </div>
        )}
      </div>

      {/* KPI Summary Strip */}
      <div className="mb-5 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Card className="flex items-center gap-4 p-4">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-600 ring-1 ring-sky-100">
            <Database className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">病例总数</div>
            <div className="tabular-nums text-2xl font-bold text-slate-900">{data?.total ?? 0}</div>
          </div>
        </Card>

        <Card className="flex items-center gap-4 p-4">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 ring-1 ring-emerald-100">
            <CheckCircle2 className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">已就绪（READY）</div>
            <div className="tabular-nums text-2xl font-bold text-slate-900">{readyCount}</div>
          </div>
        </Card>

        <Card className="flex items-center gap-4 p-4">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500">HU 刻度质检有效</div>
            <div className="tabular-nums text-2xl font-bold text-slate-900">{huValidCount}</div>
          </div>
        </Card>
      </div>

      {/* Alerts */}
      {uploadError && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{uploadError}</span>
        </div>
      )}
      {actionError && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}
      {error && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error.message}</span>
        </div>
      )}

      {/* Table Card */}
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="搜索匿名编号或来源..."
                className="w-60 rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sky-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500/15"
              />
            </div>

            <div className="flex items-center gap-1 rounded-lg bg-slate-100/80 p-0.5">
              {[
                { key: "ALL", label: "全部" },
                { key: "READY", label: "已就绪" },
                { key: "PENDING_DEID_REVIEW", label: "待脱敏复核" },
                { key: "INGESTING", label: "入库中" },
                { key: "FAILED", label: "失败" },
              ].map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setStatusFilter(tab.key)}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                    statusFilter === tab.key
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <span className="text-xs text-slate-400">
            显示 <span className="tabular-nums font-medium text-slate-600">{filteredItems.length}</span> /{" "}
            <span className="tabular-nums">{allItems.length}</span> 条
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <th className="px-4 py-3">匿名编号</th>
                <th className="px-4 py-3">来源</th>
                <th className="px-4 py-3">格式</th>
                <th className="px-4 py-3">状态</th>
                <th className="px-4 py-3">体素尺寸 / 间距 (mm)</th>
                <th className="px-4 py-3">HU 质检</th>
                <th className="px-4 py-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {isLoading && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-400">
                    正在加载病例列表...
                  </td>
                </tr>
              )}

              {!isLoading && filteredItems.length === 0 && (
                <tr>
                  <td colSpan={7}>
                    <EmptyState
                      icon={<Database className="h-5 w-5" />}
                      title="暂无匹配的病例数据"
                      description={
                        allItems.length === 0
                          ? "请上传 .nrrd / .nii.gz 文件，或运行 seed_datasets.py 导入演示数据。"
                          : "请尝试调整搜索关键词或状态筛选条件。"
                      }
                    />
                  </td>
                </tr>
              )}

              {filteredItems.map((vol) => {
                const meta = vol.spatial_meta as
                  | { shape?: number[]; spacing_mm?: number[]; hu_valid?: boolean }
                  | null
                  | undefined;
                const canDelete =
                  user?.role === "ADMIN" ||
                  (user?.role === "RESEARCHER" && vol.created_by === user.id);

                return (
                  <tr key={vol.id} className="transition-colors hover:bg-slate-50/70">
                    <td className="px-4 py-3.5">
                      <Link
                        to={`/volumes/${vol.id}`}
                        className="mono font-semibold text-sky-700 hover:text-sky-800 hover:underline"
                      >
                        {vol.code}
                      </Link>
                    </td>
                    <td className="px-4 py-3.5 text-slate-600">{vol.dataset_source}</td>
                    <td className="px-4 py-3.5">
                      <span className="mono rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                        {vol.source_format}
                      </span>
                    </td>
                    <td className="px-4 py-3.5">
                      <StatusBadge status={vol.status} />
                    </td>
                    <td className="mono px-4 py-3.5 text-xs text-slate-700">
                      {meta?.shape ? meta.shape.join("×") : "—"}
                      {meta?.spacing_mm && (
                        <span className="ml-1.5 text-slate-400">
                          ({meta.spacing_mm.join(", ")})
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5">
                      {meta && typeof meta.hu_valid === "boolean" ? (
                        meta.hu_valid ? (
                          <Badge variant="success">有效 HU</Badge>
                        ) : (
                          <Badge variant="warning">疑似非 HU</Badge>
                        )
                      ) : (
                        <span className="text-slate-300">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center justify-end gap-1.5">
                        <Link to={`/volumes/${vol.id}`}>
                          <Button variant="secondary" size="xs">
                            <Eye className="h-3.5 w-3.5" />
                            查看
                          </Button>
                        </Link>
                        {canWrite && vol.status === "READY" && (
                          <Link to={`/workbench?volumeId=${vol.id}`}>
                            <Button variant="primary" size="xs">
                              <Workflow className="h-3.5 w-3.5" />
                              编排重建
                            </Button>
                          </Link>
                        )}
                        {canDelete && (
                          <Button
                            variant="danger"
                            size="xs"
                            disabled={deleteMutation.isPending}
                            onClick={() => deleteMutation.mutate(vol.id)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            删除
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
