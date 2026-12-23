// @vitest-environment node
import { expect, it } from "vitest";
import {
  nativeProfileConfiguration,
  nativeProfileDigest,
  nativeProfileFields,
  nativeProfilePath,
  nativeProfileSubmission,
  nativeTargets,
  nativeOperations,
  validateNativeProfile,
  validateNativeProfilePage,
  validateNativeProfileSaved,
} from "./native-profiles";
import {
  nativeBase,
  nativeConfiguration,
  nativeRecord,
  nativeScope,
} from "../test/native-profile-fixtures";

it("matches independent RFC 8785 SHA-256 vectors, including exact Unicode", () => {
  const configuration = nativeConfiguration();
  expect(nativeProfileDigest(configuration)).toBe(
    "cd83d1829ec1bf02e303efb27cb97a0048c31eb499edaeb36d3f0fefac383a88",
  );
  expect(
    nativeProfileDigest({
      ...configuration,
      resource_allowlist: ["line\nbreak", "café", "cafe\u0301", "🧪", "\u2028"],
    }),
  ).toBe("1dca8ae995f572c220a739a9be492c5e58cf954b78703f538a38922fa4e0096f");
});

it.each([
  "",
  ".",
  "..",
  "a/b",
  "a\\b",
  "a\n",
  "a\0",
  "a\u007f",
  "\ud800",
  "x".repeat(513),
])("rejects unsafe route identity %j", (identity) => {
  expect(() => nativeProfilePath(nativeScope, identity)).toThrow();
  expect(() =>
    nativeProfilePath({ ...nativeScope, project: identity }),
  ).toThrow();
});
it("encodes valid identities once and counts astral scalars", () => {
  expect(nativeProfilePath(nativeScope, "profile %?🧪")).toBe(
    `${nativeBase}/profile%20%25%3F%F0%9F%A7%AA`,
  );
  expect(nativeProfilePath(nativeScope, "🧪".repeat(512))).toContain(
    "%F0%9F%A7%AA",
  );
  expect(() => nativeProfilePath(nativeScope, "🧪".repeat(513))).toThrow();
});
it("starts fields blank with empty lists and creates only a null connection", () => {
  const blank = nativeProfileFields();
  expect(
    Object.values(blank).every(
      (value) => value === "" || (Array.isArray(value) && value.length === 0),
    ),
  ).toBe(true);
  expect(() => nativeProfileSubmission(blank)).toThrow();
  const fields = nativeProfileFields(nativeRecord());
  expect(nativeProfileSubmission(fields)).toEqual(nativeConfiguration());
  expect(() =>
    nativeProfileSubmission({ ...fields, connection: "reserved" }),
  ).toThrow();
});
it.each(nativeTargets)("accepts explicit %s target with HTTPS", (kind) => {
  const fields = { ...nativeProfileFields(nativeRecord()), targetKind: kind };
  expect(nativeProfileSubmission(fields)).toMatchObject({
    target: { kind },
    transport: "https",
  });
});
it.each(nativeOperations)(
  "accepts declared operation %s without granting it",
  (operation) => {
    expect(
      nativeProfileSubmission({
        ...nativeProfileFields(nativeRecord()),
        operations: [operation],
      }),
    ).toMatchObject({ operations: [operation] });
  },
);
it.each(["mcp", "model_provider", "smtp", "", "Git"])(
  "rejects unsupported target %s",
  (kind) => {
    expect(() =>
      nativeProfileSubmission({
        ...nativeProfileFields(nativeRecord()),
        targetKind: kind,
      }),
    ).toThrow();
  },
);
it("requires Git and host fingerprints for SSH", () => {
  const fields = { ...nativeProfileFields(nativeRecord()), transport: "ssh" };
  expect(() => nativeProfileSubmission(fields)).toThrow();
  expect(
    nativeProfileSubmission({ ...fields, hostKeys: ["fingerprint-explicit"] }),
  ).toMatchObject({ transport: "ssh" });
  expect(() =>
    nativeProfileSubmission({
      ...fields,
      hostKeys: ["fingerprint-explicit"],
      targetKind: "provider_api",
    }),
  ).toThrow();
});
it.each([
  "",
  " ",
  "0",
  "1.5",
  "1.0",
  "1\n",
  "1e2",
  "01",
  "-1",
  "+1",
  "NaN",
  "Infinity",
  "9007199254740992",
])("rejects noncanonical integer %j", (value) => {
  for (const field of ["concurrency", "deadline"] as const)
    expect(() =>
      nativeProfileSubmission({
        ...nativeProfileFields(nativeRecord()),
        [field]: value,
      }),
    ).toThrow();
});
it("enforces both exact integer ceilings", () => {
  const fields = nativeProfileFields(nativeRecord());
  expect(
    nativeProfileSubmission({
      ...fields,
      concurrency: "1000",
      deadline: "3600",
    }),
  ).toMatchObject({ max_concurrency: 1000, deadline_seconds: 3600 });
  expect(() =>
    nativeProfileSubmission({ ...fields, concurrency: "1001" }),
  ).toThrow();
  expect(() =>
    nativeProfileSubmission({ ...fields, deadline: "3601" }),
  ).toThrow();
});
it.each(["origins", "hostKeys", "authenticationOrigins", "resources"] as const)(
  "preserves exact %s values and rejects duplicate/empty/overlong arrays",
  (field) => {
    const fields = nativeProfileFields(nativeRecord());
    for (const values of [
      ["duplicate", "duplicate"],
      [""],
      Array.from({ length: 101 }, (_, n) => `r${n}`),
    ])
      expect(() =>
        nativeProfileSubmission({ ...fields, [field]: values }),
      ).toThrow();
    expect(() =>
      nativeProfileSubmission({
        ...fields,
        [field]: Array.from({ length: 100 }, (_, n) => `r${n}`),
      }),
    ).not.toThrow();
  },
);
it.each(["origins", "resources"] as const)(
  "requires a nonempty %s array",
  (field) => {
    expect(() =>
      nativeProfileSubmission({
        ...nativeProfileFields(nativeRecord()),
        [field]: [],
      }),
    ).toThrow();
  },
);
it.each([
  "environment",
  "targetDefinition",
  "authentication",
  "destination",
  "trustBundle",
] as const)("validates exact reference %s without trimming", (field) => {
  const fields = nativeProfileFields(nativeRecord());
  for (const value of ["", "x".repeat(513), "a\0", "\ud800"])
    expect(() =>
      nativeProfileSubmission({ ...fields, [field]: value }),
    ).toThrow();
  expect(() =>
    nativeProfileSubmission({ ...fields, [field]: "🧪".repeat(512) }),
  ).not.toThrow();
});
it("preserves complete configuration, nullable references, Unicode and array order on revision", () => {
  const configuration = nativeConfiguration();
  configuration.endpoint_policy.approved_origin_ids = [" second ", "first"];
  configuration.endpoint_policy.authentication_origin_ids = ["origin-auth"];
  configuration.endpoint_policy.private_route_binding_id = " private-route ";
  configuration.resource_allowlist = ["line\nbreak", "caf\u00e9", "cafe\u0301"];
  const record = nativeRecord(3, configuration);
  const fields = nativeProfileFields(record);
  const before = structuredClone(record);
  const body = nativeProfileSubmission(
    { ...fields, connection: "reserved-connection" },
    record,
  );
  expect(body).toEqual({
    expected_revision: 3,
    configuration: { ...configuration, connection_id: "reserved-connection" },
  });
  fields.origins[0] = "edited later";
  expect(body).toMatchObject({
    configuration: {
      endpoint_policy: { approved_origin_ids: [" second ", "first"] },
    },
  });
  expect(Object.isFrozen(body)).toBe(true);
  expect(record).toEqual(before);
  expect(() =>
    nativeProfileSubmission({ ...fields, environment: "other" }, record),
  ).toThrow();
});
it.each([0, -1, 1.5, Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER + 1])(
  "rejects invalid or exhausted revision %s",
  (revision) => {
    const record = nativeRecord(revision);
    expect(() =>
      nativeProfileSubmission(nativeProfileFields(record), record),
    ).toThrow();
  },
);
it.each([
  { tenant_id: "foreign" },
  { application_project_id: "foreign" },
  { profile_id: "../bad" },
  { revision: 1.5 },
  { revision: Number.MAX_SAFE_INTEGER + 1 },
  { state: "active" },
  { qualification_evidence_ref: "invented" },
  { configuration_review_evidence_ref: "invented" },
  { configuration_digest: "0".repeat(64) },
  { extra: true },
])("rejects malformed current projection %j", (change) => {
  expect(() =>
    validateNativeProfile(
      { ...nativeRecord(), ...change },
      nativeScope,
      "profile-one",
    ),
  ).toThrow();
});
it.each([
  "credentials_in_urls",
  "unapproved_redirects",
  "metadata_access",
] as const)("never permits security flag %s", (flag) => {
  const record = nativeRecord();
  const bad = {
    ...record,
    endpoint_policy: { ...record.endpoint_policy, [flag]: true },
  };
  expect(() => validateNativeProfile(bad, nativeScope)).toThrow();
});
it("validates exact receipt status, full configuration, identity and draft-only fields", () => {
  const create = nativeConfiguration();
  const saved = nativeRecord();
  expect(validateNativeProfileSaved(saved, 201, nativeScope, create)).toEqual(
    saved,
  );
  for (const status of [200, 202, 204])
    expect(() =>
      validateNativeProfileSaved(saved, status, nativeScope, create),
    ).toThrow();
  const previous = nativeRecord(1);
  const revision = nativeProfileSubmission(
    nativeProfileFields(previous),
    previous,
  );
  expect(
    validateNativeProfileSaved(
      nativeRecord(2),
      200,
      nativeScope,
      revision,
      "profile-one",
    ),
  ).toEqual(nativeRecord(2));
  expect(() =>
    validateNativeProfileSaved(
      nativeRecord(2),
      201,
      nativeScope,
      revision,
      "profile-one",
    ),
  ).toThrow();
  expect(() =>
    validateNativeProfileSaved(
      nativeRecord(3),
      200,
      nativeScope,
      revision,
      "profile-one",
    ),
  ).toThrow();
  expect(() =>
    validateNativeProfileSaved(saved, 201, nativeScope, create, "profile-one"),
  ).toThrow();
  expect(() =>
    validateNativeProfileSaved(
      nativeRecord(1, { ...create, deadline_seconds: 31 }),
      201,
      nativeScope,
      create,
    ),
  ).toThrow();
});
it("keeps canonical digest insensitive to object order but sensitive to every configuration field", () => {
  const configuration = nativeConfiguration();
  expect(
    nativeProfileDigest(
      Object.fromEntries(
        Object.entries(configuration).reverse(),
      ) as typeof configuration,
    ),
  ).toBe(nativeProfileDigest(configuration));
  expect(nativeProfileConfiguration(nativeRecord())).toEqual(configuration);
  expect(
    nativeProfileDigest({ ...configuration, environment_id: "other" }),
  ).not.toBe(nativeProfileDigest(configuration));
  expect(
    nativeProfileDigest({ ...configuration, resource_allowlist: ["b", "a"] }),
  ).not.toBe(
    nativeProfileDigest({ ...configuration, resource_allowlist: ["a", "b"] }),
  );
});
it("rejects repeated/foreign/oversized/empty cursor pages", () => {
  const one = nativeRecord();
  for (const page of [
    { items: [one, one], next_cursor: null },
    { items: [{ ...one, tenant_id: "foreign" }], next_cursor: null },
    {
      items: Array.from({ length: 51 }, (_, n) => ({
        ...one,
        profile_id: `p${n}`,
      })),
      next_cursor: null,
    },
    { items: [], next_cursor: "next" },
    { items: [one], next_cursor: "same" },
  ])
    expect(() =>
      validateNativeProfilePage(page, nativeScope, "same"),
    ).toThrow();
  expect(
    validateNativeProfilePage(
      { items: [one], next_cursor: "next" },
      nativeScope,
      null,
    ),
  ).toEqual({ items: [one], next_cursor: "next" });
});

it("reads disabled projections but refuses revising them or treating them as save receipts", () => {
  const candidate = { ...nativeRecord(), state: "disabled" as const };
  expect(validateNativeProfile(candidate, nativeScope)).toEqual(candidate);
  expect(() =>
    nativeProfileSubmission(nativeProfileFields(candidate), candidate),
  ).toThrow();
  expect(() =>
    validateNativeProfileSaved(
      candidate,
      201,
      nativeScope,
      nativeProfileSubmission(nativeProfileFields(nativeRecord())),
    ),
  ).toThrow();
});
