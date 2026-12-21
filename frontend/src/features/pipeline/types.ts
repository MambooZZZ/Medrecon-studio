import type { Node } from "@xyflow/react";
import type { NodeExecutionRead, OperatorSpecRead } from "../../api/client";

export type ArtifactPortType =
  | "CT_VOLUME_HU"
  | "MASK_LABEL"
  | "MESH_STL"
  | "METRICS_JSON"
  | string;

export interface DagPosition {
  x: number;
  y: number;
}

export interface DagVolumeSourceNode {
  id: string;
  type: "volume_source";
  position?: DagPosition;
}

export interface DagOperatorNode {
  id: string;
  type: "operator";
  operator_id: string;
  operator_version?: string;
  params?: Record<string, unknown>;
  position?: DagPosition;
}

export type DagNodeDef = DagVolumeSourceNode | DagOperatorNode;

export interface DagEdgeDef {
  source_node: string;
  source_port: string;
  target_node: string;
  target_port: string;
}

export interface DagDefinition {
  nodes: DagNodeDef[];
  edges: DagEdgeDef[];
}

export interface PortMeta {
  label: string;
  color: string;
}

export const PORT_TYPE_META: Record<string, PortMeta> = {
  CT_VOLUME_HU: { label: "CT 体数据", color: "#38bdf8" },
  MASK_LABEL: { label: "标签掩码", color: "#22c55e" },
  MESH_STL: { label: "STL 网格", color: "#f59e0b" },
  METRICS_JSON: { label: "指标 JSON", color: "#a78bfa" },
};

export function getPortMeta(portType: string): PortMeta {
  return PORT_TYPE_META[portType] ?? { label: portType, color: "#94a3b8" };
}

export const OPERATOR_CATEGORY_LABELS: Record<string, string> = {
  preprocess: "预处理",
  segment: "分割与形态学",
  reconstruct: "表面重建",
  mesh: "网格后处理",
};

export interface StatusMeta {
  label: string;
  color: string;
  badgeClass: string;
  badgeVariant: "success" | "info" | "warning" | "danger" | "neutral" | "cache";
  execPillClass: string;
}

export const NODE_STATUS_META: Record<string, StatusMeta> = {
  PENDING: {
    label: "待调度",
    color: "#64748b",
    badgeClass: "badge-muted",
    badgeVariant: "neutral",
    execPillClass: "dag-exec-muted",
  },
  QUEUED: {
    label: "排队中",
    color: "#38bdf8",
    badgeClass: "badge-info",
    badgeVariant: "info",
    execPillClass: "dag-exec-info",
  },
  RUNNING: {
    label: "运行中",
    color: "#0ea5e9",
    badgeClass: "badge-info",
    badgeVariant: "info",
    execPillClass: "dag-exec-info",
  },
  CANCELLING: {
    label: "取消中",
    color: "#f59e0b",
    badgeClass: "badge-warn",
    badgeVariant: "warning",
    execPillClass: "dag-exec-warn",
  },
  SUCCEEDED: {
    label: "已完成",
    color: "#10b981",
    badgeClass: "badge-ok",
    badgeVariant: "success",
    execPillClass: "dag-exec-ok",
  },
  FAILED: {
    label: "失败",
    color: "#f43f5e",
    badgeClass: "badge-err",
    badgeVariant: "danger",
    execPillClass: "dag-exec-err",
  },
  CANCELLED: {
    label: "已取消",
    color: "#f59e0b",
    badgeClass: "badge-warn",
    badgeVariant: "warning",
    execPillClass: "dag-exec-warn",
  },
  SKIPPED: {
    label: "已跳过",
    color: "#94a3b8",
    badgeClass: "badge-muted",
    badgeVariant: "neutral",
    execPillClass: "dag-exec-muted",
  },
};

export function getStatusMeta(status: string): StatusMeta {
  return (
    NODE_STATUS_META[status] ?? {
      label: status,
      color: "#94a3b8",
      badgeClass: "badge-muted",
      badgeVariant: "neutral",
      execPillClass: "dag-exec-muted",
    }
  );
}

export function formatDurationMs(durationMs: unknown): string | null {
  if (typeof durationMs !== "number" || !Number.isFinite(durationMs) || durationMs < 0) {
    return null;
  }
  if (durationMs < 1000) {
    return `${Math.round(durationMs)} ms`;
  }
  return `${(durationMs / 1000).toFixed(2)} s`;
}

export type VolumeSourceNodeData = {
  label: string;
  isSelectedForViewer?: boolean;
};

export type OperatorNodeData = {
  operatorId: string;
  operatorSpec?: OperatorSpecRead;
  params: Record<string, unknown>;
  execution?: NodeExecutionRead;
  isSelectedForViewer?: boolean;
};

export type PipelineFlowNode =
  | Node<VolumeSourceNodeData, "volume_source">
  | Node<OperatorNodeData, "operator">;
