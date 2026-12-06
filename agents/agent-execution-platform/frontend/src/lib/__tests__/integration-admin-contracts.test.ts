// @vitest-environment node
/** Wire contracts only; reservation and identity authority remain server-owned. */
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import type { components } from "../generated/api";
import schema from "../generated/runtime.schema.json";

const roots = [
  "IntegrationIdentityRequest",
  "IntegrationIdentity",
  "IntegrationIdentityPage",
  "ConnectionCreate",
  "CredentialConnection",
  "CredentialConnectionPage",
] as const;
type Contracts = Pick<components["schemas"], (typeof roots)[number]>;
const request = {
  application_project_id: "project-example",
  environment_id: "dev",
  service: "atlassian",
  display_name: "service-principal-placeholder",
  principal_kind: "entra_user",
  owner_ref: "owner-fixture",
  entra_identity_ref: "entra-fixture-id",
  provider_subject: "service-subject",
  provider_tenant: "site-fixture",
  approved_resources: ["project-fixture", "space-fixture"],
  approved_permissions: ["read", "search", "write"],
  approval_evidence_ref: "approval-fixture",
  review_due_at: "2027-01-01T00:00:00Z",
} satisfies Contracts["IntegrationIdentityRequest"];
const identity = {
  ...request,
  identity_id: "identity-atlassian-dev",
  tenant_id: "tenant",
  generation: 1,
  verification_state: "unverified",
  intent_digest: "a".repeat(64),
  owner_scope: "project",
} satisfies Contracts["IntegrationIdentity"];
const reservation = {
  application_project_id: "project-example",
  environment_id: "dev",
  integration_profile_id: "docs",
  identity_id: "identity-atlassian-dev",
  authentication_profile_id: "tavily-key",
  auth_profile: "service_api_key",
  destination_binding_id: "docs-destination",
  target: { kind: "mcp", definition_id: "tavily" },
  smtp_profile: null,
} satisfies Contracts["ConnectionCreate"];
const connection = {
  ...reservation,
  connection_id: "connection-tavily",
  tenant_id: "tenant",
  owner_scope: "project",
  approved_configuration_digest: null,
  generation: 1,
  authorization_generation: 1,
  credential_generation: null,
  credential_ref: null,
  workload_identity_binding_id: null,
  state: "reserved",
  granted_scopes: [],
  verified_subject: null,
  verified_provider_tenant: null,
  expires_at: null,
  last_verified_at: null,
  refresh_supported: false,
  upstream_revocation: "not_requested",
  blocking_codes: ["configuration_review_required"],
} satisfies Contracts["CredentialConnection"];
const fixtures = {
  IntegrationIdentityRequest: request,
  IntegrationIdentity: identity,
  IntegrationIdentityPage: {
    items: [identity],
    next_cursor: null,
    snapshot_id: "snapshot",
  },
  ConnectionCreate: reservation,
  CredentialConnection: connection,
  CredentialConnectionPage: {
    items: [connection],
    next_cursor: null,
    snapshot_id: "snapshot",
  },
} satisfies Contracts;
const canonical = JSON.parse(
  readFileSync(
    new URL(
      "../../../../docs/contracts/schemas/domain.schema.json",
      import.meta.url,
    ),
    "utf8",
  ),
);
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validator = (name: string) =>
  ajv.compile({ ...schema, $ref: `#/$defs/${name}` });

it.each(roots)(
  "declares each integration administration runtime root: %s",
  (name) => {
    expect(Object.hasOwn(schema.$defs, name)).toBe(true);
  },
);
it.each(roots)("matches canonical closed %s without input mutation", (name) => {
  expect(Reflect.get(schema.$defs, name)).toStrictEqual(canonical.$defs[name]);
  const validate = validator(name);
  const value = structuredClone(fixtures[name]);
  expect(validate(value), JSON.stringify(validate.errors)).toBe(true);
  expect(value).toStrictEqual(fixtures[name]);
  expect(validate({ ...value, unexpected: true })).toBe(false);
  const missing = { ...value };
  Reflect.deleteProperty(missing, Object.keys(value)[0]!);
  expect(validate(missing)).toBe(false);
});
const examples: {
  name: string;
  definition: string;
  value: unknown;
  expected_valid: boolean;
}[] = JSON.parse(
  readFileSync(
    new URL("../../../../docs/contracts/fixtures/domain.json", import.meta.url),
    "utf8",
  ),
).fixtures;
it.each(
  examples.filter(
    (row) =>
      row.definition === "IntegrationIdentity" ||
      row.definition === "CredentialConnection",
  ),
)(
  "preserves canonical fixture $name",
  ({ definition, value, expected_valid }) => {
    expect(validator(definition)(value)).toBe(expected_valid);
  },
);
it.each([0, -1, 1.5, "1", true, null])(
  "rejects invalid identity generation %s",
  (generation) => {
    expect(validator("IntegrationIdentity")({ ...identity, generation })).toBe(
      false,
    );
  },
);
it.each(["intent_digest", "identity_id", "generation", "verification_state"])(
  "rejects caller-assigned identity field %s",
  (field) => {
    expect(
      validator("IntegrationIdentityRequest")({
        ...request,
        [field]: Reflect.get(identity, field),
      }),
    ).toBe(false);
  },
);
it.each([
  "credential_ref",
  "approved_configuration_digest",
  "state",
  "generation",
])("rejects caller-assigned connection authority %s", (field) => {
  expect(
    validator("ConnectionCreate")({
      ...reservation,
      [field]: Reflect.get(connection, field),
    }),
  ).toBe(false);
});
it("preserves anonymous null identity and rejects an identity on anonymous connection", () => {
  const anonymous = { ...connection, auth_profile: "none", identity_id: null };
  expect(validator("CredentialConnection")(anonymous)).toBe(true);
  expect(
    validator("CredentialConnection")({
      ...anonymous,
      identity_id: identity.identity_id,
    }),
  ).toBe(false);
});
it("rejects reserved credential authority without promoting unverified identity intent", () => {
  expect(
    validator("CredentialConnection")({
      ...connection,
      credential_generation: 1,
    }),
  ).toBe(false);
  expect(
    validator("IntegrationIdentity")({ ...identity, intent_digest: "invalid" }),
  ).toBe(false);
});
it.each(["IntegrationIdentityPage", "CredentialConnectionPage"] as const)(
  "bounds %s and preserves opaque pagination",
  (name) => {
    const page = fixtures[name];
    expect(validator(name)({ ...page, next_cursor: "opaque-cursor" })).toBe(
      true,
    );
    expect(validator(name)({ ...page, next_cursor: "x".repeat(513) })).toBe(
      false,
    );
    expect(
      validator(name)({
        ...page,
        items: Array.from({ length: 101 }, () => page.items[0]),
      }),
    ).toBe(false);
  },
);
