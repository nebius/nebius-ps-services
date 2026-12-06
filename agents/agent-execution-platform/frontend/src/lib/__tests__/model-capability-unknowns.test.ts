// @vitest-environment node
/** Independent unavailable-value controls; original PC20 corpus remains intact. */
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { expect, expectTypeOf, it } from "vitest";
import type { components } from "../generated/api";
import schema from "../generated/runtime.schema.json";
import { validateCacheContract } from "../prompt-cache-contracts";

const supported = {
  state: "unavailable",
  qualification_record_id: null,
  reasoning_effort_values: [],
  recommended_reasoning_effort: null,
  temperature_range: null,
  max_output_tokens: null,
  settings_digest: null,
};
const qualified = {
  ...supported,
  state: "qualified",
  qualification_record_id: "synthetic-qualification",
  max_output_tokens: 1000,
  settings_digest: "a".repeat(64),
};
const cache = {
  state: "unavailable",
  capability_digest: null,
  policy_digest: null,
  default_option_id: null,
  options: [],
  blocking_code: "cache_qualification_required",
};
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validateSupported = ajv.compile({
  ...schema,
  $ref: "#/$defs/SupportedModelSettings",
});

it.each([
  ["unavailable unknowns", supported, true],
  ["qualified known", qualified, true],
  ["qualified null maximum", { ...qualified, max_output_tokens: null }, false],
  ["qualified null digest", { ...qualified, settings_digest: null }, false],
  [
    "qualified null record",
    { ...qualified, qualification_record_id: null },
    false,
  ],
  ["unavailable zero maximum", { ...supported, max_output_tokens: 0 }, false],
  [
    "unavailable invalid digest",
    { ...supported, settings_digest: "unknown" },
    false,
  ],
  [
    "unavailable claimed record",
    { ...supported, qualification_record_id: "invented" },
    false,
  ],
] as const)("supported settings: %s", (_name, value, accepted) => {
  const before = structuredClone(value);
  expect(validateSupported(value)).toBe(accepted);
  expect(value).toStrictEqual(before);
});

it.each([
  ["unavailable unknown", cache, true],
  [
    "not applicable known",
    {
      ...cache,
      state: "not_applicable",
      capability_digest: "a".repeat(64),
      blocking_code: null,
    },
    true,
  ],
  [
    "not applicable null",
    { ...cache, state: "not_applicable", blocking_code: null },
    false,
  ],
  [
    "ready null",
    {
      ...cache,
      state: "ready",
      policy_digest: "b".repeat(64),
      default_option_id: "automatic",
      options: [
        {
          option_id: "automatic",
          label: "Automatic",
          mode: "automatic",
          wire_mode: "openai_implicit",
          ttl: "30m",
          billing_basis: "token",
        },
      ],
      blocking_code: null,
    },
    false,
  ],
  ["unavailable default", { ...cache, default_option_id: "invented" }, false],
  ["unavailable no blocker", { ...cache, blocking_code: null }, false],
] as const)("cache options: %s", (_name, value, accepted) => {
  const before = structuredClone(value);
  if (accepted) {
    const result = validateCacheContract("PromptCacheOptionsView", value);
    expect(result).toStrictEqual(before);
    expect(result).not.toBe(value);
  } else {
    expect(() =>
      validateCacheContract("PromptCacheOptionsView", value),
    ).toThrow();
  }
  expect(value).toStrictEqual(before);
});

it("unknown fields stay required and generated types expose null explicitly", () => {
  type Supported = components["schemas"]["SupportedModelSettings"];
  type Cache = components["schemas"]["PromptCacheOptionsView"];
  expectTypeOf<Supported["max_output_tokens"]>().toEqualTypeOf<number | null>();
  expectTypeOf<Supported["settings_digest"]>().toEqualTypeOf<string | null>();
  expectTypeOf<Cache["capability_digest"]>().toEqualTypeOf<string | null>();
  for (const field of ["max_output_tokens", "settings_digest"] as const) {
    const missing: Record<string, unknown> = { ...supported };
    delete missing[field];
    expect(validateSupported(missing)).toBe(false);
  }
  const missing: Record<string, unknown> = { ...cache };
  delete missing.capability_digest;
  expect(() =>
    validateCacheContract("PromptCacheOptionsView", missing),
  ).toThrow();
});

it("private approval and trust records do not enter the browser runtime closure", () => {
  for (const name of [
    "ConfigurationTrustPolicy",
    "ModelConfigurationDraftApproval",
    "ModelConfigurationDraftApprovals",
    "ProjectModelDraftSourcePins",
  ]) {
    expect(Object.hasOwn(schema.$defs, name)).toBe(false);
  }
});
