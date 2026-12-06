// @vitest-environment node
/** Public draft shapes only; these validators grant no model eligibility. */
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { expect, it } from "vitest";
import type { components } from "../generated/api";
import schema from "../generated/runtime.schema.json";

const settings = {
  provider_profile_id: "provider",
  model_profile_id: "model",
  provider_revision: "revision",
  purpose: "general",
  max_output_tokens: 100,
  max_cost_microunits: 20,
  deadline_seconds: 30,
  connection_id: "connection",
  connection_grant_id: null,
  cache_policy: null,
} satisfies components["schemas"]["ProjectModelSettings"];
const configuration = {
  configuration_id: "configuration",
  tenant_id: "tenant",
  application_project_id: "project",
  environment_id: "environment",
  revision: 1,
  candidate_digest: "a".repeat(64),
  settings,
  credential_generation: null,
  active_revision: null,
  state: "draft",
  blocking_codes: ["configuration_not_checked"],
  cache_options: {
    state: "unavailable",
    capability_digest: null,
    policy_digest: null,
    default_option_id: null,
    options: [],
    blocking_code: "cache_qualification_required",
  },
  supported_settings: {
    state: "unavailable",
    qualification_record_id: null,
    reasoning_effort_values: [],
    recommended_reasoning_effort: null,
    temperature_range: null,
    max_output_tokens: null,
    settings_digest: null,
  },
} satisfies components["schemas"]["ProjectModelConfiguration"];
const shapes = [
  ["ProjectModelConfiguration", configuration, "configuration_id"],
  [
    "ProjectModelConfigurationPage",
    { items: [configuration], next_cursor: null },
    "items",
  ],
  [
    "ProjectModelConfigurationCreate",
    { environment_id: "environment", settings },
    "environment_id",
  ],
  [
    "ProjectModelConfigurationRevision",
    { expected_revision: 1, settings },
    "expected_revision",
  ],
] as const;

const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);

it.each(shapes)(
  "validates the actual generated %s shape",
  (name, value, required) => {
    const validate = ajv.compile({ ...schema, $ref: `#/$defs/${name}` });
    const before = structuredClone(value);
    expect(validate(value)).toBe(true);
    expect(value).toStrictEqual(before);
    const missing: Record<string, unknown> = { ...value };
    delete missing[required];
    expect(validate(missing)).toBe(false);
    expect(validate({ ...value, approval: "not-public" })).toBe(false);
  },
);

it.each([
  ["max_output_tokens", 0],
  ["max_cost_microunits", -1],
  ["deadline_seconds", 1.5],
] as const)("retains requested %s bounds without coercion", (field, value) => {
  const validate = ajv.compile({
    ...schema,
    $ref: "#/$defs/ProjectModelConfigurationCreate",
  });
  const invalid = {
    environment_id: "environment",
    settings: { ...settings, [field]: value },
  };
  const before = structuredClone(invalid);
  expect(validate(invalid)).toBe(false);
  expect(invalid).toStrictEqual(before);
});
