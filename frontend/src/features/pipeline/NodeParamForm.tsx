import { useMemo } from "react";
import Form from "@rjsf/core";
import validator from "@rjsf/validator-ajv8";
import type { OperatorSpecRead } from "../../api/client";
import {
  adaptPydanticSchemaForRjsf,
  formDataToParams,
  paramsToFormData,
} from "./schemaAdapter";

interface NodeParamFormProps {
  nodeId: string;
  operatorSpec: OperatorSpecRead;
  params: Record<string, unknown>;
  readonly: boolean;
  onChangeParams?: (nextParams: Record<string, unknown>) => void;
  onDeleteNode?: () => void;
}

export function NodeParamForm({
  nodeId,
  operatorSpec,
  params,
  readonly,
  onChangeParams,
  onDeleteNode,
}: NodeParamFormProps) {
  const adapted = useMemo(
    () => adaptPydanticSchemaForRjsf(operatorSpec.params_schema),
    [operatorSpec.params_schema],
  );

  const formData = useMemo(
    () => paramsToFormData(params, adapted.defaults, adapted.nullableFields),
    [params, adapted.defaults, adapted.nullableFields],
  );

  const hasFields = Object.keys(adapted.schema.properties ?? {}).length > 0;

  return (
    <div className="param-form-shell">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: 14 }}>{operatorSpec.display_name}</div>
          <div className="mono" style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
            {nodeId} · {operatorSpec.operator_id} v{operatorSpec.version}
          </div>
        </div>
        {!readonly && onDeleteNode && (
          <button type="button" className="danger" style={{ padding: "4px 8px", fontSize: 12 }} onClick={onDeleteNode}>
            删除
          </button>
        )}
      </div>

      <p style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.5, margin: "8px 0 12px" }}>
        {operatorSpec.description}
      </p>

      {hasFields ? (
        <div className="rjsf-dark">
          <Form
            key={nodeId}
            schema={adapted.schema}
            uiSchema={adapted.uiSchema}
            validator={validator}
            formData={formData}
            readonly={readonly}
            liveValidate={false}
            onChange={(evt) => {
              if (readonly || !onChangeParams) return;
              onChangeParams(formDataToParams(evt.formData, adapted.nullableFields));
            }}
          >
            <></>
          </Form>
        </div>
      ) : (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>该算子无额外可调参数。</div>
      )}

      {!readonly && hasFields && onChangeParams && (
        <button
          type="button"
          style={{ marginTop: 10, width: "100%" }}
          onClick={() => onChangeParams({ ...adapted.defaults })}
        >
          恢复默认参数
        </button>
      )}
    </div>
  );
}
