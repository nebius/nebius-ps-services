/** Compile-only assertions; Vitest execution does not qualify these types. */
import type { components } from "../generated/api";
import type { SpecialistContractName } from "../specialist-contracts";

type ExpectedNames =
  | "AgentSettings"
  | "AgentDefinitionCreate"
  | "AgentDefinitionRevision"
  | "AgentDefinitionCommand"
  | "AgentDefinition"
  | "AgentDefinitionPage"
  | "AgentToolSetupWrite"
  | "AgentToolSetupRecord"
  | "AgentProfileReference"
  | "AgentProfile"
  | "AgentProfilePage"
  | "RequestedModelBinding"
  | "ResolvedModelBinding"
  | "ModelBindingReference"
  | "SpecialistAssessment"
  | "DecisionTaskInput"
  | "DecisionTaskResult"
  | "TroubleshootingTaskInput"
  | "TroubleshootingTaskResult"
  | "JudgeTaskInput"
  | "JudgeTaskResult"
  | "WorkspaceAgentAttachmentCreate"
  | "WorkspaceAgentAttachmentUpdate"
  | "WorkspaceAgentAttachment"
  | "WorkspaceAgentAttachmentPage"
  | "RunCreate"
  | "RunExecutionSnapshot"
  | "TaskLaunch"
  | "TaskResult";

type Equal<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
export const exactNameUnion: Equal<ExpectedNames, SpecialistContractName> =
  true;

type Decision = components["schemas"]["DecisionTaskResult"];
type Troubleshooting = components["schemas"]["TroubleshootingTaskResult"];
type Judge = components["schemas"]["JudgeTaskResult"];

export function correctDecision(value: Decision): "recommend" | "abstain" {
  return value.specialist_assessment.verdict;
}
export function correctTroubleshooting(
  value: Troubleshooting,
): "diagnose" | "abstain" {
  return value.specialist_assessment.verdict;
}
export function correctJudge(value: Judge): "pass" | "fail" | "abstain" {
  return value.specialist_assessment.verdict;
}

export function negativeTypeAssertions(): void {
  // @ts-expect-error A Judge verdict cannot be used for a decision result.
  const wrongDecision: Decision["specialist_assessment"]["verdict"] = "pass";
  // @ts-expect-error A recommendation is not a troubleshooting diagnosis.
  const wrongTroubleshooting: Troubleshooting["specialist_assessment"]["verdict"] =
    "recommend";
  // @ts-expect-error A diagnosis is not a Judge verdict.
  const wrongJudge: Judge["specialist_assessment"]["verdict"] = "diagnose";
  // @ts-expect-error Specialist assessment is mandatory and non-null.
  const missingDecision: Decision["specialist_assessment"] = null;
  // @ts-expect-error Specialist assessment is mandatory and non-null.
  const missingTroubleshooting: Troubleshooting["specialist_assessment"] = null;
  // @ts-expect-error Specialist assessment is mandatory and non-null.
  const missingJudge: Judge["specialist_assessment"] = null;
  // @ts-expect-error Only the exact selected root union is accepted.
  const unknown: SpecialistContractName = "S21-unknown";
  void [
    wrongDecision,
    wrongTroubleshooting,
    wrongJudge,
    missingDecision,
    missingTroubleshooting,
    missingJudge,
    unknown,
  ];
}
