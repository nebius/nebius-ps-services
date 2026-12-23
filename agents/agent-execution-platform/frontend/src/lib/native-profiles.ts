import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import { opaqueIdentity } from "./session-outcomes";

const names = [
  "NativeIntegrationProfile",
  "NativeIntegrationProfileCreate",
  "NativeIntegrationProfileRevision",
  "NativeIntegrationProfilePage",
  "NativeResourceCommand",
  "AdminOperation",
] as const;
export type NativeProfileContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
export type NativeProfile = NativeProfileContracts["NativeIntegrationProfile"];
export type NativeProfileCreate =
  NativeProfileContracts["NativeIntegrationProfileCreate"];
export type NativeProfileBody =
  | NativeProfileCreate
  | NativeProfileContracts["NativeIntegrationProfileRevision"];
export type NativeProfileScope = { tenant: string; project: string };
export const nativeTargets = [
  "git",
  "provider_api",
  "oci_registry",
  "helm_repository",
] as const;
export const nativeOperations = [
  "fetch",
  "push_branch",
  "create_review",
  "merge",
  "create_tag",
  "read_artifact",
  "publish_image",
  "publish_chart",
  "publish_release",
  "inspect_repository",
  "inspect_review",
  "inspect_release",
] as const;
export type NativeProfileFields = {
  environment: string;
  targetKind: string;
  targetDefinition: string;
  transport: string;
  authentication: string;
  connection: string;
  destination: string;
  origins: string[];
  trustBundle: string;
  hostKeys: string[];
  authenticationOrigins: string[];
  privateRoute: string;
  resources: string[];
  operations: string[];
  concurrency: string;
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

function canonical(value: unknown): unknown {
  if (typeof value === "string") {
    for (const character of value) {
      const point = character.codePointAt(0)!;
      if (point === 0 || (point >= 0xd800 && point <= 0xdfff))
        throw new Error("Invalid native profile Unicode");
    }
  }
  if (typeof value === "number" && !Number.isSafeInteger(value))
    throw new Error("Invalid native profile integer");
  if (Array.isArray(value)) return value.map(canonical);
  if (value !== null && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([key, item]) => [key, canonical(item)]),
    );
  return value;
}
export function nativeProfileDigest(
  configuration: NativeProfileCreate,
): string {
  // Closed ASCII keys, safe integers and well-formed strings match RFC 8785.
  return bytesToHex(
    sha256(new TextEncoder().encode(JSON.stringify(canonical(configuration)))),
  );
}
function validate<Name extends keyof NativeProfileContracts>(
  name: Name,
  value: unknown,
): NativeProfileContracts[Name] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid native profile contract");
  canonical(value);
  return value as NativeProfileContracts[Name];
}
function quotedComponent(value: string): string {
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (character) => `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
  );
}
export function nativeProfilePath(
  scope: NativeProfileScope,
  identity?: string,
): string {
  if (
    ![
      scope.tenant,
      scope.project,
      ...(identity === undefined ? [] : [identity]),
    ].every(opaqueIdentity)
  )
    throw new Error("Invalid native profile path");
  return (
    `/v1/tenants/${quotedComponent(scope.tenant)}/projects/${quotedComponent(scope.project)}/native-integration-profiles` +
    (identity === undefined ? "" : `/${quotedComponent(identity)}`)
  );
}
export function nativeProfileConfiguration(
  record: NativeProfile,
): NativeProfileCreate {
  return {
    target: structuredClone(record.target),
    transport: record.transport,
    authentication_profile_id: record.authentication_profile_id,
    connection_id: record.connection_id,
    endpoint_policy: structuredClone(record.endpoint_policy),
    resource_allowlist: [...record.resource_allowlist],
    operations: [...record.operations],
    max_concurrency: record.max_concurrency,
    deadline_seconds: record.deadline_seconds,
    environment_id: record.environment_id,
  };
}
export function nativeProfileFields(
  record?: NativeProfile,
): NativeProfileFields {
  return {
    environment: record?.environment_id ?? "",
    targetKind: record?.target.kind ?? "",
    targetDefinition: record?.target.definition_id ?? "",
    transport: record?.transport ?? "",
    authentication: record?.authentication_profile_id ?? "",
    connection: record?.connection_id ?? "",
    destination: record?.endpoint_policy.destination_binding_id ?? "",
    origins: [...(record?.endpoint_policy.approved_origin_ids ?? [])],
    trustBundle: record?.endpoint_policy.trust_bundle_ref ?? "",
    hostKeys: [...(record?.endpoint_policy.ssh_host_key_fingerprints ?? [])],
    authenticationOrigins: [
      ...(record?.endpoint_policy.authentication_origin_ids ?? []),
    ],
    privateRoute: record?.endpoint_policy.private_route_binding_id ?? "",
    resources: [...(record?.resource_allowlist ?? [])],
    operations: [...(record?.operations ?? [])],
    concurrency: record ? String(record.max_concurrency) : "",
    deadline: record ? String(record.deadline_seconds) : "",
  };
}
function integer(value: string, maximum: number): number {
  if (!/^[1-9][0-9]*$/.test(value))
    throw new Error("An exact positive integer is required");
  const number = Number(value);
  if (!Number.isSafeInteger(number) || number > maximum)
    throw new Error("Integer exceeds profile bound");
  return number;
}
function frozen<T>(value: T): T {
  if (value !== null && typeof value === "object") {
    Object.values(value).forEach(frozen);
    Object.freeze(value);
  }
  return value;
}
export function nativeProfileSubmission(
  fields: NativeProfileFields,
  previous?: NativeProfile,
): NativeProfileBody {
  if (
    (!previous && fields.connection !== "") ||
    (previous &&
      (fields.environment !== previous.environment_id ||
        !Number.isSafeInteger(previous.revision) ||
        previous.revision < 1 ||
        previous.revision >= Number.MAX_SAFE_INTEGER))
  )
    throw new Error(
      "Create without a connection; retain the existing environment and revision",
    );
  if (previous && previous.state !== "draft")
    throw new Error("Disabled native profiles cannot be revised");
  const configuration = validate("NativeIntegrationProfileCreate", {
    target: { kind: fields.targetKind, definition_id: fields.targetDefinition },
    transport: fields.transport,
    authentication_profile_id: fields.authentication,
    connection_id: fields.connection === "" ? null : fields.connection,
    endpoint_policy: {
      destination_binding_id: fields.destination,
      approved_origin_ids: [...fields.origins],
      trust_bundle_ref: fields.trustBundle,
      ssh_host_key_fingerprints: [...fields.hostKeys],
      authentication_origin_ids: [...fields.authenticationOrigins],
      private_route_binding_id:
        fields.privateRoute === "" ? null : fields.privateRoute,
      credentials_in_urls: false,
      unapproved_redirects: false,
      metadata_access: false,
    },
    resource_allowlist: [...fields.resources],
    operations: [...fields.operations],
    max_concurrency: integer(fields.concurrency, 1000),
    deadline_seconds: integer(fields.deadline, 3600),
    environment_id: fields.environment,
  });
  return frozen(
    previous
      ? validate("NativeIntegrationProfileRevision", {
          expected_revision: previous.revision,
          configuration,
        })
      : configuration,
  );
}
export function validateNativeProfile(
  value: unknown,
  scope: NativeProfileScope,
  identity?: string,
): NativeProfile {
  const record = validate("NativeIntegrationProfile", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.application_project_id !== scope.project ||
    !opaqueIdentity(record.profile_id) ||
    (identity !== undefined && record.profile_id !== identity) ||
    !["draft", "disabled"].includes(record.state) ||
    record.qualification_evidence_ref !== null ||
    record.configuration_review_evidence_ref !== null ||
    record.configuration_digest.length !== 64 ||
    record.configuration_digest !==
      nativeProfileDigest(nativeProfileConfiguration(record))
  )
    throw new Error("Native profile scope or declaration differs");
  return record;
}
export function validateNativeProfilePage(
  value: unknown,
  scope: NativeProfileScope,
  after: string | null,
) {
  const page = validate("NativeIntegrationProfilePage", value);
  page.items.forEach((record) => validateNativeProfile(record, scope));
  if (
    page.items.length > 50 ||
    new Set(page.items.map((record) => record.profile_id)).size !==
      page.items.length ||
    (page.next_cursor !== null &&
      (!page.items.length || page.next_cursor === after))
  )
    throw new Error("Invalid native profile page");
  return page;
}
export function validateNativeProfileSaved(
  value: unknown,
  status: number,
  scope: NativeProfileScope,
  body: NativeProfileBody,
  identity?: string,
): NativeProfile {
  const revision = "expected_revision" in body;
  if (
    status !== (revision ? 200 : 201) ||
    revision !== (identity !== undefined)
  )
    throw new Error("Invalid native profile acknowledgement");
  const record = validateNativeProfile(value, scope, identity);
  const configuration = revision ? body.configuration : body;
  if (
    record.state !== "draft" ||
    record.revision !== (revision ? body.expected_revision + 1 : 1) ||
    JSON.stringify(canonical(nativeProfileConfiguration(record))) !==
      JSON.stringify(canonical(configuration))
  )
    throw new Error("Native profile save response differs");
  return record;
}

export function nativeProfileDisableCommand(candidate: NativeProfile) {
  validateNativeProfile(candidate, {
    tenant: candidate.tenant_id,
    project: candidate.application_project_id,
  });
  if (candidate.state !== "draft")
    throw new Error("Only a saved never-active draft can be disabled");
  return Object.freeze(
    validate("NativeResourceCommand", {
      expected_revision: candidate.revision,
    }),
  );
}

export function validateNativeProfileDisableOperation(
  value: unknown,
  status: number,
  location: string | null,
  candidate: NativeProfile,
  previous?: NativeProfileContracts["AdminOperation"],
) {
  const result = validate("AdminOperation", value);
  const expected = `/v1/tenants/${quotedComponent(candidate.tenant_id)}/agent-administration/administration-operations/${quotedComponent(result.operation_id)}`;
  if (
    !opaqueIdentity(result.operation_id) ||
    status !== (previous ? 200 : 202) ||
    location !== expected ||
    result.kind !== "disable_native_resource" ||
    result.native_resource_kind !== "native_integration_profile" ||
    result.state !== "succeeded" ||
    result.blocking_codes.length !== 0 ||
    result.tenant_id !== candidate.tenant_id ||
    result.application_project_id !== candidate.application_project_id ||
    result.resource_id !== candidate.profile_id ||
    result.environment_id !== candidate.environment_id ||
    result.expected_revision !== candidate.revision ||
    (previous &&
      JSON.stringify(canonical(result)) !== JSON.stringify(canonical(previous)))
  )
    throw new Error("Native draft disablement operation differs");
  return result;
}
