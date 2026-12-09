import type { SessionView } from "./contracts";
import { opaqueIdentity } from "./session-outcomes";

export type ExtensionTarget = Readonly<
  | { kind: "tenant"; tenant: string }
  | { kind: "project"; tenant: string; project: string }
>;
export type ExtensionScope = Readonly<
  | { kind: "tenant"; principal: string; tenant: string; project: null }
  | { kind: "project"; principal: string; tenant: string; project: string }
>;
export type ExtensionPermission = "read" | "install" | "manage";

/** An explicit route target can only narrow the current session's authority. */
export function extensionScope(
  session: SessionView | null,
  target: ExtensionTarget,
  permission?: ExtensionPermission,
): ExtensionScope | null {
  if (
    !target ||
    session?.access_state !== "active" ||
    !opaqueIdentity(session.principal_id!) ||
    !opaqueIdentity(target.tenant) ||
    session.tenant_id !== target.tenant ||
    (permission !== undefined &&
      !["read", "install", "manage"].includes(permission))
  )
    return null;
  if (target.kind === "tenant") {
    if (!session.governance_permissions.includes("tenant.tools.manage"))
      return null;
    return Object.freeze({
      kind: "tenant",
      principal: session.principal_id!,
      tenant: target.tenant,
      project: null,
    });
  }
  const project = session.project_permissions;
  if (
    target.kind !== "project" ||
    !opaqueIdentity(target.project) ||
    project?.application_project_id !== target.project ||
    !(permission
      ? project.permissions.includes(`project.tools.${permission}`)
      : project.permissions.some((right) =>
          [
            "project.tools.read",
            "project.tools.install",
            "project.tools.manage",
          ].includes(right),
        ))
  )
    return null;
  return Object.freeze({
    kind: "project",
    principal: session.principal_id!,
    tenant: target.tenant,
    project: target.project,
  });
}

export function extensionScopeKey(scope: ExtensionScope): string {
  if (
    !scope ||
    !opaqueIdentity(scope.principal) ||
    !opaqueIdentity(scope.tenant) ||
    (scope.kind === "tenant"
      ? scope.project !== null
      : scope.kind !== "project" || !opaqueIdentity(scope.project))
  )
    throw new Error("Invalid extension scope");
  return JSON.stringify([
    scope.kind,
    scope.principal,
    scope.tenant,
    scope.project,
  ]);
}
