import { MarkerType, type Connection, type Edge } from "@xyflow/react";
import type { NodeExecutionRead, OperatorSpecRead } from "../../api/client";
import {
  getPortMeta,
  type DagDefinition,
  type DagEdgeDef,
  type DagNodeDef,
  type OperatorNodeData,
  type PipelineFlowNode,
} from "./types";

export const OUT_HANDLE_PREFIX = "out:";
export const IN_HANDLE_PREFIX = "in:";

export function makeOutHandleId(port: string): string {
  return `${OUT_HANDLE_PREFIX}${port}`;
}

export function makeInHandleId(port: string): string {
  return `${IN_HANDLE_PREFIX}${port}`;
}

export function stripHandlePrefix(handleId: string | null | undefined, prefix: string): string {
  if (!handleId) return "";
  return handleId.startsWith(prefix) ? handleId.slice(prefix.length) : handleId;
}

export function getPortArtifactType(
  node: PipelineFlowNode | undefined,
  port: string,
  direction: "in" | "out",
  operatorMap: Map<string, OperatorSpecRead>,
): string | null {
  if (!node || !port) return null;
  if (node.type === "volume_source") {
    return direction === "out" && port === "volume" ? "CT_VOLUME_HU" : null;
  }
  const opData = node.data as OperatorNodeData;
  const spec = opData.operatorSpec ?? operatorMap.get(opData.operatorId);
  if (!spec) return null;
  const portDict = direction === "out" ? spec.output_spec : spec.input_spec;
  return portDict[port] ?? null;
}

export function dagToFlow(
  dag: DagDefinition,
  operatorMap: Map<string, OperatorSpecRead>,
  execMap?: Map<string, NodeExecutionRead>,
  selectedViewerNodeId?: string | null,
): { nodes: PipelineFlowNode[]; edges: Edge[] } {
  const nodes: PipelineFlowNode[] = dag.nodes.map((n, index) => {
    const position = n.position ?? { x: index * 260, y: 180 };
    if (n.type === "volume_source") {
      return {
        id: n.id,
        type: "volume_source",
        position,
        deletable: false,
        data: {
          label: "原始 CT 体数据",
          isSelectedForViewer: selectedViewerNodeId === n.id,
        },
      };
    }
    const spec = operatorMap.get(n.operator_id);
    const execution = execMap?.get(n.id);
    return {
      id: n.id,
      type: "operator",
      position,
      data: {
        operatorId: n.operator_id,
        operatorSpec: spec,
        params: n.params ? { ...n.params } : {},
        execution,
        isSelectedForViewer: selectedViewerNodeId === n.id,
      },
    };
  });

  const nodeMap = new Map(nodes.map((n) => [n.id, n]));

  const edges: Edge[] = dag.edges.map((e, idx) => {
    const srcNode = nodeMap.get(e.source_node);
    const portType = getPortArtifactType(srcNode, e.source_port, "out", operatorMap) ?? "";
    const meta = getPortMeta(portType);
    return {
      id: `edge-${e.source_node}:${e.source_port}->${e.target_node}:${e.target_port}-${idx}`,
      source: e.source_node,
      sourceHandle: makeOutHandleId(e.source_port),
      target: e.target_node,
      targetHandle: makeInHandleId(e.target_port),
      type: "smoothstep",
      animated: execMap?.get(e.target_node)?.status === "RUNNING",
      style: { stroke: meta.color, strokeWidth: 2 },
      markerEnd: { type: MarkerType.ArrowClosed, color: meta.color, width: 16, height: 16 },
    };
  });

  return { nodes, edges };
}

export function flowToDag(nodes: PipelineFlowNode[], edges: Edge[]): DagDefinition {
  const dagNodes: DagNodeDef[] = nodes.map((node) => {
    const position = {
      x: Math.round(node.position.x),
      y: Math.round(node.position.y),
    };
    if (node.type === "volume_source") {
      return {
        id: node.id,
        type: "volume_source",
        position,
      };
    }
    const opData = node.data as OperatorNodeData;
    return {
      id: node.id,
      type: "operator",
      operator_id: opData.operatorId,
      params: { ...opData.params },
      position,
    };
  });

  const dagEdges: DagEdgeDef[] = edges.map((e) => ({
    source_node: e.source,
    source_port: stripHandlePrefix(e.sourceHandle, OUT_HANDLE_PREFIX),
    target_node: e.target,
    target_port: stripHandlePrefix(e.targetHandle, IN_HANDLE_PREFIX),
  }));

  return { nodes: dagNodes, edges: dagEdges };
}

function wouldCreateCycle(sourceId: string, targetId: string, edges: Edge[]): boolean {
  const adjacency = new Map<string, string[]>();
  for (const e of edges) {
    const list = adjacency.get(e.source) ?? [];
    list.push(e.target);
    adjacency.set(e.source, list);
  }
  const visited = new Set<string>();
  const stack: string[] = [targetId];
  while (stack.length > 0) {
    const curr = stack.pop()!;
    if (curr === sourceId) return true;
    if (visited.has(curr)) continue;
    visited.add(curr);
    for (const next of adjacency.get(curr) ?? []) {
      stack.push(next);
    }
  }
  return false;
}

export interface ConnectionCheckResult {
  valid: boolean;
  reason?: string;
}

