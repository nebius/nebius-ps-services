import { expect, it } from "vitest";
import {
  connectionListPath,
  disconnectedReservation,
  connectionDisconnectCommand,
  validateConnectionDisconnectOperation,
  connectionPath,
  connectionSubmission,
  emptyReservationFields,
  validateConnectionCreate,
  validateConnectionIdentityPage,
  validateReservation,
  validateReservationPage,
  validateReservationSaved,
} from "./credential-connections";
import type {
  ConnectionCreate,
  Reservation,
  ReservationFields,
} from "./credential-connections";
const scope = {
  tenant: "tenant-one",
  project: "project-one",
  environment: "environment-one",
};
function fields(): ReservationFields {
  return {
    ...emptyReservationFields(),
    target: "git",
    definition: "definition",
    integration: "integration",
    authentication: "authentication",
    destination: "destination",
  };
}
function body(): ConnectionCreate {
  return connectionSubmission(fields(), scope);
}
function record(): Reservation {
  return {
    ...body(),
    connection_id: "connection-one",
    tenant_id: scope.tenant,
    owner_scope: "project",
    approved_configuration_digest: null,
    generation: 1,
    authorization_generation: 1,
    credential_generation: null,
    credential_ref: null,
    state: "reserved",
    granted_scopes: [],
    verified_subject: null,
    verified_provider_tenant: null,
    expires_at: null,
    last_verified_at: null,
    refresh_supported: false,
    upstream_revocation: "not_requested",
    blocking_codes: ["configuration_review_required"],
    workload_identity_binding_id: null,
  };
}
function smtp(auth = "smtp_expiring_token"): ReservationFields {
  return {
    ...fields(),
    target: "smtp",
    auth,
    identity: "identity-one",
    smtpProfile: "smtp-one",
    smtpRevision: "1",
    host: "smtp.example.invalid",
    port: "587",
    trust: "trust-one",
    smtpDestination: "destination-one",
    username: "service",
    mechanism: "XOAUTH2",
    namespace: "namespace-one",
    secretName: "example-secret",
    secretKey: "token",
    consumer: "smtp-consumer",
    expiresAt: "2030-02-28T12:30:00Z",
    oauthConnection: "oauth-reference",
    headerFrom: "sender@example.invalid",
    displayName: "Sender",
    envelopeFrom: "sender@example.invalid",
    replyTo: "",
    recipientPolicy: "recipients-one",
    maxBytes: "1000",
    maxRecipients: "2",
    maxRate: "5",
    connectionTimeout: "5",
    phaseTimeout: "10",
    attemptTimeout: "30",
    evidence: "evidence-one\nevidence-two",
  };
}
it.each(["mcp", "git", "provider_api", "oci_registry", "helm_repository"])(
  "builds closed inert %s metadata with anonymous identity",
  (target) => {
    const input = { ...fields(), target, identity: "discarded-for-anonymous" };
    const result = connectionSubmission(input, scope);
    expect(result).toEqual({
      environment_id: scope.environment,
      application_project_id: scope.project,
      target: { kind: target, definition_id: "definition" },
      integration_profile_id: "integration",
      authentication_profile_id: "authentication",
      auth_profile: "none",
      identity_id: null,
      destination_binding_id: "destination",
      smtp_profile: null,
    });
    expect(Object.isFrozen(result)).toBe(true);
    expect(Object.isFrozen(result.target)).toBe(true);
    input.definition = "changed";
    expect(result.target.definition_id).toBe("definition");
  },
);
it.each([
  "service_api_key",
  "service_oauth",
  "delegated_oauth",
  "github_app",
  "workload_identity",
  "ssh_key",
])("authenticated %s requires explicit identity", (auth) => {
  expect(
    connectionSubmission({ ...fields(), auth, identity: "identity-one" }, scope)
      .identity_id,
  ).toBe("identity-one");
  expect(() => connectionSubmission({ ...fields(), auth }, scope)).toThrow();
});
it.each(["model_provider", "unknown", ""])(
  "rejects unsupported target %s",
  (target) =>
    expect(() =>
      connectionSubmission({ ...fields(), target }, scope),
    ).toThrow(),
);
it.each(["\u0000", "\ud800", "\udfff"])("rejects invalid text %j", (suffix) =>
  expect(() =>
    connectionSubmission({ ...fields(), definition: `ref${suffix}` }, scope),
  ).toThrow(),
);
it("rejects unknown properties without mutating input", () => {
  const input = { ...body(), unexpected: "not-accepted" };
  const before = structuredClone(input);
  expect(() => validateConnectionCreate(input, scope)).toThrow();
  expect(input).toEqual(before);
});
it.each(["application_project_id", "environment_id"])(
  "rejects wrong request %s",
  (key) =>
    expect(() =>
      validateConnectionCreate({ ...body(), [key]: "another" }, scope),
    ).toThrow(),
);
it("requires Git for SSH and SMTP modes for SMTP", () => {
  expect(() =>
    connectionSubmission(
      { ...fields(), target: "mcp", auth: "ssh_key", identity: "one" },
      scope,
    ),
  ).toThrow();
  expect(() =>
    connectionSubmission({ ...smtp(), auth: "none" }, scope),
  ).toThrow();
  expect(() =>
    connectionSubmission(
      { ...fields(), auth: "smtp_password", identity: "one" },
      scope,
    ),
  ).toThrow();
});
it.each([
  "smtp_password",
  "smtp_app_password",
  "smtp_expiring_token",
  "service_oauth",
  "delegated_oauth",
])("builds typed %s SMTP references", (auth) => {
  const input = smtp(auth);
  if (auth === "smtp_password" || auth === "smtp_app_password")
    input.mechanism = "PLAIN";
  const result = connectionSubmission(input, scope);
  expect(result.smtp_profile?.port).toBe(587);
  expect(result.smtp_profile?.tls_mode).toBe("starttls_required");
  expect(result.smtp_profile?.minimum_tls).toBe("1.2");
  expect(result.smtp_profile?.reply_to).toBeNull();
  expect(result.smtp_profile?.authentication.kind).toBe(
    (
      {
        smtp_password: "password",
        smtp_app_password: "app_password",
        smtp_expiring_token: "expiring_token",
        service_oauth: "oauth",
        delegated_oauth: "oauth",
      } as Record<string, string>
    )[auth],
  );
});
it("465 selects implicit TLS with references only", () => {
  const result = connectionSubmission(
    { ...smtp(), port: "465" },
    scope,
  ).smtp_profile!;
  expect(result.tls_mode).toBe("implicit_tls");
  expect(result.authentication).toEqual({
    kind: "expiring_token",
    username: "service",
    mechanism: "XOAUTH2",
    secret_ref: {
      namespace_ref: "namespace-one",
      secret_name: "example-secret",
      key: "token",
      consumer_id: "smtp-consumer",
    },
    expires_at: "2030-02-28T12:30:00Z",
  });
});
it.each(["0", "01", "1.0", "1e2", " 2", "2\n", "9007199254740992"])(
  "rejects noncanonical SMTP integer %j",
  (maxBytes) =>
    expect(() =>
      connectionSubmission({ ...smtp(), maxBytes }, scope),
    ).toThrow(),
);
it.each([
  "2030-02-29T12:30:00Z",
  "2000-02-30T00:00:00Z",
  "0000-01-01T00:00:00Z",
  "2030-01-01T24:00:00Z",
  "2030-01-01T23:59:60Z",
  "2030-01-01",
  "2030-01-01T00:00:00+24:00",
  "2030-01-01T00:00:00Z\n",
])("rejects invalid SMTP expiry %j", (expiresAt) =>
  expect(() => connectionSubmission({ ...smtp(), expiresAt }, scope)).toThrow(),
);
it("accepts leap calendar and lowercase RFC3339 separator", () =>
  expect(
    connectionSubmission(
      { ...smtp(), expiresAt: "2032-02-29t23:59:59.9z" },
      scope,
    ).smtp_profile,
  ).not.toBeNull());
