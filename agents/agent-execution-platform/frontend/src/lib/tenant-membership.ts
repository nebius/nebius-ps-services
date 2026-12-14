import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { SessionView } from "./contracts";
import type {
  AccessContracts,
  AccessGroup,
  AccessMember,
  AccessRole,
  AccessAssignment,
  MemberCandidate,
} from "./project-access";
import { candidateQuery, validateCandidates } from "./project-access";
import schema from "./generated/runtime.schema.json";
import { opaqueIdentity } from "./session-outcomes";
import type { components } from "./generated/api";

export type TenantProject = components["schemas"]["AccessProject"];
type TenantContracts = AccessContracts &
  Pick<components["schemas"], "AccessProject" | "AccessProjectPage">;

export type TenantScope = { tenant: string; principal: string };
export type TenantCommand =
  | { kind: "create"; body: AccessContracts["AccessGroupCreate"] }
  | {
      kind: "rename";
      group: string;
      body: AccessContracts["AccessGroupUpdate"];
    }
  | {
      kind: "membership";
      group: string;
      body: AccessContracts["AccessMembershipCommand"];
    }
  | { kind: "grant"; body: AccessContracts["AccessRoleAssignmentCreate"] }
  | {
      kind: "revoke";
      assignment: AccessAssignment;
      body: AccessContracts["AccessRevisionCommand"];
    };
