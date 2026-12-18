import { expect, it } from "vitest";
import type { Project, Receipt } from "./contracts";
import { federationSession } from "../test/federation-fixtures";
import {
  lifecycleBinding,
  lifecyclePath,
  lifecycleReceiptIdentity,
  lifecycleReceiptPath,
  lifecycleScope,
  suspensionCommand,
  validateLifecycleProject,
  validateLifecycleReceipt,
} from "./project-lifecycle";

const scope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const project: Project = {
  tenant_id: scope.tenant,
  application_project_id: scope.project,
  display_name: "Review",
  status: "provisioning",
  revision: 2,
  authorization_revision: 3,
  creation_receipt_id: "created",
  execution_binding_id: null,
  blocking_codes: [],
};
const command = suspensionCommand(project, scope, "Review 🌱");
const binding = lifecycleBinding(scope, command);
function receipt(): Receipt {
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    requester_id: scope.principal,
    request_digest: binding.requestDigest,
    receipt_id: "result",
    expected_project_revision: 3,
    expected_authorization_revision: 4,
    operation: "suspend",
    state: "suspended",
    bootstrap_assignment_ids: [],
    blocking_codes: [],
  };
}

it("matches the native canonical request digest including Unicode", () => {
  expect(binding.requestDigest).toBe(
    "df63875fe230eee5d60c001e856c5cdad581557742157626a3074c61c0b8d450",
  );
  expect(Object.isFrozen(command)).toBe(true);
  expect(validateLifecycleReceipt(receipt(), scope, binding)).toEqual(
    receipt(),
  );
});

it.each(["project", "tenant"])(
  "admits the current %s lifecycle permission",
  (kind) => {
    const session = federationSession(
      kind === "tenant" ? ["tenant.projects.manage"] : [],
    );
    session.project_permissions = {
      application_project_id: scope.project,
      authorization_revision: 3,
      permissions: kind === "project" ? ["project.lifecycle.manage"] : [],
    };
    expect(lifecycleScope(session, scope.project)).toEqual(scope);
    expect(lifecycleScope(session, "foreign")).toBeNull();
    session.access_state = "awaiting_assignment";
    expect(lifecycleScope(session, scope.project)).toBeNull();
  },
);

it.each([true, 1.5, -1, Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER + 1])(
  "refuses invalid command revision %j",
  (revision) => {
    expect(() =>
      suspensionCommand({ ...project, revision } as Project, scope, "reason"),
    ).toThrow();
  },
);
it.each([" ", "\0", "\ud800", "x".repeat(513)])(
  "refuses malformed reason %j",
  (reason) => {
    expect(() => suspensionCommand(project, scope, reason)).toThrow();
    expect(() => lifecycleBinding(scope, { ...command, reason })).toThrow();
  },
);
it("refuses suspended or foreign project metadata", () => {
  expect(() =>
    suspensionCommand({ ...project, status: "suspended" }, scope, "reason"),
  ).toThrow();
  expect(() =>
    validateLifecycleProject({ ...project, tenant_id: "foreign" }, scope),
  ).toThrow();
});
it.each([
  { tenant_id: "foreign" },
  { application_project_id: "foreign" },
  { requester_id: "foreign" },
  { request_digest: "a".repeat(64) },
  { operation: "enable" },
  { state: "accepted" },
  { state: "active" },
  { expected_project_revision: 2 },
  { expected_authorization_revision: 3 },
  { bootstrap_assignment_ids: ["grant"] },
  { blocking_codes: ["conflict"] },
  { receipt_id: "../foreign" },
  { unexpected: true },
])("rejects a shape-valid or malformed receipt mismatch %j", (change) => {
  expect(() =>
    validateLifecycleReceipt({ ...receipt(), ...change }, scope, binding),
  ).toThrow();
});
it.each(["failed", "fenced"] as const)(
  "retains original revisions on a %s receipt",
  (state) => {
    const value = {
      ...receipt(),
      state,
      expected_project_revision: 2,
      expected_authorization_revision: 3,
      blocking_codes: ["refused"],
    };
    expect(validateLifecycleReceipt(value, scope, binding).state).toBe(state);
    expect(() =>
      validateLifecycleReceipt(
        { ...value, blocking_codes: [] },
        scope,
        binding,
      ),
    ).toThrow();
  },
);
it("requires the canonical same-origin receipt identity", () => {
  const path = lifecycleReceiptPath(scope, "receipt-🌱");
  expect(lifecycleReceiptIdentity(scope, path)).toBe("receipt-🌱");
  for (const value of [
    "https://other.invalid" + path,
    path + "?next=1",
    path + "/more",
    path + "#part",
    path.replace("tenant-one", "foreign"),
    path.replaceAll("%F0", "%f0"),
  ])
    expect(() => lifecycleReceiptIdentity(scope, value)).toThrow();
  expect(() =>
    validateLifecycleReceipt(receipt(), scope, binding, "another"),
  ).toThrow();
  expect(lifecyclePath(scope)).toBe(
    "/v1/tenants/tenant-one/projects/project-one/lifecycle",
  );
});
