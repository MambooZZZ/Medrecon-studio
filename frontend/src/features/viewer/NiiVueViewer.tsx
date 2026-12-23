import { useEffect, useRef, useState } from "react";
import { Niivue, SLICE_TYPE } from "@niivue/niivue";
import { AlertCircle, Camera, CheckCircle2, Loader2, Scissors } from "lucide-react";
import {
  applyMaskColormap,
  applyMeshShaderAll,
  MASK_COLOR_PRESETS,
  MESH_SHADER_OPTIONS,
  syncViewerLayers,
  type MaskColorKey,
  type MeshShaderKey,
} from "./syncViewerLayers";

export interface NiiVueViewerProps {
  baseVolumeArtifactId: string | null;
  maskArtifactId?: string | null;
  secondaryMaskArtifactId?: string | null;
  secondaryMaskColor?: MaskColorKey;
  meshArtifactId?: string | null;
  secondaryMeshArtifactId?: string | null;
  meshRgba255?: [number, number, number, number];
  secondaryMeshRgba255?: [number, number, number, number];
  defaultSliceMode?: "multiplanar" | "axial" | "render";
  height?: number | string;
  onCaptureScreenshot?: (blob: Blob, viewMode: string) => Promise<void> | void;
  capturingScreenshot?: boolean;
  onCrosshairChange?: (coords: [number, number, number]) => void;
}

type WindowPreset = {
  label: string;
  min?: number;
  max?: number;
};

const WINDOW_PRESETS: WindowPreset[] = [
  { label: "自动", min: undefined, max: undefined },
  { label: "肺窗 (-1350~150)", min: -1350, max: 150 },
  { label: "软组织 (-160~240)", min: -160, max: 240 },
  { label: "骨窗 (-450~1050)", min: -450, max: 1050 },
];

const SLICE_MODES = [
  { label: "三视图", type: SLICE_TYPE.MULTIPLANAR },
  { label: "轴位", type: SLICE_TYPE.AXIAL },
  { label: "冠状", type: SLICE_TYPE.CORONAL },
  { label: "矢状", type: SLICE_TYPE.SAGITTAL },
  { label: "3D", type: SLICE_TYPE.RENDER },
];

