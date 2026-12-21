import type { Niivue } from "@niivue/niivue";
import { fetchArtifactBlob } from "../../api/client";

export interface ViewerLayerIds {
  baseVolumeArtifactId: string | null;
  maskArtifactId: string | null;
  secondaryMaskArtifactId?: string | null;
  meshArtifactId: string | null;
  secondaryMeshArtifactId?: string | null;
}

export type MaskColorKey = "red" | "green" | "cyan";
export type MeshShaderKey = "Phong" | "Matte" | "Outline" | "Edge" | "Toon" | "Flat";

export interface DiscreteLabelColormap {
  R: number[];
  G: number[];
  B: number[];
  A: number[];
  I: number[];
  labels: string[];
}

// Multi-label discrete colormaps (I: [0..5]) so both binary masks and multi-label GT (e.g. left/right lung {1,2}) render clearly.
export const MASK_COLOR_PRESETS: Record<
  MaskColorKey,
  { label: string; swatch: string; cmap: DiscreteLabelColormap }
> = {
  red: {
    label: "红膜",
    swatch: "#ef4444",
    cmap: {
      R: [0, 239, 251, 249, 244, 236],
      G: [0, 68, 113, 115, 63, 72],
      B: [0, 68, 133, 22, 94, 153],
      A: [0, 255, 255, 255, 255, 255],
      I: [0, 1, 2, 3, 4, 5],
      labels: ["背景", "标签 1", "标签 2", "标签 3", "标签 4", "标签 5"],
    },
  },
  green: {
    label: "翠绿",
    swatch: "#22c55e",
    cmap: {
      R: [0, 34, 16, 132, 20, 52],
      G: [0, 197, 185, 204, 184, 211],
      B: [0, 94, 129, 22, 166, 153],
      A: [0, 255, 255, 255, 255, 255],
      I: [0, 1, 2, 3, 4, 5],
      labels: ["背景", "标签 1", "标签 2", "标签 3", "标签 4", "标签 5"],
    },
  },
  cyan: {
    label: "天蓝",
    swatch: "#38bdf8",
    cmap: {
      R: [0, 56, 96, 129, 167, 34],
      G: [0, 189, 165, 140, 139, 211],
      B: [0, 248, 250, 248, 250, 238],
      A: [0, 255, 255, 255, 255, 255],
      I: [0, 1, 2, 3, 4, 5],
      labels: ["背景", "标签 1", "标签 2", "标签 3", "标签 4", "标签 5"],
    },
  },
};

export const MESH_SHADER_OPTIONS: Array<{ key: MeshShaderKey; label: string }> = [
  { key: "Phong", label: "Phong 高光" },
  { key: "Matte", label: "哑光" },
  { key: "Outline", label: "轮廓线" },
  { key: "Edge", label: "边缘增强" },
  { key: "Toon", label: "分层" },
  { key: "Flat", label: "平面" },
];

export interface SyncViewerOptions {
  calMin?: number;
  calMax?: number;
  maskColor: MaskColorKey;
  secondaryMaskColor?: MaskColorKey;
  maskOpacity: number;
  meshRgba255?: [number, number, number, number];
  secondaryMeshRgba255?: [number, number, number, number];
  meshShader?: MeshShaderKey;
}

// Small bounded in-memory Blob cache keyed by `${artifactId}:${kind}`.
const MAX_BLOB_CACHE_ENTRIES = 16;
const blobCache = new Map<string, Blob>();

async function getCachedArtifactBlob(
  artifactId: string,
  kind: "preview" | "file",
): Promise<Blob> {
  const key = `${artifactId}:${kind}`;
  const cached = blobCache.get(key);
  if (cached) {
    blobCache.delete(key);
    blobCache.set(key, cached);
    return cached;
  }
  const blob = await fetchArtifactBlob(artifactId, kind);
  blobCache.set(key, blob);
  while (blobCache.size > MAX_BLOB_CACHE_ENTRIES) {
    const oldestKey = blobCache.keys().next().value;
    if (oldestKey === undefined) break;
    blobCache.delete(oldestKey);
  }
  return blob;
}

export function applyMaskColormap(nv: Niivue, colorKey: MaskColorKey, opacity: number): void {
  const maskVol = nv.volumes[1];
  if (!maskVol) return;
  const preset = MASK_COLOR_PRESETS[colorKey] ?? MASK_COLOR_PRESETS.red;
  // NiiVue 0.46: MUST call setColormapLabel on the volume object itself.
  maskVol.setColormapLabel(preset.cmap);
  nv.setOpacity(1, opacity);
  nv.updateGLVolume();
}

export function applyMeshShaderAll(nv: Niivue, shaderKey: MeshShaderKey): void {
  if (!nv.meshes || nv.meshes.length === 0) return;
  const idx = nv.meshShaderNameToNumber(shaderKey);
  if (idx === undefined) return;
  for (let i = 0; i < nv.meshes.length; i++) {
    nv.setMeshShader(i, idx);
  }
  nv.drawScene();
}

