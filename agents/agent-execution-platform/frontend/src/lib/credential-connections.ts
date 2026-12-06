import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import { opaqueIdentity } from "./session-outcomes";

export type ConnectionCreate = components["schemas"]["ConnectionCreate"];
export type ConnectionOperation = components["schemas"]["AdminOperation"];
export type Reservation = components["schemas"]["CredentialConnection"];
export type ReservationPage = components["schemas"]["CredentialConnectionPage"];
export type ConnectionIdentity = components["schemas"]["IntegrationIdentity"];
export type ConnectionIdentityPage =
  components["schemas"]["IntegrationIdentityPage"];
export type ReservationScope = {
  tenant: string;
  project: string;
  environment: string;
};
export const connectionTargets = [
  "mcp",
  "git",
  "provider_api",
  "oci_registry",
  "helm_repository",
  "smtp",
] as const;
export const connectionAuth = [
  "none",
  "service_api_key",
  "service_oauth",
  "delegated_oauth",
  "github_app",
  "workload_identity",
  "ssh_key",
  "smtp_password",
  "smtp_app_password",
  "smtp_expiring_token",
] as const;
export const smtpTextFields = [
  ["smtpProfile", "SMTP profile reference"],
  ["smtpRevision", "SMTP profile revision"],
  ["host", "SMTP host"],
  ["trust", "TLS trust profile reference"],
  ["smtpDestination", "SMTP destination policy reference"],
  ["username", "SMTP username"],
  ["headerFrom", "Header sender address"],
  ["displayName", "Sender display name"],
  ["envelopeFrom", "Envelope sender address"],
  ["replyTo", "Reply-to address (optional)"],
  ["recipientPolicy", "Recipient policy reference"],
  ["maxBytes", "Maximum message bytes"],
  ["maxRecipients", "Maximum recipients"],
  ["maxRate", "Maximum messages per minute"],
  ["connectionTimeout", "Connection timeout seconds"],
  ["phaseTimeout", "Phase timeout seconds"],
  ["attemptTimeout", "Attempt timeout seconds"],
] as const;
type SmtpTextKey = (typeof smtpTextFields)[number][0];
export type ReservationFields = Record<SmtpTextKey, string> & {
  target: string;
  definition: string;
  integration: string;
  authentication: string;
  auth: string;
  identity: string;
  destination: string;
  port: string;
  mechanism: string;
  namespace: string;
  secretName: string;
  secretKey: string;
  consumer: string;
  oauthConnection: string;
  expiresAt: string;
  utf8: boolean;
  evidence: string;
};
export function emptyReservationFields(): ReservationFields {
  return {
    ...Object.fromEntries(smtpTextFields.map(([name]) => [name, ""])),
    target: "",
    definition: "",
    integration: "",
    authentication: "",
    auth: "none",
    identity: "",
    destination: "",
    port: "",
    mechanism: "",
    namespace: "",
    secretName: "",
    secretKey: "",
    consumer: "",
    oauthConnection: "",
    expiresAt: "",
    utf8: false,
    evidence: "",
  } as ReservationFields;
}
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const names = [
  "ConnectionCreate",
  "ConnectionCommand",
  "AdminOperation",
  "CredentialConnection",
  "CredentialConnectionPage",
  "IntegrationIdentity",
  "IntegrationIdentityPage",
] as const;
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
        throw new Error("Invalid reference text");
    }
  }
  if (typeof value === "number" && !Number.isSafeInteger(value))
    throw new Error("Invalid integer");
  if (Array.isArray(value)) return value.map(canonical);
  if (value !== null && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([key, item]) => [key, canonical(item)]),
    );
  return value;
}
export function reservationBytes(value: unknown): string {
  return JSON.stringify(canonical(value));
}
function valid(name: (typeof names)[number], value: unknown) {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid connection reservation contract");
  canonical(value);
}
function freeze<T>(value: T): T {
  if (value !== null && typeof value === "object") {
    Object.values(value).forEach(freeze);
    Object.freeze(value);
  }
  return value;
}
function integer(value: string): number {
  const number = Number(value);
  if (
    !/^[1-9][0-9]*$/.test(value) ||
    String(number) !== value ||
    !Number.isSafeInteger(number)
  )
    throw new Error("An exact positive integer is required");
  return number;
}
function timestamp(value: string) {
  const match =
    /^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.exec(
      value,
    );
  if (!match || match[0] !== value) throw new Error("Invalid expiry timestamp");
  const [year, month, day, hour, minute, second] = match.slice(1).map(Number);
  const days = [
    31,
    year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0) ? 29 : 28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
  ];
  if (
    year < 1 ||
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > days[month - 1]! ||
    hour > 23 ||
    minute > 59 ||
    second > 59
  )
    throw new Error("Invalid expiry calendar");
}
export function validateConnectionCreate(
  value: unknown,
  scope: ReservationScope,
): ConnectionCreate {
  valid("ConnectionCreate", value);
  const body = value as ConnectionCreate;
  if (
    body.application_project_id !== scope.project ||
    body.environment_id !== scope.environment ||
    body.target.kind === "model_provider"
  )
    throw new Error("Wrong reservation scope or target");
  if (body.smtp_profile !== null) {
    const kinds: Record<string, string> = {
      smtp_password: "password",
      smtp_app_password: "app_password",
      smtp_expiring_token: "expiring_token",
      service_oauth: "oauth",
      delegated_oauth: "oauth",
    };
    if (kinds[body.auth_profile] !== body.smtp_profile.authentication.kind)
      throw new Error("SMTP authentication mismatch");
    if (body.smtp_profile.authentication.kind === "expiring_token")
      timestamp(body.smtp_profile.authentication.expires_at);
    if (/[\r\n]/.test(body.smtp_profile.display_name))
      throw new Error("Invalid sender display name");
  }
  return body;
}
export function connectionSubmission(
  fields: ReservationFields,
  scope: ReservationScope,
): ConnectionCreate {
  let smtp = null;
  if (fields.target === "smtp") {
    const oauth =
      fields.auth === "service_oauth" || fields.auth === "delegated_oauth";
    const authentication = {
      kind: oauth
        ? "oauth"
        : fields.auth === "smtp_password"
          ? "password"
          : fields.auth === "smtp_app_password"
            ? "app_password"
            : "expiring_token",
      username: fields.username,
      mechanism: fields.mechanism,
      ...(oauth
        ? { oauth_connection_id: fields.oauthConnection }
        : {
            secret_ref: {
              namespace_ref: fields.namespace,
              secret_name: fields.secretName,
              key: fields.secretKey,
              consumer_id: fields.consumer,
            },
          }),
      ...(fields.auth === "smtp_expiring_token"
        ? { expires_at: fields.expiresAt }
        : {}),
    };
    const port = integer(fields.port);
    smtp = {
      profile_id: fields.smtpProfile,
      revision: integer(fields.smtpRevision),
      host: fields.host,
      port,
      tls_mode: port === 465 ? "implicit_tls" : "starttls_required",
      minimum_tls: "1.2",
      trust_profile_id: fields.trust,
      destination_policy_id: fields.smtpDestination,
      authentication,
      header_from: fields.headerFrom,
      display_name: fields.displayName,
      envelope_from: fields.envelopeFrom,
      reply_to: fields.replyTo === "" ? null : fields.replyTo,
      recipient_policy_id: fields.recipientPolicy,
      max_message_bytes: integer(fields.maxBytes),
      max_recipients: integer(fields.maxRecipients),
      max_messages_per_minute: integer(fields.maxRate),
      connection_timeout_seconds: integer(fields.connectionTimeout),
      phase_timeout_seconds: integer(fields.phaseTimeout),
      attempt_timeout_seconds: integer(fields.attemptTimeout),
      smtp_utf8: fields.utf8,
      qualification_evidence_ids:
        fields.evidence === "" ? [] : fields.evidence.split("\n"),
    };
  }
  return freeze(
    validateConnectionCreate(
      {
        application_project_id: scope.project,
        environment_id: scope.environment,
        target: { kind: fields.target, definition_id: fields.definition },
        integration_profile_id: fields.integration,
        authentication_profile_id: fields.authentication,
        auth_profile: fields.auth,
        identity_id: fields.auth === "none" ? null : fields.identity,
        destination_binding_id: fields.destination,
        smtp_profile: smtp,
      },
      scope,
    ),
  );
}
function quotedComponent(value: string): string {
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (character) => `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
  );
}
export function connectionPath(
  scope: Pick<ReservationScope, "tenant" | "project">,
  id?: string,
  identities = false,
): string {
  if (
    ![scope.tenant, scope.project, ...(id === undefined ? [] : [id])].every(
      opaqueIdentity,
    )
  )
    throw new Error("Invalid reservation path");
  return `/v1/tenants/${quotedComponent(scope.tenant)}/agent-administration/${identities ? "integration-identities" : "connections"}${id === undefined ? "" : `/${quotedComponent(id)}`}`;
}
export function connectionListPath(
  scope: ReservationScope,
  cursor: string | null,
  identities = false,
): string {
  if (!opaqueIdentity(scope.environment))
    throw new Error("Invalid environment");
  const params = new URLSearchParams({
    application_project_id: scope.project,
    environment_id: scope.environment,
    limit: "50",
  });
  if (cursor !== null) params.set("cursor", cursor);
  return `${connectionPath(scope, undefined, identities)}?${params}`;
}
export function reservationConfiguration(
  record: Reservation,
): ConnectionCreate {
  return {
    application_project_id: record.application_project_id!,
    environment_id: record.environment_id,
    target: record.target,
    integration_profile_id: record.integration_profile_id,
    authentication_profile_id: record.authentication_profile_id,
    auth_profile: record.auth_profile,
    identity_id: record.identity_id,
    destination_binding_id: record.destination_binding_id,
    smtp_profile: record.smtp_profile,
  };
}
export function validateReservation(
  value: unknown,
  scope: ReservationScope,
  id?: string,
): Reservation {
  valid("CredentialConnection", value);
  const record = value as Reservation;
  validateConnectionCreate(reservationConfiguration(record), scope);
  if (
    record.tenant_id !== scope.tenant ||
    record.owner_scope !== "project" ||
    (id !== undefined && record.connection_id !== id) ||
    !opaqueIdentity(record.connection_id) ||
    !["reserved", "disconnected"].includes(record.state) ||
    record.generation !== 1 ||
    record.authorization_generation !==
      (record.state === "disconnected" ? 2 : 1) ||
    record.approved_configuration_digest !== null ||
    record.credential_ref !== null ||
    record.credential_generation !== null ||
    record.workload_identity_binding_id !== null ||
    record.expires_at !== null ||
    record.last_verified_at !== null ||
    record.verified_subject !== null ||
    record.verified_provider_tenant !== null ||
    record.refresh_supported !== false ||
    record.granted_scopes.length !== 0 ||
    record.upstream_revocation !== "not_requested" ||
    reservationBytes(record.blocking_codes) !==
      (record.state === "disconnected"
        ? '["connection_disconnected"]'
        : '["configuration_review_required"]')
  )
    throw new Error("Invalid reserved connection projection");
  return record;
}
export function validateReservationSaved(
  value: unknown,
  status: number,
  scope: ReservationScope,
  body: ConnectionCreate,
): Reservation {
  if (status !== 201) throw new Error("Reservation confirmation requires 201");
  const record = validateReservation(value, scope);
  if (
    record.state !== "reserved" ||
    reservationBytes(reservationConfiguration(record)) !==
      reservationBytes(body)
  )
    throw new Error("Reservation receipt does not match submitted metadata");
  return record;
}
function pageCheck(
  items: string[],
  cursor: string | null,
  after: string | null,
) {
  if (
    items.length > 50 ||
    new Set(items).size !== items.length ||
    (cursor !== null && cursor === after)
  )
    throw new Error("Invalid reservation pagination");
}
export function validateReservationPage(
  value: unknown,
  scope: ReservationScope,
  after: string | null,
): ReservationPage {
  valid("CredentialConnectionPage", value);
  const page = value as ReservationPage;
  page.items.forEach((item) => validateReservation(item, scope));
  pageCheck(
    page.items.map((item) => item.connection_id),
    page.next_cursor,
    after,
  );
  return page;
}
export function validateConnectionIdentity(
  value: unknown,
  scope: ReservationScope,
): ConnectionIdentity {
  valid("IntegrationIdentity", value);
  const item = value as ConnectionIdentity;
  if (
    item.tenant_id !== scope.tenant ||
    item.application_project_id !== scope.project ||
    item.environment_id !== scope.environment ||
    item.owner_scope !== "project" ||
    !opaqueIdentity(item.identity_id)
  )
    throw new Error("Wrong identity scope");
  return item;
}
export function validateConnectionIdentityPage(
  value: unknown,
  scope: ReservationScope,
  after: string | null,
): ConnectionIdentityPage {
  valid("IntegrationIdentityPage", value);
  const page = value as ConnectionIdentityPage;
  page.items.forEach((item) => validateConnectionIdentity(item, scope));
  pageCheck(
    page.items.map((item) => item.identity_id),
    page.next_cursor,
    after,
  );
  return page;
}

export function disconnectedReservation(candidate: Reservation): Reservation {
  return {
    ...structuredClone(candidate),
    state: "disconnected",
    authorization_generation: 2,
    blocking_codes: ["connection_disconnected"],
  };
}
export function reservationImmutableBytes(record: Reservation): string {
  return reservationBytes({
    ...record,
    state: "reserved",
    authorization_generation: 1,
    blocking_codes: ["configuration_review_required"],
  });
}
export function connectionDisconnectCommand(candidate: Reservation) {
  validateReservation(candidate, {
    tenant: candidate.tenant_id,
    project: candidate.application_project_id!,
    environment: candidate.environment_id,
  });
  if (candidate.state !== "reserved")
    throw new Error("Only never-enrolled reservations can disconnect");
  const body = Object.freeze({
    expected_generation: candidate.generation,
    expected_authorization_generation: candidate.authorization_generation,
  });
  valid("ConnectionCommand", body);
  return body;
}
export function validateConnectionDisconnectOperation(
  value: unknown,
  status: number,
  location: string | null,
  candidate: Reservation,
  previous?: ConnectionOperation,
): ConnectionOperation {
  valid("AdminOperation", value);
  const result = value as ConnectionOperation;
  const expected = `/v1/tenants/${quotedComponent(candidate.tenant_id)}/agent-administration/administration-operations/${quotedComponent(result.operation_id)}`;
  if (
    !opaqueIdentity(result.operation_id) ||
    status !== (previous ? 200 : 202) ||
    location !== expected ||
    result.kind !== "disconnect" ||
    result.state !== "succeeded" ||
    result.blocking_codes.length !== 0 ||
    result.tenant_id !== candidate.tenant_id ||
    result.application_project_id !== candidate.application_project_id ||
    result.environment_id !== candidate.environment_id ||
    result.resource_id !== candidate.connection_id ||
    (previous && reservationBytes(previous) !== reservationBytes(result))
  )
    throw new Error("Disconnect operation binding differs");
  return result;
}
