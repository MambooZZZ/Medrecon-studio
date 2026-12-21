import type { RJSFSchema, UiSchema } from "@rjsf/utils";

export interface AdaptedSchemaResult {
  schema: RJSFSchema;
  uiSchema: UiSchema;
  nullableFields: Set<string>;
  defaults: Record<string, unknown>;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNullBranch(branch: unknown): boolean {
  return isPlainObject(branch) && branch.type === "null";
}

/**
 * Adapt Pydantic v2 JSON Schema for @rjsf/core v5.
 *
 * Pydantic emits `anyOf: [{ type: "number", ... }, { type: "null" }]` for `T | None`,
 * which causes RJSF to render an awkward Option 1 / Option 2 selector dropdown.
 * This flattens nullable scalar branches into optional fields and tracks them so
 * empty inputs serialize back to `null` before hitting the backend DAG compiler.
 */
export function adaptPydanticSchemaForRjsf(
  rawSchema: Record<string, unknown>,
): AdaptedSchemaResult {
  const nullableFields = new Set<string>();
  const defaults: Record<string, unknown> = {};
  const adaptedProps: Record<string, RJSFSchema> = {};
  const uiSchema: UiSchema = {
    "ui:submitButtonOptions": { norender: true },
  };

  const rawProps = isPlainObject(rawSchema.properties) ? rawSchema.properties : {};
  const rawRequired = Array.isArray(rawSchema.required)
    ? rawSchema.required.filter((item): item is string => typeof item === "string")
    : [];

  for (const [key, rawField] of Object.entries(rawProps)) {
    if (!isPlainObject(rawField)) continue;

    const fieldCopy: Record<string, unknown> = { ...rawField };
    const uiField: Record<string, unknown> = {};

    if (Array.isArray(fieldCopy.anyOf)) {
      const branches = fieldCopy.anyOf;
      const nonNullBranches = branches.filter((b) => !isNullBranch(b));
      const hasNullBranch = branches.some((b) => isNullBranch(b));

      if (hasNullBranch && nonNullBranches.length === 1 && isPlainObject(nonNullBranches[0])) {
        nullableFields.add(key);
        const primary = nonNullBranches[0];
        delete fieldCopy.anyOf;
        for (const [pk, pv] of Object.entries(primary)) {
          if (fieldCopy[pk] === undefined) {
            fieldCopy[pk] = pv;
          }
        }
        uiField["ui:placeholder"] = "留空表示不限 / 关闭";
      }
    }

    // Track default value separately; drop `default: null` so AJV doesn't fail scalar type checks.
    if ("default" in rawField) {
      defaults[key] = rawField.default;
      if (fieldCopy.default === null) {
        delete fieldCopy.default;
      }
    }

    if (fieldCopy.type === "boolean") {
      uiField["ui:widget"] = "checkbox";
    }

    if (Object.keys(uiField).length > 0) {
      uiSchema[key] = uiField;
    }

    adaptedProps[key] = fieldCopy as RJSFSchema;
  }

  const required = rawRequired.filter((field) => !nullableFields.has(field));

  const schema: RJSFSchema = {
    type: "object",
    properties: adaptedProps,
    ...(required.length > 0 ? { required } : {}),
    additionalProperties: false,
  };

  return { schema, uiSchema, nullableFields, defaults };
}

export function paramsToFormData(
  params: Record<string, unknown>,
  defaults: Record<string, unknown>,
  nullableFields: Set<string>,
): Record<string, unknown> {
  const merged: Record<string, unknown> = { ...defaults, ...params };
  const result: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(merged)) {
    if (nullableFields.has(key) && (value === null || value === "")) {
      result[key] = undefined;
    } else if (value !== undefined) {
      result[key] = value;
    }
  }
  return result;
}

export function formDataToParams(
  formData: unknown,
  nullableFields: Set<string>,
): Record<string, unknown> {
  const input = isPlainObject(formData) ? formData : {};
  const result: Record<string, unknown> = {};

  for (const [key, value] of Object.entries(input)) {
    if (nullableFields.has(key)) {
      if (
        value === undefined ||
        value === null ||
        value === "" ||
        (typeof value === "number" && Number.isNaN(value))
      ) {
        result[key] = null;
      } else {
        result[key] = value;
      }
    } else if (value !== undefined) {
      result[key] = typeof value === "number" && Number.isNaN(value) ? null : value;
    }
  }

  // Explicitly persist `null` for cleared nullable fields so canonical JSON matches backend.
  for (const key of nullableFields) {
    if (!(key in result)) {
      result[key] = null;
    }
  }

  return result;
}

export function getOperatorDefaultParams(spec: { params_schema: Record<string, unknown> }): Record<string, unknown> {
  const adapted = adaptPydanticSchemaForRjsf(spec.params_schema);
  return { ...adapted.defaults };
}
