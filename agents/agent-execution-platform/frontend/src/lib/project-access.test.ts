import { expect, it } from "vitest";
import {
  accessPath,
  addMemberCommand,
  candidateQuery,
  candidatesPath,
  commandPath,
  groupCommand,
  grantCommand,
  revokeCommand,
  removeMemberCommand,
  validateGroup,
  validateRole,
  validateAccessPage,
  validateAccessResult,
  validateCandidates,
  validateMembersPage,
} from "./project-access";
import type {
  AccessAssignment,
  AccessGroup,
  AccessRole,
} from "./project-access";

const scope = { tenant: "tenant", project: "project", principal: "person" };
const group: AccessGroup = {
  tenant_id: "tenant",
  group_id: "group",
  name: "Team",
  revision: 3,
  owner_scope: { kind: "project", application_project_id: "project" },
};
const role: AccessRole = {
  tenant_id: null,
  role_id: "approver",
  name: "Approver",
  kind: "builtin",
  scope: "project",
  permissions: ["approval.decide", "project.view"],
  revision: 0,
};
const assignment: AccessAssignment = {
  tenant_id: "tenant",
  assignment_id: "assignment",
  group_id: "group",
  role_id: "approver",
  scope: group.owner_scope,
  revision: 1,
};

it("matches canonical encoded response Locations for Unicode and reserved identifiers", () => {
  const selectedScope = {
    ...scope,
    tenant: "tenant-😀!'()*",
    project: "project-%?#",
  };
  const selectedGroup: AccessGroup = {
    ...group,
    tenant_id: selectedScope.tenant,
    group_id: "group é",
    owner_scope: {
      kind: "project",
      application_project_id: selectedScope.project,
    },
  };
  const location =
    "/v1/tenants/tenant-%F0%9F%98%80%21%27%28%29%2A/projects/project-%25%3F%23/access/groups/group%20%C3%A9";
  expect(accessPath(selectedScope, "groups", selectedGroup.group_id)).toBe(
    location,
  );
  expect(() =>
    validateAccessResult(
      { ...selectedGroup, name: "Renamed", revision: 4 },
      location,
      selectedScope,
      groupCommand("Renamed", selectedGroup),
    ),
  ).not.toThrow();
});

it("uses exact existing bodies, initial revisions and non-fetchable receipt locations", () => {
  expect(groupCommand("  研究 😀  ")).toEqual({
    kind: "create",
    body: { name: "  研究 😀  " },
  });
  expect(groupCommand("Renamed", group)).toEqual({
    kind: "rename",
    id: "group",
    body: { name: "Renamed", expected_revision: 3 },
  });
  expect(grantCommand(scope, group, role).body).toEqual({
    group_id: "group",
    role_id: "approver",
    scope: { kind: "project", application_project_id: "project" },
  });
  expect(revokeCommand(scope, assignment).body).toEqual({
    expected_revision: 1,
  });
  expect(() =>
    validateAccessResult(
      { ...group, name: "Renamed", revision: 4 },
      accessPath(scope, "groups", "group"),
      scope,
      groupCommand("Renamed", group),
    ),
  ).not.toThrow();
  expect(() =>
    validateAccessResult(
      assignment,
      accessPath(scope, "role-assignments", "assignment"),
      scope,
      grantCommand(scope, group, role),
    ),
  ).not.toThrow();
  expect(() =>
    validateAccessResult(
      { resource_id: "assignment", revision: 2, authorization_revision: 5 },
      accessPath(scope, "role-assignments", "assignment"),
      scope,
      revokeCommand(scope, assignment),
    ),
  ).not.toThrow();
});

const member = {
  tenant_id: "tenant",
  group_id: "group",
  user_id: "teammate",
  display_name: "Same name",
  revision: 7,
};
const candidate = { user_id: "teammate", display_name: "Same name" };
const members =
  "/v1/tenants/tenant/projects/project/access/groups/group/members";
