import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { expect, it } from "vitest";
import catalog from "./generated/custom-role-permissions.json";
import {
  customPermissionChoices,
  roleCommand,
  roleCommandPath,
  roleIntent,
  tenantRolesPath,
  validateRoleResult,
} from "./tenant-roles";
import type { AccessRole } from "./project-access";

const scope = { tenant: "tenant", principal: "person" };
const role: AccessRole = {
  tenant_id: "tenant",
  role_id: "role-one",
  name: "Readers",
  kind: "custom",
  scope: "project",
  permissions: ["case.read"],
  revision: 3,
};
const draft = {
  name: "Changed",
  scope: "project" as const,
  permissions: ["project.view", "case.read"],
};

it("generates permission choices from exact canonical eligibility with a source digest", () => {
  const bytes = readFileSync("../docs/contracts/human-access.json");
  const source = JSON.parse(bytes.toString());
  expect(catalog.source_sha256).toBe(
    createHash("sha256").update(bytes).digest("hex"),
  );
  for (const declared of ["tenant", "project"] as const)
    expect(customPermissionChoices(declared)).toEqual(
      source.permissions
        .filter(
          (p: { scope: string; custom_assignable: boolean }) =>
            p.scope === declared && p.custom_assignable,
        )
        .map((p: { key: string }) => p.key)
        .sort(),
    );
  expect(customPermissionChoices("project")).not.toContain(
    "project.access.manage",
  );
});
it("constructs frozen exact revision commands and the native canonical intent digest", () => {
  const command = roleCommand(scope, draft, role);
  expect(command.body).toEqual({
    name: "Changed",
    scope: "project",
    permissions: ["case.read", "project.view"],
    expected_revision: 3,
  });
  expect(Object.isFrozen(command)).toBe(true);
  expect(Object.isFrozen(command.body)).toBe(true);
  const raw =
    '{"body":{"expected_revision":3,"name":"Changed","permissions":["case.read","project.view"],"scope":"project"},"operation":"update_accessrole","target":"/v1/tenants/tenant/access/roles/role-one"}';
  expect(roleIntent(scope, command).requestDigest).toBe(
    createHash("sha256").update(raw).digest("hex"),
  );
  expect(roleCommandPath(scope, roleCommand(scope, draft, role, true))).toBe(
    "/v1/tenants/tenant/access/roles/role-one/delete",
  );
});
it.each([
  { ...draft, permissions: ["tenant.audit.read"] },
  { ...draft, permissions: ["project.access.manage"] },
  { ...draft, permissions: ["case.read", "case.read"] },
  { ...draft, name: " " },
  { ...draft, name: "\0" },
  { ...draft, name: "\ud800" },
])("rejects invalid custom role intent %j", (value) =>
  expect(() => roleCommand(scope, value, null)).toThrow(),
);
it.each([
  { ...role, tenant_id: "foreign" },
  { ...role, kind: "builtin" },
  { ...role, role_id: "auditor" },
  { ...role, revision: Number.MAX_SAFE_INTEGER },
])("rejects uneditable role %j", (value) =>
  expect(() => roleCommand(scope, draft, value as AccessRole)).toThrow(),
);
it("binds successful records and deletion receipts to the original command and exact location", () => {
  const command = roleCommand(scope, draft, role);
  const result = {
    ...role,
    ...draft,
    permissions: ["case.read", "project.view"],
    revision: 4,
  };
  const location = "/v1/tenants/tenant/access/roles/role-one";
  expect(validateRoleResult(result, location, scope, command)).toEqual(result);
  for (const change of [
    { revision: 3 },
    { tenant_id: "foreign" },
    { role_id: "role-other" },
    { name: "Other" },
    { permissions: [] },
  ])
    expect(() =>
      validateRoleResult({ ...result, ...change }, location, scope, command),
    ).toThrow();
  for (const invalid of [
    null,
    "https://example.invalid" + location,
    "//example.invalid" + location,
    location + "?x=1",
    location + "/",
  ])
    expect(() => validateRoleResult(result, invalid, scope, command)).toThrow();
  const deletion = roleCommand(scope, draft, role, true),
    receipt = {
      resource_id: role.role_id,
      revision: 4,
      authorization_revision: 9,
    };
  expect(validateRoleResult(receipt, location, scope, deletion)).toEqual(
    receipt,
  );
  expect(() =>
    validateRoleResult({ ...receipt, revision: 3 }, location, scope, deletion),
  ).toThrow();
});
it("keeps empty roles explicit and canonically encodes route identities", () => {
  expect(
    roleCommand(
      scope,
      { name: "Empty", scope: "tenant", permissions: [] },
      null,
    ).body,
  ).toEqual({ name: "Empty", scope: "tenant", permissions: [] });
  expect(tenantRolesPath({ tenant: "a!'()*😀", principal: "person" })).toBe(
    "/t/a%21%27%28%29%2A%F0%9F%98%80/settings/roles",
  );
});
