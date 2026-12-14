import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import type { SessionView } from "./contracts";
import { opaqueIdentity } from "./session-outcomes";

const names = [
  "AccessGroup",
  "AccessGroupCreate",
  "AccessGroupUpdate",
  "AccessGroupPage",
  "AccessRole",
  "AccessRolePage",
  "AccessRoleAssignment",
  "AccessRoleAssignmentCreate",
  "AccessRoleAssignmentPage",
  "AccessRevisionCommand",
  "AccessMutationReceipt",
  "AccessMembershipPage",
  "AccessMembership",
  "AccessMembershipCommand",
  "ProjectMemberCandidatePage",
  "ProjectMemberCandidate",
] as const;
export type AccessContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
export type AccessGroup = AccessContracts["AccessGroup"];
export type AccessRole = AccessContracts["AccessRole"];
export type AccessAssignment = AccessContracts["AccessRoleAssignment"];
export type AccessMember = AccessContracts["AccessMembership"];
export type MemberCandidate = AccessContracts["ProjectMemberCandidate"];
export type AccessScope = {
  tenant: string;
  project: string;
  principal: string;
};
export type Catalog = "groups" | "roles" | "role-assignments";
export type AccessCommand =
  | { kind: "create"; body: AccessContracts["AccessGroupCreate"] }
  | { kind: "rename"; id: string; body: AccessContracts["AccessGroupUpdate"] }
  | { kind: "grant"; body: AccessContracts["AccessRoleAssignmentCreate"] }
  | {
      kind: "revoke";
      id: string;
      body: AccessContracts["AccessRevisionCommand"];
    }
  | {
      kind: "add-member" | "remove-member";
      id: string;
      body: AccessContracts["AccessMembershipCommand"];
    };
