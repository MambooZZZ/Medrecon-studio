import { useEffect, useRef, useState } from "react";
import { Niivue, SLICE_TYPE } from "@niivue/niivue";
import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";
import {
  applyMaskColormap,
  MASK_COLOR_PRESETS,
  syncViewerLayers,
  type MaskColorKey,
} from "./syncViewerLayers";

export interface NiiVueViewerProps {
  baseVolumeArtifactId: string | null;
  maskArtifactId?: string | null;
  meshArtifactId?: string | null;
  height?: number | string;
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
  meshArtifactId = null,
  height = 560,
}: NiiVueViewerProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const nvRef = useRef<Niivue | null>(null);
  const requestSeqRef = useRef<number>(0);

  const [statusText, setStatusText] = useState<string>("正在初始化阅片器...");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [crosshairText, setCrosshairText] = useState<string>("RAS —");
  const [sliceMode, setSliceMode] = useState<number>(SLICE_TYPE.MULTIPLANAR);
  const [presetLabel, setPresetLabel] = useState<string>("软组织 (-160~240)");
  const [maskColor, setMaskColor] = useState<MaskColorKey>("red");
  const [maskOpacity, setMaskOpacity] = useState<number>(0.45);
  const [isLoading, setIsLoading] = useState<boolean>(false);

  // Keep latest interactive view settings in refs so layer-loading effect never depends on them.
  const viewOptsRef = useRef({
    calMin: -160 as number | undefined,
    calMax: 240 as number | undefined,
    maskColor: "red" as MaskColorKey,
    maskOpacity: 0.45,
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
        // data.mm is a 4-element homogeneous Float32Array [x, y, z, 1].
        const coords = Array.from(d.mm.slice(0, 3), (v) => Number(v).toFixed(2));
        const val = d.values?.[0]?.value;
        const valStr = typeof val === "number" ? ` · ${val.toFixed(0)} HU` : "";
        setCrosshairText(`RAS (${coords.join(", ")}) mm${valStr}`);
      }
    };

    nv.attachToCanvas(canvas);
    // Hard rules per AGENTS.md §5 / ADR-002 (NiiVue 0.46).
    nv.setInterpolation(false);
    nv.setRadiologicalConvention(true);
    nv.setMeshThicknessOn2D(2.0);
    nv.opts.meshThicknessOn2D = 2.0;
    nv.setSliceType(SLICE_TYPE.MULTIPLANAR);

    nvRef.current = nv;

    return () => {
      nvRef.current = null;
    };
  }, []);

  // Load ONLY when immutable artifact IDs change (strictly decoupled from polled run objects).
  useEffect(() => {
    const nv = nvRef.current;
    if (!nv) return;

    if (!baseVolumeArtifactId && !meshArtifactId) {
      setStatusText("暂无可渲染图层");
      setErrorText(null);
      return;
    }

    const seq = ++requestSeqRef.current;
    const isStale = () => seq !== requestSeqRef.current || !nvRef.current;

    const layersSummary = [
      baseVolumeArtifactId ? "CT" : null,
      maskArtifactId ? "掩码" : null,
      meshArtifactId ? "STL" : null,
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
        meshArtifactId,
      },
      {
        calMin: viewOptsRef.current.calMin,
        calMax: viewOptsRef.current.calMax,
        maskColor: viewOptsRef.current.maskColor,
        maskOpacity: viewOptsRef.current.maskOpacity,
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
  }, [baseVolumeArtifactId, maskArtifactId, meshArtifactId]);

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
    if (nv && nv.volumes[1]) {
      nv.setOpacity(1, nextOpacity);
      nv.updateGLVolume();
    }
  };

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
        </div>
      </div>

      {/* Mask appearance sub-toolbar */}
      {maskArtifactId && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/90 bg-[#0e1420] px-3 py-1.5">
          <div className="flex items-center gap-1.5">
            <span className="mr-1 text-[11px] font-medium text-slate-500">掩码离散配色</span>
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
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ background: preset.swatch }}
                  />
                  {preset.label}
                </button>
              );
            })}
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
