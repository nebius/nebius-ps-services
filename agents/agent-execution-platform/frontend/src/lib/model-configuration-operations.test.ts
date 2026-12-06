import { expect, it } from "vitest";
import { modelBase, modelRecord } from "../test/model-configuration-fixtures";
import {
  modelConfigurationCommand,
  modelConfigurationPath,
  validateModelConfigurationOperation,
} from "./model-configurations";

const candidate = modelRecord();
const record = {
  operation_id: "operation",
  tenant_id: candidate.tenant_id,
  application_project_id: candidate.application_project_id,
  configuration_id: candidate.configuration_id,
  revision: candidate.revision,
  candidate_digest: candidate.candidate_digest,
  kind: "disable",
  state: "succeeded",
  blocking_codes: [],
  created_at: "2026-01-01T00:00:00Z",
};
const location = modelBase + "/operations/operation";

it("freezes the exact saved candidate command", () => {
  const body = modelConfigurationCommand(candidate, "disable");
  expect(body).toEqual({
    expected_revision: candidate.revision,
    candidate_digest: candidate.candidate_digest,
  });
  expect(Object.isFrozen(body)).toBe(true);
});
it.each([
  { kind: "activate" },
  { state: "accepted" },
  { tenant_id: "foreign" },
  { application_project_id: "foreign" },
  { configuration_id: "foreign" },
  { revision: 2 },
  { candidate_digest: "b".repeat(64) },
  { operation_id: "../escape" },
  { blocking_codes: ["unknown"] },
  { created_at: "invalid" },
  { extra: true },
])("refuses an unbound or incomplete operation %j", (change) => {
  expect(() =>
    validateModelConfigurationOperation(
      { ...record, ...change },
      202,
      location,
      candidate,
      "disable",
    ),
  ).toThrow();
});
it.each([
  [200, location],
  [202, "https://foreign.example.invalid/status"],
  [202, location + "?x=1"],
  [202, null],
] as const)("refuses wrong status/Location", (status, path) => {
  expect(() =>
    validateModelConfigurationOperation(
      record,
      status,
      path,
      candidate,
      "disable",
    ),
  ).toThrow();
});
it("validates status against the original operation, not today's mutable head", () => {
  const original = validateModelConfigurationOperation(
    record,
    202,
    location,
    candidate,
    "disable",
  );
  expect(
    validateModelConfigurationOperation(
      record,
      200,
      location,
      candidate,
      "disable",
      original,
    ),
  ).toEqual(original);
  expect(() =>
    validateModelConfigurationOperation(
      { ...record, created_at: "2026-01-02T00:00:00Z" },
      200,
      location,
      candidate,
      "disable",
      original,
    ),
  ).toThrow();
});

it("uses the producer's canonical encoding for punctuation and Unicode identities", () => {
  const custom = {
    ...candidate,
    tenant_id: "tenant!",
    application_project_id: "project'()*",
    configuration_id: "模型",
  };
  const operation = {
    ...record,
    tenant_id: custom.tenant_id,
    application_project_id: custom.application_project_id,
    configuration_id: custom.configuration_id,
    operation_id: "operation!雪",
  };
  const base =
    "/v1/tenants/tenant%21/projects/project%27%28%29%2A/model-configurations";
  expect(
    modelConfigurationPath(
      { tenant: custom.tenant_id, project: custom.application_project_id },
      custom.configuration_id,
    ),
  ).toBe(base + "/%E6%A8%A1%E5%9E%8B");
  expect(
    validateModelConfigurationOperation(
      operation,
      202,
      base + "/operations/operation%21%E9%9B%AA",
      custom,
      "disable",
    ),
  ).toEqual(operation);
  expect(() =>
    validateModelConfigurationOperation(
      operation,
      202,
      base + "/operations/operation!%E9%9B%AA",
      custom,
      "disable",
    ),
  ).toThrow();
});

it("validates a saved revision without inventing runtime eligibility or changing the candidate", () => {
  const before = structuredClone(candidate);
  const command = modelConfigurationCommand(candidate, "validate");
  expect(command).toEqual({
    expected_revision: candidate.revision,
    candidate_digest: candidate.candidate_digest,
  });
  expect(Object.isFrozen(command)).toBe(true);
  expect(candidate).toEqual(before);
  expect(() =>
    modelConfigurationCommand({ ...candidate, state: "disabled" }, "validate"),
  ).toThrow();
  expect(() =>
    modelConfigurationCommand({ ...candidate, state: "revoked" }, "validate"),
  ).toThrow();
});

it.each([
  { kind: "disable" },
  { kind: "probe" },
  { state: "accepted" },
  { state: "failed" },
  { tenant_id: "foreign" },
  { application_project_id: "foreign" },
  { configuration_id: "foreign" },
  { revision: 2 },
  { candidate_digest: "b".repeat(64) },
  { operation_id: "../escape" },
  { blocking_codes: ["qualification_unavailable"] },
  { created_at: "invalid" },
  { extra: true },
])("rejects unbound, incomplete or non-validation results %j", (patch) => {
  expect(() =>
    validateModelConfigurationOperation(
      { ...record, kind: "validate", ...patch },
      202,
      location,
      candidate,
      "validate",
    ),
  ).toThrow();
});

it("retains detached immutable validation evidence for exact later status checks", () => {
  const incoming = {
    ...record,
    kind: "validate",
    blocking_codes: [] as string[],
  };
  const retained = validateModelConfigurationOperation(
    incoming,
    202,
    location,
    candidate,
    "validate",
  );
  incoming.created_at = "2026-01-02T00:00:00Z";
  incoming.blocking_codes.push("qualification_unavailable");
  expect(retained.created_at).toBe(record.created_at);
  expect(retained.blocking_codes).toEqual([]);
  expect(Object.isFrozen(retained)).toBe(true);
  expect(Object.isFrozen(retained.blocking_codes)).toBe(true);
  expect(() =>
    validateModelConfigurationOperation(
      incoming,
      200,
      location,
      candidate,
      "validate",
      retained,
    ),
  ).toThrow();
  expect(
    validateModelConfigurationOperation(
      { ...record, kind: "validate" },
      200,
      location,
      candidate,
      "validate",
      retained,
    ),
  ).toEqual(retained);
});
