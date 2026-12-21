import { ArrowRight, Plus } from "lucide-react";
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
    <aside className="thin-scroll overflow-y-auto border-r border-slate-200 bg-white p-3.5">
      <div className="mb-1 text-xs font-semibold text-slate-900">算子库</div>
      <p className="mb-3.5 text-[11px] leading-relaxed text-slate-500">
        点击添加算子到画布，拖曳端口圆点建立连线
      </p>

      {orderedCategories.map((cat) => {
        const items = grouped.get(cat) ?? [];
        return (
          <div key={cat} className="mb-4">
            <div className="mb-1.5 px-1 text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
              {OPERATOR_CATEGORY_LABELS[cat] ?? cat}
            </div>
            <div className="flex flex-col gap-1.5">
              {items.map((op) => {
                const inTypes = Object.values(op.input_spec);
                const outTypes = Object.values(op.output_spec);
                return (
                  <button
                    key={op.operator_id}
                    type="button"
                    onClick={() => onAddOperator(op)}
                    title={op.description}
                    className="group w-full rounded-lg border border-slate-200/90 bg-slate-50/50 p-2.5 text-left transition-all hover:border-sky-300 hover:bg-sky-50/60 hover:shadow-2xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-slate-800 group-hover:text-sky-800">
                          {op.display_name}
                        </div>
                        <div className="mono mt-0.5 truncate text-[10px] text-slate-400">
                          {op.operator_id} · v{op.version}
                        </div>
                      </div>
                      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-white text-slate-400 ring-1 ring-slate-200 transition-colors group-hover:bg-sky-600 group-hover:text-white group-hover:ring-sky-600">
                        <Plus className="h-3 w-3" />
                      </span>
                    </div>

                    <div className="mt-2 flex items-center gap-1.5">
                      {inTypes.map((t, i) => (
                        <span
                          key={`in-${i}`}
                          className="h-2 w-2 rounded-full"
                          style={{ background: getPortMeta(t).color }}
                          title={`输入：${getPortMeta(t).label}`}
                        />
                      ))}
                      <ArrowRight className="h-2.5 w-2.5 text-slate-300" />
                      {outTypes.map((t, i) => (
                        <span
                          key={`out-${i}`}
                          className="h-2 w-2 rounded-full"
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

      <div className="mt-3 border-t border-slate-100 pt-3">
        <div className="mb-2 px-1 text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
          端口类型图例
        </div>
        <div className="grid grid-cols-2 gap-1.5 px-1 text-[11px] text-slate-600">
          {["CT_VOLUME_HU", "MASK_LABEL", "MESH_STL", "METRICS_JSON"].map((typeKey) => {
            const meta = getPortMeta(typeKey);
            return (
              <div key={typeKey} className="flex items-center gap-1.5">
                <span
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{ background: meta.color }}
                />
                <span className="truncate">{meta.label}</span>
              </div>
            );
          })}
        </div>
      </div>
    </aside>
  );
}
