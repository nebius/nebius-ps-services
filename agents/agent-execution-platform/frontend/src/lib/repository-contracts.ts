/** Contract validation only; source rights and admission remain server-owned. */
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schema from "./generated/runtime.schema.json";
import type { components } from "./generated/api";

type RunCreate = components["schemas"]["RunCreate"];
const ajv = new Ajv2020({
  strict: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const runValidator = ajv.compile<RunCreate>({
  ...schema,
  $ref: "#/$defs/RunCreate",
});

export function validateRunCreate(value: unknown): RunCreate {
  if (!runValidator(value)) throw new Error("Invalid Run contract");
  const identifiers = (value.repositories ?? []).map(
    (selection) => selection.repository_id,
  );
  if (new Set(identifiers).size !== identifiers.length)
    throw new Error("Duplicate repository selection");
  return value;
}
