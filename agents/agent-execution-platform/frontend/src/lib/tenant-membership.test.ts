import { expect, it } from "vitest";
import {
  groupsPath,
  groupPath,
  commandPath,
  createGroupCommand,
  renameGroupCommand,
  membersPath,
  validateGroups,
  validateMembers,
  membershipCommand,
  validateReceipt,
  rolesPath,
  projectsPath,
  assignmentsPath,
  assignmentPath,
  validateRoles,
  validateProjects,
  validateAssignments,
  grantRoleCommand,
  revokeRoleCommand,
} from "./tenant-membership";
import type { TenantProject } from "./tenant-membership";
import type {
  AccessGroup,
  AccessMember,
  AccessRole,
  AccessAssignment,
} from "./project-access";

const scope = { tenant: "tenant", principal: "admin" };
const group: AccessGroup = {
  tenant_id: "tenant",
  group_id: "group",
  name: "Team",
  revision: 2,
  owner_scope: { kind: "tenant", application_project_id: null },
};
const member: AccessMember = {
  tenant_id: "tenant",
  group_id: "group",
  user_id: "person",
  display_name: "Name",
  revision: 3,
};
const projectRole: AccessRole = {
  tenant_id: null,
  role_id: "approver",
  name: "Approver",
  kind: "builtin",
  scope: "project",
  permissions: ["approval.decide", "project.view"],
  revision: 0,
};
const tenantRole: AccessRole = {
  tenant_id: null,
  role_id: "tenant-administrator",
  name: "Tenant Administrator",
  kind: "builtin",
  scope: "tenant",
  permissions: [
    "tenant.access.manage",
    "tenant.federation.manage",
    "tenant.audit.read",
    "tenant.projects.create",
    "tenant.projects.manage",
    "tenant.tools.manage",
  ],
  revision: 0,
};
const project: TenantProject = {
  tenant_id: "tenant",
  application_project_id: "named-project",
  display_name: "Named project",
  status: "suspended",
  revision: 1,
  authorization_revision: 1,
  creation_receipt_id: "receipt",
  execution_binding_id: null,
  blocking_codes: [],
};
const assignment: AccessAssignment = {
  tenant_id: "tenant",
  assignment_id: "assignment",
  group_id: "group",
  role_id: "approver",
  scope: { kind: "project", application_project_id: "named-project" },
  revision: 3,
};

