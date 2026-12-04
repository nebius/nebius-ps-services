import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";

const cacheNames = [
  "CacheWriteUsage",
  "ModelUsage",
  "PromptCacheCapabilities",
  "PromptCacheChoice",
  "PromptCacheOption",
  "PromptCacheOptionsView",
  "PromptCachePolicy",
  "ResolvedPromptCache",
  "ServiceModelBinding",
  "ServiceModelCacheAdmission",
] as const;

export type CacheContractName = (typeof cacheNames)[number];
export type CacheContracts = Pick<components["schemas"], CacheContractName>;

// Canonical schemas own structural constraints. Policy, qualification, digests
// and accounting semantics remain with their domain owners.
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  cacheNames.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);

export function validateCacheContract<Name extends CacheContractName>(
  name: Name,
  value: unknown,
): CacheContracts[Name] {
  const validate = validators.get(name);
  if (!validate) throw new Error("Unknown cache contract");
  try {
    // Validate and return the same detached snapshot, preserving the caller's
    // data and preventing later caller mutations from changing the result.
    const detached: unknown = structuredClone(value);
    if (validate(detached)) return detached as CacheContracts[Name];
  } catch {
    // Neither cloning errors nor validator diagnostics may echo input data.
  }
  throw new Error("Invalid cache contract");
}
