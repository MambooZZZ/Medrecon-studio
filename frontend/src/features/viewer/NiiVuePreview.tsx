import { useEffect, useRef, useState } from "react";
import { Niivue, SLICE_TYPE } from "@niivue/niivue";
import { fetchArtifactBlob } from "../../api/client";

interface NiiVuePreviewProps {
  rawArtifactId: string;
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

export function NiiVuePreview({ rawArtifactId }: NiiVuePreviewProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const nvRef = useRef<Niivue | null>(null);
  const [statusText, setStatusText] = useState<string>("正在初始化阅片器...");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [crosshairText, setCrosshairText] = useState<string>("—");
  const [sliceMode, setSliceMode] = useState<number>(SLICE_TYPE.MULTIPLANAR);
  const [presetLabel, setPresetLabel] = useState<string>("软组织 (-160~240)");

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
    // Hard rules per AGENTS.md §5 / ADR-002 (NiiVue 0.46)
    nv.setInterpolation(false); // Smooth trilinear grayscale CT
    nv.setRadiologicalConvention(true); // Match 3D Slicer radiological L/R
    nv.setMeshThicknessOn2D(2.0);
    nv.opts.meshThicknessOn2D = 2.0;
    nv.setSliceType(SLICE_TYPE.MULTIPLANAR);

    nvRef.current = nv;

    return () => {
      nvRef.current = null;
    };
  }, []);

  // Load ONLY when immutable rawArtifactId changes (never depend on polled objects).
  useEffect(() => {
    const nv = nvRef.current;
    if (!nv || !rawArtifactId) return;

    let cancelled = false;
    let objectUrl: string | null = null;

    async function loadPreview() {
      setErrorText(null);
      setStatusText("正在下载降采样预览体数据...");
      try {
        const blob = await fetchArtifactBlob(rawArtifactId, "preview");
        if (cancelled || !nvRef.current) return;

        objectUrl = URL.createObjectURL(blob);
        setStatusText("正在渲染 RAS+ 视图...");
        await nvRef.current.loadVolumes([{ url: objectUrl, name: "preview.nii.gz" }]);
        await nvRef.current.loadMeshes([]);

        const vol = nvRef.current.volumes[0];
        if (vol) {
          vol.cal_min = -160;
          vol.cal_max = 240;
          nvRef.current.updateGLVolume();
        }
        nvRef.current.drawScene();
        if (!cancelled) {
          setStatusText("预览加载完成（RAS+ 放射学视角）");
        }
      } catch (err) {
        if (!cancelled) {
          const msg = err instanceof Error ? err.message : "预览加载失败";
          setErrorText(msg);
          setStatusText("加载失败");
        }
      } finally {
        // Revoke object URL strictly AFTER await loadVolumes completes.
        if (objectUrl) {
          URL.revokeObjectURL(objectUrl);
        }
      }
    }

    void loadPreview();
    return () => {
      cancelled = true;
    };
  }, [rawArtifactId]);

  const handleSliceMode = (mode: number) => {
    setSliceMode(mode);
    nvRef.current?.setSliceType(mode);
  };

  const handleWindowPreset = (preset: WindowPreset) => {
    setPresetLabel(preset.label);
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

  return (
    <div className="viewer-shell">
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

      {errorText && (
        <div className="error-banner" style={{ margin: 8 }}>
          {errorText}
        </div>
      )}

      <div className="viewer-canvas-wrap">
        <canvas ref={canvasRef} />
      </div>

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          gap: 12,
          padding: "6px 12px",
          fontSize: 12,
          color: "var(--muted)",
          background: "var(--surface-alt)",
          borderTop: "1px solid var(--border)",
        }}
      >
        <span>{statusText}</span>
        <span className="mono">{crosshairText}</span>
      </div>
    </div>
  );
}
