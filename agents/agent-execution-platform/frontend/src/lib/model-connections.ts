import Ajv2020 from "ajv/dist/2020";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";

const names = [
  "ModelConnectionSettings",
  "ModelConnectionCreate",
  "ModelConnectionRevision",
  "ModelConnection",
  "ModelConnectionPage",
] as const;
export type ModelConnectionContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);

export function validateModelConnection<
  Name extends keyof ModelConnectionContracts,
>(name: Name, value: unknown): ModelConnectionContracts[Name] {
  const validate = validators.get(name);
  if (!validate || !validate(value))
    throw new Error("Invalid model connection contract");
  return value as ModelConnectionContracts[Name];
}
