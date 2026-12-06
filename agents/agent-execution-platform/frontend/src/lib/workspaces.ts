import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";

const names = [
  "CloudWorkspace",
  "CloudWorkspaceCreate",
  "CloudWorkspacePage",
  "WorkspaceLifecycleCommand",
  "WorkOperation",
] as const;
export type WorkspaceContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
export type WorkspaceScope = {
  tenant: string;
  project: string;
  principal: string;
};
export type CloudWorkspace = WorkspaceContracts["CloudWorkspace"];
export function workspaceSuspendCommand(workspace: CloudWorkspace) {
  if (
    workspace.state !== "active" ||
    workspace.lifecycle_revision !== 0 ||
    workspace.visibility !== "private" ||
    workspace.head_revision_id !== null ||
    workspace.accepted_specification_head !== null
  )
    throw new Error("Only empty private workspaces can request suspension");
  return validate("WorkspaceLifecycleCommand", {
    action: "suspend",
    expected_head_revision_id: workspace.head_revision_id,
    expected_lifecycle_revision: workspace.lifecycle_revision,
    active_work_disposition: "reject_if_active",
  });
}
export function workOperationPath(scope: WorkspaceScope, identity: string) {
  if (!workspaceIdentity(identity)) throw new Error("Invalid work operation");
  workspacePath(scope);
  const encode = (value: string) =>
    encodeURIComponent(value).replace(
      /[!'()*]/g,
      (character) => "%" + character.charCodeAt(0).toString(16).toUpperCase(),
    );
  return `/v1/tenants/${encode(scope.tenant)}/projects/${encode(scope.project)}/work-operations/${encode(identity)}`;
}
export function validateWorkspaceSuspended(
  value: unknown,
  scope: WorkspaceScope,
  workspace: CloudWorkspace,
  location?: string | null,
) {
  const operation = validate("WorkOperation", value);
  if (
    operation.tenant_id !== scope.tenant ||
    operation.application_project_id !== scope.project ||
    operation.originating_principal_id !== scope.principal ||
    operation.target_id !== workspace.cloud_workspace_id ||
    operation.kind !== "workspace_lifecycle" ||
    operation.originating_operation_id !== "change_workspace_lifecycle" ||
    operation.state !== "succeeded" ||
    operation.result_artifact_id !== null ||
    operation.reason_code !== null ||
    operation.created_at !== operation.updated_at ||
    (location !== undefined &&
      location !== workOperationPath(scope, operation.operation_id))
  )
    throw new Error("Workspace suspension receipt differs");
  return operation;
}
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
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);

function validate<Name extends keyof WorkspaceContracts>(
  name: Name,
  value: unknown,
): WorkspaceContracts[Name] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid workspace contract");
  return value as WorkspaceContracts[Name];
}
export function workspaceIdentity(value: string): boolean {
  return (
    value.length > 0 &&
    Array.from(value).length <= 512 &&
    value !== "." &&
    value !== ".." &&
    !value.includes("/") &&
    !value.includes("\\") &&
    !Array.from(value).some(
      (character) =>
        character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127,
    )
  );
}
export function workspacePath(
  scope: WorkspaceScope,
  identity?: string,
): string {
  if (
    ![
      scope.tenant,
      scope.project,
      scope.principal,
      ...(identity === undefined ? [] : [identity]),
    ].every(workspaceIdentity)
  )
    throw new Error("Invalid workspace path");
  return (
    `/v1/tenants/${encodeURIComponent(scope.tenant)}/projects/${encodeURIComponent(scope.project)}/workspaces` +
    (identity === undefined ? "" : `/${encodeURIComponent(identity)}`)
  );
}
export function workspaceSubmission(name: string) {
  if (!name.trim() || name.includes("\0"))
    throw new Error("Enter a workspace name");
  return validate("CloudWorkspaceCreate", { name });
}
export function validateWorkspace(
  value: unknown,
  scope: WorkspaceScope,
  identity?: string,
): CloudWorkspace {
  const record = validate("CloudWorkspace", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.application_project_id !== scope.project ||
    record.owner_principal_id !== scope.principal ||
    !workspaceIdentity(record.cloud_workspace_id) ||
    (identity !== undefined && record.cloud_workspace_id !== identity) ||
    !Number.isSafeInteger(record.lifecycle_revision) ||
    !Number.isSafeInteger(record.capability_selection_revision)
  )
    throw new Error("Workspace ownership or identity mismatch");
  return record;
}
export function validateWorkspacePage(
  value: unknown,
  scope: WorkspaceScope,
  after: string | null,
) {
  const page = validate("CloudWorkspacePage", value);
  page.items.forEach((item) => validateWorkspace(item, scope));
  if (
    new Set(page.items.map((item) => item.cloud_workspace_id)).size !==
      page.items.length ||
    (page.next_cursor !== null &&
      (!page.items.length || page.next_cursor === after))
  )
    throw new Error("Invalid workspace page");
  return page;
}
export function validateWorkspaceCreated(
  value: unknown,
  scope: WorkspaceScope,
  name: string,
) {
  const record = validateWorkspace(value, scope);
  if (
    record.name !== name ||
    record.state !== "active" ||
    record.lifecycle_revision !== 0 ||
    record.capability_selection_revision !== 1 ||
    record.head_revision_id !== null ||
    record.accepted_specification_head !== null
  )
    throw new Error("Workspace creation response differs");
  return record;
}
