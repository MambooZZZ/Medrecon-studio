import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type UserRead = components["schemas"]["UserRead"];
export type TokenResponse = components["schemas"]["TokenResponse"];
export type VolumeRead = components["schemas"]["VolumeRead"];
export type VolumeDetailRead = components["schemas"]["VolumeDetailRead"];
export type ArtifactRead = components["schemas"]["ArtifactRead"];
export type OperatorSpecRead = components["schemas"]["OperatorSpecRead"];
export type TemplateRead = components["schemas"]["TemplateRead"];
export type TemplateCreate = components["schemas"]["TemplateCreate"];
export type RunRead = components["schemas"]["RunRead"];
export type RunDetailRead = components["schemas"]["RunDetailRead"];
export type RunCreate = components["schemas"]["RunCreate"];
export type RunLineageRead = components["schemas"]["RunLineageRead"];
export type LineageNodeRead = components["schemas"]["LineageNodeRead"];
export type LineageEdgeRead = components["schemas"]["LineageEdgeRead"];
export type NodeExecutionRead = components["schemas"]["NodeExecutionRead"];
export type EvaluationRead = components["schemas"]["EvaluationRead"];
export type EvaluationCreate = components["schemas"]["EvaluationCreate"];
export type AuditLogRead = components["schemas"]["AuditLogRead"];
export type UserCreate = components["schemas"]["UserCreate"];
export type UserUpdate = components["schemas"]["UserUpdate"];
export type ProjectRead = components["schemas"]["ProjectRead"];
export type ProjectCreate = components["schemas"]["ProjectCreate"];
export type ProjectUpdate = components["schemas"]["ProjectUpdate"];
export type ProjectMemberRead = components["schemas"]["ProjectMemberRead"];
export type PatientRead = components["schemas"]["PatientRead"];
export type PatientDetailRead = components["schemas"]["PatientDetailRead"];
export type PatientCreate = components["schemas"]["PatientCreate"];
export type PatientUpdate = components["schemas"]["PatientUpdate"];
export type ClinicalCategoryRead = components["schemas"]["ClinicalCategoryRead"];
export type ClinicalCategoryCreate = components["schemas"]["ClinicalCategoryCreate"];
export type ClinicalCategoryUpdate = components["schemas"]["ClinicalCategoryUpdate"];
export type ClinicalRecordRead = components["schemas"]["ClinicalRecordRead"];
export type ClinicalRecordDetailRead = components["schemas"]["ClinicalRecordDetailRead"];
export type ClinicalRecordCreate = components["schemas"]["ClinicalRecordCreate"];
export type ClinicalRecordUpdate = components["schemas"]["ClinicalRecordUpdate"];
export type GeneratePlanRequest = components["schemas"]["GeneratePlanRequest"];
export type DashboardSummaryRead = components["schemas"]["DashboardSummaryRead"];
export type DashboardAnalyticsRead = components["schemas"]["DashboardAnalyticsRead"];
export type ReviewTaskRead = components["schemas"]["ReviewTaskRead"];
export type ReviewTaskDetailRead = components["schemas"]["ReviewTaskDetailRead"];
export type ReviewCommentRead = components["schemas"]["ReviewCommentRead"];
export type ReviewerOptionRead = components["schemas"]["ReviewerOptionRead"];
export type BatchRead = components["schemas"]["BatchRead"];
export type BatchDetailRead = components["schemas"]["BatchDetailRead"];
export type NotificationRead = components["schemas"]["NotificationRead"];
export type RecycleBinItemRead = components["schemas"]["RecycleBinItemRead"];
export type SystemSettingRead = components["schemas"]["SystemSettingRead"];
export type OpsOverviewRead = components["schemas"]["OpsOverviewRead"];
export type ConsultationMessageRead = components["schemas"]["ConsultationMessageRead"];
export type ConsultationMessageListRead = components["schemas"]["ConsultationMessageListRead"];
export type PaginatedResponse_RunRead_ = components["schemas"]["PaginatedResponse_RunRead_"];
export type PaginatedResponse_TemplateRead_ = components["schemas"]["PaginatedResponse_TemplateRead_"];

const TOKEN_STORAGE_KEY = "medrecon_access_token";

let memoryToken: string | null = sessionStorage.getItem(TOKEN_STORAGE_KEY);

export function getAccessToken(): string | null {
  return memoryToken;
}

