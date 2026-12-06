import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schema from "./generated/runtime.schema.json";
import type { components } from "./generated/api";

export type SessionView = components["schemas"]["SessionView"];
export type ProjectPage = components["schemas"]["AccessProjectPage"];
export type Project = components["schemas"]["AccessProject"];
export type Receipt = components["schemas"]["ProjectProvisioningReceipt"];
// Schema strictness is owned by the canonical artifact. No input mutation,
// coercion, default insertion, or removal of unknown properties is enabled.
const ajv = new Ajv2020({
  strict: false,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const sessionValidator = ajv.compile<SessionView>({
  ...schema,
  $ref: "#/$defs/SessionView",
});
const eventValidator = ajv.compile({ ...schema, $ref: "#/$defs/RunEvent" });

const projectPageValidator = ajv.compile<ProjectPage>({
  ...schema,
  $ref: "#/$defs/AccessProjectPage",
});
const receiptValidator = ajv.compile<Receipt>({
  ...schema,
  $ref: "#/$defs/ProjectProvisioningReceipt",
});

export function validateProjectPage(value: unknown): ProjectPage {
  if (!projectPageValidator(value)) throw new Error("Invalid project page");
  return value;
}

export function validateReceipt(value: unknown): Receipt {
  if (!receiptValidator(value)) throw new Error("Invalid provisioning receipt");
  return value;
}

export function validateSession(value: unknown): SessionView {
  if (!sessionValidator(value)) throw new Error("Invalid session contract");
  return value;
}

export function validateRunEvent(
  value: unknown,
  scope: { tenant_id: string; application_project_id: string; run_id: string },
): unknown {
  if (!eventValidator(value) || typeof value !== "object" || value === null)
    throw new Error("Invalid Run event");
  const record = value as Record<string, unknown>;
  for (const key of [
    "tenant_id",
    "application_project_id",
    "run_id",
  ] as const) {
    if (record[key] !== scope[key]) throw new Error("Foreign Run event");
  }
  return value;
}