it("keeps tenant group ownership distinct from explicit role target scope", () => {
  expect(grantRoleCommand(scope, group, tenantRole, null).body).toEqual({
    group_id: "group",
    role_id: "tenant-administrator",
    scope: { kind: "tenant", application_project_id: null },
  });
  expect(grantRoleCommand(scope, group, projectRole, project).body).toEqual({
    group_id: "group",
    role_id: "approver",
    scope: { kind: "project", application_project_id: "named-project" },
  });
  expect(() => grantRoleCommand(scope, group, tenantRole, project)).toThrow();
  expect(() => grantRoleCommand(scope, group, projectRole, null)).toThrow();
  expect(() =>
    grantRoleCommand(scope, group, projectRole, {
      ...project,
      tenant_id: "foreign",
    }),
  ).toThrow();
  expect(() =>
    grantRoleCommand(
      scope,
      {
        ...group,
        owner_scope: {
          kind: "project",
          application_project_id: "named-project",
        },
      },
      projectRole,
      project,
    ),
  ).toThrow();
});
it("uses only the existing tenant catalogs and quoted assignment resource", () => {
  expect(rolesPath(scope)).toBe("/v1/tenants/tenant/access/roles");
  expect(projectsPath(scope)).toBe("/v1/tenants/tenant/projects");
  expect(
    commandPath(scope, grantRoleCommand(scope, group, tenantRole, null)),
  ).toBe(assignmentsPath(scope));
  const odd = { ...scope, tenant: "t!'()*😀" };
  expect(assignmentPath(odd, "a!'()*😀")).toBe(
    "/v1/tenants/t%21%27%28%29%2A%F0%9F%98%80/access/role-assignments/a%21%27%28%29%2A%F0%9F%98%80",
  );
});
it.each([
  { ...projectRole, role_id: "unknown" },
  { ...projectRole, kind: "custom" },
  { ...projectRole, scope: "platform" },
  { ...projectRole, tenant_id: "tenant" },
  { ...projectRole, revision: Number.MAX_SAFE_INTEGER + 1 },
  { ...projectRole, permissions: ["tenant.access.manage"] },
])("rejects ineligible role records", (role) => {
  expect(() =>
    validateRoles({ items: [role], next_cursor: null }, scope, null),
  ).toThrow();
});
it("bounds role, assignment and project pages and rejects duplicate/foreign/invalid scopes", () => {
  expect(
    validateRoles(
      { items: [tenantRole, projectRole], next_cursor: null },
      scope,
      null,
    ).items,
  ).toHaveLength(2);
  expect(
    validateProjects({ items: [project], next_cursor: null }, scope, null)
      .items[0].status,
  ).toBe("suspended");
  for (const [check, item] of [
    [
      (value: unknown, after: string | null) =>
        validateRoles(value, scope, after),
      projectRole,
    ],
    [
      (value: unknown, after: string | null) =>
        validateProjects(value, scope, after),
      project,
    ],
    [
      (value: unknown, after: string | null) =>
        validateAssignments(value, scope, after),
      assignment,
    ],
  ] as const) {
    expect(() =>
      check({ items: [item, item], next_cursor: null }, null),
    ).toThrow();
    expect(() =>
      check({ items: [item], next_cursor: "same" }, "same"),
    ).toThrow();
    expect(() => check({ items: [], next_cursor: "next" }, null)).toThrow();
  }
  expect(() =>
    validateProjects(
      { items: [{ ...project, tenant_id: "other" }], next_cursor: null },
      scope,
      null,
    ),
  ).toThrow();
  for (const change of [
    { tenant_id: "other" },
    { scope: { kind: "tenant", application_project_id: "named-project" } },
    { scope: { kind: "project", application_project_id: null } },
    { revision: Number.MAX_SAFE_INTEGER + 1 },
  ])
    expect(() =>
      validateAssignments(
        { items: [{ ...assignment, ...change }], next_cursor: null },
        scope,
        null,
      ),
    ).toThrow();
});
it("validates every grant receipt binding and revision one", () => {
  for (const [role, target] of [
    [tenantRole, null],
    [projectRole, project],
  ] as const) {
    const command = grantRoleCommand(scope, group, role, target);
    const result = { ...assignment, ...command.body, revision: 1 };
    const location = assignmentPath(scope, result.assignment_id);
    expect(() =>
      validateReceipt(result, location, scope, command),
    ).not.toThrow();
    for (const wrong of [
      { ...result, tenant_id: "other" },
      { ...result, group_id: "other" },
      { ...result, role_id: "other" },
      {
        ...result,
        scope:
          role.scope === "tenant"
            ? assignment.scope
            : { kind: "tenant", application_project_id: null },
      },
      { ...result, revision: 2 },
      { ...result, assignment_id: "" },
    ])
      expect(() => validateReceipt(wrong, location, scope, command)).toThrow();
    for (const wrong of [
      null,
      location + "/revoke",
      location + "?extra=1",
      location + "#x",
      "https://foreign.invalid" + location,
      location.replace("/tenant/", "/foreign/"),
    ])
      expect(() => validateReceipt(result, wrong, scope, command)).toThrow();
  }
});
it("pins revocation to the original named assignment and exact successor without accepting regrant identity", () => {
  const command = revokeRoleCommand(
    scope,
    group,
    projectRole,
    project,
    assignment,
  );
  expect(command.body).toEqual({ expected_revision: 3 });
  expect(commandPath(scope, command)).toBe(
    assignmentPath(scope, "assignment") + "/revoke",
  );
  const receipt = {
    resource_id: "assignment",
    revision: 4,
    authorization_revision: 9,
  };
  expect(() =>
    validateReceipt(
      receipt,
      assignmentPath(scope, "assignment"),
      scope,
      command,
    ),
  ).not.toThrow();
  for (const wrong of [
    { ...receipt, resource_id: "new-assignment" },
    { ...receipt, revision: 5 },
    { ...receipt, authorization_revision: Number.MAX_SAFE_INTEGER + 1 },
  ])
    expect(() =>
      validateReceipt(
        wrong,
        assignmentPath(scope, "assignment"),
        scope,
        command,
      ),
    ).toThrow();
  expect(() =>
    validateReceipt(receipt, commandPath(scope, command), scope, command),
  ).toThrow();
  for (const wrong of [
    { ...assignment, group_id: "other" },
    { ...assignment, role_id: "tenant-administrator" },
    {
      ...assignment,
      scope: { kind: "tenant" as const, application_project_id: null },
    },
    { ...assignment, revision: Number.MAX_SAFE_INTEGER },
  ])
    expect(() =>
      revokeRoleCommand(scope, group, projectRole, project, wrong),
    ).toThrow();
});

