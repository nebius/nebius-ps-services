import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";

const specialistNames = [
  "AgentSettings",
  "AgentDefinitionCreate",
  "AgentDefinitionRevision",
  "AgentDefinitionCommand",
  "AgentDefinition",
  "AgentDefinitionPage",
  "AgentToolSetupWrite",
  "AgentToolSetupRecord",
  "AgentProfileReference",
  "AgentProfile",
  "AgentProfilePage",
  "RequestedModelBinding",
  "ResolvedModelBinding",
  "ModelBindingReference",
  "SpecialistAssessment",
  "DecisionTaskInput",
  "DecisionTaskResult",
  "TroubleshootingTaskInput",
  "TroubleshootingTaskResult",
  "JudgeTaskInput",
  "JudgeTaskResult",
  "WorkspaceAgentAttachmentCreate",
  "WorkspaceAgentAttachmentUpdate",
  "WorkspaceAgentAttachment",
  "WorkspaceAgentAttachmentPage",
  "RunCreate",
  "RunExecutionSnapshot",
  "TaskLaunch",
  "TaskResult",
] as const;

export type SpecialistContractName = (typeof specialistNames)[number];
export type SpecialistContracts = Pick<
  components["schemas"],
  SpecialistContractName
>;

const inputNames = {
  "decision-advisor": "DecisionTaskInput",
  troubleshooter: "TroubleshootingTaskInput",
  judge: "JudgeTaskInput",
} as const;
const resultNames = {
  "decision-advisor": "DecisionTaskResult",
  troubleshooter: "TroubleshootingTaskResult",
  judge: "JudgeTaskResult",
} as const;
export type SpecialistTemplate = keyof typeof inputNames;

// The canonical schemas own their structure, including composed definitions.
// Validation neither changes caller values nor grants execution authority.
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
  specialistNames.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);

export function validateSpecialistContract<Name extends SpecialistContractName>(
  name: Name,
  value: unknown,
): SpecialistContracts[Name] {
  const validate = validators.get(name);
  if (!validate) throw new Error("Unknown specialist contract");
  try {
    if (validate(value)) return value as SpecialistContracts[Name];
  } catch {
    // Do not expose input values through validator or property-access errors.
  }
  throw new Error("Invalid specialist contract");
}

export function validateSpecialistInput<Template extends SpecialistTemplate>(
  template: Template,
  value: unknown,
): SpecialistContracts[(typeof inputNames)[Template]] {
  if (typeof template !== "string" || !Object.hasOwn(inputNames, template))
    throw new Error("Unknown specialist template");
  return validateSpecialistContract(inputNames[template], value);
}

export function validateSpecialistResult<Template extends SpecialistTemplate>(
  template: Template,
  value: unknown,
): SpecialistContracts[(typeof resultNames)[Template]] {
  if (typeof template !== "string" || !Object.hasOwn(resultNames, template))
    throw new Error("Unknown specialist template");
  return validateSpecialistContract(resultNames[template], value);
}