const names = [
  "AccessGroup",
  "AccessGroupCreate",
  "AccessGroupUpdate",
  "AccessGroupPage",
  "AccessMembershipPage",
  "AccessMembershipCommand",
  "AccessMutationReceipt",
  "AccessRole",
  "AccessRolePage",
  "AccessRoleAssignment",
  "AccessRoleAssignmentCreate",
  "AccessRoleAssignmentPage",
  "AccessRevisionCommand",
  "AccessProject",
  "AccessProjectPage",
] as const;
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: "#/$defs/" + name }),
  ]),
);
function validate<N extends (typeof names)[number]>(
  name: N,
  value: unknown,
): TenantContracts[N] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid tenant membership contract");
  return value as TenantContracts[N];
}
function integer(value: number, increment = false) {
  return (
    Number.isSafeInteger(value) &&
    value >= 0 &&
    (!increment || value < Number.MAX_SAFE_INTEGER)
  );
}
function text(value: string) {
  return !Array.from(value).some((character) => {
    const point = character.codePointAt(0)!;
    return point >= 0xd800 && point <= 0xdfff;
  });
}
function literalName(value: string) {
  return (
    text(value) &&
    !value.includes("\0") &&
    Array.from(value).length >= 1 &&
    Array.from(value).length <= 512
  );
}
// Match the API's quote(component, safe="") convention, including these five
// characters that encodeURIComponent intentionally leaves literal.
function component(value: string) {
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (character) => "%" + character.charCodeAt(0).toString(16).toUpperCase(),
  );
}
export function tenantScope(session: SessionView | null): TenantScope | null {
  if (
    !session ||
    session.access_state !== "active" ||
    !session.tenant_id ||
    !session.principal_id ||
    !session.governance_permissions.includes("tenant.access.manage") ||
    ![session.tenant_id, session.principal_id].every(opaqueIdentity)
  )
    return null;
  return { tenant: session.tenant_id, principal: session.principal_id };
}
function base(scope: TenantScope) {
  if (![scope.tenant, scope.principal].every(opaqueIdentity))
    throw new Error("Invalid tenant scope");
  return "/v1/tenants/" + component(scope.tenant) + "/access";
}
export function tenantMembersPath(scope: TenantScope) {
  base(scope);
  return "/t/" + component(scope.tenant) + "/settings/members";
}
export function groupsPath(scope: TenantScope) {
  return base(scope) + "/groups";
}
export function groupPath(scope: TenantScope, group: string) {
  if (!opaqueIdentity(group)) throw new Error("Invalid tenant group");
  return groupsPath(scope) + "/" + component(group);
}
export function membersPath(scope: TenantScope, group: string) {
  return groupPath(scope, group) + "/members";
}
export function rolesPath(scope: TenantScope) {
  return base(scope) + "/roles";
}
export function assignmentsPath(scope: TenantScope) {
  return base(scope) + "/role-assignments";
}
export function assignmentPath(scope: TenantScope, id: string) {
  if (!opaqueIdentity(id)) throw new Error("Invalid assignment identity");
  return assignmentsPath(scope) + "/" + component(id);
}
export function projectsPath(scope: TenantScope) {
  base(scope);
  return "/v1/tenants/" + component(scope.tenant) + "/projects";
}
export function candidatesPath(scope: TenantScope, query: string) {
  return (
    base(scope) +
    "/member-candidates?" +
    new URLSearchParams({ query: candidateQuery(query), limit: "20" })
  );
}
function groupIdentity(group: AccessGroup, scope: TenantScope) {
  return (
    group.tenant_id === scope.tenant &&
    group.owner_scope.kind === "tenant" &&
    group.owner_scope.application_project_id === null &&
    opaqueIdentity(group.group_id) &&
    integer(group.revision) &&
    literalName(group.name)
  );
}
function pageIdentity(
  items: string[],
  next: string | null,
  after: string | null,
) {
  return (
    items.length <= 50 &&
    new Set(items).size === items.length &&
    (next === null || (items.length > 0 && next !== after))
  );
}
export function validateGroups(
  value: unknown,
  scope: TenantScope,
  after: string | null,
) {
  const page = validate("AccessGroupPage", value);
  if (
    !page.items.every((group) => groupIdentity(group, scope)) ||
    !pageIdentity(
      page.items.map((item) => item.group_id),
      page.next_cursor,
      after,
    )
  )
    throw new Error("Invalid tenant group page");
  return page;
}
export function validateMembers(
  value: unknown,
  scope: TenantScope,
  group: string,
  after: string | null,
) {
  const page = validate("AccessMembershipPage", value);
  if (
    !page.items.every(
      (item) =>
        item.tenant_id === scope.tenant &&
        item.group_id === group &&
        opaqueIdentity(item.user_id) &&
        integer(item.revision) &&
        text(item.display_name),
    ) ||
    !pageIdentity(
      page.items.map((item) => item.user_id),
      page.next_cursor,
      after,
    )
  )
    throw new Error("Invalid tenant member page");
  return page;
}
function roleIdentity(role: AccessRole, scope: TenantScope) {
  return (
    ((role.kind === "builtin" && role.tenant_id === null) ||
      (role.kind === "custom" && role.tenant_id === scope.tenant)) &&
    (role.scope === "tenant" || role.scope === "project") &&
    opaqueIdentity(role.role_id) &&
    integer(role.revision) &&
    literalName(role.name)
  );
}
function projectIdentity(project: TenantProject, scope: TenantScope) {
  return (
    project.tenant_id === scope.tenant &&
    opaqueIdentity(project.application_project_id) &&
    literalName(project.display_name) &&
    integer(project.revision) &&
    integer(project.authorization_revision)
  );
}
function assignmentIdentity(assignment: AccessAssignment, scope: TenantScope) {
  return (
    assignment.tenant_id === scope.tenant &&
    [assignment.assignment_id, assignment.group_id, assignment.role_id].every(
      opaqueIdentity,
    ) &&
    integer(assignment.revision) &&
    ((assignment.scope.kind === "tenant" &&
      assignment.scope.application_project_id === null) ||
      (assignment.scope.kind === "project" &&
        assignment.scope.application_project_id !== null &&
        opaqueIdentity(assignment.scope.application_project_id)))
  );
}
export function validateRoles(
  value: unknown,
  scope: TenantScope,
  after: string | null,
) {
  const page = validate("AccessRolePage", value);
  if (
    !page.items.every((item) => roleIdentity(item, scope)) ||
    !pageIdentity(
      page.items.map((item) => item.role_id),
      page.next_cursor,
      after,
    )
  )
    throw new Error("Invalid tenant role page");
  return page;
}
export function validateProjects(
  value: unknown,
  scope: TenantScope,
  after: string | null,
) {
  const page = validate("AccessProjectPage", value);
  if (
    !page.items.every((item) => projectIdentity(item, scope)) ||
    !pageIdentity(
      page.items.map((item) => item.application_project_id),
      page.next_cursor,
      after,
    )
  )
    throw new Error("Invalid tenant project page");
  return page;
}
export function validateAssignments(
  value: unknown,
  scope: TenantScope,
  after: string | null,
) {
  const page = validate("AccessRoleAssignmentPage", value);
  if (
    !page.items.every((item) => assignmentIdentity(item, scope)) ||
    !pageIdentity(
      page.items.map((item) => item.assignment_id),
      page.next_cursor,
      after,
    )
  )
    throw new Error("Invalid tenant assignment page");
  return page;
}
export function grantRoleCommand(
  scope: TenantScope,
  group: AccessGroup,
  role: AccessRole,
  project: TenantProject | null,
): Extract<TenantCommand, { kind: "grant" }> {
  validate("AccessGroup", group);
  validate("AccessRole", role);
  if (!groupIdentity(group, scope) || !roleIdentity(role, scope))
    throw new Error("Invalid named group or role");
  if (role.scope === "project") {
    if (!project) throw new Error("Select a current named project");
    validate("AccessProject", project);
    if (!projectIdentity(project, scope))
      throw new Error("Invalid named project");
  } else if (project !== null)
    throw new Error("Tenant roles have no project target");
  return {
    kind: "grant",
    body: validate("AccessRoleAssignmentCreate", {
      group_id: group.group_id,
      role_id: role.role_id,
      scope: {
        kind: role.scope,
        application_project_id: project?.application_project_id ?? null,
      },
    }),
  };
}
export function revokeRoleCommand(
  scope: TenantScope,
  group: AccessGroup,
  role: AccessRole,
  project: TenantProject | null,
  assignment: AccessAssignment,
): Extract<TenantCommand, { kind: "revoke" }> {
  const grant = grantRoleCommand(scope, group, role, project);
  validate("AccessRoleAssignment", assignment);
  if (
    !assignmentIdentity(assignment, scope) ||
    !integer(assignment.revision, true) ||
    assignment.group_id !== grant.body.group_id ||
    assignment.role_id !== grant.body.role_id ||
    assignment.scope.kind !== grant.body.scope.kind ||
    assignment.scope.application_project_id !==
      grant.body.scope.application_project_id
  )
    throw new Error("Assignment differs from current named selection");
  return {
    kind: "revoke",
    assignment,
    body: validate("AccessRevisionCommand", {
      expected_revision: assignment.revision,
    }),
  };
}
export function membershipCommand(
  scope: TenantScope,
  group: AccessGroup,
  person: MemberCandidate | AccessMember,
  member: boolean,
): Extract<TenantCommand, { kind: "membership" }> {
  if (!groupIdentity(group, scope))
    throw new Error("Invalid selected tenant group");
  let revision = 0;
  if (member)
    validateCandidates({
      items: [{ user_id: person.user_id, display_name: person.display_name }],
    });
  else {
    if (!("revision" in person)) throw new Error("Select a current member");
    validateMembers(
      { items: [person], next_cursor: null },
      scope,
      group.group_id,
      null,
    );
    if (!integer(person.revision, true))
      throw new Error("Invalid membership revision");
    revision = person.revision;
  }
  return {
    kind: "membership",
    group: group.group_id,
    body: validate("AccessMembershipCommand", {
      user_id: person.user_id,
      member,
      expected_revision: revision,
    }),
  };
}
export function createGroupCommand(
  scope: TenantScope,
  name: string,
): Extract<TenantCommand, { kind: "create" }> {
  base(scope);
  if (!literalName(name)) throw new Error("Invalid literal group name");
  return { kind: "create", body: validate("AccessGroupCreate", { name }) };
}
export function renameGroupCommand(
  scope: TenantScope,
  group: AccessGroup,
  name: string,
): Extract<TenantCommand, { kind: "rename" }> {
  base(scope);
  if (
    !groupIdentity(group, scope) ||
    !integer(group.revision, true) ||
    !literalName(name)
  )
    throw new Error("Invalid selected group or name");
  return {
    kind: "rename",
    group: group.group_id,
    body: validate("AccessGroupUpdate", {
      name,
      expected_revision: group.revision,
    }),
  };
}
export function commandPath(scope: TenantScope, command: TenantCommand) {
  switch (command.kind) {
    case "create":
      return groupsPath(scope);
    case "rename":
      return groupPath(scope, command.group);
    case "membership":
      return membersPath(scope, command.group);
    case "grant":
      return assignmentsPath(scope);
    case "revoke":
      return (
        assignmentPath(scope, command.assignment.assignment_id) + "/revoke"
      );
  }
}
export function validateReceipt(
  value: unknown,
  location: string | null,
  scope: TenantScope,
  command: TenantCommand,
) {
  if (command.kind === "grant") {
    const assignment = validate("AccessRoleAssignment", value);
    if (
      !assignmentIdentity(assignment, scope) ||
      assignment.revision !== 1 ||
      assignment.group_id !== command.body.group_id ||
      assignment.role_id !== command.body.role_id ||
      assignment.scope.kind !== command.body.scope.kind ||
      assignment.scope.application_project_id !==
        command.body.scope.application_project_id ||
      location !== assignmentPath(scope, assignment.assignment_id)
    )
      throw new Error("Assignment receipt differs from command");
    return;
  }
  if (command.kind === "revoke") {
    const receipt = validate("AccessMutationReceipt", value);
    if (
      receipt.resource_id !== command.assignment.assignment_id ||
      !integer(receipt.revision) ||
      !integer(receipt.authorization_revision) ||
      receipt.revision !== command.body.expected_revision + 1 ||
      location !== assignmentPath(scope, command.assignment.assignment_id)
    )
      throw new Error("Revocation receipt differs from command");
    return;
  }
  if (command.kind !== "membership") {
    const group = validate("AccessGroup", value);
    if (
      !groupIdentity(group, scope) ||
      group.name !== command.body.name ||
      group.revision !==
        (command.kind === "create" ? 1 : command.body.expected_revision + 1) ||
      (command.kind === "rename" && group.group_id !== command.group) ||
      location !== groupPath(scope, group.group_id)
    )
      throw new Error("Group receipt differs from command");
    return;
  }
  const receipt = validate("AccessMutationReceipt", value);
  if (
    receipt.resource_id !== command.group ||
    !integer(receipt.revision) ||
    receipt.revision === 0 ||
    !integer(receipt.authorization_revision) ||
    (!command.body.member &&
      receipt.revision !== command.body.expected_revision + 1) ||
    location !== membersPath(scope, command.group)
  )
    throw new Error("Membership receipt differs from command");
}
