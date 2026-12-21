import type { Niivue } from "@niivue/niivue";
import { fetchArtifactBlob } from "../../api/client";

export interface ViewerLayerIds {
  baseVolumeArtifactId: string | null;
  maskArtifactId: string | null;
  meshArtifactId: string | null;
}

export type MaskColorKey = "red" | "green" | "cyan";

export interface DiscreteLabelColormap {
  R: number[];
  G: number[];
  B: number[];
  A: number[];
  I: number[];
  labels: string[];
}

export const MASK_COLOR_PRESETS: Record<
  MaskColorKey,
  { label: string; swatch: string; cmap: DiscreteLabelColormap }
> = {
  red: {
    label: "红膜",
    swatch: "#ef4444",
    cmap: {
      R: [0, 239],
      G: [0, 68],
      B: [0, 68],
      A: [0, 255],
      I: [0, 1],
      labels: ["背景", "前景掩码"],
    },
  },
  green: {
    label: "翠绿",
    swatch: "#22c55e",
    cmap: {
      R: [0, 34],
      G: [0, 197],
      B: [0, 94],
      A: [0, 255],
      I: [0, 1],
      labels: ["背景", "前景掩码"],
    },
  },
  cyan: {
    label: "天蓝",
    swatch: "#38bdf8",
    cmap: {
      R: [0, 56],
      G: [0, 189],
      B: [0, 248],
      A: [0, 255],
      I: [0, 1],
      labels: ["背景", "前景掩码"],
    },
  },
};

export interface SyncViewerOptions {
  calMin?: number;
  calMax?: number;
  maskColor: MaskColorKey;
  maskOpacity: number;
  meshRgba255?: [number, number, number, number];
}

// Small bounded in-memory Blob cache keyed by `${artifactId}:${kind}`.
const MAX_BLOB_CACHE_ENTRIES = 12;
const blobCache = new Map<string, Blob>();

async function getCachedArtifactBlob(
  artifactId: string,
  kind: "preview" | "file",
): Promise<Blob> {
  const key = `${artifactId}:${kind}`;
  const cached = blobCache.get(key);
  if (cached) {
    // Refresh insertion order (LRU-like).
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
  // NiiVue 0.46: MUST call setColormapLabel on the volume object itself (never nv.setColormapLabel(1, ...)).
  maskVol.setColormapLabel(preset.cmap);
  nv.setOpacity(1, opacity);
  nv.updateGLVolume();
}

export async function syncViewerLayers(
  nv: Niivue,
  layers: ViewerLayerIds,
  opts: SyncViewerOptions,
  isStale: () => boolean,
): Promise<void> {
  const { baseVolumeArtifactId, maskArtifactId, meshArtifactId } = layers;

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

  const meshBlob = meshArtifactId
    ? await getCachedArtifactBlob(meshArtifactId, "file")
    : null;
  if (isStale()) return;

  const createdUrls: string[] = [];
  const trackUrl = (blob: Blob): string => {
    const url = URL.createObjectURL(blob);
    createdUrls.push(url);
    return url;
  };

  try {
    const preset = MASK_COLOR_PRESETS[opts.maskColor] ?? MASK_COLOR_PRESETS.red;

    if (baseBlob) {
      const volItems: Array<Record<string, unknown>> = [
        { url: trackUrl(baseBlob), name: "base.nii.gz" },
      ];
      if (maskBlob) {
        volItems.push({
          url: trackUrl(maskBlob),
          name: "mask.nii.gz",
          colormapLabel: preset.cmap,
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
        nv.volumes[1].setColormapLabel(preset.cmap);
        nv.setOpacity(1, opts.maskOpacity);
      }

      nv.updateGLVolume();
    } else {
      await nv.loadVolumes([]);
      if (isStale()) return;
    }

    // Explicitly clear meshes when no meshArtifactId is selected (AGENTS.md §5).
    if (meshBlob) {
      await nv.loadMeshes([
        {
          url: trackUrl(meshBlob),
          name: "model.stl",
          rgba255: opts.meshRgba255 ?? [245, 222, 179, 255],
        } as unknown as Parameters<Niivue["loadMeshes"]>[0][number],
      ]);
    } else {
      await nv.loadMeshes([]);
    }
    if (isStale()) return;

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