export type AccessItem = AccessGroup | AccessRole | AccessAssignment;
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
function validate<N extends keyof AccessContracts>(
  name: N,
  value: unknown,
): AccessContracts[N] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid project access contract");
  return value as AccessContracts[N];
}
export function accessScope(
  session: SessionView | null,
  selected: string,
): AccessScope | null {
  if (
    !session ||
    session.access_state !== "active" ||
    !session.tenant_id ||
    !session.principal_id ||
    session.project_permissions?.application_project_id !== selected ||
    !session.project_permissions.permissions.includes(
      "project.access.manage",
    ) ||
    ![session.tenant_id, session.principal_id, selected].every(opaqueIdentity)
  )
    return null;
  return {
    tenant: session.tenant_id,
    project: selected,
    principal: session.principal_id,
  };
}
function encodedComponent(value: string): string {
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (character) => "%" + character.charCodeAt(0).toString(16).toUpperCase(),
  );
}
export function accessSettingsPath(scope: AccessScope): string {
  basePath(scope);
  return (
    "/t/" +
    encodedComponent(scope.tenant) +
    "/p/" +
    encodedComponent(scope.project) +
    "/settings/access"
  );
}
function basePath(scope: AccessScope): string {
  if (![scope.tenant, scope.project, scope.principal].every(opaqueIdentity))
    throw new Error("Invalid project access scope");
  return (
    "/v1/tenants/" +
    encodedComponent(scope.tenant) +
    "/projects/" +
    encodedComponent(scope.project) +
    "/access"
  );
}
export function accessPath(
  scope: AccessScope,
  catalog: Catalog,
  id?: string,
): string {
  if (id !== undefined && !opaqueIdentity(id))
    throw new Error("Invalid access identity");
  return (
    basePath(scope) +
    "/" +
    catalog +
    (id === undefined ? "" : "/" + encodedComponent(id))
  );
}
function revision(value: number, increment = false): boolean {
  return (
    Number.isSafeInteger(value) &&
    value >= 0 &&
    (!increment || value < Number.MAX_SAFE_INTEGER)
  );
}
function projectScope(
  value: AccessContracts["AccessGroup"]["owner_scope"],
  scope: AccessScope,
) {
  return (
    value.kind === "project" && value.application_project_id === scope.project
  );
}
function scalarText(value: string): boolean {
  return !Array.from(value).some((c) => {
    const point = c.codePointAt(0)!;
    return point >= 0xd800 && point <= 0xdfff;
  });
}
export function validateGroup(value: unknown, scope: AccessScope): AccessGroup {
  const item = validate("AccessGroup", value);
  if (
    item.tenant_id !== scope.tenant ||
    !projectScope(item.owner_scope, scope) ||
    !opaqueIdentity(item.group_id) ||
    !revision(item.revision) ||
    !scalarText(item.name)
  )
    throw new Error("Invalid project group ownership");
  return item;
}
export function validateRole(value: unknown, scope: AccessScope): AccessRole {
  const item = validate("AccessRole", value);
  if (
    !(
      (item.kind === "builtin" && item.tenant_id === null) ||
      (item.kind === "custom" && item.tenant_id === scope.tenant)
    ) ||
    item.scope !== "project" ||
    !opaqueIdentity(item.role_id) ||
    !revision(item.revision) ||
    !scalarText(item.name)
  )
    throw new Error("Invalid project role");
  return item;
}
export function validateAssignment(
  value: unknown,
  scope: AccessScope,
): AccessAssignment {
  const item = validate("AccessRoleAssignment", value);
  if (
    item.tenant_id !== scope.tenant ||
    !projectScope(item.scope, scope) ||
    ![item.assignment_id, item.group_id, item.role_id].every(opaqueIdentity) ||
    !revision(item.revision)
  )
    throw new Error("Invalid project assignment ownership");
  return item;
}
export function itemIdentity(item: AccessItem): string {
  return "assignment_id" in item
    ? item.assignment_id
    : "group_id" in item
      ? item.group_id
      : item.role_id;
}
export function validateAccessPage(
  value: unknown,
  scope: AccessScope,
  catalog: Catalog,
  after: string | null,
) {
  const name =
    catalog === "groups"
      ? "AccessGroupPage"
      : catalog === "roles"
        ? "AccessRolePage"
        : "AccessRoleAssignmentPage";
  const page = validate(name, value);
  for (const item of page.items) {
    if (catalog === "groups") validateGroup(item, scope);
    else if (catalog === "roles") validateRole(item, scope);
    else validateAssignment(item, scope);
  }
  if (
    new Set(page.items.map(itemIdentity)).size !== page.items.length ||
    (page.next_cursor !== null &&
      (!page.items.length || page.next_cursor === after))
  )
    throw new Error("Invalid access catalog page");
  return page;
}
export function groupCommand(name: string, group?: AccessGroup): AccessCommand {
  if (!scalarText(name)) throw new Error("Invalid group name");
  if (!group)
    return { kind: "create", body: validate("AccessGroupCreate", { name }) };
  if (!opaqueIdentity(group.group_id) || !revision(group.revision, true))
    throw new Error("Invalid group revision");
  return {
    kind: "rename",
    id: group.group_id,
    body: validate("AccessGroupUpdate", {
      name,
      expected_revision: group.revision,
    }),
  };
}
export function grantCommand(
  scope: AccessScope,
  group: AccessGroup,
  role: AccessRole,
): AccessCommand {
  validateGroup(group, scope);
  validateRole(role, scope);
  return {
    kind: "grant",
    body: validate("AccessRoleAssignmentCreate", {
      group_id: group.group_id,
      role_id: role.role_id,
      scope: { kind: "project", application_project_id: scope.project },
    }),
  };
}
export function revokeCommand(
  scope: AccessScope,
  assignment: AccessAssignment,
): AccessCommand {
  validateAssignment(assignment, scope);
  if (!revision(assignment.revision, true))
    throw new Error("Invalid assignment revision");
  return {
    kind: "revoke",
    id: assignment.assignment_id,
    body: validate("AccessRevisionCommand", {
      expected_revision: assignment.revision,
    }),
  };
}
export function membersPath(scope: AccessScope, group: string): string {
  return accessPath(scope, "groups", group) + "/members";
}
export function candidateQuery(query: string): string {
  if (query.length > 240 || !scalarText(query))
    throw new Error("Invalid candidate search");
  const length = Array.from(query).length;
  if (length < 3 || length > 120) throw new Error("Invalid candidate search");
  return query;
}
export function candidatesPath(scope: AccessScope, query: string): string {
  return (
    basePath(scope) +
    "/member-candidates?" +
    new URLSearchParams({
      query: candidateQuery(query),
      limit: "20",
    })
  );
}
export function validateMember(
  value: unknown,
  scope: AccessScope,
  group: string,
): AccessMember {
  const item = validate("AccessMembership", value);
  membersPath(scope, group);
  if (
    item.tenant_id !== scope.tenant ||
    item.group_id !== group ||
    !opaqueIdentity(item.user_id) ||
    !revision(item.revision) ||
    !scalarText(item.display_name)
  )
    throw new Error("Invalid member ownership");
  return item;
}
function validateCandidate(value: unknown): MemberCandidate {
  const item = validate("ProjectMemberCandidate", value);
  if (!opaqueIdentity(item.user_id) || !scalarText(item.display_name))
    throw new Error("Invalid member candidate");
  return item;
}
export function validateMembersPage(
  value: unknown,
  scope: AccessScope,
  group: string,
  after: string | null,
) {
  const page = validate("AccessMembershipPage", value);
  page.items.forEach((item) => validateMember(item, scope, group));
  if (
    page.items.length > 50 ||
    new Set(page.items.map((item) => item.user_id)).size !==
      page.items.length ||
    (page.next_cursor !== null &&
      (!page.items.length || page.next_cursor === after))
  )
    throw new Error("Invalid member page");
  return page;
}
export function validateCandidates(value: unknown) {
  const page = validate("ProjectMemberCandidatePage", value);
  page.items.forEach(validateCandidate);
  if (
    page.items.length > 20 ||
    new Set(page.items.map((item) => item.user_id)).size !== page.items.length
  )
    throw new Error("Invalid candidate page");
  return page;
}
export function addMemberCommand(
  scope: AccessScope,
  group: AccessGroup,
  candidate: MemberCandidate,
): AccessCommand {
  validateGroup(group, scope);
  validateCandidate(candidate);
  return {
    kind: "add-member",
    id: group.group_id,
    body: validate("AccessMembershipCommand", {
      user_id: candidate.user_id,
      member: true,
      expected_revision: 0,
    }),
  };
}
export function removeMemberCommand(
  scope: AccessScope,
  group: AccessGroup,
  member: AccessMember,
): AccessCommand {
  validateGroup(group, scope);
  validateMember(member, scope, group.group_id);
  if (!revision(member.revision, true))
    throw new Error("Invalid member revision");
  return {
    kind: "remove-member",
    id: group.group_id,
    body: validate("AccessMembershipCommand", {
      user_id: member.user_id,
      member: false,
      expected_revision: member.revision,
    }),
  };
}
export function commandPath(
  scope: AccessScope,
  command: AccessCommand,
): string {
  switch (command.kind) {
    case "create":
      return accessPath(scope, "groups");
    case "rename":
      return accessPath(scope, "groups", command.id);
    case "grant":
      return accessPath(scope, "role-assignments");
    case "revoke":
      return accessPath(scope, "role-assignments", command.id) + "/revoke";
    case "add-member":
    case "remove-member":
      return membersPath(scope, command.id);
  }
}
export function validateAccessResult(
  value: unknown,
  location: string | null,
  scope: AccessScope,
  command: AccessCommand,
): void {
  let expectedLocation: string;
  if (command.kind === "create" || command.kind === "rename") {
    const item = validateGroup(value, scope);
    if (
      item.name !== command.body.name ||
      item.revision !==
        (command.kind === "create" ? 1 : command.body.expected_revision + 1) ||
      (command.kind === "rename" && item.group_id !== command.id)
    )
      throw new Error("Group response differs from command");
    expectedLocation = accessPath(scope, "groups", item.group_id);
  } else if (command.kind === "grant") {
    const item = validateAssignment(value, scope);
    if (
      item.group_id !== command.body.group_id ||
      item.role_id !== command.body.role_id ||
      item.revision !== 1
    )
      throw new Error("Assignment response differs from command");
    expectedLocation = accessPath(
      scope,
      "role-assignments",
      item.assignment_id,
    );
  } else if (command.kind === "revoke") {
    const item = validate("AccessMutationReceipt", value);
    if (
      item.resource_id !== command.id ||
      item.revision !== command.body.expected_revision + 1 ||
      !revision(item.revision) ||
      !revision(item.authorization_revision)
    )
      throw new Error("Revocation receipt differs from command");
    expectedLocation = accessPath(scope, "role-assignments", command.id);
  } else {
    const item = validate("AccessMutationReceipt", value);
    if (
      item.resource_id !== command.id ||
      !revision(item.revision) ||
      item.revision === 0 ||
      !revision(item.authorization_revision) ||
      (command.kind === "remove-member" &&
        item.revision !== command.body.expected_revision + 1)
    )
      throw new Error("Membership receipt differs from command");
    expectedLocation = membersPath(scope, command.id);
  }
  if (location !== expectedLocation)
    throw new Error("Invalid access receipt location");
}
