import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  addEdge,
  MarkerType,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
} from "@xyflow/react";
import {
  AlertCircle,
  CheckCircle2,
  MousePointerClick,
  Play,
  Save,
  SlidersHorizontal,
} from "lucide-react";
import {
  apiClient,
  extractErrorMessage,
  type OperatorSpecRead,
  type TemplateRead,
} from "../api/client";
import { Button } from "../components/ui/Button";
import { DagCanvas } from "../features/pipeline/DagCanvas";
import {
  dagToFlow,
  flowToDag,
  getPortArtifactType,
  OUT_HANDLE_PREFIX,
  stripHandlePrefix,
  validateDagBeforeSubmit,
} from "../features/pipeline/dagValidation";
import { NodeParamForm } from "../features/pipeline/NodeParamForm";
import { OperatorPalette } from "../features/pipeline/OperatorPalette";
import { SaveTemplateModal } from "../features/pipeline/SaveTemplateModal";
import { getOperatorDefaultParams } from "../features/pipeline/schemaAdapter";
import {
  getPortMeta,
  type DagDefinition,
  type OperatorNodeData,
  type PipelineFlowNode,
} from "../features/pipeline/types";

export function WorkbenchPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const paramVolumeId = searchParams.get("volumeId") ?? "";
  const paramTemplateId = searchParams.get("templateId") ?? "";
  const paramFromRunId = searchParams.get("fromRunId") ?? "";

  const [nodes, setNodes, onNodesChange] = useNodesState<PipelineFlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);

  const [selectedVolumeId, setSelectedVolumeId] = useState<string>(paramVolumeId);
  const [selectedTemplateKey, setSelectedTemplateKey] = useState<string>("");
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>("");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [noticeText, setNoticeText] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [saveModalOpen, setSaveModalOpen] = useState<boolean>(false);

  const initializedRef = useRef<boolean>(false);
  const nodeCounterRef = useRef<number>(1);

  const operatorsQuery = useQuery({
    queryKey: ["operators"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/operators");
      if (error || !data) throw new Error(extractErrorMessage(error, "加载算子目录失败"));
      return data;
    },
  });

  const volumesQuery = useQuery({
    queryKey: ["volumes", "ready-for-workbench"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/volumes", {
        params: { query: { page: 1, size: 100 } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载病例列表失败"));
      return data;
    },
  });

  const templatesQuery = useQuery({
    queryKey: ["templates"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/templates", {
        params: { query: { page: 1, size: 100 } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "加载模板列表失败"));
      return data;
    },
  });

  const versionsQuery = useQuery({
    queryKey: ["template-versions", selectedTemplateKey],
    enabled: Boolean(selectedTemplateKey),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/api/v1/templates/{template_key}/versions",
        { params: { path: { template_key: selectedTemplateKey } } },
      );
      if (error || !data) throw new Error(extractErrorMessage(error, "加载模板版本失败"));
      return data;
    },
  });

  const fromRunQuery = useQuery({
    queryKey: ["run", paramFromRunId, "snapshot-init"],
    enabled: Boolean(paramFromRunId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/runs/{run_id}", {
        params: { path: { run_id: paramFromRunId } },
      });
      if (error || !data) throw new Error(extractErrorMessage(error, "载入历史 Run 快照失败"));
      return data;
    },
  });

  const operatorMap = useMemo(() => {
    const map = new Map<string, OperatorSpecRead>();
    for (const op of operatorsQuery.data ?? []) {
      map.set(op.operator_id, op);
    }
    return map;
  }, [operatorsQuery.data]);

  const readyVolumes = useMemo(
    () => (volumesQuery.data?.items ?? []).filter((v) => v.status === "READY"),
    [volumesQuery.data?.items],
  );

  const templateGroups = useMemo(() => {
    const map = new Map<string, TemplateRead>();
    for (const t of templatesQuery.data?.items ?? []) {
      const existing = map.get(t.template_key);
      if (!existing || t.version > existing.version) {
        map.set(t.template_key, t);
      }
    }
    return Array.from(map.values());
  }, [templatesQuery.data?.items]);

  const applyDagDefinition = useCallback(
    (dag: DagDefinition, message?: string) => {
      const flow = dagToFlow(dag, operatorMap);
      setNodes(flow.nodes);
      setEdges(flow.edges);
      setSelectedNodeId(null);
      setErrorBanner(null);
      if (message) setNoticeText(message);
    },
    [operatorMap, setNodes, setEdges],
  );

  useEffect(() => {
    if (selectedVolumeId || readyVolumes.length === 0) return;
    if (paramVolumeId && readyVolumes.some((v) => v.id === paramVolumeId)) {
      setSelectedVolumeId(paramVolumeId);
    } else {
      setSelectedVolumeId(readyVolumes[0].id);
    }
  }, [readyVolumes, paramVolumeId, selectedVolumeId]);

  useEffect(() => {
    if (initializedRef.current || operatorMap.size === 0) return;

    if (paramFromRunId) {
      if (fromRunQuery.isLoading) return;
      if (fromRunQuery.data) {
        initializedRef.current = true;
        setSelectedVolumeId(fromRunQuery.data.volume_id);
        if (fromRunQuery.data.template_id) {
          const matchedTmpl = (templatesQuery.data?.items ?? []).find(
            (t) => t.id === fromRunQuery.data?.template_id,
          );
          if (matchedTmpl) {
            setSelectedTemplateKey(matchedTmpl.template_key);
            setSelectedTemplateId(matchedTmpl.id);
          }
        }
        applyDagDefinition(
          fromRunQuery.data.dag_snapshot as unknown as DagDefinition,
          `已从运行 ${fromRunQuery.data.id.slice(0, 8)} 载入冻结快照，修改参数后点击「触发重建」即可复用前序缓存。`,
        );
        return;
      }
    }

    const allTemplates = templatesQuery.data?.items ?? [];
    if (allTemplates.length === 0) return;

    const targetTemplate =
      (paramTemplateId && allTemplates.find((t) => t.id === paramTemplateId)) ||
      allTemplates.find((t) => t.template_key === "ct_bone_recon") ||
      allTemplates[0];

    initializedRef.current = true;
    setSelectedTemplateKey(targetTemplate.template_key);
    setSelectedTemplateId(targetTemplate.id);
    applyDagDefinition(
      targetTemplate.dag_definition as unknown as DagDefinition,
      `已加载模板「${targetTemplate.name}」v${targetTemplate.version}`,
    );
  }, [
    operatorMap,
    paramFromRunId,
    paramTemplateId,
    fromRunQuery.isLoading,
    fromRunQuery.data,
    templatesQuery.data?.items,
    applyDagDefinition,
  ]);

  const handleSelectTemplateKey = (key: string) => {
    setSelectedTemplateKey(key);
    const rep = templateGroups.find((t) => t.template_key === key);
    if (!rep) return;
    setSelectedTemplateId(rep.id);
    applyDagDefinition(
      rep.dag_definition as unknown as DagDefinition,
      `已加载模板「${rep.name}」v${rep.version}`,
    );
  };

  const handleSelectTemplateVersion = (templateId: string) => {
    const versionList = versionsQuery.data ?? [];
    const target = versionList.find((t) => t.id === templateId);
    if (!target) return;
    setSelectedTemplateId(target.id);
    applyDagDefinition(
      target.dag_definition as unknown as DagDefinition,
      `已切换至「${target.name}」v${target.version}`,
    );
  };

  const handleAddOperator = (spec: OperatorSpecRead) => {
    const shortName = spec.operator_id.split(".").pop() ?? "op";
    const existingIds = new Set(nodes.map((n) => n.id));
    let idx = nodeCounterRef.current++;
    let newId = `${shortName}_${idx}`;
    while (existingIds.has(newId)) {
      idx = nodeCounterRef.current++;
      newId = `${shortName}_${idx}`;
    }

    const offset = (nodes.length % 5) * 45;
    const newNode: PipelineFlowNode = {
      id: newId,
      type: "operator",
      position: { x: 260 + offset * 2, y: 80 + offset },
      data: {
        operatorId: spec.operator_id,
        operatorSpec: spec,
        params: getOperatorDefaultParams(spec),
      },
    };
    setNodes((prev) => [...prev, newNode]);
    setSelectedNodeId(newId);
    setErrorBanner(null);
    setNoticeText(`已添加算子节点 ${newId}（${spec.display_name}）`);
  };

  const handleConnectValid = useCallback(
    (connection: Connection) => {
      const srcNode = nodes.find((n) => n.id === connection.source);
      const srcPort = stripHandlePrefix(connection.sourceHandle, OUT_HANDLE_PREFIX);
      const portType = getPortArtifactType(srcNode, srcPort, "out", operatorMap) ?? "";
      const meta = getPortMeta(portType);

      setEdges((eds) =>
        addEdge(
          {
            ...connection,
            type: "smoothstep",
            style: { stroke: meta.color, strokeWidth: 2 },
            markerEnd: { type: MarkerType.ArrowClosed, color: meta.color, width: 16, height: 16 },
          },
          eds,
        ),
      );
      setErrorBanner(null);
    },
    [nodes, operatorMap, setEdges],
  );

  const handleConnectInvalid = useCallback((reason: string) => {
    setErrorBanner(`连线已拦截：${reason}`);
  }, []);

  const handleUpdateNodeParams = (nodeId: string, nextParams: Record<string, unknown>) => {
    setNodes((prev) =>
      prev.map((n) => {
        if (n.id !== nodeId || n.type !== "operator") return n;
        return {
          ...n,
          data: {
            ...n.data,
            params: nextParams,
          },
        };
      }),
    );
  };

  const handleDeleteNode = (nodeId: string) => {
    setNodes((prev) => prev.filter((n) => n.id !== nodeId || n.type === "volume_source"));
    setEdges((prev) => prev.filter((e) => e.source !== nodeId && e.target !== nodeId));
    setSelectedNodeId(null);
  };

  const triggerRunMutation = useMutation({
    mutationFn: async () => {
      if (!selectedVolumeId) {
        throw new Error("请先选择一个 READY 状态的病例体数据");
      }
      const validationErrors = validateDagBeforeSubmit(nodes, edges, operatorMap);
      if (validationErrors.length > 0) {
        throw new Error(`DAG 校验未通过：\n${validationErrors.join("；")}`);
      }
      const dag = flowToDag(nodes, edges);
      const { data, error } = await apiClient.POST("/api/v1/runs", {
        body: {
          volume_id: selectedVolumeId,
          template_id: selectedTemplateId || null,
          dag_definition: dag as unknown as Record<string, unknown>,
        },
      });
      if (error || !data) {
        throw new Error(extractErrorMessage(error, "触发重建运行失败"));
      }
      return data;
    },
    onSuccess: (created) => {
      navigate(`/runs/${created.id}`);
    },
    onError: (err) => {
      setErrorBanner(err instanceof Error ? err.message : "触发重建失败");
    },
  });

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedNodeId) ?? null,
    [nodes, selectedNodeId],
  );

  const selectedTemplateMeta = templateGroups.find((t) => t.template_key === selectedTemplateKey);
  const currentDagForSave = useMemo(() => flowToDag(nodes, edges), [nodes, edges]);

  return (
    <div className="workbench-layout">
      {/* Light clean toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-slate-500">
            <span className="font-medium">目标病例</span>
            <select
              value={selectedVolumeId}
              onChange={(e) => setSelectedVolumeId(e.target.value)}
              className="mono rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500/15"
            >
              {readyVolumes.length === 0 && <option value="">无可用 READY 病例</option>}
              {readyVolumes.map((vol) => {
                const meta = vol.spatial_meta as { shape?: number[] } | null | undefined;
                const shapeStr = meta?.shape ? ` (${meta.shape.join("×")})` : "";
                return (
                  <option key={vol.id} value={vol.id}>
                    {vol.code}
                    {shapeStr}
                  </option>
                );
              })}
            </select>
          </label>

          <div className="hidden h-5 w-px bg-slate-200 sm:block" />

          <label className="flex items-center gap-2 text-xs text-slate-500">
            <span className="font-medium">SOP 模板</span>
            <select
              value={selectedTemplateKey}
              onChange={(e) => handleSelectTemplateKey(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500/15"
            >
              {templateGroups.map((t) => (
                <option key={t.template_key} value={t.template_key}>
                  {t.is_preset ? "[预设] " : ""}
                  {t.name}
                </option>
              ))}
            </select>
          </label>

          {selectedTemplateKey && (versionsQuery.data?.length ?? 0) > 0 && (
            <label className="flex items-center gap-2 text-xs text-slate-500">
              <span className="font-medium">版本</span>
              <select
                value={selectedTemplateId}
                onChange={(e) => handleSelectTemplateVersion(e.target.value)}
                className="mono rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500/15"
              >
                {(versionsQuery.data ?? []).map((ver) => (
                  <option key={ver.id} value={ver.id}>
                    v{ver.version}
                    {ver.is_preset ? " (预置)" : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={nodes.length === 0}
            onClick={() => {
              const errs = validateDagBeforeSubmit(nodes, edges, operatorMap);
              if (errs.length > 0) {
                setErrorBanner(`保存前请先修正 DAG：\n${errs.join("；")}`);
                return;
              }
              setErrorBanner(null);
              setSaveModalOpen(true);
            }}
          >
            <Save className="h-3.5 w-3.5" />
            保存新版本模板
          </Button>

          <Button
            variant="primary"
            size="sm"
            loading={triggerRunMutation.isPending}
            disabled={!selectedVolumeId || nodes.length === 0}
            onClick={() => triggerRunMutation.mutate()}
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            {triggerRunMutation.isPending ? "正在提交..." : "触发重建"}
          </Button>
        </div>
      </div>

      {/* Inline status / error strip */}
      {errorBanner && (
        <div className="flex items-start gap-2 border-b border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700 whitespace-pre-line">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{errorBanner}</span>
        </div>
      )}
      {noticeText && !errorBanner && (
        <div className="flex items-center gap-2 border-b border-sky-100 bg-sky-50/70 px-4 py-1.5 text-xs text-sky-800">
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-sky-600" />
          <span>{noticeText}</span>
        </div>
      )}

      {/* 3-pane workbench */}
      <div className="workbench-grid">
        <OperatorPalette
          operators={operatorsQuery.data ?? []}
          onAddOperator={handleAddOperator}
        />

        {/* Dark diagnostic React Flow viewport */}
        <div className="min-h-0 min-w-0 bg-[#0b0f17]">
          <DagCanvas
            nodes={nodes}
            edges={edges}
            operatorMap={operatorMap}
            editable={true}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnectValid={handleConnectValid}
            onConnectInvalid={handleConnectInvalid}
            onSelectNode={setSelectedNodeId}
          />
        </div>

        {/* Clean light parameter inspector */}
        <aside className="thin-scroll overflow-y-auto border-l border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center gap-1.5 border-b border-slate-100 pb-2.5 text-xs font-semibold text-slate-900">
            <SlidersHorizontal className="h-3.5 w-3.5 text-sky-600" />
            节点参数检查器
          </div>

          {!selectedNode && (
            <div className="space-y-3 text-xs leading-relaxed text-slate-500">
              <div className="flex flex-col items-center rounded-xl border border-dashed border-slate-200 bg-slate-50/60 px-4 py-6 text-center">
                <MousePointerClick className="mb-2 h-6 w-6 text-slate-300" />
                <div className="font-medium text-slate-700">未选中节点</div>
                <p className="mt-1 m-0 text-[11px] text-slate-400">
                  点击画布中任意算子节点，此处将由后端 JSON Schema 动态渲染中文参数表单
                </p>
              </div>

              <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-3 text-[11px] text-slate-500">
                <div className="mb-1.5 font-semibold text-slate-700">操作提示</div>
                <ul className="m-0 list-disc space-y-1 pl-4">
                  <li>拖曳端口圆点连线（自动校验类型与防环）</li>
                  <li>选中算子节点或连线按 Delete 可删除</li>
                  <li>
                    <code className="mono text-slate-700">volume_source</code> 为唯一源节点，不可删除
                  </li>
                </ul>
              </div>
            </div>
          )}

          {selectedNode && selectedNode.type === "volume_source" && (
            <div className="rounded-xl border border-sky-100 bg-sky-50/50 p-3.5">
              <div className="text-sm font-semibold text-slate-900">原始 CT 体数据（源节点）</div>
              <div className="mono mt-0.5 text-[11px] text-sky-700">id: {selectedNode.id}</div>
              <p className="mt-2 m-0 text-xs leading-relaxed text-slate-600">
                运行时自动绑定目标病例的 <code className="mono font-medium">raw</code>（RAS+ HU 体数据）产物。固定输出端口{" "}
                <code className="mono font-medium">volume: CT_VOLUME_HU</code>，不可删除。
              </p>
            </div>
          )}

          {selectedNode && selectedNode.type === "operator" && (() => {
            const opData = selectedNode.data as OperatorNodeData;
            const spec = opData.operatorSpec ?? operatorMap.get(opData.operatorId);
            if (!spec) {
              return (
                <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                  未知算子：{opData.operatorId}
                </div>
              );
            }
            return (
              <NodeParamForm
                nodeId={selectedNode.id}
                operatorSpec={spec}
                params={opData.params}
                readonly={false}
                onChangeParams={(next) => handleUpdateNodeParams(selectedNode.id, next)}
                onDeleteNode={() => handleDeleteNode(selectedNode.id)}
              />
            );
          })()}
        </aside>
      </div>

      {saveModalOpen && (
        <SaveTemplateModal
          key={`${selectedTemplateKey}-${selectedTemplateId}`}
          open={saveModalOpen}
          defaultTemplateKey={selectedTemplateKey || "custom_recon"}
          defaultName={selectedTemplateMeta?.name ?? "自定义重建模板"}
          dagDefinition={currentDagForSave}
          onClose={() => setSaveModalOpen(false)}
          onSaved={(created) => {
            setSelectedTemplateKey(created.template_key);
            setSelectedTemplateId(created.id);
            setNoticeText(
              `已发布模板「${created.name}」v${created.version}（key: ${created.template_key}）`,
            );
          }}
        />
      )}
    </div>
  );
}
