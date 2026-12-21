import { useEffect, useRef, useState } from "react";
import { Niivue, SLICE_TYPE } from "@niivue/niivue";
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
  { label: "轴位 Axial", type: SLICE_TYPE.AXIAL },
  { label: "冠状 Coronal", type: SLICE_TYPE.CORONAL },
  { label: "矢状 Sagittal", type: SLICE_TYPE.SAGITTAL },
  { label: "3D", type: SLICE_TYPE.RENDER },
];

export function NiiVueViewer({
  baseVolumeArtifactId,
  maskArtifactId = null,
  meshArtifactId = null,
  height,
}: NiiVueViewerProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const nvRef = useRef<Niivue | null>(null);
  const requestSeqRef = useRef<number>(0);

  const [statusText, setStatusText] = useState<string>("正在初始化阅片器...");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [crosshairText, setCrosshairText] = useState<string>("—");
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
      backColor: [0.03, 0.05, 0.09, 1],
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
        const valStr = typeof val === "number" ? ` | ${val.toFixed(0)} HU` : "";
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
    <div className="viewer-shell" style={height ? { height } : undefined}>
      <div className="viewer-toolbar">
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {SLICE_MODES.map((m) => (
            <button
              key={m.label}
              type="button"
              className={sliceMode === m.type ? "active" : ""}
              onClick={() => handleSliceMode(m.type)}
            >
              {m.label}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <span style={{ fontSize: 12, color: "var(--muted)" }}>窗宽窗位:</span>
          {WINDOW_PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              className={presetLabel === p.label ? "active" : ""}
              onClick={() => handleWindowPreset(p)}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {maskArtifactId && (
        <div className="viewer-subtoolbar">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span style={{ fontSize: 12, color: "var(--muted)" }}>掩码离散配色:</span>
            {(Object.keys(MASK_COLOR_PRESETS) as MaskColorKey[]).map((key) => {
              const preset = MASK_COLOR_PRESETS[key];
              return (
                <button
                  key={key}
                  type="button"
                  className={maskColor === key ? "active" : ""}
                  style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "3px 8px", fontSize: 12 }}
                  onClick={() => handleMaskColor(key)}
                >
                  <span
                    style={{
                      width: 10,
                      height: 10,
                      borderRadius: "50%",
                      background: preset.swatch,
                      display: "inline-block",
                    }}
                  />
                  {preset.label}
                </button>
              );
            })}
          </div>

          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--muted)" }}>
            <span>掩码透明度</span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={maskOpacity}
              onChange={(e) => handleMaskOpacity(Number(e.target.value))}
              style={{ width: 120, padding: 0 }}
            />
            <span className="mono" style={{ minWidth: 34, color: "var(--text)" }}>
              {Math.round(maskOpacity * 100)}%
            </span>
          </label>
        </div>
      )}

      {errorText && (
        <div className="error-banner" style={{ margin: 8 }}>
          {errorText}
        </div>
      )}

      <div className="viewer-canvas-wrap">
        <canvas ref={canvasRef} />
      </div>

      <div className="viewer-statusbar">
        <span>{isLoading ? "⏳ " : ""}{statusText}</span>
        <span className="mono">{crosshairText}</span>
      </div>
    </div>
  );
}
