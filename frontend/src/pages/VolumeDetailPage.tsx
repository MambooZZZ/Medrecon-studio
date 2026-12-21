import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { apiClient, extractErrorMessage } from "../api/client";
import { canWriteRole, useAuth } from "../features/auth/AuthContext";
import { getStatusMeta } from "../features/pipeline/types";
import { NiiVuePreview } from "../features/viewer/NiiVuePreview";

export function VolumeDetailPage() {
  const { volumeId = "" } = useParams<{ volumeId: string }>();
  const { user } = useAuth();
  const canWrite = canWriteRole(user?.role);

  const { data: volume, isLoading, error } = useQuery({
    queryKey: ["volume", volumeId],
    enabled: Boolean(volumeId),
    queryFn: async () => {
      const { data, error: apiErr } = await apiClient.GET("/api/v1/volumes/{volume_id}", {
        params: { path: { volume_id: volumeId } },
      });
      if (apiErr || !data) {
        throw new Error(extractErrorMessage(apiErr, "加载病例详情失败"));
      }
      return data;
    },
    refetchInterval: (query) => {
      return query.state.data?.status === "INGESTING" ? 2000 : false;
    },
  });

  const runsQuery = useQuery({
    queryKey: ["runs", volumeId],
    enabled: Boolean(volumeId),
    queryFn: async () => {
      const { data, error: apiErr } = await apiClient.GET("/api/v1/runs", {
        params: { query: { volume_id: volumeId, page: 1, size: 20 } },
      });
      if (apiErr || !data) {
        throw new Error(extractErrorMessage(apiErr, "加载关联运行记录失败"));
      }
      return data;
    },
  });

  if (isLoading) {
    return (
      <div className="page" style={{ color: "var(--muted)" }}>
        正在加载病例详情...
      </div>
    );
  }

  if (error || !volume) {
    return (
      <div className="page">
        <div className="error-banner">{error?.message ?? "未找到病例"}</div>
        <Link to="/volumes">← 返回病例列表</Link>
      </div>
    );
  }

  const meta = volume.spatial_meta as
    | {
        shape?: number[];
        spacing_mm?: number[];
        orientation_codes?: string;
        hu_min?: number;
        hu_max?: number;
        hu_valid?: boolean;
      }
    | null
    | undefined;

  return (
    <div className="page">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 12,
          flexWrap: "wrap",
          gap: 10,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <Link to="/volumes" style={{ fontSize: 13 }}>
            ← 返回列表
          </Link>
          <h2 className="mono" style={{ margin: 0 }}>
            {volume.code}
          </h2>
          <span
            className={`badge ${
              volume.status === "READY"
                ? "badge-ok"
                : volume.status === "INGESTING"
                ? "badge-info"
                : "badge-err"
            }`}
          >
            {volume.status}
          </span>
        </div>

        {meta && (
          <div style={{ fontSize: 12, color: "var(--muted)" }} className="mono">
            {meta.orientation_codes ?? "RAS"} | {meta.shape?.join("×") ?? "—"} |{" "}
            {meta.spacing_mm?.join(", ") ?? "—"} mm | HU [{meta.hu_min ?? "—"}, {meta.hu_max ?? "—"}]
          </div>
        )}
      </div>

      {volume.status === "FAILED" && (
        <div className="error-banner">入库失败：{volume.error_message ?? "未知错误"}</div>
      )}

      {meta && meta.hu_valid === false && (
        <div className="warning-banner">
          HU 刻度警告：检测到最小体素值高于 -500 HU，当前影像可能为归一化灰阶而非真实 CT HU 值，后续阈值分割预设可能失效。
        </div>
      )}

      {volume.status === "INGESTING" && (
        <div className="card" style={{ color: "var(--muted)" }}>
          正在后台异步转换为 RAS+ 标准体数据并生成按轴降采样预览，页面每 2 秒自动刷新状态...
        </div>
      )}

      {volume.status === "READY" && volume.raw_artifact_id && (
        <NiiVuePreview rawArtifactId={volume.raw_artifact_id} />
      )}

      <div className="card" style={{ marginTop: 16, padding: 0, overflow: "hidden" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            padding: "12px 16px",
            borderBottom: "1px solid var(--border)",
          }}
        >
          <div>
            <strong>历史重建运行记录</strong>
            <span style={{ fontSize: 12, color: "var(--muted)", marginLeft: 8 }}>
              共 {runsQuery.data?.total ?? 0} 次
            </span>
          </div>
          {canWrite && volume.status === "READY" && (
            <Link to={`/workbench?volumeId=${volume.id}`}>
              <button type="button" className="primary">
                去编排重建
              </button>
            </Link>
          )}
        </div>
        <table>
          <thead>
            <tr>
              <th>Run ID</th>
              <th>状态</th>
              <th>进度</th>
              <th>创建时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {runsQuery.isLoading && (
              <tr>
                <td colSpan={5} style={{ color: "var(--muted)" }}>
                  正在加载运行记录...
                </td>
              </tr>
            )}
            {!runsQuery.isLoading && (runsQuery.data?.items.length ?? 0) === 0 && (
              <tr>
                <td colSpan={5} style={{ color: "var(--muted)" }}>
                  该病例尚无重建运行记录。
                </td>
              </tr>
            )}
            {(runsQuery.data?.items ?? []).map((r) => {
              const sm = getStatusMeta(r.status);
              return (
                <tr key={r.id}>
                  <td className="mono">
                    <Link to={`/runs/${r.id}`}>{r.id.slice(0, 8)}</Link>
                  </td>
                  <td>
                    <span className={`badge ${sm.badgeClass}`}>{sm.label}</span>
                  </td>
                  <td className="mono">{Math.round(r.progress * 100)}%</td>
                  <td style={{ fontSize: 12, color: "var(--muted)" }}>
                    {new Date(r.created_at).toLocaleString()}
                  </td>
                  <td>
                    <Link to={`/runs/${r.id}`}>
                      <button type="button">查看阅片</button>
                    </Link>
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