export async function syncViewerLayers(
  nv: Niivue,
  layers: ViewerLayerIds,
  opts: SyncViewerOptions,
  isStale: () => boolean,
): Promise<void> {
  const {
    baseVolumeArtifactId,
    maskArtifactId,
    secondaryMaskArtifactId = null,
    meshArtifactId,
    secondaryMeshArtifactId = null,
  } = layers;

  // Fetch all required blobs before touching the GL scene.
  const baseBlob = baseVolumeArtifactId
    ? await getCachedArtifactBlob(baseVolumeArtifactId, "preview")
    : null;
  if (isStale()) return;

  const maskBlob =
    baseVolumeArtifactId && maskArtifactId
      ? await getCachedArtifactBlob(maskArtifactId, "preview")
      : null;
  if (isStale()) return;

  const secondMaskBlob =
    baseVolumeArtifactId && secondaryMaskArtifactId
      ? await getCachedArtifactBlob(secondaryMaskArtifactId, "preview")
      : null;
  if (isStale()) return;

  const meshBlob = meshArtifactId
    ? await getCachedArtifactBlob(meshArtifactId, "file")
    : null;
  if (isStale()) return;

  const secondMeshBlob = secondaryMeshArtifactId
    ? await getCachedArtifactBlob(secondaryMeshArtifactId, "file")
    : null;
  if (isStale()) return;

  const createdUrls: string[] = [];
  const trackUrl = (blob: Blob): string => {
    const url = URL.createObjectURL(blob);
    createdUrls.push(url);
    return url;
  };

  try {
    const primaryPreset = MASK_COLOR_PRESETS[opts.maskColor] ?? MASK_COLOR_PRESETS.red;
    const secondaryPreset =
      MASK_COLOR_PRESETS[opts.secondaryMaskColor ?? "green"] ?? MASK_COLOR_PRESETS.green;

    if (baseBlob) {
      const volItems: Array<Record<string, unknown>> = [
        { url: trackUrl(baseBlob), name: "base.nii.gz" },
      ];
      if (maskBlob) {
        volItems.push({
          url: trackUrl(maskBlob),
          name: "mask_primary.nii.gz",
          colormapLabel: primaryPreset.cmap,
          opacity: opts.maskOpacity,
        });
      }
      if (secondMaskBlob) {
        volItems.push({
          url: trackUrl(secondMaskBlob),
          name: "mask_secondary.nii.gz",
          colormapLabel: secondaryPreset.cmap,
          opacity: opts.maskOpacity,
        });
      }
      await nv.loadVolumes(volItems as unknown as Parameters<Niivue["loadVolumes"]>[0]);
      if (isStale()) return;

      const baseVol = nv.volumes[0];
      if (baseVol) {
        if (opts.calMin !== undefined && opts.calMax !== undefined) {
          baseVol.cal_min = opts.calMin;
          baseVol.cal_max = opts.calMax;
        } else {
          baseVol.cal_min = baseVol.global_min;
          baseVol.cal_max = baseVol.global_max;
        }
      }

      if (maskBlob && nv.volumes[1]) {
        nv.volumes[1].setColormapLabel(primaryPreset.cmap);
        nv.setOpacity(1, opts.maskOpacity);
      }
      if (secondMaskBlob) {
        const idx = maskBlob ? 2 : 1;
        if (nv.volumes[idx]) {
          nv.volumes[idx].setColormapLabel(secondaryPreset.cmap);
          nv.setOpacity(idx, opts.maskOpacity);
        }
      }

      nv.updateGLVolume();
    } else {
      await nv.loadVolumes([]);
      if (isStale()) return;
    }

    // Explicitly clear meshes when no meshArtifactId is selected (AGENTS.md §5).
    const meshItems: Array<Record<string, unknown>> = [];
    if (meshBlob) {
      meshItems.push({
        url: trackUrl(meshBlob),
        name: "model_primary.stl",
        rgba255: opts.meshRgba255 ?? [245, 222, 179, 255],
      });
    }
    if (secondMeshBlob) {
      meshItems.push({
        url: trackUrl(secondMeshBlob),
        name: "model_secondary.stl",
        rgba255: opts.secondaryMeshRgba255 ?? [56, 189, 248, 190],
      });
    }
    await nv.loadMeshes(meshItems as unknown as Parameters<Niivue["loadMeshes"]>[0]);
    if (isStale()) return;

    if (opts.meshShader && meshItems.length > 0) {
      applyMeshShaderAll(nv, opts.meshShader);
    }

    // Re-affirm hard medical rendering rules (AGENTS.md §5 / ADR-002).
    nv.setInterpolation(false);
    nv.setRadiologicalConvention(true);
    nv.setMeshThicknessOn2D(2.0);
    nv.opts.meshThicknessOn2D = 2.0;
    nv.drawScene();
  } finally {
    // Strictly revoke Blob URLs AFTER all await loadVolumes / loadMeshes complete.
    for (const url of createdUrls) {
      URL.revokeObjectURL(url);
    }
  }
}
