import { authoringContent } from "./authoring-digest";
import { validateSpecialistContract } from "./specialist-contracts";
import type { SpecialistContracts } from "./specialist-contracts";

type Agent = SpecialistContracts["AgentDefinition"];

export const agentCheckBlockers = {
  configuration_unavailable:
    "An authenticated configuration is not available for this check.",
  configuration_reference_invalid:
    "A saved configuration reference is not valid for the configured release.",
  safeguard_limits_invalid:
    "Review the requested safeguards and their ordering.",
  requested_budget_exceeds_profile:
    "Requested usage exceeds the configured budget limits.",
  model_authority_unavailable:
    "Current model eligibility cannot yet be confirmed.",
  installation_authority_unavailable:
    "Current tool or extension installation eligibility cannot yet be confirmed.",
  capability_authority_unavailable:
    "Current access to one or more requested capabilities cannot yet be confirmed.",
} as const;

export function agentBlockerText(code: string): string {
  if (Object.hasOwn(agentCheckBlockers, code))
    return agentCheckBlockers[code as keyof typeof agentCheckBlockers];
  return code === "configuration_not_checked"
    ? "This saved configuration has not been checked."
    : "An additional configuration issue needs review.";
}

export function canCheckAgent(agent: Agent): boolean {
  return (
    (agent.state === "draft" || agent.state === "validated") &&
    Number.isSafeInteger(agent.revision) &&
    agent.revision >= 1 &&
    agent.revision !== agent.active_revision
  );
}

export function agentCheckCommand(
  agent: Agent,
): SpecialistContracts["AgentDefinitionCommand"] {
  validateSpecialistContract("AgentDefinition", agent);
  if (!canCheckAgent(agent)) throw new Error("Saved candidate required");
  return validateSpecialistContract("AgentDefinitionCommand", {
    expected_revision: agent.revision,
    candidate_digest: agent.candidate_digest,
  });
}

export function checkedAgentResult(
  status: number,
  value: unknown,
  original: Agent,
): Agent {
  const record = validateSpecialistContract("AgentDefinition", value);
  const {
    state: _beforeState,
    blocking_codes: _beforeCodes,
    ...before
  } = original;
  const { state: _afterState, blocking_codes: codes, ...after } = record;
  if (
    status !== 200 ||
    !canCheckAgent(original) ||
    record.state !== "draft" ||
    authoringContent(before) !== authoringContent(after) ||
    !codes.includes("model_authority_unavailable") ||
    codes.some(
      (code, index) =>
        !Object.hasOwn(agentCheckBlockers, code) ||
        (index > 0 && codes[index - 1]! >= code),
    )
  )
    throw new Error("Configuration check could not be confirmed");
  return record;
}