export function NiiVueViewer({
  baseVolumeArtifactId,
  maskArtifactId = null,
  secondaryMaskArtifactId = null,
  secondaryMaskColor = "green",
  meshArtifactId = null,
  secondaryMeshArtifactId = null,
  meshRgba255,
  secondaryMeshRgba255,
  defaultSliceMode = "multiplanar",
  height = 560,
  onCaptureScreenshot,
  capturingScreenshot = false,
  onCrosshairChange,
}: NiiVueViewerProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const nvRef = useRef<Niivue | null>(null);
  const requestSeqRef = useRef<number>(0);
  const onCrosshairChangeRef = useRef(onCrosshairChange);
  onCrosshairChangeRef.current = onCrosshairChange;

  const initialMode =
    defaultSliceMode === "render"
      ? SLICE_TYPE.RENDER
      : defaultSliceMode === "axial"
      ? SLICE_TYPE.AXIAL
      : SLICE_TYPE.MULTIPLANAR;

  const [statusText, setStatusText] = useState<string>("正在初始化阅片器...");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [crosshairText, setCrosshairText] = useState<string>("RAS —");
  const [sliceMode, setSliceMode] = useState<number>(initialMode);
  const [presetLabel, setPresetLabel] = useState<string>("软组织 (-160~240)");
  const [maskColor, setMaskColor] = useState<MaskColorKey>("red");
  const [maskOpacity, setMaskOpacity] = useState<number>(0.45);
  const [clipEnabled, setClipEnabled] = useState<boolean>(false);
  const [meshShader, setMeshShader] = useState<MeshShaderKey>("Phong");
  const [isLoading, setIsLoading] = useState<boolean>(false);

  // Keep latest interactive view settings in refs so layer-loading effect never depends on them.
  const viewOptsRef = useRef({
    calMin: -160 as number | undefined,
    calMax: 240 as number | undefined,
    maskColor: "red" as MaskColorKey,
    secondaryMaskColor,
    maskOpacity: 0.45,
    meshShader: "Phong" as MeshShaderKey,
    meshRgba255,
    secondaryMeshRgba255,
  });

  // Create and reuse a single Niivue instance (AGENTS.md §5).
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || nvRef.current) return;

    const nv = new Niivue({
      backColor: [0.03, 0.04, 0.06, 1],
      crosshairColor: [0.18, 0.85, 0.55, 0.9],
      isColorbar: false,
      show3Dcrosshair: true,
      dragAndDropEnabled: false,
    });

    nv.onLocationChange = (data: unknown) => {
      if (!data || typeof data !== "object") return;
      const d = data as { mm?: Float32Array; values?: Array<{ value?: number }> };
      if (d.mm && d.mm.length >= 3) {
        const coords = Array.from(d.mm.slice(0, 3), (v) => Number(v).toFixed(2));
        const val = d.values?.[0]?.value;
        const valStr = typeof val === "number" ? ` · ${val.toFixed(0)} HU` : "";
        setCrosshairText(`RAS (${coords.join(", ")}) mm${valStr}`);
        const numCoords: [number, number, number] = [
          Number(coords[0]),
          Number(coords[1]),
          Number(coords[2]),
        ];
        if (numCoords.every((n) => Number.isFinite(n))) {
          onCrosshairChangeRef.current?.(numCoords);
        }
      }
    };

    nv.attachToCanvas(canvas);
    nv.setInterpolation(false);
    nv.setRadiologicalConvention(true);
    nv.setMeshThicknessOn2D(2.0);
    nv.opts.meshThicknessOn2D = 2.0;
    nv.setSliceType(initialMode);

    nvRef.current = nv;

    return () => {
      nvRef.current = null;
    };
  }, [initialMode]);

  // Load ONLY when immutable artifact IDs change (strictly decoupled from polled run objects).
  useEffect(() => {
    const nv = nvRef.current;
    if (!nv) return;

    if (!baseVolumeArtifactId && !meshArtifactId && !secondaryMeshArtifactId) {
      setStatusText("暂无可渲染图层");
      setErrorText(null);
      return;
    }

    const seq = ++requestSeqRef.current;
    const isStale = () => seq !== requestSeqRef.current || !nvRef.current;

    const layersSummary = [
      baseVolumeArtifactId ? "CT" : null,
      maskArtifactId ? "掩码1" : null,
      secondaryMaskArtifactId ? "掩码2" : null,
      meshArtifactId ? "STL1" : null,
      secondaryMeshArtifactId ? "STL2" : null,
    ]
      .filter(Boolean)
      .join(" + ");

    setIsLoading(true);
    setErrorText(null);
    setStatusText(`正在同步图层（${layersSummary}）...`);

    syncViewerLayers(
      nv,
      {
        baseVolumeArtifactId,
        maskArtifactId,
        secondaryMaskArtifactId,
        meshArtifactId,
        secondaryMeshArtifactId,
      },
      {
        calMin: viewOptsRef.current.calMin,
        calMax: viewOptsRef.current.calMax,
        maskColor: viewOptsRef.current.maskColor,
        secondaryMaskColor,
        maskOpacity: viewOptsRef.current.maskOpacity,
        meshRgba255,
        secondaryMeshRgba255,
        meshShader: viewOptsRef.current.meshShader,
      },
      isStale,
    )
      .then(() => {
        if (!isStale()) {
          setStatusText(`渲染完成：${layersSummary}（RAS+ 放射学视角 · 交线 2 mm）`);
        }
      })
      .catch((err) => {
        if (!isStale()) {
          const msg = err instanceof Error ? err.message : "图层加载失败";
          setErrorText(msg);
          setStatusText("加载失败");
        }
      })
      .finally(() => {
        if (!isStale()) {
          setIsLoading(false);
        }
      });
  }, [
    baseVolumeArtifactId,
    maskArtifactId,
    secondaryMaskArtifactId,
    secondaryMaskColor,
    meshArtifactId,
    secondaryMeshArtifactId,
    meshRgba255,
    secondaryMeshRgba255,
  ]);

  const handleSliceMode = (mode: number) => {
    setSliceMode(mode);
    nvRef.current?.setSliceType(mode);
  };

  const handleWindowPreset = (preset: WindowPreset) => {
    setPresetLabel(preset.label);
    viewOptsRef.current.calMin = preset.min;
    viewOptsRef.current.calMax = preset.max;

    const nv = nvRef.current;
    if (!nv || !nv.volumes[0]) return;
    const vol = nv.volumes[0];
    if (preset.min === undefined || preset.max === undefined) {
      vol.cal_min = vol.global_min;
      vol.cal_max = vol.global_max;
    } else {
      vol.cal_min = preset.min;
      vol.cal_max = preset.max;
    }
    nv.updateGLVolume();
  };

  const handleMaskColor = (key: MaskColorKey) => {
    setMaskColor(key);
    viewOptsRef.current.maskColor = key;
    if (nvRef.current) {
      applyMaskColormap(nvRef.current, key, viewOptsRef.current.maskOpacity);
    }
  };

  const handleMaskOpacity = (nextOpacity: number) => {
    setMaskOpacity(nextOpacity);
    viewOptsRef.current.maskOpacity = nextOpacity;
    const nv = nvRef.current;
    if (!nv) return;
    if (nv.volumes[1]) nv.setOpacity(1, nextOpacity);
    if (nv.volumes[2]) nv.setOpacity(2, nextOpacity);
    nv.updateGLVolume();
  };

  const handleToggleClipPlane = () => {
    const next = !clipEnabled;
    setClipEnabled(next);
    const nv = nvRef.current;
    if (!nv) return;
    // NiiVue depth >= 2 disables clipping plane; [0.2, 180, 0] slices axially/obliquely in 3D view.
    nv.setClipPlane(next ? [0.15, 220, 20] : [2, 0, 0]);
  };

  const handleMeshShader = (key: MeshShaderKey) => {
    setMeshShader(key);
    viewOptsRef.current.meshShader = key;
    if (nvRef.current) {
      applyMeshShaderAll(nvRef.current, key);
    }
  };

  const handleCapture = async () => {
    const nv = nvRef.current;
    const canvas = canvasRef.current;
    if (!nv || !canvas || !onCaptureScreenshot) return;
    try {
      // Draw immediately in the same frame so preserveDrawingBuffer=false never yields a blank PNG.
      nv.drawScene();
      const blob = await new Promise<Blob | null>((resolve) => {
        canvas.toBlob((b) => resolve(b), "image/png");
      });
      if (!blob || blob.size === 0) {
        setErrorText("截图捕获失败：画布输出为空");
        return;
      }
      const modeName = SLICE_MODES.find((m) => m.type === sliceMode)?.label ?? "三视图";
      await onCaptureScreenshot(blob, modeName);
    } catch (err) {
      setErrorText(err instanceof Error ? err.message : "截图捕获失败");
    }
  };

  const hasMesh = Boolean(meshArtifactId || secondaryMeshArtifactId);

  return (
    <div
      className="flex flex-col overflow-hidden rounded-xl border border-slate-800 bg-[#0b0f17] shadow-md"
      style={{ height, minHeight: 480 }}
    >
      {/* Primary dark toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-[#121926] px-3 py-2">
        <div className="flex items-center gap-0.5 rounded-lg bg-slate-950/70 p-0.5 ring-1 ring-inset ring-slate-800">
          {SLICE_MODES.map((m) => (
            <button
              key={m.label}
              type="button"
              onClick={() => handleSliceMode(m.type)}
              className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                sliceMode === m.type
                  ? "bg-sky-600 text-white shadow-xs"
                  : "text-slate-400 hover:bg-slate-800/80 hover:text-slate-200"
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1">
          <span className="mr-1 text-[11px] font-medium text-slate-500">窗宽窗位</span>
          {WINDOW_PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => handleWindowPreset(p)}
              className={`rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                presetLabel === p.label
                  ? "bg-sky-500/20 text-sky-300 ring-1 ring-inset ring-sky-400/50"
                  : "text-slate-400 ring-1 ring-inset ring-slate-800 hover:bg-slate-800 hover:text-slate-200"
              }`}
            >
              {p.label}
            </button>
          ))}

          <div className="mx-1 h-4 w-px bg-slate-700" />

          <button
            type="button"
            onClick={handleToggleClipPlane}
            title="切换 3D 剖切面（建议在 3D 视图下查看）"
            className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
              clipEnabled
                ? "bg-amber-500/20 text-amber-300 ring-1 ring-inset ring-amber-400/50"
                : "text-slate-400 ring-1 ring-inset ring-slate-800 hover:bg-slate-800 hover:text-slate-200"
            }`}
          >
            <Scissors className="h-3 w-3" />
            剖切面
          </button>

          {hasMesh && (
            <select
              value={meshShader}
              onChange={(e) => handleMeshShader(e.target.value as MeshShaderKey)}
              aria-label="3D 网格着色器"
              className="rounded-md border border-slate-700 bg-slate-900 px-1.5 py-1 text-[11px] text-slate-200 focus:border-sky-500 focus:outline-none"
            >
              {MESH_SHADER_OPTIONS.map((sh) => (
                <option key={sh.key} value={sh.key}>
                  {sh.label}
                </option>
              ))}
            </select>
          )}

          {onCaptureScreenshot && (
            <button
              type="button"
              disabled={capturingScreenshot || isLoading}
              onClick={() => void handleCapture()}
              className="inline-flex items-center gap-1 rounded-md bg-sky-600/90 px-2.5 py-1 text-[11px] font-medium text-white transition-colors hover:bg-sky-500 disabled:opacity-50"
            >
              {capturingScreenshot ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Camera className="h-3 w-3" />
              )}
              一键截图存档
            </button>
          )}
        </div>
      </div>

      {/* Mask appearance sub-toolbar */}
      {(maskArtifactId || secondaryMaskArtifactId) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/90 bg-[#0e1420] px-3 py-1.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11px] font-medium text-slate-500">主掩码配色</span>
            {(Object.keys(MASK_COLOR_PRESETS) as MaskColorKey[]).map((key) => {
              const preset = MASK_COLOR_PRESETS[key];
              const isActive = maskColor === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => handleMaskColor(key)}
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                    isActive
                      ? "bg-slate-800 text-white ring-1 ring-inset ring-sky-400/60"
                      : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                  }`}
                >
                  <span className="h-2 w-2 rounded-full" style={{ background: preset.swatch }} />
                  {preset.label}
                </button>
              );
            })}
            {secondaryMaskArtifactId && (
              <span className="ml-2 inline-flex items-center gap-1.5 rounded-full bg-slate-800/80 px-2.5 py-0.5 text-[11px] text-slate-300">
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ background: MASK_COLOR_PRESETS[secondaryMaskColor].swatch }}
                />
                对照层：{MASK_COLOR_PRESETS[secondaryMaskColor].label}
              </span>
            )}
          </div>

          <label className="flex items-center gap-2.5 text-[11px] text-slate-400">
            <span>透明度</span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={maskOpacity}
              onChange={(e) => handleMaskOpacity(Number(e.target.value))}
              className="viewer-range w-28"
            />
            <span className="mono min-w-[34px] text-right text-slate-200">
              {Math.round(maskOpacity * 100)}%
            </span>
          </label>
        </div>
      )}

      {errorText && (
        <div className="m-2 flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
          <span>{errorText}</span>
        </div>
      )}

      <div className="viewer-canvas-wrap">
        <canvas ref={canvasRef} />
      </div>

      {/* Diagnostic status bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 bg-[#121926] px-3 py-1.5 text-[11px]">
        <span className="inline-flex items-center gap-1.5 text-slate-300">
          {isLoading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-400" />
          ) : errorText ? (
            <AlertCircle className="h-3.5 w-3.5 text-rose-400" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
          )}
          {statusText}
        </span>
        <span className="mono text-sky-300/90">{crosshairText}</span>
      </div>
    </div>
  );
}
