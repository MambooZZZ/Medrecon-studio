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
export type NodeExecutionRead = components["schemas"]["NodeExecutionRead"];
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

export async function uploadVolumeFile(file: File): Promise<VolumeRead> {
  const token = getAccessToken();
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch("/api/v1/volumes", {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: form,
  });
  if (!resp.ok) {
    let payload: ApiErrorPayload = {};
    try {
      payload = (await resp.json()) as ApiErrorPayload;
    } catch {
      // ignore
    }
    throw new Error(extractErrorMessage(payload, `上传失败 (HTTP ${resp.status})`));
  }
  return (await resp.json()) as VolumeRead;
}
