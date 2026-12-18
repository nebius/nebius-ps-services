import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import type { Project, Receipt, SessionView } from "./contracts";
import { opaqueIdentity } from "./session-outcomes";

export type LifecycleScope = {
  tenant: string;
  project: string;
  principal: string;
};
export type LifecycleCommand =
  components["schemas"]["AccessProjectLifecycleCommand"];
export type LifecycleBinding = {
  revision: number;
  authorization: number;
  requestDigest: string;
};
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const projectValidator = ajv.compile<Project>({
  ...schema,
  $ref: "#/$defs/AccessProject",
});
const commandValidator = ajv.compile<LifecycleCommand>({
  ...schema,
  $ref: "#/$defs/AccessProjectLifecycleCommand",
});
const receiptValidator = ajv.compile<Receipt>({
  ...schema,
  $ref: "#/$defs/ProjectProvisioningReceipt",
});
const revision = (value: number, increment = false) =>
  Number.isSafeInteger(value) &&
  value >= 0 &&
  (!increment || value < Number.MAX_SAFE_INTEGER);

export function lifecycleScope(
  session: SessionView | null,
  project: string,
): LifecycleScope | null {
  if (
    !session ||
    session.access_state !== "active" ||
    !session.tenant_id ||
    !session.principal_id ||
    session.project_permissions?.application_project_id !== project ||
    ![session.tenant_id, session.principal_id, project].every(opaqueIdentity) ||
    !(
      session.governance_permissions.includes("tenant.projects.manage") ||
      session.project_permissions.permissions.includes(
        "project.lifecycle.manage",
      )
    )
  )
    return null;
  return {
    tenant: session.tenant_id,
    principal: session.principal_id,
    project,
  };
}
function encoded(value: string) {
  if (!opaqueIdentity(value)) throw new Error("Invalid lifecycle identity");
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase(),
  );
}
export function lifecycleSettingsPath(scope: LifecycleScope) {
  return `/t/${encoded(scope.tenant)}/p/${encoded(scope.project)}/settings/lifecycle`;
}
export function projectPath(scope: LifecycleScope) {
  encoded(scope.principal);
  return `/v1/tenants/${encoded(scope.tenant)}/projects/${encoded(scope.project)}`;
}
export const lifecyclePath = (scope: LifecycleScope) =>
  projectPath(scope) + "/lifecycle";
export const lifecycleReceiptPath = (scope: LifecycleScope, id: string) =>
  projectPath(scope) + "/provisioning/" + encoded(id);

export function validateLifecycleProject(
  value: unknown,
  scope: LifecycleScope,
): Project {
  if (
    !projectValidator(value) ||
    value.tenant_id !== scope.tenant ||
    value.application_project_id !== scope.project ||
    !revision(value.revision) ||
    !revision(value.authorization_revision)
  )
    throw new Error("Invalid lifecycle project");
  return value;
}
export function suspensionCommand(
  project: Project,
  scope: LifecycleScope,
  reason: string,
): LifecycleCommand {
  validateLifecycleProject(project, scope);
  const body = {
    expected_revision: project.revision,
    expected_authorization_revision: project.authorization_revision,
    operation: "suspend" as const,
    reason: reason.trim(),
  };
  if (
    !commandValidator(body) ||
    !revision(project.revision, true) ||
    !revision(project.authorization_revision, true) ||
    !["provisioning", "active", "provisioning_failed"].includes(
      project.status,
    ) ||
    Array.from(body.reason).some(
      (c) =>
        c === "\0" ||
        (c.codePointAt(0)! >= 0xd800 && c.codePointAt(0)! <= 0xdfff),
    )
  )
    throw new Error("Invalid suspension command");
  return Object.freeze(body);
}
export function lifecycleBinding(
  scope: LifecycleScope,
  body: LifecycleCommand,
): LifecycleBinding {
  if (
    !commandValidator(body) ||
    body.operation !== "suspend" ||
    !body.reason.trim() ||
    Array.from(body.reason).some(
      (c) =>
        c === "\0" ||
        (c.codePointAt(0)! >= 0xd800 && c.codePointAt(0)! <= 0xdfff),
    ) ||
    !revision(body.expected_revision, true) ||
    !revision(body.expected_authorization_revision, true)
  )
    throw new Error("Invalid suspension command");
  // The API hashes the decoded request path and a canonical, sorted envelope.
  const envelope = {
    body: {
      expected_authorization_revision: body.expected_authorization_revision,
      expected_revision: body.expected_revision,
      operation: body.operation,
      reason: body.reason,
    },
    operation: "change_project_lifecycle",
    target: decodeURIComponent(lifecyclePath(scope)),
  };
  return {
    revision: body.expected_revision,
    authorization: body.expected_authorization_revision,
    requestDigest: bytesToHex(
      sha256(new TextEncoder().encode(JSON.stringify(envelope))),
    ),
  };
}
export function lifecycleReceiptIdentity(
  scope: LifecycleScope,
  location: string | null,
): string {
  const prefix = projectPath(scope) + "/provisioning/";
  if (!location?.startsWith(prefix))
    throw new Error("Invalid lifecycle receipt location");
  const id = decodeURIComponent(location.slice(prefix.length));
  if (location !== lifecycleReceiptPath(scope, id))
    throw new Error("Invalid lifecycle receipt location");
  return id;
}
export function validateLifecycleReceipt(
  value: unknown,
  scope: LifecycleScope,
  binding: LifecycleBinding,
  id?: string,
): Receipt {
  if (
    !receiptValidator(value) ||
    value.tenant_id !== scope.tenant ||
    value.application_project_id !== scope.project ||
    value.requester_id !== scope.principal ||
    value.operation !== "suspend" ||
    value.request_digest !== binding.requestDigest ||
    !opaqueIdentity(value.receipt_id) ||
    (id !== undefined && id !== value.receipt_id) ||
    value.bootstrap_assignment_ids.length !== 0 ||
    !revision(value.expected_project_revision) ||
    !revision(value.expected_authorization_revision)
  )
    throw new Error("Invalid suspension receipt");
  const success = value.state === "suspended";
  if (
    value.expected_project_revision !== binding.revision + Number(success) ||
    value.expected_authorization_revision !==
      binding.authorization + Number(success) ||
    (success
      ? value.blocking_codes.length !== 0
      : value.blocking_codes.length === 0)
  )
    throw new Error("Invalid suspension receipt transition");
  return value;
}
