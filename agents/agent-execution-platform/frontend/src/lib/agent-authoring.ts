import Ajv2020 from "ajv/dist/2020";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import { validateSpecialistContract } from "./specialist-contracts";
import type { SpecialistContracts } from "./specialist-contracts";

export type AuthoringOptions = components["schemas"]["AgentAuthoringOptions"];
export type StartingProfile = SpecialistContracts["AgentProfile"];
export type AgentDraft = SpecialistContracts["AgentDefinition"];
export type DraftCreate = SpecialistContracts["AgentDefinitionCreate"];
export type AuthoringScope = {
  tenant: string;
  project: string;
  release: string;
};
export type DraftInputs = {
  name: string;
  description: string;
  instructions: string;
  examples: string[];
  resource: string;
  budget: string;
  conversationOnly: boolean;
  calls: string;
  cost: string;
  seconds: string;
};

const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
const optionsValidator = ajv.compile<AuthoringOptions>({
  ...schema,
  $ref: "#/$defs/AgentAuthoringOptions",
});

// All object keys in these closed DTOs are ASCII. Strings remain unchanged.
export function authoringContent(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    item && typeof item === "object" && !Array.isArray(item)
      ? Object.fromEntries(
          Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
        )
      : item,
  );
}
function safeIntegers(value: unknown): boolean {
  if (typeof value === "number") return Number.isSafeInteger(value);
  return (
    value === null ||
    typeof value !== "object" ||
    Object.values(value).every(safeIntegers)
  );
}
export function validateAuthoringOptions(
  value: unknown,
  scope: AuthoringScope,
): AuthoringOptions {
  if (
    !optionsValidator(value) ||
    !safeIntegers(value) ||
    value.tenant_id !== scope.tenant ||
    value.application_project_id !== scope.project ||
    value.release_id !== scope.release ||
    new Set(value.resource_profiles.map((item) => item.profile_id)).size !==
      value.resource_profiles.length ||
    new Set(value.budget_profiles.map((item) => item.profile_id)).size !==
      value.budget_profiles.length
  )
    throw new Error("Invalid authoring choices");
  const { projection_sha256, ...content } = value;
  if (
    bytesToHex(sha256(new TextEncoder().encode(authoringContent(content)))) !==
    projection_sha256
  )
    throw new Error("Authoring choices content differs");
  return value;
}
export function initialDraftInputs(
  profile: StartingProfile | null,
): DraftInputs {
  if (profile) validateSpecialistContract("AgentProfile", profile);
  return {
    name: "",
    description: "",
    instructions: profile?.instructions ?? "",
    examples: [...(profile?.examples ?? [])],
    resource: "",
    budget: "",
    conversationOnly: false,
    calls: "",
    cost: "",
    seconds: "",
  };
}
export function validateDraftPurpose(input: DraftInputs): void {
  if (
    !input.name.trim() ||
    Array.from(input.name).length > 120 ||
    !input.instructions.trim() ||
    Array.from(input.instructions).length > 32768 ||
    Array.from(input.description).length > 16000 ||
    input.examples.length > 10 ||
    new Set(input.examples).size !== input.examples.length ||
    input.examples.some(
      (example) => !example.trim() || Array.from(example).length > 16000,
    ) ||
    [input.name, input.description, input.instructions, ...input.examples].some(
      (text) => text.includes("\0"),
    )
  )
    throw new Error("Invalid draft purpose");
}
function positive(value: string, maximum: number): number {
  const number = Number(value);
  if (
    !value.trim() ||
    !Number.isSafeInteger(number) ||
    number < 1 ||
    number > maximum
  )
    throw new Error("Enter a bounded positive integer");
  return number;
}
export type SavedDraftCapabilities = {
  resource: string;
  budget: string;
  calls: string;
  cost: string;
  seconds: string;
};
export function savedDraftCapabilities(
  settings: AgentDraft["settings"],
): SavedDraftCapabilities {
  return {
    resource: settings.resource_profile_id,
    budget: settings.budget_profile_id,
    calls: String(settings.safeguards.max_model_calls),
    cost: String(settings.safeguards.max_cost_microunits),
    seconds: String(settings.safeguards.max_duration_seconds),
  };
}
export function savedDraftSettings(
  settings: AgentDraft["settings"],
  original: AgentDraft["settings"],
  input: SavedDraftCapabilities,
  options: AuthoringOptions | null,
): AgentDraft["settings"] {
  // Inert revisions may retain unresolved references. Replacement references
  // require explicit choices from the current scoped projection.
  if (
    (input.resource !== original.resource_profile_id &&
      !options?.resource_profiles.some(
        (item) => item.profile_id === input.resource,
      )) ||
    (input.budget !== original.budget_profile_id &&
      !options?.budget_profiles.some(
        (item) => item.profile_id === input.budget,
      ))
  )
    throw new Error("Choose available replacement profiles");
  const result = structuredClone(settings);
  result.resource_profile_id = input.resource;
  result.budget_profile_id = input.budget;
  result.safeguards.max_model_calls = positive(input.calls, 10000);
  result.safeguards.max_cost_microunits = positive(input.cost, 1000000000);
  result.safeguards.max_duration_seconds = positive(input.seconds, 604800);
  return validateSpecialistContract("AgentSettings", result);
}

