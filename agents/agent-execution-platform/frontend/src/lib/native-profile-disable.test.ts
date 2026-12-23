import { expect, it } from "vitest";
import { nativeRecord } from "../test/native-profile-fixtures";
import {
  nativeProfileDisableCommand,
  nativeProfilePath,
  validateNativeProfileDisableOperation,
} from "./native-profiles";
const candidate = nativeRecord();
const operation = {
  operation_id: "operation",
  tenant_id: candidate.tenant_id,
  application_project_id: candidate.application_project_id,
  environment_id: candidate.environment_id,
  resource_id: candidate.profile_id,
  kind: "disable_native_resource",
  native_resource_kind: "native_integration_profile",
  expected_revision: candidate.revision,
  state: "succeeded",
  blocking_codes: [],
  created_at: "2026-01-01T00:00:00Z",
};
const location = `/v1/tenants/${candidate.tenant_id}/agent-administration/administration-operations/operation`;
it("freezes the saved revision and binds a terminal native operation/status", () => {
  const body = nativeProfileDisableCommand(candidate);
  expect(body).toEqual({ expected_revision: 1 });
  expect(Object.isFrozen(body)).toBe(true);
  const record = validateNativeProfileDisableOperation(
    operation,
    202,
    location,
    candidate,
  );
  expect(record).toEqual(operation);
  expect(
    validateNativeProfileDisableOperation(
      operation,
      200,
      location,
      candidate,
      record,
    ),
  ).toEqual(record);
});
it.each([
  { kind: "activate_native_resource" },
  { native_resource_kind: "repository_binding" },
  { state: "accepted" },
  { tenant_id: "foreign" },
  { application_project_id: "foreign" },
  { environment_id: "foreign" },
  { resource_id: "foreign" },
  { expected_revision: 2 },
  { expected_revision: 1.5 },
  { operation_id: "../escape" },
  { blocking_codes: ["unknown"] },
  { created_at: "invalid" },
  { extra: true },
])("rejects unbound operation %j", (change) => {
  expect(() =>
    validateNativeProfileDisableOperation(
      { ...operation, ...change },
      202,
      location,
      candidate,
    ),
  ).toThrow();
});
it.each([
  [200, location],
  [202, null],
  [202, location + "?x=1"],
  [202, "https://foreign.example.invalid/status"],
] as const)("rejects wrong status/Location", (status, path) => {
  expect(() =>
    validateNativeProfileDisableOperation(operation, status, path, candidate),
  ).toThrow();
});
it("rejects changed immutable operation metadata on refresh", () => {
  const original = validateNativeProfileDisableOperation(
    operation,
    202,
    location,
    candidate,
  );
  expect(() =>
    validateNativeProfileDisableOperation(
      { ...operation, created_at: "2026-01-02T00:00:00Z" },
      200,
      location,
      candidate,
      original,
    ),
  ).toThrow();
});

it("uses canonical quoted opaque identities for native paths and operation locations", () => {
  const identity = "native!'()*é";
  const quoted = "native%21%27%28%29%2A%C3%A9";
  const draft = {
    ...candidate,
    tenant_id: identity,
    application_project_id: identity,
    profile_id: identity,
  };
  expect(
    nativeProfilePath({ tenant: identity, project: identity }, identity),
  ).toBe(
    `/v1/tenants/${quoted}/projects/${quoted}/native-integration-profiles/${quoted}`,
  );
  const result = {
    ...operation,
    tenant_id: identity,
    application_project_id: identity,
    resource_id: identity,
    operation_id: identity,
  };
  const path = `/v1/tenants/${quoted}/agent-administration/administration-operations/${quoted}`;
  expect(
    validateNativeProfileDisableOperation(result, 202, path, draft),
  ).toEqual(result);
  expect(() =>
    validateNativeProfileDisableOperation(
      result,
      202,
      path.replaceAll("%21", "!"),
      draft,
    ),
  ).toThrow();
});
