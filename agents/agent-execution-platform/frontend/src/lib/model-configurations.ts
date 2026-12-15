import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";

const names = [
  "ProjectModelConfiguration",
  "ProjectModelConfigurationPage",
  "ProjectModelConfigurationCreate",
  "ProjectModelConfigurationRevision",
  "ProjectModelConfigurationCommand",
  "ProjectModelOperation",
] as const;
export type ModelConfigurationContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
export type ModelConfiguration =
  ModelConfigurationContracts["ProjectModelConfiguration"];
export type ModelSettings = components["schemas"]["ProjectModelSettings"];
export type ModelConfigurationScope = { tenant: string; project: string };
export type ModelConfigurationBody =
  | ModelConfigurationContracts["ProjectModelConfigurationCreate"]
  | ModelConfigurationContracts["ProjectModelConfigurationRevision"];
export const modelPurposes = [
  "general",
  "code",
  "investigation",
  "decision",
  "troubleshooting",
  "judging",
  "review",
  "verification",
] as const;
export type ModelConfigurationFields = {
  environment: string;
  connection: string;
  provider: string;
  model: string;
  providerRevision: string;
  purpose: string;
  outputTokens: string;
  cost: string;
  deadline: string;
};
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);
function validate<Name extends keyof ModelConfigurationContracts>(
  name: Name,
  value: unknown,
): ModelConfigurationContracts[Name] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid model configuration contract");
  return value as ModelConfigurationContracts[Name];
}
export function modelConfigurationIdentity(value: string): boolean {
  return (
    value.length > 0 &&
    Array.from(value).length <= 512 &&
    value !== "." &&
    value !== ".." &&
    !value.includes("/") &&
    !value.includes("\\") &&
    !Array.from(value).some((character) => {
      const point = character.codePointAt(0)!;
      return (
        point < 32 || point === 127 || (point >= 0xd800 && point <= 0xdfff)
      );
    })
  );
}
function quotedComponent(value: string): string {
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (character) => `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
  );
}

export function modelConfigurationPath(
  scope: ModelConfigurationScope,
  identity?: string,
): string {
  if (
    ![
      scope.tenant,
      scope.project,
      ...(identity === undefined ? [] : [identity]),
    ].every(modelConfigurationIdentity)
  )
    throw new Error("Invalid model configuration path");
  return (
    `/v1/tenants/${quotedComponent(scope.tenant)}/projects/${quotedComponent(scope.project)}/model-configurations` +
    (identity === undefined ? "" : `/${quotedComponent(identity)}`)
  );
}
export function modelConfigurationFields(
  record?: ModelConfiguration,
): ModelConfigurationFields {
  return {
    environment: record?.environment_id ?? "",
    connection: record?.settings.connection_id ?? "",
    provider: record?.settings.provider_profile_id ?? "",
    model: record?.settings.model_profile_id ?? "",
    providerRevision: record?.settings.provider_revision ?? "",
    purpose: record?.settings.purpose ?? "",
    outputTokens: record ? String(record.settings.max_output_tokens) : "",
    cost: record ? String(record.settings.max_cost_microunits) : "",
    deadline: record ? String(record.settings.deadline_seconds) : "",
  };
}
function integer(value: string, minimum: number): number {
  if (!/^(?:0|[1-9][0-9]*)$/.test(value))
    throw new Error("An integer is required");
  const number = Number(value);
  if (!Number.isSafeInteger(number) || number < minimum)
    throw new Error("An exact bounded integer is required");
  return number;
}
export function modelConfigurationSubmission(
  fields: ModelConfigurationFields,
  previous?: ModelConfiguration,
): ModelConfigurationBody {
  if (
    Object.values(fields).some(
      (value) => !value.trim() || value.includes("\0"),
    ) ||
    !modelPurposes.some((purpose) => purpose === fields.purpose) ||
    (previous !== undefined && fields.environment !== previous.environment_id)
  )
    throw new Error("Explicit model references and purpose are required");
  const settings: ModelSettings = {
    connection_id: fields.connection,
    connection_grant_id: previous?.settings.connection_grant_id ?? null,
    provider_profile_id: fields.provider,
    model_profile_id: fields.model,
    provider_revision: fields.providerRevision,
    purpose: fields.purpose as (typeof modelPurposes)[number],
    max_output_tokens: integer(fields.outputTokens, 1),
    max_cost_microunits: integer(fields.cost, 0),
    deadline_seconds: integer(fields.deadline, 1),
    cache_policy: previous?.settings.cache_policy ?? null,
  };
  return previous
    ? validate("ProjectModelConfigurationRevision", {
        expected_revision: previous.revision,
        settings,
      })
    : validate("ProjectModelConfigurationCreate", {
        environment_id: fields.environment,
        settings,
      });
}
export function validateModelConfiguration(
  value: unknown,
  scope: ModelConfigurationScope,
  identity?: string,
): ModelConfiguration {
  const record = validate("ProjectModelConfiguration", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.application_project_id !== scope.project ||
    !modelConfigurationIdentity(record.configuration_id) ||
    record.candidate_digest.length !== 64 ||
    (identity !== undefined && record.configuration_id !== identity) ||
    !Number.isSafeInteger(record.revision) ||
    (record.active_revision !== null &&
      (!Number.isSafeInteger(record.active_revision) ||
        record.active_revision > record.revision)) ||
    (record.credential_generation !== null &&
      !Number.isSafeInteger(record.credential_generation)) ||
    ![
      record.settings.max_output_tokens,
      record.settings.max_cost_microunits,
      record.settings.deadline_seconds,
    ].every(Number.isSafeInteger)
  )
    throw new Error("Model configuration scope or identity differs");
  return record;
}
export function validateModelConfigurationPage(
  value: unknown,
  scope: ModelConfigurationScope,
  after: string | null,
) {
  const page = validate("ProjectModelConfigurationPage", value);
  page.items.forEach((record) => validateModelConfiguration(record, scope));
  if (
    page.items.length > 50 ||
    new Set(page.items.map((record) => record.configuration_id)).size !==
      page.items.length ||
    (page.next_cursor !== null &&
      (!page.items.length || page.next_cursor === after))
  )
    throw new Error("Invalid model configuration page");
  return page;
}
function ordered(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(ordered);
  if (value && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value)
        .sort(([left], [right]) => left.localeCompare(right))
        .map(([key, item]) => [key, ordered(item)]),
    );
  return value;
}
export function modelConfigurationVersion(record: ModelConfiguration) {
  // Source pins are private. Compare the server digest and every visible
  // immutable setting, independently of JSON object member order.
  return {
    environment: record.environment_id,
    revision: record.revision,
    digest: record.candidate_digest,
    settings: JSON.stringify(ordered(record.settings)),
  };
}

export type ModelConfigurationPredecessor = Pick<
  ModelConfiguration,
  | "configuration_id"
  | "environment_id"
  | "revision"
  | "active_revision"
  | "credential_generation"
>;

export function validateModelConfigurationSaved(
  value: unknown,
  scope: ModelConfigurationScope,
  body: ModelConfigurationBody,
  previous?: ModelConfigurationPredecessor,
) {
  const record = validateModelConfiguration(
    value,
    scope,
    previous?.configuration_id,
  );
  if (
    "expected_revision" in body
      ? previous?.revision !== body.expected_revision ||
        record.environment_id !== previous.environment_id
      : previous !== undefined || record.environment_id !== body.environment_id
  )
    throw new Error("Model configuration predecessor differs");
  if (
    record.revision !== (previous?.revision ?? 0) + 1 ||
    record.state !== "draft" ||
    record.credential_generation !==
      (previous?.credential_generation ?? null) ||
    record.active_revision !== (previous?.active_revision ?? null) ||
    record.blocking_codes.length !== 1 ||
    record.blocking_codes[0] !== "configuration_not_checked" ||
    record.supported_settings.state !== "unavailable" ||
    record.cache_options.state !== "unavailable" ||
    JSON.stringify(ordered(record.settings)) !==
      JSON.stringify(ordered(body.settings))
  )
    throw new Error("Model configuration save response differs");
  return record;
}

export type ModelConfigurationOperationKind = "validate" | "disable";

export function modelConfigurationCommand(
  candidate: ModelConfiguration,
  kind: ModelConfigurationOperationKind,
) {
  validateModelConfiguration(candidate, {
    tenant: candidate.tenant_id,
    project: candidate.application_project_id,
  });
  if (
    !["validate", "disable"].includes(kind) ||
    ["disabled", "revoked"].includes(candidate.state) ||
    (kind === "disable" &&
      (candidate.active_revision !== null || candidate.state === "active"))
  )
    throw new Error("This saved configuration does not allow the operation");
  return Object.freeze(
    validate("ProjectModelConfigurationCommand", {
      expected_revision: candidate.revision,
      candidate_digest: candidate.candidate_digest,
    }),
  );
}

export function validateModelConfigurationOperation(
  value: unknown,
  status: number,
  location: string | null,
  candidate: ModelConfiguration,
  kind: ModelConfigurationOperationKind,
  previous?: ModelConfigurationContracts["ProjectModelOperation"],
) {
  const result = validate("ProjectModelOperation", value);
  const expected =
    modelConfigurationPath({
      tenant: candidate.tenant_id,
      project: candidate.application_project_id,
    }) +
    "/operations/" +
    quotedComponent(result.operation_id);
  if (
    !modelConfigurationIdentity(result.operation_id) ||
    status !== (previous ? 200 : 202) ||
    location !== expected ||
    result.tenant_id !== candidate.tenant_id ||
    result.application_project_id !== candidate.application_project_id ||
    result.configuration_id !== candidate.configuration_id ||
    result.revision !== candidate.revision ||
    result.candidate_digest !== candidate.candidate_digest ||
    !["validate", "disable"].includes(kind) ||
    result.kind !== kind ||
    result.state !== "succeeded" ||
    result.blocking_codes.length !== 0 ||
    (previous &&
      JSON.stringify(ordered(result)) !== JSON.stringify(ordered(previous)))
  )
    throw new Error("Model configuration operation differs");
  // Detach the retained terminal receipt from mutable transport/cache values.
  const retained = structuredClone(result);
  Object.freeze(retained.blocking_codes);
  return Object.freeze(retained);
}
