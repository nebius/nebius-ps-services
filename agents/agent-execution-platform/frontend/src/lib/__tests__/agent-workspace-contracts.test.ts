// @vitest-environment node
/** Existing browser authoring schemas; no start, setup or authority is executed. */
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { expect, it } from "vitest";
import fixtures from "../../../../docs/contracts/fixtures/agent-authoring.json";
import schema from "../generated/runtime.schema.json";

const names = [
  "AgentProfileReference",
  "AgentReferenceSelection",
  "AgentModelSettings",
  "AgentSafeguards",
  "AgentToolComponentSelection",
  "WorkspaceCapabilitySelection",
  "WorkspaceAgentAttachmentCreate",
  "WorkspaceAgentAttachmentUpdate",
  "WorkspaceAgentAttachment",
  "WorkspaceExecutionBinding",
  "AgentToolSetupContext",
  "AgentToolSetupWrite",
  "AgentToolSetupRecord",
  "AgentToolInstallationReference",
];
const ajv = new Ajv2020({
  strict: false,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);

it("retains positive and negative coverage for every selected boundary", () => {
  for (const name of names) {
    expect(
      new Set(
        fixtures.schemas
          .filter((row) => row.definition === name)
          .map((row) => row.valid),
      ),
    ).toEqual(new Set([true, false]));
  }
});

it.each(fixtures.schemas.filter((row) => names.includes(row.definition)))(
  "validates $name without mutation",
  (row) => {
    const value = structuredClone(row.value);
    const validate = validators.get(row.definition);
    expect(validate).toBeDefined();
    expect(validate!(value)).toBe(row.valid);
    expect(value).toEqual(row.value);
  },
);
