import type { OperatorSpecRead } from "../../api/client";
import { getPortMeta, OPERATOR_CATEGORY_LABELS } from "./types";

interface OperatorPaletteProps {
  operators: OperatorSpecRead[];
  onAddOperator: (spec: OperatorSpecRead) => void;
}

const CATEGORY_ORDER = ["preprocess", "segment", "reconstruct", "mesh"];

export function OperatorPalette({ operators, onAddOperator }: OperatorPaletteProps) {
  const grouped = new Map<string, OperatorSpecRead[]>();
  for (const op of operators) {
    const list = grouped.get(op.category) ?? [];
    list.push(op);
    grouped.set(op.category, list);
  }

  const orderedCategories = [
    ...CATEGORY_ORDER.filter((c) => grouped.has(c)),
    ...Array.from(grouped.keys()).filter((c) => !CATEGORY_ORDER.includes(c)),
  ];

  return (
    <aside className="workbench-palette">
      <div className="panel-heading">算子库</div>
      <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 10 }}>
        点击添加到画布，再拖线连接端口
      </div>

      {orderedCategories.map((cat) => {
        const items = grouped.get(cat) ?? [];
        return (
          <div key={cat} style={{ marginBottom: 14 }}>
            <div className="palette-group-title">
              {OPERATOR_CATEGORY_LABELS[cat] ?? cat}
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {items.map((op) => {
                const inTypes = Object.values(op.input_spec);
                const outTypes = Object.values(op.output_spec);
                return (
                  <button
                    key={op.operator_id}
                    type="button"
                    className="palette-item"
                    onClick={() => onAddOperator(op)}
                    title={op.description}
                  >
                    <div style={{ fontWeight: 600, fontSize: 13 }}>{op.display_name}</div>
                    <div className="mono" style={{ fontSize: 10, color: "var(--muted)", marginTop: 2 }}>
                      {op.operator_id} · v{op.version}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 4, marginTop: 6, flexWrap: "wrap" }}>
                      {inTypes.map((t, i) => (
                        <span
                          key={`in-${i}`}
                          className="dag-port-dot"
                          style={{ background: getPortMeta(t).color }}
                          title={`输入：${getPortMeta(t).label}`}
                        />
                      ))}
                      <span style={{ fontSize: 10, color: "var(--muted)" }}>→</span>
                      {outTypes.map((t, i) => (
                        <span
                          key={`out-${i}`}
                          className="dag-port-dot"
                          style={{ background: getPortMeta(t).color }}
                          title={`输出：${getPortMeta(t).label}`}
                        />
                      ))}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        );
      })}

      <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
        <div className="palette-group-title">端口类型图例</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 11, color: "var(--muted)" }}>
          {["CT_VOLUME_HU", "MASK_LABEL", "MESH_STL", "METRICS_JSON"].map((typeKey) => {
            const meta = getPortMeta(typeKey);
            return (
              <div key={typeKey} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <span className="dag-port-dot" style={{ background: meta.color }} />
                <span>{meta.label}</span>
              </div>
            );
          })}
        </div>
      </div>
    </aside>
  );
}
