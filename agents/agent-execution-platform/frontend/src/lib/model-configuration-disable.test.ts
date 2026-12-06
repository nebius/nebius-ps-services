import { expect, it } from "vitest";
import { modelBase, modelRecord } from "../test/model-configuration-fixtures";
import {
  modelConfigurationDisableCommand,
  modelConfigurationPath,
  validateModelConfigurationDisableOperation,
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
  const body = modelConfigurationDisableCommand(candidate);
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
    validateModelConfigurationDisableOperation(
      { ...record, ...change },
      202,
      location,
      candidate,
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
    validateModelConfigurationDisableOperation(record, status, path, candidate),
  ).toThrow();
});
it("validates status against the original operation, not today's mutable head", () => {
  const original = validateModelConfigurationDisableOperation(
    record,
    202,
    location,
    candidate,
  );
  expect(
    validateModelConfigurationDisableOperation(
      record,
      200,
      location,
      candidate,
      original,
    ),
  ).toEqual(original);
  expect(() =>
    validateModelConfigurationDisableOperation(
      { ...record, created_at: "2026-01-02T00:00:00Z" },
      200,
      location,
      candidate,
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
    validateModelConfigurationDisableOperation(
      operation,
      202,
      base + "/operations/operation%21%E9%9B%AA",
      custom,
    ),
  ).toEqual(operation);
  expect(() =>
    validateModelConfigurationDisableOperation(
      operation,
      202,
      base + "/operations/operation!%E9%9B%AA",
      custom,
    ),
  ).toThrow();
});
