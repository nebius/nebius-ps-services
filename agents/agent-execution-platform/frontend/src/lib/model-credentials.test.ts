import { expect, it } from "vitest";
import {
  checkedModelCredentialLocation,
  checkedModelCredentialOperation,
  currentModelCredentialConnection,
  modelCredentialBase,
  modelCredentialLookupPath,
  modelCredentialOperationPath,
  modelCredentialSubmission,
} from "./model-connections";
import type { ModelConnectionContracts } from "./model-connections";

const connection: ModelConnectionContracts["ModelConnection"] = {
  connection_id: "connection-one",
  tenant_id: "tenant-one",
  owner_scope: "project",
  application_project_id: "project-one",
  revision: 7,
  candidate_digest:
    "b993dd4a8a6e15fa0a299c69a2c4b0520e9318a9fe798289e2fc5d835c05de58",
  settings: {
    name: "Saved model",
    environment_id: "environment-one",
    provider_profile_id: "profile-one",
    provider_metadata: {
      kind: "self_hosted",
      locality: "locality-one",
      budget_owner_ref: "budget-one",
    },
  },
  credential_connection_id: "credential-reference",
  credential_generation: 2,
  active_revision: 4,
  state: "draft",
  blocking_codes: ["provider_not_qualified"],
};
const operation = {
  operation_id: "operation-one",
  tenant_id: connection.tenant_id,
  owner_scope: connection.owner_scope,
  application_project_id: connection.application_project_id,
  connection_id: connection.connection_id,
  revision: 7,
  kind: "credentials",
  state: "accepted",
  blocking_codes: [],
  created_at: "2026-12-04T00:00:00Z",
};

it.each([null, 2])(
  "preserves material and compares the promoted generation %s",
  (generation) => {
    const value = " \tα\n" + String.fromCodePoint(0x1f30d) + " ";
    const record = { ...connection, credential_generation: generation };
    expect(modelCredentialSubmission(record, value)).toEqual({
      expected_revision: 7,
      candidate_digest: connection.candidate_digest,
      expected_credential_generation: generation,
      secret_value: value,
    });
    expect(record.active_revision).toBe(4);
  },
);
it("accepts the full Unicode code point and UTF-8 bound without UTF-16 truncation", () => {
  const value = String.fromCodePoint(0x1f30d).repeat(65536);
  expect(new TextEncoder().encode(value).byteLength).toBe(262144);
  expect(modelCredentialSubmission(connection, value).secret_value).toBe(value);
});
it.each([
  "",
  "x".repeat(65537),
  String.fromCodePoint(0x1f30d).repeat(65537),
  "\ud800",
  "\udfff",
])(
  "rejects malformed or over-bound material without including it in diagnostics %#",
  (value) => {
    expect(() => modelCredentialSubmission(connection, value)).toThrow(
      "Invalid model credential length",
    );
  },
);
it.each([0, 1.5, Number.MAX_SAFE_INTEGER + 1])(
  "rejects unsafe numeric scope %s",
  (revision) => {
    expect(() =>
      modelCredentialSubmission({ ...connection, revision }, "a"),
    ).toThrow();
    expect(() =>
      modelCredentialSubmission(
        { ...connection, credential_generation: revision },
        "a",
      ),
    ).toThrow();
  },
);
it.each([".", "..", "foreign/path", "foreign\\path", "bad\nidentity"])(
  "rejects unsafe path identities %#",
  (id) => {
    expect(() => modelCredentialOperationPath(connection, id)).toThrow();
    expect(() =>
      modelCredentialBase({ ...connection, connection_id: id }),
    ).toThrow();
  },
);
it("uses exact canonical owner paths and original opaque keys", () => {
  expect(modelCredentialLookupPath(connection, "original-key-0001")).toBe(
    "/v1/tenants/tenant-one/projects/project-one/model-connections/connection-one/credentials/operations/original-key-0001",
  );
  expect(
    modelCredentialBase({
      ...connection,
      owner_scope: "tenant",
      application_project_id: null,
    }),
  ).toBe("/v1/tenants/tenant-one/model-connections");
  expect(() =>
    modelCredentialLookupPath(connection, "../invalid-key-0001"),
  ).toThrow();
});
it.each([
  { tenant_id: "other" },
  { application_project_id: "other" },
  { owner_scope: "tenant", application_project_id: null },
  { connection_id: "other" },
  { operation_id: "other" },
  { revision: 8 },
  { kind: "activate" },
  { state: "running" },
  { created_at: "invalid" },
  { secret_value: "unexpected" },
])(
  "rejects wrong, malformed or secret-bearing operation metadata %#",
  (change) => {
    expect(() =>
      checkedModelCredentialOperation(
        { ...operation, ...change },
        connection,
        7,
        "operation-one",
      ),
    ).toThrow();
  },
);
it("checks the original operation revision independently of a newer current draft", () => {
  expect(
    checkedModelCredentialOperation(
      operation,
      { ...connection, revision: 9 },
      7,
    ).revision,
  ).toBe(7);
  expect(
    currentModelCredentialConnection({ ...connection, revision: 9 }, connection)
      .revision,
  ).toBe(9);
  expect(() =>
    currentModelCredentialConnection(
      { ...connection, revision: 6 },
      connection,
    ),
  ).toThrow();
  expect(() =>
    currentModelCredentialConnection(
      { ...connection, connection_id: "other" },
      connection,
    ),
  ).toThrow();
});
it.each([
  null,
  "https://other.invalid/path",
  "//other/path",
  "/v1/tenants/other/model-connections/operations/operation-one",
  "?operation-one",
])("rejects missing or foreign response action metadata %#", (location) => {
  expect(() =>
    checkedModelCredentialLocation(location, connection, "operation-one"),
  ).toThrow();
});
it("requires exact canonical operation Location without suffixes", () => {
  const path = modelCredentialOperationPath(connection, "operation-one");
  checkedModelCredentialLocation(path, connection, "operation-one");
  for (const suffix of ["?q=1", "#fragment", "/reconcile", "/"])
    expect(() =>
      checkedModelCredentialLocation(
        path + suffix,
        connection,
        "operation-one",
      ),
    ).toThrow();
});

it("uses Unicode code points for canonical model identity bounds", () => {
  const identity = String.fromCodePoint(0x1f30d).repeat(300);
  const current = {
    ...connection,
    tenant_id: identity,
    application_project_id: identity,
  };
  expect(modelCredentialBase(current)).toContain(encodeURIComponent(identity));
  expect(modelCredentialOperationPath(current, identity)).toContain(
    encodeURIComponent(identity),
  );
  for (const invalid of [
    String.fromCodePoint(0x1f30d).repeat(513),
    "\ud800",
    "\udfff",
  ])
    expect(() => modelCredentialOperationPath(connection, invalid)).toThrow();
});