it("uses tenant-only paths and exact membership bodies", () => {
  expect(groupsPath(scope)).toBe("/v1/tenants/tenant/access/groups");
  expect(membershipCommand(scope, group, member, true).body).toEqual({
    user_id: "person",
    member: true,
    expected_revision: 0,
  });
  expect(membershipCommand(scope, group, member, false).body).toEqual({
    user_id: "person",
    member: false,
    expected_revision: 3,
  });
});
it.each([
  { ...group, tenant_id: "other" },
  {
    ...group,
    owner_scope: { kind: "project", application_project_id: "project" },
  },
  {
    ...group,
    owner_scope: { kind: "tenant", application_project_id: "project" },
  },
])("rejects foreign or project ownership", (item) => {
  expect(() =>
    validateGroups({ items: [item], next_cursor: null }, scope, null),
  ).toThrow();
});
it("accepts a tombstone re-add receipt beyond revision one, but exact removal revision", () => {
  const add = membershipCommand(scope, group, member, true),
    remove = membershipCommand(scope, group, member, false);
  const receipt = {
    resource_id: "group",
    revision: 7,
    authorization_revision: 9,
  };
  expect(() =>
    validateReceipt(receipt, membersPath(scope, "group"), scope, add),
  ).not.toThrow();
  expect(() =>
    validateReceipt(receipt, membersPath(scope, "group"), scope, remove),
  ).toThrow();
  expect(() =>
    validateReceipt(
      { ...receipt, revision: 4 },
      membersPath(scope, "group"),
      scope,
      remove,
    ),
  ).not.toThrow();
});
it.each([
  "https://other.test/members",
  "/v1/tenants/other/access/groups/group/members",
  "/v1/tenants/tenant/access/groups/group/members?extra=1",
  null,
])("rejects a foreign receipt location", (location) => {
  expect(() =>
    validateReceipt(
      { resource_id: "group", revision: 3, authorization_revision: 4 },
      location,
      scope,
      membershipCommand(scope, group, member, true),
    ),
  ).toThrow();
});
it("rejects foreign, duplicate and unsafe member pages", () => {
  for (const items of [
    [{ ...member, group_id: "other" }],
    [member, member],
    [{ ...member, revision: Number.MAX_SAFE_INTEGER + 1 }],
  ])
    expect(() =>
      validateMembers({ items, next_cursor: null }, scope, "group", null),
    ).toThrow();
});