export function validateConnection(
  connection: Connection | Edge,
  nodes: PipelineFlowNode[],
  edges: Edge[],
  operatorMap: Map<string, OperatorSpecRead>,
): ConnectionCheckResult {
  const { source, target, sourceHandle, targetHandle } = connection;
  if (!source || !target) {
    return { valid: false, reason: "连线缺少源节点或目标节点" };
  }
  if (source === target) {
    return { valid: false, reason: "禁止节点连接到自身（自环）" };
  }
  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  const srcNode = nodeMap.get(source);
  const dstNode = nodeMap.get(target);
  if (!srcNode || !dstNode) {
    return { valid: false, reason: "源节点或目标节点不存在" };
  }
  if (dstNode.type === "volume_source") {
    return { valid: false, reason: "volume_source 源节点不能接收任何输入连线" };
  }

  const srcPort = stripHandlePrefix(sourceHandle, OUT_HANDLE_PREFIX);
  const dstPort = stripHandlePrefix(targetHandle, IN_HANDLE_PREFIX);
  const srcType = getPortArtifactType(srcNode, srcPort, "out", operatorMap);
  const dstType = getPortArtifactType(dstNode, dstPort, "in", operatorMap);

  if (!srcType || !dstType) {
    return { valid: false, reason: `无效端口：${source}.${srcPort} → ${target}.${dstPort}` };
  }
  if (srcType !== dstType) {
    const srcMeta = getPortMeta(srcType);
    const dstMeta = getPortMeta(dstType);
    return {
      valid: false,
      reason: `端口类型不匹配：${source}.${srcPort}（${srcMeta.label} / ${srcType}）不能连接到 ${target}.${dstPort}（${dstMeta.label} / ${dstType}）`,
    };
  }

  const existingIncoming = edges.some(
    (e) =>
      e.target === target &&
      stripHandlePrefix(e.targetHandle, IN_HANDLE_PREFIX) === dstPort,
  );
  if (existingIncoming) {
    return {
      valid: false,
      reason: `节点 ${target} 的输入端口 "${dstPort}" 已有连线（每个输入端口仅允许 1 条入边）`,
    };
  }

  if (wouldCreateCycle(source, target, edges)) {
    return { valid: false, reason: "该连线会导致 DAG 出现循环依赖（环），已拦截" };
  }

  return { valid: true };
}

export function validateDagBeforeSubmit(
  nodes: PipelineFlowNode[],
  edges: Edge[],
  operatorMap: Map<string, OperatorSpecRead>,
): string[] {
  const errors: string[] = [];
  const sourceNodes = nodes.filter((n) => n.type === "volume_source");
  const operatorNodes = nodes.filter((n) => n.type === "operator");

  if (sourceNodes.length !== 1) {
    errors.push(`必须包含且仅包含 1 个 volume_source 源节点（当前 ${sourceNodes.length} 个）`);
  }
  if (operatorNodes.length === 0) {
    errors.push("至少需要添加 1 个算子节点");
  }

  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  const incomingByNode = new Map<string, Map<string, Edge>>();
  for (const n of operatorNodes) {
    incomingByNode.set(n.id, new Map());
  }

  for (const e of edges) {
    const srcNode = nodeMap.get(e.source);
    const dstNode = nodeMap.get(e.target);
    const srcPort = stripHandlePrefix(e.sourceHandle, OUT_HANDLE_PREFIX);
    const dstPort = stripHandlePrefix(e.targetHandle, IN_HANDLE_PREFIX);
    const srcType = getPortArtifactType(srcNode, srcPort, "out", operatorMap);
    const dstType = getPortArtifactType(dstNode, dstPort, "in", operatorMap);
    if (!srcType || !dstType) {
      errors.push(`存在无效连线：${e.source}.${srcPort} → ${e.target}.${dstPort}`);
      continue;
    }
    if (srcType !== dstType) {
      errors.push(
        `端口类型不匹配：${e.source}.${srcPort} (${srcType}) → ${e.target}.${dstPort} (${dstType})`,
      );
    }
    const map = incomingByNode.get(e.target);
    if (map) {
      if (map.has(dstPort)) {
        errors.push(`节点 ${e.target} 的输入端口 "${dstPort}" 存在多条入边`);
      } else {
        map.set(dstPort, e);
      }
    }
  }

  for (const n of operatorNodes) {
    const opData = n.data as OperatorNodeData;
    const spec = opData.operatorSpec ?? operatorMap.get(opData.operatorId);
    if (!spec) {
      errors.push(`节点 ${n.id} 引用了未知算子：${opData.operatorId}`);
      continue;
    }
    const incoming = incomingByNode.get(n.id) ?? new Map();
    for (const port of Object.keys(spec.input_spec)) {
      if (!incoming.has(port)) {
        errors.push(`节点 ${n.id}（${spec.display_name}）缺少必填输入连线：${port}`);
      }
    }
  }

  // Kahn topological sort cycle check
  const indegree = new Map<string, number>();
  const adj = new Map<string, string[]>();
  for (const n of nodes) {
    indegree.set(n.id, 0);
    adj.set(n.id, []);
  }
  for (const e of edges) {
    if (!indegree.has(e.source) || !indegree.has(e.target)) continue;
    adj.get(e.source)!.push(e.target);
    indegree.set(e.target, (indegree.get(e.target) ?? 0) + 1);
  }
  const queue: string[] = [];
  for (const [id, deg] of indegree.entries()) {
    if (deg === 0) queue.push(id);
  }
  let visitedCount = 0;
  while (queue.length > 0) {
    const curr = queue.shift()!;
    visitedCount += 1;
    for (const nxt of adj.get(curr) ?? []) {
      const nextDeg = (indegree.get(nxt) ?? 0) - 1;
      indegree.set(nxt, nextDeg);
      if (nextDeg === 0) queue.push(nxt);
    }
  }
  if (visitedCount !== nodes.length) {
    errors.push("DAG 中存在循环依赖（环），请检查连线");
  }

  return errors;
}
