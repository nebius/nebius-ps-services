import { expect, it } from "vitest";
import {
  initialIntegrationIdentityFields,
  integrationEnvironment,
  integrationIdentityDigest,
  integrationIdentityPath,
  integrationIdentitySubmission,
  validateIntegrationIdentity,
  validateIntegrationIdentityCreated,
  validateIntegrationIdentityPage,
  validateIntegrationIdentityRequest,
} from "./integration-identities";
import type {
  IntegrationIdentity,
  IntegrationIdentityRequest,
} from "./integration-identities";

const scope = {
  tenant: "tenant-one",
  project: "project-one",
  environment: "environment-one",
};
function body(): IntegrationIdentityRequest {
  return {
    application_project_id: scope.project,
    environment_id: scope.environment,
    service: "search",
    display_name: "Declared account",
    principal_kind: "provider_account",
    owner_ref: "owner-reference",
    entra_identity_ref: null,
    provider_subject: "provider-subject",
    provider_tenant: "provider-realm",
    approved_resources: ["resource-reference"],
    approved_permissions: ["permission-reference"],
    approval_evidence_ref: "review-reference",
    review_due_at: "2027-02-28T10:20:30Z",
  };
}
function record(request = body()): IntegrationIdentity {
  return {
    ...request,
    identity_id: "identity-one",
    tenant_id: scope.tenant,
    owner_scope: "project",
    generation: 1,
    verification_state: "unverified",
    intent_digest: integrationIdentityDigest(request),
  };
}
it("builds only the closed declarative body without mutating explicit input", () => {
  const request = body();
  const fields = {
    ...request,
    entra_identity_ref: "",
    identity_id: "forged",
    verification_state: "verified",
  };
  const before = structuredClone(fields);
  const result = integrationIdentitySubmission(fields, scope);
  expect(result).toEqual(request);
  result.approved_resources.push("changed");
  expect(fields).toEqual(before);
  expect(initialIntegrationIdentityFields().principal_kind).toBe("");
});
it.each([
  "identity_id",
  "owner_scope",
  "generation",
  "verification_state",
  "intent_digest",
  "credential",
])("rejects caller-controlled %s", (key) => {
  expect(() =>
    validateIntegrationIdentityRequest({ ...body(), [key]: "forged" }, scope),
  ).toThrow();
});
it.each(["entra_user", "entra_application"] as const)(
  "requires an Entra reference for %s",
  (kind) => {
    expect(() =>
      validateIntegrationIdentityRequest(
        { ...body(), principal_kind: kind },
        scope,
      ),
    ).toThrow();
    expect(
      validateIntegrationIdentityRequest(
        {
          ...body(),
          principal_kind: kind,
          entra_identity_ref: "entra-reference",
        },
        scope,
      ).principal_kind,
    ).toBe(kind);
  },
);
it("requires null for provider accounts and allows optional references for other kinds", () => {
  expect(() =>
    validateIntegrationIdentityRequest(
      { ...body(), entra_identity_ref: "entra-reference" },
      scope,
    ),
  ).toThrow();
  for (const principal_kind of [
    "provider_app",
    "provider_bot",
    "provider_service_account",
    "workload",
    "delegated_user",
  ] as const)
    for (const entra_identity_ref of [null, "entra-reference"])
      expect(
        validateIntegrationIdentityRequest(
          { ...body(), principal_kind, entra_identity_ref },
          scope,
        ).entra_identity_ref,
      ).toBe(entra_identity_ref);
});
it.each([
  "2027-02-29T10:20:30Z",
  "2028-02-30T10:20:30Z",
  "0000-01-01T00:00:00Z",
  "2027-01-01T24:00:00Z",
  "2027-01-01T00:00:60Z",
  "2027-01-01T00:00:00",
  "2027-01-01",
  "2027-01-01T00:00:00+24:00",
])("rejects invalid review date %s", (review_due_at) => {
  expect(() =>
    validateIntegrationIdentityRequest({ ...body(), review_due_at }, scope),
  ).toThrow();
});
it.each([
  "2028-02-29T10:20:30.123456Z",
  "2027-02-28t10:20:30z",
  "2027-02-28T10:20:30-07:30",
])("retains valid exact review date %s", (review_due_at) => {
  expect(
    validateIntegrationIdentityRequest({ ...body(), review_due_at }, scope)
      .review_due_at,
  ).toBe(review_due_at);
});
it.each(["\0", "\ud800", "\udfff", "a".repeat(513)])(
  "rejects malformed or overlong intent text",
  (display_name) => {
    expect(() =>
      validateIntegrationIdentityRequest({ ...body(), display_name }, scope),
    ).toThrow();
  },
);
it("validates exact scope, distinct bounded lists and lossless Unicode", () => {
  expect(() =>
    validateIntegrationIdentityRequest(
      { ...body(), environment_id: "other" },
      scope,
    ),
  ).toThrow();
  expect(() =>
    validateIntegrationIdentityRequest(
      { ...body(), application_project_id: "other" },
      scope,
    ),
  ).toThrow();
  for (const approved_resources of [
    ["same", "same"],
    [""],
    Array.from({ length: 101 }, (_, n) => String(n)),
  ])
    expect(() =>
      validateIntegrationIdentityRequest(
        { ...body(), approved_resources },
        scope,
      ),
    ).toThrow();
  const request = {
    ...body(),
    display_name: "Declared 🛰️ e\u0301",
    approved_permissions: [],
  };
  expect(validateIntegrationIdentityRequest(request, scope)).toEqual(request);
  expect(integrationIdentityDigest(request)).not.toBe(
    integrationIdentityDigest({
      ...request,
      display_name: request.display_name.normalize("NFC"),
    }),
  );
});
it("hashes only the exact canonical intent and accepts a matching initial receipt", () => {
  const request = body();
  // Independently computed from UTF-8, sorted JSON keys and compact separators.
  expect(integrationIdentityDigest(request)).toBe(
    "fc28944d18d2d332435cef777b562da85889e480ac21989714997ddcb6190033",
  );
  const reversed = Object.fromEntries(
    Object.entries(request).reverse(),
  ) as IntegrationIdentityRequest;
  expect(integrationIdentityDigest(reversed)).toBe(
    integrationIdentityDigest(request),
  );
  expect(validateIntegrationIdentityCreated(record(), scope, request)).toEqual(
    record(),
  );
  expect(() =>
    validateIntegrationIdentityCreated(record(), scope, {
      ...request,
      approved_permissions: [],
    }),
  ).toThrow();
});
it.each([
  { tenant_id: "other" },
  { application_project_id: "other" },
  { environment_id: "other" },
  { owner_scope: "tenant", application_project_id: null },
  { identity_id: ".." },
  { identity_id: "bad/path" },
  { intent_digest: "0".repeat(64) },
  { generation: 9007199254740992 },
])("rejects untrusted record %j", (change) => {
  expect(() =>
    validateIntegrationIdentity({ ...record(), ...change }, scope),
  ).toThrow();
});
it.each([
  { generation: 2 },
  { verification_state: "verified" },
  { verification_state: "mismatch" },
  { verification_state: "revoked" },
])("rejects a noninitial create response %j", (change) => {
  expect(() =>
    validateIntegrationIdentityCreated(
      { ...record(), ...change },
      scope,
      body(),
    ),
  ).toThrow();
});
it("binds detail identity and environment, pages, snapshots and cursors", () => {
  expect(() => validateIntegrationIdentity(record(), scope, "other")).toThrow();
  const page = {
    items: [record()],
    next_cursor: "next",
    snapshot_id: "snapshot-one",
  };
  expect(validateIntegrationIdentityPage(page, scope, null)).toEqual(page);
  for (const invalid of [
    { ...page, items: [record(), record()] },
    { ...page, items: [] },
    { ...page, items: [record({ ...body(), environment_id: "other" })] },
  ])
    expect(() =>
      validateIntegrationIdentityPage(invalid, scope, null),
    ).toThrow();
  expect(() =>
    validateIntegrationIdentityPage(page, scope, "next", "snapshot-one"),
  ).toThrow();
  expect(() =>
    validateIntegrationIdentityPage(page, scope, "previous", "snapshot-other"),
  ).toThrow();
  expect(
    validateIntegrationIdentityPage(
      { ...page, next_cursor: null },
      scope,
      "previous",
      "snapshot-one",
    ).snapshot_id,
  ).toBe("snapshot-one");
});
it("uses the project-owned tenant route with encoded identities and explicit environments", () => {
  expect(integrationIdentityPath(scope, "identity #one")).toBe(
    "/v1/tenants/tenant-one/agent-administration/integration-identities/identity%20%23one",
  );
  expect(() =>
    integrationIdentityPath({ ...scope, tenant: "../tenant" }),
  ).toThrow();
  expect(integrationEnvironment("environment/one")).toBe(true);
  expect(integrationEnvironment("")).toBe(false);
  expect(integrationEnvironment("\ud800")).toBe(false);
});
