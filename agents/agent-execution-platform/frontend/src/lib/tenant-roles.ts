import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import schema from "./generated/runtime.schema.json";
import catalog from "./generated/custom-role-permissions.json";
import type { components } from "./generated/api";
import type { AccessRole } from "./project-access";
import type { TenantRoleAttempt } from "./session-outcomes";
import { opaqueIdentity } from "./session-outcomes";
import { rolesPath, validateRoles } from "./tenant-membership";
import type { TenantScope } from "./tenant-membership";

export type RoleDraft = Readonly<{
  name: string;
  scope: "tenant" | "project";
  permissions: readonly string[];
}>;
export type RoleCommand =
  | Readonly<{ kind: "create"; roleId: null; body: RoleDraft }>
  | Readonly<{
      kind: "update";
      roleId: string;
      body: RoleDraft & { expected_revision: number };
    }>
  | Readonly<{
      kind: "delete";
      roleId: string;
      body: { readonly expected_revision: number };
    }>;
type Receipt = components["schemas"]["AccessMutationReceipt"];
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = Object.fromEntries(
  [
    "AccessRoleCreate",
    "AccessRoleUpdate",
    "AccessRevisionCommand",
    "AccessMutationReceipt",
  ].map((name) => [name, ajv.compile({ ...schema, $ref: "#/$defs/" + name })]),
);
const revision = (n: number) =>
  Number.isSafeInteger(n) && n >= 1 && n < Number.MAX_SAFE_INTEGER;
function encoded(value: string) {
  if (!opaqueIdentity(value)) throw new Error("Invalid role identity");
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase(),
  );
}
export function tenantRolesPath(scope: TenantScope) {
  rolesPath(scope);
  return `/t/${encoded(scope.tenant)}/settings/roles`;
}
export function customPermissionChoices(
  scope: RoleDraft["scope"],
): readonly string[] {
  if (scope !== "tenant" && scope !== "project")
    throw new Error("Invalid role scope");
  return catalog[scope];
}
export function currentCustomRole(
  value: unknown,
  scope: TenantScope,
): AccessRole {
  const role = validateRoles({ items: [value], next_cursor: null }, scope, null)
    .items[0];
  if (role.kind !== "custom" || !revision(role.revision))
    throw new Error("This role cannot be changed");
  return role;
}
function validateBody(command: RoleCommand) {
  const name =
    command.kind === "create"
      ? "AccessRoleCreate"
      : command.kind === "update"
        ? "AccessRoleUpdate"
        : "AccessRevisionCommand";
  if (
    !validators[name](command.body) ||
    (command.kind !== "create" &&
      (!opaqueIdentity(command.roleId) ||
        !revision(command.body.expected_revision)))
  )
    throw new Error("Invalid role command");
  if (command.kind !== "delete") {
    const body = command.body;
    if (
      !body.name.trim() ||
      body.name.includes("\0") ||
      Array.from(body.name).some((c) => {
        const point = c.codePointAt(0)!;
        return point >= 0xd800 && point <= 0xdfff;
      }) ||
      body.permissions.some(
        (p) => !customPermissionChoices(body.scope).includes(p),
      )
    )
      throw new Error("Invalid custom role fields");
  }
}
export function roleCommand(
  scope: TenantScope,
  draft: RoleDraft,
  current: AccessRole | null,
  deleting = false,
): RoleCommand {
  rolesPath(scope);
  const role = current ? currentCustomRole(current, scope) : null;
  if (deleting && !role) throw new Error("Select a current custom role");
  const fields = {
    name: draft.name.trim(),
    scope: draft.scope,
    permissions: Object.freeze([...draft.permissions].sort()),
  };
  const command: RoleCommand =
    deleting && role
      ? {
          kind: "delete",
          roleId: role.role_id,
          body: Object.freeze({ expected_revision: role.revision }),
        }
      : role
        ? {
            kind: "update",
            roleId: role.role_id,
            body: Object.freeze({
              expected_revision: role.revision,
              ...fields,
            }),
          }
        : { kind: "create", roleId: null, body: Object.freeze(fields) };
  validateBody(command);
  return Object.freeze(command);
}
export function roleCommandPath(scope: TenantScope, command: RoleCommand) {
  validateBody(command);
  return (
    rolesPath(scope) +
    (command.kind === "create"
      ? ""
      : "/" +
        encoded(command.roleId) +
        (command.kind === "delete" ? "/delete" : ""))
  );
}
export function roleIntent(scope: TenantScope, command: RoleCommand) {
  // All envelope/object keys are fixed ASCII, matching the API's canonical JSON.
  const body =
    command.kind === "delete"
      ? command.body
      : command.kind === "create"
        ? {
            name: command.body.name,
            permissions: command.body.permissions,
            scope: command.body.scope,
          }
        : {
            expected_revision: command.body.expected_revision,
            name: command.body.name,
            permissions: command.body.permissions,
            scope: command.body.scope,
          };
  const envelope = {
    body,
    operation: command.kind + "_accessrole",
    target: decodeURIComponent(roleCommandPath(scope, command)),
  };
  return {
    kind: command.kind,
    roleId: command.roleId,
    expectedRevision:
      command.kind === "create" ? null : command.body.expected_revision,
    requestDigest: bytesToHex(
      sha256(new TextEncoder().encode(JSON.stringify(envelope))),
    ),
  };
}
export function matchesRoleIntent(
  scope: TenantScope,
  command: RoleCommand,
  attempt: TenantRoleAttempt,
) {
  const intent = roleIntent(scope, command);
  return (
    intent.kind === attempt.kind &&
    intent.roleId === attempt.roleId &&
    intent.expectedRevision === attempt.expectedRevision &&
    intent.requestDigest === attempt.requestDigest
  );
}
export function validateRoleResult(
  value: unknown,
  location: string | null,
  scope: TenantScope,
  command: RoleCommand,
) {
  validateBody(command);
  if (command.kind === "delete") {
    if (!validators.AccessMutationReceipt(value))
      throw new Error("Invalid role deletion receipt");
    const receipt = value as Receipt;
    if (
      receipt.resource_id !== command.roleId ||
      receipt.revision !== command.body.expected_revision + 1 ||
      !Number.isSafeInteger(receipt.authorization_revision) ||
      receipt.authorization_revision < 1 ||
      location !== rolesPath(scope) + "/" + encoded(command.roleId)
    )
      throw new Error("Unbound role deletion receipt");
    return receipt;
  }
  const role = validateRoles({ items: [value], next_cursor: null }, scope, null)
    .items[0];
  if (
    role.kind !== "custom" ||
    role.revision !==
      (command.kind === "create" ? 1 : command.body.expected_revision + 1) ||
    (command.roleId !== null && role.role_id !== command.roleId) ||
    role.name !== command.body.name ||
    role.scope !== command.body.scope ||
    JSON.stringify(role.permissions) !==
      JSON.stringify(command.body.permissions) ||
    location !== rolesPath(scope) + "/" + encoded(role.role_id)
  )
    throw new Error("Unbound role result");
  return role;
}
