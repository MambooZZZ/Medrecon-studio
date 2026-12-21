import { useMemo } from "react";
import Form from "@rjsf/core";
import validator from "@rjsf/validator-ajv8";
import type {
  BaseInputTemplateProps,
  FieldTemplateProps,
  ObjectFieldTemplateProps,
  WidgetProps,
} from "@rjsf/utils";
import { RotateCcw, Trash2 } from "lucide-react";
import type { OperatorSpecRead } from "../../api/client";
import { Button } from "../../components/ui/Button";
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

function MedicalObjectFieldTemplate({ properties }: ObjectFieldTemplateProps) {
  return (
    <div className="flex flex-col gap-3.5">
      {properties.map((prop) => (
        <div key={prop.name}>{prop.content}</div>
      ))}
    </div>
  );
}

function MedicalFieldTemplate({
  id,
  label,
  required,
  rawDescription,
  rawErrors,
  children,
  hidden,
  displayLabel,
  schema,
}: FieldTemplateProps) {
  if (hidden) {
    return <div className="hidden">{children}</div>;
  }
  const isBoolean = schema.type === "boolean";
  return (
    <div className="flex flex-col gap-1">
      {displayLabel && !isBoolean && (
        <label htmlFor={id} className="text-xs font-medium text-slate-700">
          {label}
          {required && <span className="ml-0.5 text-rose-500">*</span>}
        </label>
      )}
      {children}
      {rawDescription && (
        <p className="m-0 text-[11px] leading-relaxed text-slate-400">{rawDescription}</p>
      )}
      {rawErrors && rawErrors.length > 0 && (
        <ul className="m-0 list-none space-y-0.5 p-0 text-[11px] text-rose-600">
          {rawErrors.map((err, i) => (
            <li key={i}>{err}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function MedicalBaseInputTemplate(props: BaseInputTemplateProps) {
  const {
    id,
    value,
    required,
    disabled,
    readonly,
    placeholder,
    type,
    options,
    schema,
    onChange,
    onBlur,
    onFocus,
  } = props;

  const inputType = type || (schema.type === "number" || schema.type === "integer" ? "number" : "text");
  const isNumeric = inputType === "number";

  return (
    <input
      id={id}
      type={inputType}
      value={value === undefined || value === null ? "" : String(value)}
      required={required}
      disabled={disabled}
      readOnly={readonly}
      placeholder={placeholder}
      step={
        isNumeric
          ? schema.type === "integer"
            ? 1
            : "any"
          : undefined
      }
      min={typeof schema.minimum === "number" ? schema.minimum : undefined}
      max={typeof schema.maximum === "number" ? schema.maximum : undefined}
      onChange={(e) => {
        const raw = e.target.value;
        onChange(raw === "" ? options.emptyValue : raw);
      }}
      onBlur={onBlur && ((e) => onBlur(id, e.target.value))}
      onFocus={onFocus && ((e) => onFocus(id, e.target.value))}
      className={`w-full rounded-lg border px-2.5 py-1.5 text-[13px] transition-colors focus:outline-none ${
        isNumeric ? "tabular-nums" : ""
      } ${
        readonly || disabled
          ? "border-slate-200 bg-slate-50 text-slate-600"
          : "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 hover:border-slate-300 focus:border-sky-500 focus:ring-2 focus:ring-sky-500/15"
      }`}
    />
  );
}

function MedicalSelectWidget(props: WidgetProps) {
  const { id, value, disabled, readonly, options, onChange, onBlur, onFocus } = props;
  const enumOptions = (options.enumOptions ?? []) as Array<{ value: unknown; label: string }>;

  return (
    <select
      id={id}
      value={value === undefined || value === null ? "" : String(value)}
      disabled={disabled || readonly}
      onChange={(e) => {
        const matched = enumOptions.find((opt) => String(opt.value) === e.target.value);
        onChange(matched ? matched.value : undefined);
      }}
      onBlur={onBlur && ((e) => onBlur(id, e.target.value))}
      onFocus={onFocus && ((e) => onFocus(id, e.target.value))}
      className={`w-full rounded-lg border px-2.5 py-1.5 text-[13px] transition-colors focus:outline-none ${
        disabled || readonly
          ? "border-slate-200 bg-slate-50 text-slate-600"
          : "border-slate-200 bg-white text-slate-900 hover:border-slate-300 focus:border-sky-500 focus:ring-2 focus:ring-sky-500/15"
      }`}
    >
      {enumOptions.map((opt) => (
        <option key={String(opt.value)} value={String(opt.value)}>
          {opt.label}
        </option>
      ))}
    </select>
  );
}

function MedicalCheckboxWidget(props: WidgetProps) {
  const { id, value, disabled, readonly, label, onChange } = props;
  const checked = Boolean(value);

  return (
    <label
      htmlFor={id}
      className={`flex items-center justify-between gap-3 rounded-lg border border-slate-200/80 bg-slate-50/70 px-3 py-2 ${
        disabled || readonly ? "opacity-75" : "cursor-pointer hover:bg-slate-100/70"
      }`}
    >
      <span className="text-xs font-medium text-slate-700">{label}</span>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled || readonly}
        onChange={(e) => onChange(e.target.checked)}
        className="h-4 w-4 rounded border-slate-300 text-sky-600 accent-sky-600 focus:ring-sky-500"
      />
    </label>
  );
}

const CUSTOM_TEMPLATES = {
  ObjectFieldTemplate: MedicalObjectFieldTemplate,
  FieldTemplate: MedicalFieldTemplate,
  BaseInputTemplate: MedicalBaseInputTemplate,
};

const CUSTOM_WIDGETS = {
  SelectWidget: MedicalSelectWidget,
  CheckboxWidget: MedicalCheckboxWidget,
};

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
    <div>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-slate-900">{operatorSpec.display_name}</div>
          <div className="mono mt-0.5 text-[11px] text-slate-400">
            {nodeId} · {operatorSpec.operator_id} v{operatorSpec.version}
          </div>
        </div>
        {!readonly && onDeleteNode && (
          <Button variant="danger" size="xs" onClick={onDeleteNode}>
            <Trash2 className="h-3 w-3" />
            删除
          </Button>
        )}
      </div>

      <p className="mt-2 mb-3.5 rounded-lg bg-slate-50 px-2.5 py-2 text-[11px] leading-relaxed text-slate-500 ring-1 ring-inset ring-slate-100">
        {operatorSpec.description}
      </p>

      {hasFields ? (
        <div className="rjsf-clean">
          <Form
            key={nodeId}
            schema={adapted.schema}
            uiSchema={adapted.uiSchema}
            validator={validator}
            templates={CUSTOM_TEMPLATES}
            widgets={CUSTOM_WIDGETS}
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
        <div className="rounded-lg border border-dashed border-slate-200 px-3 py-4 text-center text-xs text-slate-400">
          该算子无额外可调参数
        </div>
      )}

      {!readonly && hasFields && onChangeParams && (
        <Button
          variant="secondary"
          size="sm"
          className="mt-4 w-full"
          onClick={() => onChangeParams({ ...adapted.defaults })}
        >
          <RotateCcw className="h-3.5 w-3.5" />
          恢复默认参数
        </Button>
      )}
    </div>
  );
}
