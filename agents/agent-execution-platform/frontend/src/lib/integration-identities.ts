import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import { opaqueIdentity } from "./session-outcomes";

const names = [
  "IntegrationIdentityRequest",
  "IntegrationIdentity",
  "IntegrationIdentityPage",
] as const;
type Contracts = Pick<components["schemas"], (typeof names)[number]>;
export type IntegrationIdentity = Contracts["IntegrationIdentity"];
export type IntegrationIdentityRequest =
  Contracts["IntegrationIdentityRequest"];
export type IntegrationIdentityPage = Contracts["IntegrationIdentityPage"];
export type IntegrationIdentityScope = {
  tenant: string;
  project: string;
  environment: string;
};
export type IntegrationIdentityFields = Omit<
  IntegrationIdentityRequest,
  | "environment_id"
  | "application_project_id"
  | "principal_kind"
  | "entra_identity_ref"
> & {
  principal_kind: string;
  entra_identity_ref: string;
};
export const principalKinds = [
  "entra_user",
  "entra_application",
  "provider_service_account",
  "provider_app",
  "provider_bot",
  "workload",
  "delegated_user",
  "provider_account",
] as const;
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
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

function canonical(value: unknown): unknown {
  if (typeof value === "string") {
    for (const character of value) {
      const point = character.codePointAt(0)!;
      if (point === 0 || (point >= 0xd800 && point <= 0xdfff))
        throw new Error("Invalid intent text");
    }
  }
  if (typeof value === "number" && !Number.isSafeInteger(value))
    throw new Error("Invalid intent integer");
  if (Array.isArray(value)) return value.map(canonical);
  if (value !== null && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([key, item]) => [key, canonical(item)]),
    );
  return value;
}
function validate<N extends keyof Contracts>(
  name: N,
  value: unknown,
): Contracts[N] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid integration identity contract");
  canonical(value);
  return value as Contracts[N];
}
export function integrationIdentityDigest(
  value: IntegrationIdentityRequest,
): string {
  return bytesToHex(
    sha256(new TextEncoder().encode(JSON.stringify(canonical(value)))),
  );
}
export function integrationEnvironment(value: string): boolean {
  try {
    canonical(value);
    return value.length > 0 && Array.from(value).length <= 512;
  } catch {
    return false;
  }
}
function validReviewDate(value: string): boolean {
  // Match the API's RFC 3339/calendar boundary, including no leap seconds.
  const parts =
    /^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.exec(
      value,
    );
  if (!parts) return false;
  const [year, month, day, hour, minute, second] = parts.slice(1).map(Number);
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  return (
    year >= 1 &&
    month >= 1 &&
    month <= 12 &&
    day >= 1 &&
    day <=
      [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1] &&
    hour < 24 &&
    minute < 60 &&
    second < 60
  );
}
export function integrationIdentityPath(
  scope: Pick<IntegrationIdentityScope, "tenant" | "project">,
  identity?: string,
): string {
  if (
    ![
      scope.tenant,
      scope.project,
      ...(identity === undefined ? [] : [identity]),
    ].every(opaqueIdentity)
  )
    throw new Error("Invalid integration identity path");
  return (
    `/v1/tenants/${encodeURIComponent(scope.tenant)}/agent-administration/integration-identities` +
    (identity === undefined ? "" : `/${encodeURIComponent(identity)}`)
  );
}
export function initialIntegrationIdentityFields(): IntegrationIdentityFields {
  return {
    service: "",
    display_name: "",
    principal_kind: "",
    owner_ref: "",
    entra_identity_ref: "",
    provider_subject: "",
    provider_tenant: "",
    approved_resources: [],
    approved_permissions: [],
    approval_evidence_ref: "",
    review_due_at: "",
  };
}
export function validateIntegrationIdentityRequest(
  value: unknown,
  scope: IntegrationIdentityScope,
): IntegrationIdentityRequest {
  const request = validate("IntegrationIdentityRequest", value);
  integrationIdentityPath(scope);
  if (
    !integrationEnvironment(scope.environment) ||
    request.application_project_id !== scope.project ||
    request.environment_id !== scope.environment ||
    !validReviewDate(request.review_due_at)
  )
    throw new Error("Invalid integration identity scope or review date");
  return request;
}
export function integrationIdentitySubmission(
  fields: IntegrationIdentityFields,
  scope: IntegrationIdentityScope,
): IntegrationIdentityRequest {
  return validateIntegrationIdentityRequest(
    {
      application_project_id: scope.project,
      environment_id: scope.environment,
      service: fields.service,
      display_name: fields.display_name,
      principal_kind: fields.principal_kind,
      owner_ref: fields.owner_ref,
      entra_identity_ref:
        fields.entra_identity_ref === "" ? null : fields.entra_identity_ref,
      provider_subject: fields.provider_subject,
      provider_tenant: fields.provider_tenant,
      approved_resources: [...fields.approved_resources],
      approved_permissions: [...fields.approved_permissions],
      approval_evidence_ref: fields.approval_evidence_ref,
      review_due_at: fields.review_due_at,
    },
    scope,
  );
}
export function integrationIdentityIntent(
  record: IntegrationIdentity,
): IntegrationIdentityRequest {
  if (record.application_project_id === null)
    throw new Error("A project-owned intent is required");
  return {
    application_project_id: record.application_project_id,
    environment_id: record.environment_id,
    service: record.service,
    display_name: record.display_name,
    principal_kind: record.principal_kind,
    owner_ref: record.owner_ref,
    entra_identity_ref: record.entra_identity_ref,
    provider_subject: record.provider_subject,
    provider_tenant: record.provider_tenant,
    approved_resources: [...record.approved_resources],
    approved_permissions: [...record.approved_permissions],
    approval_evidence_ref: record.approval_evidence_ref,
    review_due_at: record.review_due_at,
  };
}
export function validateIntegrationIdentity(
  value: unknown,
  scope: IntegrationIdentityScope,
  identity?: string,
): IntegrationIdentity {
  const record = validate("IntegrationIdentity", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.owner_scope !== "project" ||
    record.application_project_id !== scope.project ||
    record.environment_id !== scope.environment ||
    !opaqueIdentity(record.identity_id) ||
    (identity !== undefined && record.identity_id !== identity)
  )
    throw new Error("Foreign integration identity");
  const intent = validateIntegrationIdentityRequest(
    integrationIdentityIntent(record),
    scope,
  );
  if (record.intent_digest !== integrationIdentityDigest(intent))
    throw new Error("Integration identity intent differs");
  return record;
}
export function validateIntegrationIdentityCreated(
  value: unknown,
  scope: IntegrationIdentityScope,
  request: IntegrationIdentityRequest,
): IntegrationIdentity {
  const record = validateIntegrationIdentity(value, scope);
  if (
    record.generation !== 1 ||
    record.verification_state !== "unverified" ||
    JSON.stringify(canonical(integrationIdentityIntent(record))) !==
      JSON.stringify(canonical(request))
  )
    throw new Error("Integration identity creation differs");
  return record;
}
export function validateIntegrationIdentityPage(
  value: unknown,
  scope: IntegrationIdentityScope,
  cursor: string | null,
  snapshot?: string,
): IntegrationIdentityPage {
  const page = validate("IntegrationIdentityPage", value);
  page.items.forEach((record) => validateIntegrationIdentity(record, scope));
  if (
    new Set(page.items.map((record) => record.identity_id)).size !==
      page.items.length ||
    (page.next_cursor !== null &&
      (!page.items.length || page.next_cursor === cursor)) ||
    (cursor !== null && page.snapshot_id !== snapshot)
  )
    throw new Error("Invalid integration identity page");
  return page;
}
