import React, { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, extractErrorMessage, uploadVolumeFile, type VolumeRead } from "../api/client";
import { useAuth } from "../features/auth/AuthContext";

function StatusBadge({ status }: { status: string }) {
  if (status === "READY") return <span className="badge badge-ok">READY</span>;
  if (status === "INGESTING") return <span className="badge badge-info">INGESTING</span>;
  return <span className="badge badge-err">{status}</span>;
}

export function VolumesPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const canWrite = user?.role === "ADMIN" || user?.role === "RESEARCHER";

  const { data, isLoading, error } = useQuery({
    queryKey: ["volumes"],
    queryFn: async () => {
      const { data: resp, error: apiErr } = await apiClient.GET("/api/v1/volumes", {
        params: { query: { page: 1, size: 50 } },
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
    mutationFn: uploadVolumeFile,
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

  return (
    <div className="page">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 16,
          flexWrap: "wrap",
          gap: 12,
        }}
      >
        <div>
          <h2 style={{ margin: "0 0 4px" }}>病例体数据中心</h2>
          <span style={{ fontSize: 13, color: "var(--muted)" }}>
            共 {data?.total ?? 0} 例（支持 NRRD / NIfTI，统一 RAS+ 毫米坐标）
          </span>
        </div>

        {canWrite && (
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <input
              ref={fileInputRef}
              type="file"
              accept=".nrrd,.nii,.nii.gz"
              style={{ display: "none" }}
              onChange={handleFileChange}
            />
            <button
              type="button"
              className="primary"
              disabled={uploadMutation.isPending}
              onClick={() => fileInputRef.current?.click()}
            >
              {uploadMutation.isPending ? "正在上传..." : "上传 CT (.nrrd / .nii.gz)"}
            </button>
          </div>
        )}
      </div>

      {uploadError && <div className="error-banner">{uploadError}</div>}
      {actionError && <div className="error-banner">{actionError}</div>}
      {error && <div className="error-banner">{error.message}</div>}

      <div className="card" style={{ padding: 0, overflow: "hidden" }}>
        <table>
          <thead>
            <tr>
              <th>匿名编号</th>
              <th>来源</th>
              <th>格式</th>
              <th>状态</th>
              <th>体素尺寸 / 间距 (mm)</th>
              <th>HU 校验</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={7} style={{ color: "var(--muted)" }}>
                  正在加载病例列表...
                </td>
              </tr>
            )}
            {!isLoading && (data?.items.length ?? 0) === 0 && (
              <tr>
                <td colSpan={7} style={{ color: "var(--muted)" }}>
                  暂无病例数据，请上传 .nrrd / .nii.gz 或运行 seed_datasets.py 导入演示数据。
                </td>
              </tr>
            )}
            {data?.items.map((vol) => {
              const meta = vol.spatial_meta as
                | { shape?: number[]; spacing_mm?: number[]; hu_valid?: boolean }
                | null
                | undefined;
              const canDelete =
                user?.role === "ADMIN" ||
                (user?.role === "RESEARCHER" && vol.created_by === user.id);

              return (
                <tr key={vol.id}>
                  <td className="mono">
                    <Link to={`/volumes/${vol.id}`}>{vol.code}</Link>
                  </td>
                  <td>{vol.dataset_source}</td>
                  <td>{vol.source_format}</td>
                  <td>
                    <StatusBadge status={vol.status} />
                  </td>
                  <td className="mono">
                    {meta?.shape ? `${meta.shape.join("×")}` : "—"}
                    {meta?.spacing_mm ? ` (${meta.spacing_mm.join(", ")})` : ""}
                  </td>
                  <td>
                    {meta && typeof meta.hu_valid === "boolean" ? (
                      meta.hu_valid ? (
                        <span className="badge badge-ok">有效 HU</span>
                      ) : (
                        <span className="badge badge-warn">疑似非 HU</span>
                      )
                    ) : (
                      "—"
                    )}
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <Link to={`/volumes/${vol.id}`}>
                        <button type="button">查看</button>
                      </Link>
                      {canWrite && vol.status === "READY" && (
                        <Link to={`/workbench?volumeId=${vol.id}`}>
                          <button type="button" className="primary">
                            编排重建
                          </button>
                        </Link>
                      )}
                      {canDelete && (
                        <button
                          type="button"
                          className="danger"
                          disabled={deleteMutation.isPending}
                          onClick={() => deleteMutation.mutate(vol.id)}
                        >
                          删除
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
