import { useCallback } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  ReactFlow,
  type Connection,
  type Edge,
  type OnEdgesChange,
  type OnNodesChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { OperatorSpecRead } from "../../api/client";
import { DAG_NODE_TYPES } from "./DagNodes";
import { validateConnection } from "./dagValidation";
import type { PipelineFlowNode } from "./types";

interface DagCanvasProps {
  nodes: PipelineFlowNode[];
  edges: Edge[];
  operatorMap: Map<string, OperatorSpecRead>;
  editable: boolean;
  onNodesChange?: OnNodesChange<PipelineFlowNode>;
  onEdgesChange?: OnEdgesChange<Edge>;
  onConnectValid?: (connection: Connection) => void;
  onConnectInvalid?: (reason: string) => void;
  onSelectNode?: (nodeId: string | null) => void;
  height?: number | string;
  showMiniMap?: boolean;
}

export function DagCanvas({
  nodes,
  edges,
  operatorMap,
  editable,
  onNodesChange,
  onEdgesChange,
  onConnectValid,
  onConnectInvalid,
  onSelectNode,
  height = "100%",
  showMiniMap = editable,
}: DagCanvasProps) {
  const handleConnect = useCallback(
    (connection: Connection) => {
      if (!editable) return;
      const check = validateConnection(connection, nodes, edges, operatorMap);
      if (!check.valid) {
        onConnectInvalid?.(check.reason ?? "连线不合法");
        return;
      }
      onConnectValid?.(connection);
    },
    [editable, nodes, edges, operatorMap, onConnectInvalid, onConnectValid],
  );

  return (
    <div className="dag-canvas-wrap" style={{ height }}>
      <ReactFlow<PipelineFlowNode, Edge>
        nodes={nodes}
        edges={edges}
        nodeTypes={DAG_NODE_TYPES}
        onNodesChange={editable ? onNodesChange : undefined}
        onEdgesChange={editable ? onEdgesChange : undefined}
        onConnect={editable ? handleConnect : undefined}
        isValidConnection={
          editable
            ? (conn) => validateConnection(conn, nodes, edges, operatorMap).valid
            : undefined
        }
        onNodeClick={(_event, node) => onSelectNode?.(node.id)}
        onPaneClick={() => onSelectNode?.(null)}
        nodesDraggable={editable}
        nodesConnectable={editable}
        elementsSelectable={true}
        deleteKeyCode={editable ? ["Backspace", "Delete"] : null}
        fitView
        fitViewOptions={{ padding: 0.16, maxZoom: 1 }}
        minZoom={0.2}
        maxZoom={2}
        colorMode="dark"
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="#263449" />
        <Controls showInteractive={false} />
        {showMiniMap && (
          <MiniMap
            pannable
            zoomable
            nodeColor={(node) => (node.type === "volume_source" ? "#38bdf8" : "#475569")}
            maskColor="rgba(15, 23, 42, 0.72)"
          />
        )}
      </ReactFlow>
    </div>
  );
}
