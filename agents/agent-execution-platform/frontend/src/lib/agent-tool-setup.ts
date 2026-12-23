import { matchPath } from "react-router";
import type { SessionView } from "./contracts";
import { opaqueIdentity } from "./session-outcomes";
import { validateSpecialistContract } from "./specialist-contracts";
import type { SpecialistContracts } from "./specialist-contracts";

export type SavedAgent = SpecialistContracts["AgentDefinition"];
export type ToolSetup = SpecialistContracts["AgentToolSetupRecord"];
export type ToolSetupWrite = SpecialistContracts["AgentToolSetupWrite"];
export type ToolSetupScope = {
  tenant: string;
  project: string;
  principal: string;
};

export function toolSetupScope(
  session: SessionView | null,
): ToolSetupScope | null {
  if (
    !session ||
    session.access_state !== "active" ||
    !session.tenant_id ||
    !session.principal_id ||
    !session.project_permissions ||
    !session.project_permissions.permissions.includes("project.agents.read")
  )
    return null;
  const scope = {
    tenant: session.tenant_id,
    project: session.project_permissions.application_project_id,
    principal: session.principal_id,
  };
  return Object.values(scope).every(opaqueIdentity) ? scope : null;
}

export function agentPath(scope: ToolSetupScope, id: string): string {
  if (!opaqueIdentity(id)) throw new Error("Invalid agent reference");
  return `/v1/tenants/${encodeURIComponent(scope.tenant)}/projects/${encodeURIComponent(scope.project)}/agents/${encodeURIComponent(id)}`;
}

export function agentEditorPath(scope: ToolSetupScope, id: string): string {
  agentPath(scope, id);
  return `/t/${encodeURIComponent(scope.tenant)}/p/${encodeURIComponent(scope.project)}/execution/agents/${encodeURIComponent(id)}`;
}

export function toolSetupSelectionPath(
  path: string,
  session: SessionView,
  project: string,
): string | null {
  const scope = toolSetupScope(session);
  if (!scope || project !== scope.project) return null;
  for (const suffix of ["", "/tool-setup"]) {
    const match = matchPath(
      "/t/:tenantId/p/:projectId/execution/agents/:agentId" + suffix,
      path,
    );
    const id = match?.params.agentId;
    if (
      id &&
      opaqueIdentity(id) &&
      path === agentEditorPath(scope, id) + suffix
    )
      return path;
  }
  return null;
}

export function setupAgent(
  value: unknown,
  scope: ToolSetupScope,
  id: string,
): SavedAgent {
  const agent = validateSpecialistContract("AgentDefinition", value);
  if (
    agent.tenant_id !== scope.tenant ||
    agent.application_project_id !== scope.project ||
    agent.agent_definition_id !== id ||
    !Number.isSafeInteger(agent.revision)
  )
    throw new Error("Wrong saved agent scope");
  return agent;
}

export function setupRecord(
  value: unknown,
  scope: ToolSetupScope,
  id: string,
): ToolSetup {
  const record = validateSpecialistContract("AgentToolSetupRecord", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.application_project_id !== scope.project ||
    record.initiating_principal_id !== scope.principal ||
    record.context.agent_definition_id !== id ||
    !Number.isSafeInteger(record.setup_revision) ||
    !Number.isSafeInteger(record.context.expected_revision) ||
    record.context.installation !== null
  )
    throw new Error("Unqualified or foreign saved context");
  return record;
}

export function matchesSetup(record: ToolSetup, agent: SavedAgent): boolean {
  return (
    record.context.agent_definition_id === agent.agent_definition_id &&
    record.context.expected_revision === agent.revision &&
    record.context.candidate_digest === agent.candidate_digest
  );
}

export function setupWrite(
  agent: SavedAgent,
  revision: number,
): ToolSetupWrite {
  if (
    !Number.isSafeInteger(revision) ||
    revision < 0 ||
    !Number.isSafeInteger(agent.revision)
  )
    throw new Error("Invalid saved context revision");
  return validateSpecialistContract("AgentToolSetupWrite", {
    expected_setup_revision: revision,
    context: {
      agent_definition_id: agent.agent_definition_id,
      expected_revision: agent.revision,
      candidate_digest: agent.candidate_digest,
      return_step: "tools_and_knowledge",
      installation: null,
    },
  });
}