export function draftSubmission(
  input: DraftInputs,
  profile: StartingProfile | null,
  options: AuthoringOptions,
): DraftCreate {
  validateDraftPurpose(input);
  if (profile) validateSpecialistContract("AgentProfile", profile);
  if (
    !input.conversationOnly ||
    !options.resource_profiles.some(
      (item) => item.profile_id === input.resource,
    ) ||
    !options.budget_profiles.some((item) => item.profile_id === input.budget)
  )
    throw new Error("Choose explicit authoring options");
  return validateSpecialistContract("AgentDefinitionCreate", {
    settings: {
      name: input.name,
      description: input.description || null,
      instructions: input.instructions,
      examples: [...input.examples],
      template_id: profile?.template_id ?? "managed-agent",
      runtime_profile_id: "managed-sdk",
      output_contract_id: profile?.output_contract_id ?? "task-result",
      profile: profile
        ? {
            profile_id: profile.profile_id,
            revision: profile.revision,
            digest: profile.digest,
          }
        : null,
      resource_profile_id: input.resource,
      budget_profile_id: input.budget,
      model_selection: null,
      extension_installation_ids: [],
      reference_selections: [],
      tool_selections: [],
      helpers: [],
      scorer_selection: null,
      safeguards: {
        public_web: "off",
        private_connection_ids: [],
        workspace_files: "none",
        code_execution: "off",
        code_egress: "none",
        code_destination_ids: [],
        external_effects: "none",
        optional_helpers: false,
        max_helpers: 0,
        max_parallel_helpers: 0,
        max_depth: 0,
        max_model_calls: positive(input.calls, 10000),
        max_cost_microunits: positive(input.cost, 1000000000),
        max_duration_seconds: positive(input.seconds, 604800),
        memory: "off",
        background_eligible: false,
      },
    },
  });
}
export function validateCreatedDraft(
  value: unknown,
  scope: AuthoringScope,
  request: DraftCreate,
): AgentDraft {
  const record = validateSpecialistContract("AgentDefinition", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.application_project_id !== scope.project ||
    record.revision !== 1 ||
    record.active_revision !== null ||
    record.state !== "draft" ||
    record.blocking_codes.length !== 1 ||
    record.blocking_codes[0] !== "configuration_not_checked" ||
    !safeIntegers(record) ||
    [".", ".."].includes(record.agent_definition_id) ||
    record.agent_definition_id.includes("/") ||
    record.agent_definition_id.includes("\\") ||
    Array.from(record.agent_definition_id).some(
      (character) =>
        character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127,
    ) ||
    authoringContent(record.settings) !== authoringContent(request.settings) ||
    record.candidate_digest !==
      bytesToHex(
        sha256(new TextEncoder().encode(authoringContent(request.settings))),
      )
  )
    throw new Error("Draft creation response differs");
  return record;
}