it.each([" ", "  literal name 😀  ", "😀".repeat(512)])(
  "preserves a valid literal group name",
  (name) => {
    const create = createGroupCommand(scope, name),
      rename = renameGroupCommand(scope, group, name);
    expect(create.body).toEqual({ name });
    expect(rename.body).toEqual({ name, expected_revision: 2 });
    expect(commandPath(scope, create)).toBe(groupsPath(scope));
    expect(commandPath(scope, rename)).toBe(groupPath(scope, group.group_id));
  },
);
it.each([
  "",
  "x".repeat(513),
  "😀".repeat(513),
  "bad\0name",
  "\ud800",
  "\udfff",
])("rejects invalid or oversized group names", (name) => {
  expect(() => createGroupCommand(scope, name)).toThrow();
  expect(() => renameGroupCommand(scope, group, name)).toThrow();
});
it.each([-1, 1.5, Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER + 1])(
  "refuses unsafe rename revision %s",
  (revision) => {
    expect(() =>
      renameGroupCommand(scope, { ...group, revision }, "Changed"),
    ).toThrow();
  },
);
it("validates exact group receipt scope, identity, literal name, revision and Location", () => {
  const create = createGroupCommand(scope, "  Exact 😀  "),
    rename = renameGroupCommand(scope, group, "  Exact 😀  ");
  for (const command of [create, rename]) {
    const result = {
      ...group,
      name: command.body.name,
      revision: command.kind === "create" ? 1 : 3,
    };
    expect(() =>
      validateReceipt(result, groupPath(scope, group.group_id), scope, command),
    ).not.toThrow();
    for (const wrong of [
      { ...result, tenant_id: "foreign" },
      {
        ...result,
        owner_scope: { kind: "project", application_project_id: "project" },
      },
      {
        ...result,
        owner_scope: { kind: "tenant", application_project_id: "project" },
      },
      { ...result, name: "Exact 😀" },
      { ...result, revision: result.revision + 1 },
      { ...result, group_id: "" },
    ])
      expect(() =>
        validateReceipt(
          wrong,
          groupPath(scope, group.group_id),
          scope,
          command,
        ),
      ).toThrow();
    for (const location of [
      null,
      "https://foreign.invalid" + groupPath(scope, group.group_id),
      groupPath(scope, group.group_id) + "?x=1",
      groupPath(scope, group.group_id) + "#fragment",
    ])
      expect(() => validateReceipt(result, location, scope, command)).toThrow();
  }
  expect(() =>
    validateReceipt(
      { ...group, group_id: "other", name: rename.body.name, revision: 3 },
      groupPath(scope, "other"),
      scope,
      rename,
    ),
  ).toThrow();
});
it("encodes every tenant/group component with the canonical strict URI convention", () => {
  const unusual = { tenant: "t!'()* %😀", principal: "admin" },
    selected = { ...group, tenant_id: unusual.tenant, group_id: "g!'()* %😀" };
  const expected =
    "/v1/tenants/t%21%27%28%29%2A%20%25%F0%9F%98%80/access/groups/g%21%27%28%29%2A%20%25%F0%9F%98%80";
  expect(groupPath(unusual, selected.group_id)).toBe(expected);
  expect(membersPath(unusual, selected.group_id)).toBe(expected + "/members");
  const command = renameGroupCommand(unusual, selected, "Changed");
  expect(() =>
    validateReceipt(
      { ...selected, name: "Changed", revision: 3 },
      expected,
      unusual,
      command,
    ),
  ).not.toThrow();
  expect(() =>
    validateReceipt(
      { ...selected, name: "Changed", revision: 3 },
      expected.replace(/%21/g, "!"),
      unusual,
      command,
    ),
  ).toThrow();
});

it("rejects path separators rather than treating them as opaque group identities", () => {
  expect(() => groupPath(scope, "other/group")).toThrow();
});

it("requires the producer's canonical quoted Location for membership confirmations too", () => {
  const scoped = { tenant: "tenant!'()*😀", principal: "admin" };
  const selected = {
    ...group,
    tenant_id: scoped.tenant,
    group_id: "group!'()*😀",
  };
  const command = membershipCommand(
    scoped,
    selected,
    { user_id: "person", display_name: "Named person" },
    true,
  );
  const expected =
    "/v1/tenants/tenant%21%27%28%29%2A%F0%9F%98%80/access/groups/group%21%27%28%29%2A%F0%9F%98%80/members";
  const receipt = {
    resource_id: selected.group_id,
    revision: 3,
    authorization_revision: 4,
  };
  expect(commandPath(scoped, command)).toBe(expected);
  expect(() =>
    validateReceipt(receipt, expected, scoped, command),
  ).not.toThrow();
  expect(() =>
    validateReceipt(receipt, expected.replaceAll("%21", "!"), scoped, command),
  ).toThrow();
});

it("accepts tenant-owned custom roles and rejects foreign role catalogs and grants", () => {
  const custom = {
    ...projectRole,
    kind: "custom" as const,
    tenant_id: scope.tenant,
    role_id: "role-custom",
    permissions: ["case.read"] as AccessRole["permissions"],
    revision: 1,
  };
  expect(
    validateRoles({ items: [custom], next_cursor: null }, scope, null).items,
  ).toEqual([custom]);
  expect(grantRoleCommand(scope, group, custom, project).body.role_id).toBe(
    custom.role_id,
  );
  const foreign = { ...custom, tenant_id: "different" };
  expect(() =>
    validateRoles({ items: [foreign], next_cursor: null }, scope, null),
  ).toThrow();
  expect(() => grantRoleCommand(scope, group, foreign, project)).toThrow();
});
