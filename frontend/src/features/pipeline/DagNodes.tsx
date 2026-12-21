import { Handle, Position, type NodeProps, type NodeTypes } from "@xyflow/react";
import { Zap } from "lucide-react";
import { makeInHandleId, makeOutHandleId } from "./dagValidation";
import {
  formatDurationMs,
  getPortMeta,
  getStatusMeta,
  type OperatorNodeData,
  type VolumeSourceNodeData,
} from "./types";

const CATEGORY_STRIPE_COLORS: Record<string, string> = {
  preprocess: "#38bdf8",
  segment: "#10b981",
  reconstruct: "#f59e0b",
  mesh: "#a78bfa",
};

function VolumeSourceNode({ data, selected }: NodeProps) {
  const nodeData = data as VolumeSourceNodeData;
  const volMeta = getPortMeta("CT_VOLUME_HU");
  const isHighlighted = selected || nodeData.isSelectedForViewer;

  return (
    <div
      className={`dag-node dag-node-source ${isHighlighted ? "dag-node-selected" : ""}`}
      title="目标病例的原始 RAS+ CT 体数据（不可删除）"
    >
      <div className="dag-node-stripe" style={{ background: "#0ea5e9" }} />
      <div className="dag-node-body">
        <div className="dag-node-header">
          <span className="dag-node-title">{nodeData.label || "原始 CT 体数据"}</span>
          <span className="dag-exec-pill dag-exec-info">源节点</span>
        </div>
        <div className="dag-node-sub mono">volume_source</div>

        <div className="dag-node-ports">
          <div className="dag-port-col dag-port-col-right" style={{ width: "100%" }}>
            <div className="dag-port-row dag-port-row-out">
              <span className="mono" style={{ fontSize: 10 }}>volume</span>
              <span
                className="dag-port-dot"
                style={{ background: volMeta.color }}
                title={volMeta.label}
              />
              <Handle
                type="source"
                position={Position.Right}
                id={makeOutHandleId("volume")}
                className="dag-handle"
                style={{ background: volMeta.color }}
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function OperatorNode({ id, data, selected }: NodeProps) {
  const nodeData = data as OperatorNodeData;
  const spec = nodeData.operatorSpec;
  const exec = nodeData.execution;
  const statusMeta = exec ? getStatusMeta(exec.status) : null;
  const isHighlighted = selected || nodeData.isSelectedForViewer;

  const inputPorts = Object.entries(spec?.input_spec ?? {});
  const outputPorts = Object.entries(spec?.output_spec ?? {});
  const progressPct = exec ? Math.round(Math.max(0, Math.min(1, exec.progress)) * 100) : 0;
  const durationLabel = exec ? formatDurationMs(exec.metrics?.duration_ms) : null;
  const stripeColor =
    statusMeta?.color ??
    CATEGORY_STRIPE_COLORS[spec?.category ?? ""] ??
    "#64748b";

  return (
    <div
      className={`dag-node ${isHighlighted ? "dag-node-selected" : ""}`}
      style={statusMeta ? { borderColor: `${statusMeta.color}99` } : undefined}
    >
      <div className="dag-node-stripe" style={{ background: stripeColor }} />
      <div className="dag-node-body">
        <div className="dag-node-header">
          <span className="dag-node-title" title={spec?.description ?? nodeData.operatorId}>
            {spec?.display_name ?? nodeData.operatorId}
          </span>
          {spec && <span className="dag-node-ver mono">v{spec.version}</span>}
        </div>

        <div className="dag-node-sub mono">{id}</div>

        <div className="dag-node-ports">
          <div className="dag-port-col">
            {inputPorts.map(([port, pType]) => {
              const meta = getPortMeta(pType);
              return (
                <div key={port} className="dag-port-row dag-port-row-in">
                  <Handle
                    type="target"
                    position={Position.Left}
                    id={makeInHandleId(port)}
                    className="dag-handle"
                    style={{ background: meta.color }}
                  />
                  <span
                    className="dag-port-dot"
                    style={{ background: meta.color }}
                    title={meta.label}
                  />
                  <span className="mono" style={{ fontSize: 10 }}>{port}</span>
                </div>
              );
            })}
          </div>

          <div className="dag-port-col dag-port-col-right">
            {outputPorts.map(([port, pType]) => {
              const meta = getPortMeta(pType);
              return (
                <div key={port} className="dag-port-row dag-port-row-out">
                  <span className="mono" style={{ fontSize: 10 }}>{port}</span>
                  <span
                    className="dag-port-dot"
                    style={{ background: meta.color }}
                    title={meta.label}
                  />
                  <Handle
                    type="source"
                    position={Position.Right}
                    id={makeOutHandleId(port)}
                    className="dag-handle"
                    style={{ background: meta.color }}
                  />
                </div>
              );
            })}
          </div>
        </div>

        {exec && statusMeta && (
          <div className="dag-node-exec">
            <div className="dag-node-exec-row">
              <span className={`dag-exec-pill ${statusMeta.execPillClass}`}>
                {statusMeta.label}
              </span>
              {exec.cache_hit ? (
                <span className="dag-exec-pill dag-exec-cache">
                  <Zap style={{ width: 10, height: 10 }} />
                  缓存命中 · 0 ms
                </span>
              ) : durationLabel ? (
                <span className="mono" style={{ fontSize: 10, color: "#94a3b8" }}>
                  {durationLabel}
                </span>
              ) : null}
            </div>

            {exec.status === "RUNNING" && (
              <div className="dag-progress-track">
                <div className="dag-progress-fill" style={{ width: `${progressPct}%` }} />
              </div>
            )}

            {exec.status === "FAILED" && exec.error_message && (
              <div className="dag-node-err" title={exec.error_message}>
                {exec.error_message}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// Defined at module top-level to prevent React Flow from remounting custom nodes on every render.
export const DAG_NODE_TYPES: NodeTypes = {
  volume_source: VolumeSourceNode,
  operator: OperatorNode,
};