it("uses exact group membership commands and accepts tombstone re-add revisions", () => {
  const add = addMemberCommand(scope, group, candidate);
  const remove = removeMemberCommand(scope, group, member);
  expect(add).toEqual({
    kind: "add-member",
    id: "group",
    body: { user_id: "teammate", member: true, expected_revision: 0 },
  });
  expect(remove).toEqual({
    kind: "remove-member",
    id: "group",
    body: { user_id: "teammate", member: false, expected_revision: 7 },
  });
  expect(commandPath(scope, add)).toBe(members);
  expect(commandPath(scope, remove)).toBe(members);
  for (const revision of [1, 3, Number.MAX_SAFE_INTEGER])
    expect(() =>
      validateAccessResult(
        { resource_id: "group", revision, authorization_revision: 5 },
        members,
        scope,
        add,
      ),
    ).not.toThrow();
  expect(() =>
    validateAccessResult(
      { resource_id: "group", revision: 8, authorization_revision: 5 },
      members,
      scope,
      remove,
    ),
  ).not.toThrow();
  expect(() =>
    removeMemberCommand(scope, group, {
      ...member,
      revision: Number.MAX_SAFE_INTEGER,
    }),
  ).toThrow();
});
it.each([
  { resource_id: "teammate" },
  { resource_id: "foreign" },
  { revision: 0 },
  { revision: 1.5 },
  { revision: Number.MAX_SAFE_INTEGER + 1 },
  { authorization_revision: -1 },
  { authorization_revision: Number.MAX_SAFE_INTEGER + 1 },
  { user_id: "teammate" },
])(
  "rejects malformed membership receipts without invented user correlation %j",
  (change) => {
    expect(() =>
      validateAccessResult(
        {
          resource_id: "group",
          revision: 3,
          authorization_revision: 5,
          ...change,
        },
        members,
        scope,
        addMemberCommand(scope, group, candidate),
      ),
    ).toThrow();
  },
);
it.each([
  null,
  members + "?query=x",
  members.replace("tenant/", "foreign/"),
  members.replace("/members", ""),
  "https://other.invalid" + members,
])("requires exact group members Location %j", (location) => {
  expect(() =>
    validateAccessResult(
      { resource_id: "group", revision: 3, authorization_revision: 5 },
      location,
      scope,
      addMemberCommand(scope, group, candidate),
    ),
  ).toThrow();
});
it.each([1, 7, 9])(
  "requires the exact remove successor, not %s",
  (revision) => {
    expect(() =>
      validateAccessResult(
        { resource_id: "group", revision, authorization_revision: 5 },
        members,
        scope,
        removeMemberCommand(scope, group, member),
      ),
    ).toThrow();
  },
);
it("keeps literal Unicode searches and duplicate names with distinct identities", () => {
  expect(candidateQuery("😀".repeat(120))).toBe("😀".repeat(120));
  expect(
    new URL(
      candidatesPath(scope, " %_ "),
      "https://example.invalid",
    ).searchParams.get("query"),
  ).toBe(" %_ ");
  expect(
    validateCandidates({
      items: [
        candidate,
        { ...candidate, user_id: "other", display_name: "😀".repeat(512) },
      ],
    }).items,
  ).toHaveLength(2);
  expect(
    validateMembersPage(
      { items: [member, { ...member, user_id: "other" }], next_cursor: "next" },
      scope,
      "group",
      null,
    ).items,
  ).toHaveLength(2);
});
it.each(["", "ab", "😀".repeat(121), "a\ud800b"])(
  "rejects invalid literal query %j",
  (value) => expect(() => candidateQuery(value)).toThrow(),
);
it.each([
  { items: [member, member], next_cursor: null },
  { items: [], next_cursor: "next" },
  { items: [member], next_cursor: "same" },
  { items: [{ ...member, tenant_id: "foreign" }], next_cursor: null },
  { items: [{ ...member, group_id: "foreign" }], next_cursor: null },
  { items: [{ ...member, revision: 1.5 }], next_cursor: null },
  { items: [{ ...member, display_name: "" }], next_cursor: null },
  { items: [{ ...member, display_name: "x".repeat(513) }], next_cursor: null },
  { items: [{ ...member, display_name: "a\ud800" }], next_cursor: null },
  { items: [{ ...member, user_id: "../other" }], next_cursor: null },
  {
    items: Array.from({ length: 51 }, (_, i) => ({
      ...member,
      user_id: String(i),
    })),
    next_cursor: null,
  },
])("rejects foreign, unsafe or unbounded member pages %j", (value) => {
  expect(() => validateMembersPage(value, scope, "group", "same")).toThrow();
});
it.each([
  { items: [candidate, candidate] },
  { items: [{ ...candidate, tenant_id: "foreign" }] },
  { items: [{ ...candidate, display_name: "" }] },
  { items: [{ ...candidate, display_name: "x".repeat(513) }] },
  { items: [{ ...candidate, user_id: "../other" }] },
  { items: [{ ...candidate, display_name: "x\ud800" }] },
  {
    items: Array.from({ length: 21 }, (_, i) => ({
      ...candidate,
      user_id: String(i),
    })),
  },
])("rejects malformed candidate projections %j", (value) =>
  expect(() => validateCandidates(value)).toThrow(),
);
it.each(["", "a".repeat(513), "\ud800"])(
  "rejects invalid name %j before admission",
  (name) => {
    expect(() => groupCommand(name)).toThrow();
  },
);
it("uses Unicode scalar bounds for names and opaque paths without truncation", () => {
  const name = "😀".repeat(512);
  expect(groupCommand(name).body).toEqual({ name });
  expect(
    accessPath({ ...scope, project: "😀".repeat(300) }, "groups"),
  ).toContain("%F0%9F%98%80");
  expect(() =>
    accessPath({ ...scope, project: "😀".repeat(513) }, "groups"),
  ).toThrow();
});
it.each(["..", ".", "a/b", "a\\b", "a\u0000", "\ud800"])(
  "rejects unsafe identity %j",
  (id) => {
    expect(() => accessPath(scope, "groups", id)).toThrow();
  },
);
it.each([-1, 1.5, Number.MAX_SAFE_INTEGER + 1, NaN, Infinity])(
  "rejects unsafe revision %s",
  (revision) => {
    expect(() => validateGroup({ ...group, revision }, scope)).toThrow();
  },
);
it("does not increment a maximal safe CAS revision", () => {
  expect(() =>
    groupCommand("Name", { ...group, revision: Number.MAX_SAFE_INTEGER }),
  ).toThrow();
  expect(() =>
    revokeCommand(scope, { ...assignment, revision: Number.MAX_SAFE_INTEGER }),
  ).toThrow();
});
it.each([
  { tenant_id: "foreign" },
  { owner_scope: { kind: "tenant", application_project_id: null } },
  { owner_scope: { kind: "project", application_project_id: "foreign" } },
  { extra: true },
])("rejects foreign or malformed group %j", (change) => {
  expect(() => validateGroup({ ...group, ...change }, scope)).toThrow();
});
it.each([
  { kind: "custom", tenant_id: "tenant" },
  { scope: "tenant" },
  { permissions: ["project.access.manage"] },
  { tenant_id: "foreign" },
])("rejects noncanonical project role %j", (change) => {
  expect(() => validateRole({ ...role, ...change }, scope)).toThrow();
});
it.each([
  { items: [group, { ...group, name: "Other" }], next_cursor: null },
  { items: [], next_cursor: "cursor" },
  { items: [group], next_cursor: "same" },
  { items: [{ ...group, tenant_id: "foreign" }], next_cursor: null },
])("rejects duplicate identity, invalid cursor or foreign page %j", (value) => {
  expect(() => validateAccessPage(value, scope, "groups", "same")).toThrow();
});
it("permits duplicate names but keeps distinct identities", () => {
  expect(
    validateAccessPage(
      { items: [group, { ...group, group_id: "other" }], next_cursor: null },
      scope,
      "groups",
      null,
    ).items,
  ).toHaveLength(2);
});
it.each([
  { group_id: "other" },
  { name: "Other" },
  { revision: 3 },
  { revision: 5 },
])("rejects mismatched rename acknowledgement %j", (change) => {
  expect(() =>
    validateAccessResult(
      { ...group, name: "Renamed", revision: 4, ...change },
      accessPath(scope, "groups", "group"),
      scope,
      groupCommand("Renamed", group),
    ),
  ).toThrow();
});
it.each([
  null,
  "https://other.invalid/groups/group",
  "/v1/tenants/foreign/projects/project/access/groups/group",
  "/v1/tenants/tenant/projects/project/access/groups/group?token=x",
])("rejects wrong receipt Location %j", (location) => {
  expect(() =>
    validateAccessResult(
      { ...group, revision: 1 },
      location,
      scope,
      groupCommand("Team"),
    ),
  ).toThrow();
});
it.each([
  { group_id: "other" },
  { role_id: "project-viewer" },
  { revision: 2 },
])("rejects substituted grant response %j", (change) => {
  expect(() =>
    validateAccessResult(
      { ...assignment, ...change },
      accessPath(scope, "role-assignments", "assignment"),
      scope,
      grantCommand(scope, group, role),
    ),
  ).toThrow();
});
it.each([
  { resource_id: "other" },
  { revision: 1 },
  { authorization_revision: Number.MAX_SAFE_INTEGER + 1 },
])("rejects substituted revoke receipt %j", (change) => {
  expect(() =>
    validateAccessResult(
      {
        resource_id: "assignment",
        revision: 2,
        authorization_revision: 5,
        ...change,
      },
      accessPath(scope, "role-assignments", "assignment"),
      scope,
      revokeCommand(scope, assignment),
    ),
  ).toThrow();
});

it("accepts matching custom project roles and refuses foreign role grants", () => {
  const custom: AccessRole = {
    ...role,
    kind: "custom",
    tenant_id: scope.tenant,
    role_id: "role-custom",
    permissions: ["case.read"],
    revision: 1,
  };
  expect(validateRole(custom, scope)).toEqual(custom);
  expect(grantCommand(scope, group, custom).body).toMatchObject({
    role_id: custom.role_id,
  });
  const foreign = { ...custom, tenant_id: "foreign" };
  expect(() => validateRole(foreign, scope)).toThrow();
  expect(() => grantCommand(scope, group, foreign)).toThrow();
});
