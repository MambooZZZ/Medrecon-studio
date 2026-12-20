"""Pure-Python DAG compiler, validator, topological sorter, and canonical JSON helper."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.core.registry import OperatorRegistry, get_default_registry
from medrecon_engine.core.types import ArtifactType, BaseOperator


def canonical_json(obj: Any) -> str:
    """Serialize JSON deterministically for content-addressed cache keys."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class CompiledEdge:
    source_node: str
    source_port: str
    target_node: str
    target_port: str


@dataclass(frozen=True)
class CompiledNode:
    node_id: str
    operator: BaseOperator
    params: dict[str, Any]


@dataclass(frozen=True)
class CompiledDAG:
    source_node_id: str
    nodes: dict[str, CompiledNode]
    topo_order: list[str]
    upstream_map: dict[str, list[str]]
    input_edges: dict[str, dict[str, CompiledEdge]]
    snapshot: dict[str, Any]


def _invalid_dag(message: str, detail: dict[str, Any] | None = None) -> EngineError:
    return EngineError(code="INVALID_DAG", message=message, detail=detail)


def compile_dag(
    dag_definition: dict[str, Any],
    registry: OperatorRegistry | None = None,
) -> CompiledDAG:
    """Validate a DAG definition against blueprint v2.5 §4.3 rules and normalize params.

    Rules enforced:
    1. Exactly one `type="volume_source"` node (output `volume: CT_VOLUME_HU`).
    2. Acyclic graph (Kahn topological sort).
    3. Every edge references existing nodes/ports with strictly matching ArtifactType.
    4. Every operator node's `input_spec` port has exactly 1 incoming edge.
    5. Every operator's `params` is validated and default-filled via Pydantic.
    """
    reg = registry or get_default_registry()

    if not isinstance(dag_definition, dict):
        raise _invalid_dag("DAG 定义必须为 JSON 对象")

    raw_nodes = dag_definition.get("nodes")
    raw_edges = dag_definition.get("edges")
    if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list):
        raise _invalid_dag("DAG 定义必须包含 nodes 与 edges 数组")

    source_nodes: list[str] = []
    operator_nodes: dict[str, CompiledNode] = {}
    node_positions: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()

    for idx, raw in enumerate(raw_nodes):
        if not isinstance(raw, dict):
            raise _invalid_dag(f"第 {idx} 个节点格式无效")
        node_id = str(raw.get("id") or "").strip()
        if not node_id:
            raise _invalid_dag(f"第 {idx} 个节点缺少 id")
        if node_id in seen_ids:
            raise _invalid_dag(f"存在重复的节点 id: {node_id}", {"node_id": node_id})
        seen_ids.add(node_id)

        pos = raw.get("position")
        if isinstance(pos, dict):
            node_positions[node_id] = pos

        node_type = raw.get("type")
        if node_type == "volume_source":
            source_nodes.append(node_id)
        elif node_type == "operator":
            operator_id = str(raw.get("operator_id") or "").strip()
            if not operator_id:
                raise _invalid_dag(f"算子节点 {node_id} 缺少 operator_id", {"node_id": node_id})
            try:
                operator = reg.get(operator_id)
            except EngineError as exc:
                raise _invalid_dag(exc.message, {"node_id": node_id, "operator_id": operator_id}) from exc

            raw_params = raw.get("params")
            if raw_params is None:
                raw_params = {}
            if not isinstance(raw_params, dict):
                raise _invalid_dag(
                    f"节点 {node_id} 的 params 必须为对象",
                    {"node_id": node_id},
                )
            try:
                validated = operator.params_schema.model_validate(raw_params)
            except ValidationError as exc:
                raise _invalid_dag(
                    f"节点 {node_id} ({operator_id}) 参数校验失败",
                    {"node_id": node_id, "operator_id": operator_id, "errors": exc.errors()},
                ) from exc

            operator_nodes[node_id] = CompiledNode(
                node_id=node_id,
                operator=operator,
                params=validated.model_dump(mode="json"),
            )
        else:
            raise _invalid_dag(
                f"节点 {node_id} 的 type 无效: {node_type!r}",
                {"node_id": node_id, "type": node_type},
            )

    if len(source_nodes) != 1:
        raise _invalid_dag(
            f"DAG 必须包含且仅包含 1 个 volume_source 源节点，当前为 {len(source_nodes)} 个",
            {"source_count": len(source_nodes)},
        )
    source_node_id = source_nodes[0]

    # Helper to look up port type for any node.
    def _port_type(node_id: str, port: str, direction: str) -> ArtifactType:
        if node_id == source_node_id:
            if direction == "out" and port == "volume":
                return ArtifactType.CT_VOLUME_HU
            raise _invalid_dag(
                f"源节点 {source_node_id} 不存在{direction}端口 {port!r}",
                {"node_id": node_id, "port": port},
            )
        cnode = operator_nodes.get(node_id)
        if cnode is None:
            raise _invalid_dag(f"边引用了不存在的节点: {node_id}", {"node_id": node_id})
        spec = cnode.operator.output_spec if direction == "out" else cnode.operator.input_spec
        if port not in spec:
            raise _invalid_dag(
                f"节点 {node_id} ({cnode.operator.operator_id}) 不存在{direction}端口 {port!r}",
                {"node_id": node_id, "port": port, "direction": direction},
            )
        return spec[port]

    input_edges: dict[str, dict[str, CompiledEdge]] = {nid: {} for nid in operator_nodes}
    adjacency: dict[str, list[str]] = {nid: [] for nid in operator_nodes}
    upstream_sets: dict[str, set[str]] = {nid: set() for nid in operator_nodes}
    indegree: dict[str, int] = {nid: 0 for nid in operator_nodes}
    snapshot_edges: list[dict[str, str]] = []

    for idx, raw_edge in enumerate(raw_edges):
        if not isinstance(raw_edge, dict):
            raise _invalid_dag(f"第 {idx} 条边格式无效")
        src_node = str(raw_edge.get("source_node") or "").strip()
        src_port = str(raw_edge.get("source_port") or "").strip()
        dst_node = str(raw_edge.get("target_node") or "").strip()
        dst_port = str(raw_edge.get("target_port") or "").strip()

        src_type = _port_type(src_node, src_port, "out")
        dst_type = _port_type(dst_node, dst_port, "in")
        if src_type != dst_type:
            raise _invalid_dag(
                f"端口类型不匹配: {src_node}.{src_port} ({src_type.value}) -> {dst_node}.{dst_port} ({dst_type.value})",
                {
                    "source_node": src_node,
                    "source_port": src_port,
                    "source_type": src_type.value,
                    "target_node": dst_node,
                    "target_port": dst_port,
                    "target_type": dst_type.value,
                },
            )

        if dst_port in input_edges[dst_node]:
            raise _invalid_dag(
                f"节点 {dst_node} 的输入端口 {dst_port!r} 存在多条入边（仅允许 1 条）",
                {"target_node": dst_node, "target_port": dst_port},
            )

        edge = CompiledEdge(
            source_node=src_node,
            source_port=src_port,
            target_node=dst_node,
            target_port=dst_port,
        )
        input_edges[dst_node][dst_port] = edge
        snapshot_edges.append(
            {
                "source_node": src_node,
                "source_port": src_port,
                "target_node": dst_node,
                "target_port": dst_port,
            }
        )
        if src_node != source_node_id:
            if dst_node not in adjacency[src_node]:
                adjacency[src_node].append(dst_node)
                indegree[dst_node] += 1
            upstream_sets[dst_node].add(src_node)

    # Rule 4: every operator input port must be connected exactly once.
    for nid, cnode in operator_nodes.items():
        missing = sorted(set(cnode.operator.input_spec.keys()) - set(input_edges[nid].keys()))
        if missing:
            raise _invalid_dag(
                f"节点 {nid} ({cnode.operator.operator_id}) 缺少必填输入连线: {', '.join(missing)}",
                {"node_id": nid, "missing_ports": missing},
            )

    # Rule 2: Kahn topological sort to reject cycles.
    queue = deque(sorted(nid for nid, deg in indegree.items() if deg == 0))
    topo_order: list[str] = []
    while queue:
        curr = queue.popleft()
        topo_order.append(curr)
        for nxt in sorted(adjacency[curr]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if len(topo_order) != len(operator_nodes):
        raise _invalid_dag("DAG 中存在循环依赖（环），请检查连线")

    # Build normalized snapshot preserving source node & default-filled params.
    snapshot_nodes: list[dict[str, Any]] = [
        {
            "id": source_node_id,
            "type": "volume_source",
            "position": node_positions.get(source_node_id, {"x": 0, "y": 160}),
        }
    ]
    for nid in topo_order:
        cnode = operator_nodes[nid]
        snapshot_nodes.append(
            {
                "id": nid,
                "type": "operator",
                "operator_id": cnode.operator.operator_id,
                "operator_version": cnode.operator.version,
                "params": cnode.params,
                "position": node_positions.get(nid, {"x": 0, "y": 0}),
            }
        )

    return CompiledDAG(
        source_node_id=source_node_id,
        nodes=operator_nodes,
        topo_order=topo_order,
        upstream_map={nid: sorted(ups) for nid, ups in upstream_sets.items()},
        input_edges=input_edges,
        snapshot={"nodes": snapshot_nodes, "edges": snapshot_edges},
    )
