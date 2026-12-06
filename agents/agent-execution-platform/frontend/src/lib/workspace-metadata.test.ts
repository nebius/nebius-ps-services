import { expect, it } from "vitest";
import {
  validateWorkspaceCapabilitySelection,
  validateWorkspaceMembership,
  workspaceMetadataPath,
} from "./workspace-metadata";

const scope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const identity = "workspace-one";
const binding = {
  tenant_id: scope.tenant,
  application_project_id: scope.project,
  cloud_workspace_id: identity,
};
function members() {
  return {
    ...binding,
    revision: 0,
    members: [{ principal_id: scope.principal, role: "owner" }],
  };
}
function selection() {
  return {
    ...binding,
    revision: 3,
    installation_ids: ["install-one"],
    tool_selections: [
      {
        installation_id: "install-one",
        component_id: "component-one",
        operation_ids: ["read"],
        target_scope_ids: [],
        connection_binding: {
          connection_id: "connection-one",
          configuration_revision: 2,
          principal_binding: "current_user",
        },
      },
    ],
    digest: "a".repeat(64),
    denial_generation: 0,
  };
}

it("reads closed stored records without modifying the input", () => {
  const member = members(),
    selected = selection();
  const before = JSON.stringify([member, selected]);
  expect(validateWorkspaceMembership(member, scope, identity)).toBe(member);
  expect(
    validateWorkspaceCapabilitySelection(selected, scope, identity, 3),
  ).toBe(selected);
  expect(JSON.stringify([member, selected])).toBe(before);
});
it("allows genuine empty membership and requests", () => {
  expect(
    validateWorkspaceMembership({ ...members(), members: [] }, scope, identity)
      .members,
  ).toEqual([]);
  expect(
    validateWorkspaceCapabilitySelection(
      { ...selection(), installation_ids: [], tool_selections: [] },
      scope,
      identity,
      3,
    ).tool_selections,
  ).toEqual([]);
});
it.each(["tenant_id", "application_project_id", "cloud_workspace_id"])(
  "rejects a mismatched %s in either record",
  (field) => {
    expect(() =>
      validateWorkspaceMembership(
        { ...members(), [field]: "elsewhere" },
        scope,
        identity,
      ),
    ).toThrow();
    expect(() =>
      validateWorkspaceCapabilitySelection(
        { ...selection(), [field]: "elsewhere" },
        scope,
        identity,
        3,
      ),
    ).toThrow();
  },
);
it.each([
  null,
  {},
  { ...members(), extra: true },
  { ...members(), revision: "0" },
  { ...members(), revision: -1 },
  { ...members(), revision: 2 ** 53 },
  {
    ...members(),
    members: [{ principal_id: "person-one", role: "administrator" }],
  },
  { ...members(), members: [members().members[0], members().members[0]] },
  {
    ...members(),
    members: [{ ...members().members[0], email: "unused@example.invalid" }],
  },
])("rejects malformed or ambiguous membership %#", (value) => {
  expect(() => validateWorkspaceMembership(value, scope, identity)).toThrow();
});
it.each([
  null,
  {},
  { ...selection(), extra: true },
  { ...selection(), revision: 0 },
  { ...selection(), revision: "3" },
  { ...selection(), revision: 2 ** 53 },
  { ...selection(), denial_generation: 2 ** 53 },
  { ...selection(), digest: "not-a-digest" },
  { ...selection(), installation_ids: ["same", "same"] },
  {
    ...selection(),
    tool_selections: [
      selection().tool_selections[0],
      selection().tool_selections[0],
    ],
  },
  {
    ...selection(),
    tool_selections: [
      {
        ...selection().tool_selections[0],
        connection_binding: {
          connection_id: "connection-one",
          configuration_revision: 2 ** 53,
          principal_binding: "project_service",
        },
      },
    ],
  },
])("rejects malformed saved selection %#", (value) => {
  expect(() =>
    validateWorkspaceCapabilitySelection(value, scope, identity, 3),
  ).toThrow();
});
it.each([2, 4, 2 ** 53, NaN])(
  "requires the exact selected head, not newest or historical (%s)",
  (head) => {
    expect(() =>
      validateWorkspaceCapabilitySelection(selection(), scope, identity, head),
    ).toThrow();
  },
);
it("uses exact declared routes without query parameters", () => {
  expect(workspaceMetadataPath(scope, identity, "members")).toBe(
    "/v1/tenants/tenant-one/projects/project-one/workspaces/workspace-one/members",
  );
  expect(workspaceMetadataPath(scope, "café?#", "capability-selection")).toBe(
    "/v1/tenants/tenant-one/projects/project-one/workspaces/caf%C3%A9%3F%23/capability-selection",
  );
});
it.each(["café", "x?y", "x\n", "x/y", "..", ""])(
  "does not send unsupported membership path %j",
  (id) => {
    expect(() => workspaceMetadataPath(scope, id, "members")).toThrow();
  },
);
it("validates tenant/project membership path syntax too", () => {
  expect(() =>
    workspaceMetadataPath({ ...scope, tenant: "tenant?" }, identity, "members"),
  ).toThrow();
  expect(() =>
    workspaceMetadataPath(
      { ...scope, project: "project café" },
      identity,
      "members",
    ),
  ).toThrow();
});
