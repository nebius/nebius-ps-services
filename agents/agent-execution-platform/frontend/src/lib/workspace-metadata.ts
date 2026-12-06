import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import { workspacePath } from "./workspaces";
import type { WorkspaceScope } from "./workspaces";

export type WorkspaceMembership = components["schemas"]["WorkspaceMembership"];
export type WorkspaceCapabilitySelection =
  components["schemas"]["WorkspaceCapabilitySelection"];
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
const membership = ajv.compile({
  ...schema,
  $ref: "#/$defs/WorkspaceMembership",
});
const selection = ajv.compile({
  ...schema,
  $ref: "#/$defs/WorkspaceCapabilitySelection",
});

export function workspaceMetadataPath(
  scope: WorkspaceScope,
  identity: string,
  part: "members" | "capability-selection",
) {
  const base = workspacePath(scope, identity);
  if (
    part === "members" &&
    ![scope.tenant, scope.project, identity].every(
      (value) => /^[A-Za-z0-9_-]{1,512}$/.test(value) && !value.endsWith("\n"),
    )
  )
    throw new Error("Unsupported workspace membership path");
  return `${base}/${part}`;
}

function scoped(
  value: WorkspaceMembership | WorkspaceCapabilitySelection,
  scope: WorkspaceScope,
  identity: string,
) {
  workspacePath(scope, identity);
  if (
    value.tenant_id !== scope.tenant ||
    value.application_project_id !== scope.project ||
    value.cloud_workspace_id !== identity ||
    !Number.isSafeInteger(value.revision)
  )
    throw new Error("Workspace metadata scope mismatch");
}

export function validateWorkspaceMembership(
  value: unknown,
  scope: WorkspaceScope,
  identity: string,
): WorkspaceMembership {
  if (!membership(value)) throw new Error("Invalid workspace membership");
  const record = value as WorkspaceMembership;
  scoped(record, scope, identity);
  if (
    new Set(record.members.map((item) => item.principal_id)).size !==
    record.members.length
  )
    throw new Error("Duplicate workspace member");
  return record;
}

export function validateWorkspaceCapabilitySelection(
  value: unknown,
  scope: WorkspaceScope,
  identity: string,
  selectedRevision: number,
): WorkspaceCapabilitySelection {
  if (!selection(value)) throw new Error("Invalid saved capability selection");
  const record = value as WorkspaceCapabilitySelection;
  scoped(record, scope, identity);
  if (
    !Number.isSafeInteger(selectedRevision) ||
    record.revision !== selectedRevision ||
    !Number.isSafeInteger(record.denial_generation) ||
    record.tool_selections.some(
      (item) =>
        item.connection_binding !== null &&
        !Number.isSafeInteger(item.connection_binding.configuration_revision),
    )
  )
    throw new Error("Saved capability selection revision mismatch");
  return record;
}