it.each([
  "port",
  "mechanism",
  "displayName",
  "host",
  "maxRecipients",
  "maxRate",
  "attemptTimeout",
])("rejects invalid SMTP %s", (key) => {
  const invalid = {
    port: "25",
    mechanism: "LOGIN",
    displayName: "Sender\n",
    host: "https://smtp.example.invalid",
    maxRecipients: "101",
    maxRate: "1001",
    attemptTimeout: "601",
  };
  expect(() =>
    connectionSubmission(
      { ...smtp(), [key]: invalid[key as keyof typeof invalid] },
      scope,
    ),
  ).toThrow();
});
it("rejects nested OAuth mismatch", () => {
  const input = structuredClone(
    connectionSubmission(smtp("service_oauth"), scope),
  );
  input.auth_profile = "smtp_password";
  expect(() => validateConnectionCreate(input, scope)).toThrow();
});
it("encodes scoped paths and query delimiters exactly once", () => {
  const s = { tenant: "租户 #", project: "project &", environment: "env?" };
  expect(connectionPath(s, "record#")).toBe(
    "/v1/tenants/%E7%A7%9F%E6%88%B7%20%23/agent-administration/connections/record%23",
  );
  const url = new URL(
    connectionListPath(s, "cursor?&"),
    "https://example.invalid",
  );
  expect([...url.searchParams]).toEqual([
    ["application_project_id", "project &"],
    ["environment_id", "env?"],
    ["limit", "50"],
    ["cursor", "cursor?&"],
  ]);
  expect(connectionPath(s, undefined, true)).toContain(
    "/integration-identities",
  );
});
it.each(["..", ".", "a/b", "a\\b", "a\n", "\ud800"])(
  "refuses unsafe path identity %j",
  (id) => expect(() => connectionPath(scope, id)).toThrow(),
);
it("confirms exact201 without Location", () =>
  expect(validateReservationSaved(record(), 201, scope, body())).toEqual(
    record(),
  ));