export function setAccessToken(token: string | null): void {
  memoryToken = token;
  if (token) {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export const apiClient = createClient<paths>({
  baseUrl: "",
});

apiClient.use({
  onRequest({ request }) {
    const token = getAccessToken();
    if (token) {
      request.headers.set("Authorization", `Bearer ${token}`);
    }
    return request;
  },
});

export interface ApiErrorPayload {
  code?: string;
  message?: string;
}

export function extractErrorMessage(err: unknown, fallback = "请求失败，请稍后重试"): string {
  if (err && typeof err === "object") {
    const payload = err as ApiErrorPayload;
    if (payload.message) {
      return payload.code ? `[${payload.code}] ${payload.message}` : payload.message;
    }
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}

export async function fetchArtifactBlob(artifactId: string, kind: "preview" | "file"): Promise<Blob> {
  const token = getAccessToken();
  const headers: HeadersInit = token ? { Authorization: `Bearer ${token}` } : {};
  const resp = await fetch(`/api/v1/artifacts/${artifactId}/${kind}`, { headers });
  if (!resp.ok) {
    let msg = `文件拉取失败 (HTTP ${resp.status})`;
    try {
      const data = (await resp.json()) as ApiErrorPayload;
      if (data.message) msg = data.message;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(msg);
  }
  return await resp.blob();
}

export async function downloadArtifactFile(artifactId: string, suggestedName: string): Promise<void> {
  const blob = await fetchArtifactBlob(artifactId, "file");
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = suggestedName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 1000);
}

export async function downloadEvaluationsCsv(opts?: {
  projectId?: string;
  volumeId?: string;
}): Promise<void> {
  const token = getAccessToken();
  const qs = new URLSearchParams();
  if (opts?.projectId) qs.set("project_id", opts.projectId);
  if (opts?.volumeId) qs.set("volume_id", opts.volumeId);
  const queryStr = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`/api/v1/evaluations/export.csv${queryStr}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!resp.ok) {
    throw new Error(await parseUploadError(resp, "导出对比 CSV 失败"));
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "medrecon_evaluations.csv";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 1000);
}

async function parseUploadError(resp: Response, fallbackPrefix: string): Promise<string> {
  let payload: ApiErrorPayload = {};
  try {
    payload = (await resp.json()) as ApiErrorPayload;
  } catch {
    // ignore
  }
  return extractErrorMessage(payload, `${fallbackPrefix} (HTTP ${resp.status})`);
}

export interface UploadVolumeOptions {
  projectId?: string;
  patientId?: string;
  categoryId?: string;
  anatomyRegion?: string;
  clinicalPurpose?: string;
  priority?: "NORMAL" | "URGENT";
}

export async function uploadVolumeFile(
  file: File,
  opts?: UploadVolumeOptions,
): Promise<VolumeRead> {
  const token = getAccessToken();
  const form = new FormData();
  form.append("file", file);
  if (opts?.projectId) form.append("project_id", opts.projectId);
  if (opts?.patientId) form.append("patient_id", opts.patientId);
  if (opts?.categoryId) form.append("category_id", opts.categoryId);
  if (opts?.anatomyRegion) form.append("anatomy_region", opts.anatomyRegion);
  if (opts?.clinicalPurpose) form.append("clinical_purpose", opts.clinicalPurpose);
  if (opts?.priority) form.append("priority", opts.priority);
  const resp = await fetch("/api/v1/volumes", {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: form,
  });
  if (!resp.ok) {
    throw new Error(await parseUploadError(resp, "上传失败"));
  }
  return (await resp.json()) as VolumeRead;
}

export async function uploadGroundTruthFile(volumeId: string, file: File): Promise<ArtifactRead> {
  const token = getAccessToken();
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch(`/api/v1/volumes/${volumeId}/ground-truth`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: form,
  });
  if (!resp.ok) {
    throw new Error(await parseUploadError(resp, "参考掩码上传失败"));
  }
  return (await resp.json()) as ArtifactRead;
}

export async function uploadRunScreenshot(
  runId: string,
  pngBlob: Blob,
  opts?: { caption?: string; viewMode?: string },
): Promise<ArtifactRead> {
  const token = getAccessToken();
  const form = new FormData();
  form.append("file", pngBlob, "screenshot.png");
  if (opts?.caption) form.append("caption", opts.caption);
  if (opts?.viewMode) form.append("view_mode", opts.viewMode);
  const resp = await fetch(`/api/v1/runs/${runId}/screenshots`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: form,
  });
  if (!resp.ok) {
    throw new Error(await parseUploadError(resp, "截图存档失败"));
  }
  return (await resp.json()) as ArtifactRead;
}
