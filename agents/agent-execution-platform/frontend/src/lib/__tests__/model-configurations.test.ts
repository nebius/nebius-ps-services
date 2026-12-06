// @vitest-environment node
import { expect, it } from "vitest";
import {
  modelConfigurationFields,
  modelConfigurationIdentity,
  modelConfigurationPath,
  modelConfigurationSubmission,
  modelPurposes,
  validateModelConfiguration,
  validateModelConfigurationPage,
  validateModelConfigurationSaved,
} from "../model-configurations";
import {
  modelBase,
  modelRecord,
  modelScope,
} from "../../test/model-configuration-fixtures";

it.each([
  "",
  ".",
  "..",
  "a/b",
  "a\\b",
  "a\n",
  "a\0b",
  "a\u007f",
  "\ud800",
  "x".repeat(513),
])("rejects unsafe path identity %j before composing a URL", (identity) => {
  expect(modelConfigurationIdentity(identity)).toBe(false);
  expect(() => modelConfigurationPath(modelScope, identity)).toThrow();
  expect(() =>
    modelConfigurationPath({ ...modelScope, project: identity }),
  ).toThrow();
});
it("encodes a valid identity once without following URL hints", () => {
  expect(modelConfigurationPath(modelScope, "model %?🧪")).toBe(
    `${modelBase}/model%20%25%3F%F0%9F%A7%AA`,
  );
});
it("starts every authored field blank and requires explicit values", () => {
  const fields = modelConfigurationFields();
  expect(Object.values(fields).every((value) => value === "")).toBe(true);
  expect(() => modelConfigurationSubmission(fields)).toThrow();
});
it.each(modelPurposes)(
  "admits explicit draft purpose %s without introducing capability defaults",
  (purpose) => {
    const fields = {
      ...modelConfigurationFields(modelRecord()),
      purpose,
      cost: "0",
    };
    const body = modelConfigurationSubmission(fields);
    expect(body).toEqual({
      environment_id: "environment-explicit",
      settings: { ...modelRecord().settings, purpose, max_cost_microunits: 0 },
    });
    expect(fields.cost).toBe("0");
  },
);
it.each(["routing", "memory", "embedding", "", "General"])(
  "rejects unsupported draft purpose %j",
  (purpose) => {
    expect(() =>
      modelConfigurationSubmission({
        ...modelConfigurationFields(modelRecord()),
        purpose,
      }),
    ).toThrow();
  },
);
it.each([
  "",
  " ",
  "1.5",
  "1.0",
  "1\n",
  "1e2",
  "01",
  "-1",
  "+1",
  "Infinity",
  "NaN",
  "9007199254740992",
])("rejects noncanonical or unsafe integer %j without coercion", (value) => {
  for (const field of ["outputTokens", "cost", "deadline"] as const)
    expect(() =>
      modelConfigurationSubmission({
        ...modelConfigurationFields(modelRecord()),
        [field]: value,
      }),
    ).toThrow();
});
it.each(["outputTokens", "deadline"] as const)(
  "requires positive %s",
  (field) => {
    expect(() =>
      modelConfigurationSubmission({
        ...modelConfigurationFields(modelRecord()),
        [field]: "0",
      }),
    ).toThrow();
  },
);
it("preserves environment, revision and an existing cache policy without editing it", () => {
  const record = modelRecord(3);
  record.settings.cache_policy = {
    allowed_option_ids: ["off"],
    default_option_id: "off",
    provider_caching_allowed: false,
    allowed_cache_scopes: ["none"],
    max_retention_seconds: 0,
  };
  const before = structuredClone(record);
  expect(
    modelConfigurationSubmission(modelConfigurationFields(record), record),
  ).toEqual({ expected_revision: 3, settings: record.settings });
  expect(record).toEqual(before);
  expect(() =>
    modelConfigurationSubmission(
      { ...modelConfigurationFields(record), environment: "another" },
      record,
    ),
  ).toThrow();
});
it.each([
  { tenant_id: "foreign" },
  { application_project_id: "foreign" },
  { configuration_id: ".." },
  { revision: Number.MAX_SAFE_INTEGER + 1 },
  { revision: 1.5 },
  { active_revision: 2 },
  { candidate_digest: "not-a-digest" },
  { candidate_digest: "a".repeat(64) + "\n" },
  { approval: "server-only" },
])("rejects wrong scope, unsafe or extra candidate fields %j", (patch) => {
  expect(() =>
    validateModelConfiguration({ ...modelRecord(), ...patch }, modelScope),
  ).toThrow();
});
it("retains unavailable support as null and validates exact expected identity", () => {
  const record = modelRecord();
  expect(
    validateModelConfiguration(record, modelScope, "configuration-one"),
  ).toBe(record);
  expect(record.supported_settings.max_output_tokens).toBeNull();
  expect(record.cache_options.capability_digest).toBeNull();
  expect(() =>
    validateModelConfiguration(record, modelScope, "another"),
  ).toThrow();
});
it.each([
  { items: [modelRecord(), modelRecord()], next_cursor: null },
  { items: [], next_cursor: "next" },
  { items: [modelRecord()], next_cursor: "cursor" },
  { items: [{ ...modelRecord(), tenant_id: "foreign" }], next_cursor: null },
  {
    items: Array.from({ length: 51 }, (_, n) => ({
      ...modelRecord(),
      configuration_id: `configuration-${n}`,
    })),
    next_cursor: null,
  },
])("rejects an invalid bounded page %j", (page) => {
  expect(() =>
    validateModelConfigurationPage(page, modelScope, "cursor"),
  ).toThrow();
});
it("accepts an exact historical saved receipt without claiming it is the current head", () => {
  const body = modelConfigurationSubmission(
    modelConfigurationFields(modelRecord()),
  );
  const saved = modelRecord();
  expect(
    validateModelConfigurationSaved(
      saved,
      modelScope,
      body,
      saved.environment_id,
    ),
  ).toBe(saved);
  expect(() =>
    validateModelConfigurationSaved(
      { ...saved, revision: 2 },
      modelScope,
      body,
      saved.environment_id,
    ),
  ).toThrow();
  expect(() =>
    validateModelConfigurationSaved(
      { ...saved, environment_id: "other" },
      modelScope,
      body,
      saved.environment_id,
    ),
  ).toThrow();
  expect(() =>
    validateModelConfigurationSaved(
      { ...saved, active_revision: 1 },
      modelScope,
      body,
      saved.environment_id,
    ),
  ).toThrow();
  expect(() =>
    validateModelConfigurationSaved(
      { ...saved, settings: { ...saved.settings, max_output_tokens: 99 } },
      modelScope,
      body,
      saved.environment_id,
    ),
  ).toThrow();
});