it.each([200, 202, 204])("rejects matching body at status %s", (status) =>
  expect(() =>
    validateReservationSaved(record(), status, scope, body()),
  ).toThrow(),
);
it.each([
  "tenant_id",
  "application_project_id",
  "environment_id",
  "owner_scope",
  "state",
  "blocking_codes",
  "generation",
  "authorization_generation",
  "expires_at",
  "workload_identity_binding_id",
  "refresh_supported",
  "upstream_revocation",
  "approved_configuration_digest",
  "credential_ref",
  "credential_generation",
  "verified_subject",
  "verified_provider_tenant",
  "last_verified_at",
  "granted_scopes",
])("rejects false %s authority/scope", (key) => {
  const replacements: Record<string, unknown> = {
    tenant_id: "other",
    application_project_id: "other",
    environment_id: "other",
    owner_scope: "tenant",
    state: "active",
    blocking_codes: [],
    generation: 2,
    authorization_generation: 2,
    expires_at: "2030-01-01T00:00:00Z",
    workload_identity_binding_id: "binding",
    refresh_supported: true,
    upstream_revocation: "confirmed",
    approved_configuration_digest: "a".repeat(64),
    credential_ref: {},
    credential_generation: 1,
    verified_subject: "subject",
    verified_provider_tenant: "provider",
    last_verified_at: "2030-01-01T00:00:00Z",
    granted_scopes: ["scope"],
  };
  expect(() =>
    validateReservation({ ...record(), [key]: replacements[key] }, scope),
  ).toThrow();
});
it("rejects changed receipt metadata and detail ID", () => {
  expect(() =>
    validateReservationSaved(
      { ...record(), destination_binding_id: "other" },
      201,
      scope,
      body(),
    ),
  ).toThrow();
  expect(() => validateReservation(record(), scope, "other")).toThrow();
});
it("rejects duplicate, looping, excessive and foreign pages", () => {
  const page = {
    items: [record()],
    next_cursor: null,
    snapshot_id: "snapshot",
  };
  expect(validateReservationPage(page, scope, null)).toEqual(page);
  for (const invalid of [
    { ...page, items: [record(), record()] },
    { ...page, next_cursor: "cursor" },
    { ...page, extra: true },
    { ...page, items: [{ ...record(), environment_id: "other" }] },
    {
      ...page,
      items: Array.from({ length: 51 }, (_, index) => ({
        ...record(),
        connection_id: `id-${index}`,
      })),
    },
  ])
    expect(() => validateReservationPage(invalid, scope, "cursor")).toThrow();
});
it("picker accepts unverified intent only in exact scope", () => {
  const identity = {
    identity_id: "identity-one",
    tenant_id: scope.tenant,
    environment_id: scope.environment,
    application_project_id: scope.project,
    owner_scope: "project",
    service: "service",
    display_name: "Intent",
    principal_kind: "provider_account",
    owner_ref: "owner",
    entra_identity_ref: null,
    provider_subject: "subject",
    provider_tenant: "realm",
    approved_resources: [],
    approved_permissions: [],
    approval_evidence_ref: "evidence",
    review_due_at: "2030-01-01T00:00:00Z",
    generation: 1,
    verification_state: "unverified",
    intent_digest: "a".repeat(64),
  };
  const page = {
    items: [identity],
    next_cursor: null,
    snapshot_id: "snapshot",
  };
  expect(validateConnectionIdentityPage(page, scope, null)).toEqual(page);
  for (const key of [
    "tenant_id",
    "application_project_id",
    "environment_id",
    "owner_scope",
  ])
    expect(() =>
      validateConnectionIdentityPage(
        { ...page, items: [{ ...identity, [key]: "other" }] },
        scope,
        null,
      ),
    ).toThrow();
  expect(() =>
    validateConnectionIdentityPage(
      { ...page, items: [identity, identity] },
      scope,
      null,
    ),
  ).toThrow();
});

it("keeps disconnected current metadata distinct from the original create receipt", () => {
  const disconnected = disconnectedReservation(record());
  expect(validateReservationSaved(record(), 201, scope, body())).toEqual(
    record(),
  );
  expect(validateReservation(disconnected, scope)).toEqual(disconnected);
  expect(() =>
    validateReservationSaved(disconnected, 201, scope, body()),
  ).toThrow();
  expect(connectionDisconnectCommand(record())).toEqual({
    expected_generation: 1,
    expected_authorization_generation: 1,
  });
  expect(() => connectionDisconnectCommand(disconnected)).toThrow();
});
it.each([
  { authorization_generation: 1 },
  { generation: 2 },
  { credential_generation: 1 },
  { credential_ref: "credential" },
  { approved_configuration_digest: "a".repeat(64) },
  { verified_subject: "subject" },
  { workload_identity_binding_id: "binding" },
  { granted_scopes: ["read"] },
  { refresh_supported: true },
  { upstream_revocation: "succeeded" },
  { blocking_codes: [] },
])("rejects non-inert disconnected metadata %j", (change) => {
  expect(() =>
    validateReservation(
      { ...disconnectedReservation(record()), ...change },
      scope,
    ),
  ).toThrow();
});
const disconnectOperation = () => ({
  operation_id: "operation'one",
  tenant_id: scope.tenant,
  application_project_id: scope.project,
  environment_id: scope.environment,
  resource_id: record().connection_id,
  kind: "disconnect",
  state: "succeeded",
  blocking_codes: [],
  created_at: "2026-01-01T00:00:00Z",
});
const operationPath =
  "/v1/tenants/tenant-one/agent-administration/administration-operations/operation%27one";
it("binds the operation to canonical quoted Location and immutable status content", () => {
  const operation = validateConnectionDisconnectOperation(
    disconnectOperation(),
    202,
    operationPath,
    record(),
  );
  expect(
    validateConnectionDisconnectOperation(
      operation,
      200,
      operationPath,
      record(),
      operation,
    ),
  ).toEqual(operation);
  expect(() =>
    validateConnectionDisconnectOperation(
      { ...operation, created_at: "2026-02-01T00:00:00Z" },
      200,
      operationPath,
      record(),
      operation,
    ),
  ).toThrow();
  expect(() =>
    validateConnectionDisconnectOperation(
      operation,
      202,
      operationPath.replaceAll("%27", "'"),
      record(),
    ),
  ).toThrow();
  expect(connectionPath(scope, "connection'one")).toContain("connection%27one");
});
it.each([
  { tenant_id: "another" },
  { application_project_id: "another" },
  { environment_id: "another" },
  { resource_id: "another" },
  { kind: "disable" },
  { state: "pending" },
  { blocking_codes: ["unverified"] },
  { expected_generation: 1 },
])("rejects a mismatched or open disconnect operation %j", (change) => {
  expect(() =>
    validateConnectionDisconnectOperation(
      { ...disconnectOperation(), ...change },
      202,
      operationPath,
      record(),
    ),
  ).toThrow();
});
