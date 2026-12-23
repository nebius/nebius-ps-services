import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it } from "vitest";
import { createSessionClient } from "./session";
import type { ModelCredentialTarget } from "./session";
import type { ExtensionScope } from "./extension-scope";
import { federationJson, federationSession } from "../test/federation-fixtures";

const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
async function setup() {
  const queries = new QueryClient();
  caches.push(queries);
  let view = federationSession([
    "tenant.credentials.manage",
    "tenant.federation.manage",
  ]);
  view.project_permissions = {
    application_project_id: "project-one",
    authorization_revision: 1,
    permissions: [
      "project.credentials.manage",
      "project.workspaces.read",
      "project.workspaces.write",
    ],
  };
  const client = createSessionClient(queries, async () => federationJson(view));
  clients.push(client);
  await client.bootstrap("project-one");
  return {
    client,
    view,
    replace: (next: typeof view) => {
      view = next;
    },
  };
}
afterEach(() => {
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
});
const tenant: ModelCredentialTarget = {
  owner: "tenant",
  connectionId: "connection-one",
};
const project: ModelCredentialTarget = {
  owner: "project",
  projectId: "project-one",
  connectionId: "connection-one",
};
const key = "original-operation-key";

it("keeps the exact qualification attempt across permission loss without granting test authority to readers or managers", async () => {
  const { client, view } = await setup();
  const scope: ExtensionScope = {
    kind: "project",
    principal: view.principal_id!,
    tenant: view.tenant_id!,
    project: "project-one",
  };
  const input = {
    operationKey: key,
    action: "test" as const,
    installationId: "candidate-one",
    expectedRevision: 3,
    requestDigest: "a".repeat(64),
  };
  for (const permission of [
    "project.tools.read",
    "project.tools.manage",
  ] as const) {
    view.project_permissions!.permissions = [permission];
    await client.bootstrap("project-one");
    expect(() => client.beginExtension(scope, input)).toThrow();
  }
  view.project_permissions!.permissions = ["project.tools.install"];
  await client.bootstrap("project-one");
  const attempt = client.beginExtension(scope, input);
  expect(attempt.action).toBe("test");
  view.project_permissions!.permissions = ["project.tools.read"];
  await client.bootstrap("project-one");
  expect(client.extensionAttempt(scope)).toBe(attempt);
  client.resolveExtension(Symbol());
  expect(client.extensionAttempt(scope)).toBe(attempt);
  client.resolveExtension(attempt.operation);
  expect(client.extensionAttempt(scope)).toBeNull();
});

it("keeps only scoped lifecycle metadata across refresh and permission loss", async () => {
  const { client, view } = await setup();
  view.project_permissions!.permissions.push("project.lifecycle.manage");
  await client.bootstrap("project-one");
  const attempt = client.beginProjectLifecycle("project-one", {
    operationKey: key,
    revision: 2,
    authorization: 3,
    requestDigest: "a".repeat(64),
    reason: "must not be retained",
  } as Parameters<typeof client.beginProjectLifecycle>[1]);
  expect(Object.keys(attempt).sort()).toEqual(
    [
      "operation",
      "operationKey",
      "revision",
      "authorization",
      "requestDigest",
      "receiptId",
    ].sort(),
  );
  expect(Object.isFrozen(attempt)).toBe(true);
  expect(() => client.beginProjectLifecycle("project-one", attempt)).toThrow();
  client.recordProjectLifecycleReceipt(
    "project-one",
    attempt.operation,
    "receipt-one",
  );
  expect(() =>
    client.recordProjectLifecycleReceipt(
      "project-one",
      attempt.operation,
      "other",
    ),
  ).toThrow();
  client.resolveProjectLifecycle("project-one", Symbol());
  expect(client.projectLifecycle("project-one")?.receiptId).toBe("receipt-one");
  client.clearAccess();
  expect(client.projectLifecycle("project-one")).toBeNull();
  await client.bootstrap("project-one");
  expect(client.projectLifecycle("project-one")?.operation).toBe(
    attempt.operation,
  );
  view.project_permissions!.permissions = [];
  await client.bootstrap("project-one");
  expect(client.projectLifecycle("project-one")).toBeNull();
  view.governance_permissions.push("tenant.projects.manage");
  await client.bootstrap("project-one");
  expect(client.projectLifecycle("project-one")?.operation).toBe(
    attempt.operation,
  );
  client.resolveProjectLifecycle("project-one", attempt.operation);
  expect(client.projectLifecycle("project-one")).toBeNull();
});

it("permits an unpublished ready upload to expire without claiming publication", async () => {
  const { client } = await setup();
  const attempt = client.beginWorkspaceUpload(
    "workspace-one",
    key,
    "a".repeat(64),
  );
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "ready",
  });
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "uploaded",
  });
  expect(client.workspaceUpload("workspace-one")?.phase).toBe("ready");
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "expired",
  });
  expect(client.workspaceUpload("workspace-one")?.phase).toBe("expired");
  expect(client.workspacePublication("workspace-one")).toBeNull();
  client.resolveWorkspaceUpload("workspace-one", attempt.operation, "terminal");
  expect(client.workspaceUpload("workspace-one")).toBeNull();
});
it("rotates a completion key only after the exact confirmed scanning receipt", async () => {
  const { client } = await setup();
  const attempt = client.beginWorkspaceUpload(
    "workspace-one",
    key,
    "a".repeat(64),
  );
  const original = "original-completion-key",
    next = "next-completion-key";
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "completion_unknown",
    completionKey: original,
  });
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "scanning",
  });
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "completion_unknown",
    completionKey: next,
  });
  expect(client.workspaceUpload("workspace-one")).toMatchObject({
    phase: "completion_unknown",
    completionKey: original,
  });
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "scanning",
    receiptKey: original,
  });
  expect(client.workspaceUpload("workspace-one")?.phase).toBe("scanning");
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "completion_unknown",
    completionKey: next,
  });
  expect(client.workspaceUpload("workspace-one")).toMatchObject({
    phase: "completion_unknown",
    completionKey: next,
    previousCompletionKey: original,
  });
});

it.each(["uploaded", "scanning"] as const)(
  "retains the old completion key while an explicit current %s observation permits same-upload recovery",
  async (phase) => {
    const { client } = await setup();
    const attempt = client.beginWorkspaceUpload(
      "workspace-one",
      key,
      "a".repeat(64),
    );
    client.recordWorkspaceUpload("workspace-one", attempt.operation, {
      uploadId: "upload-one",
      phase: "completion_unknown",
      completionKey: "lost-completion-key",
    });
    client.recordWorkspaceUpload("workspace-one", attempt.operation, {
      uploadId: "upload-one",
      phase,
      observed: true,
    });
    client.recordWorkspaceUpload("workspace-one", attempt.operation, {
      uploadId: "upload-one",
      phase: "completion_unknown",
      completionKey: "fresh-completion-key",
    });
    expect(client.workspaceUpload("workspace-one")).toMatchObject({
      uploadId: "upload-one",
      intentDigest: "a".repeat(64),
      operationKey: key,
      completionKey: "fresh-completion-key",
      previousCompletionKey: "lost-completion-key",
      phase: "completion_unknown",
    });
  },
);

it("keeps model outcomes in the current owner scope and independently requires credential permission", async () => {
  const { client, view } = await setup();
  const t = client.beginModelCredentialAttempt(tenant, key, 2);
  const p = client.beginModelCredentialAttempt(project, key, 3);
  expect(t).not.toBe(p);
  expect(
    client.modelCredentialAttempt({ ...project, projectId: "foreign" }),
  ).toBeNull();
  view.governance_permissions = [];
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(tenant)).toBeNull();
  expect(() => client.beginModelCredentialAttempt(tenant, key, 1)).toThrow();
  expect(client.modelCredentialAttempt(project)).toBe(p);
  view.governance_permissions = ["tenant.credentials.manage"];
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(tenant)).toBe(t);
});
it("preserves exact model key and revision, fences stale callbacks, and retains terminal custody metadata", async () => {
  const { client } = await setup();
  const attempt = client.beginModelCredentialAttempt(project, key, 7);
  client.recordModelCredentialOperation(project, Symbol(), {
    operationId: "wrong",
    state: "succeeded",
  });
  expect(client.modelCredentialAttempt(project)).toBe(attempt);
  client.recordModelCredentialOperation(project, attempt.operation, {
    operationId: "operation-one",
    state: "accepted",
  });
  client.recordModelCredentialOperation(project, attempt.operation, {
    operationId: "different",
    state: "failed",
  });
  expect(client.modelCredentialAttempt(project)?.state).toBe("accepted");
  client.recordModelCredentialOperation(project, attempt.operation, {
    operationId: "operation-one",
    state: "reconciliation_required",
  });
  client.recordModelCredentialOperation(project, attempt.operation, {
    operationId: "operation-one",
    state: "accepted",
  });
  expect(client.modelCredentialAttempt(project)?.state).toBe(
    "reconciliation_required",
  );
  client.recordModelCredentialOperation(project, attempt.operation, {
    operationId: "operation-one",
    state: "succeeded",
  });
  client.recordModelCredentialOperation(project, attempt.operation, {
    operationId: "operation-one",
    state: "failed",
  });
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(project)).toMatchObject({
    operationKey: key,
    revision: 7,
    state: "succeeded",
    operationId: "operation-one",
  });
  expect(() =>
    client.beginModelCredentialAttempt(project, "replacement-operation-key", 8),
  ).toThrow();
  expect(Object.keys(client.modelCredentialAttempt(project)!)).toEqual([
    "operation",
    "operationKey",
    "revision",
    "operationId",
    "state",
  ]);
  await client.logout();
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(project)).toBeNull();
  client.beginModelCredentialAttempt(project, key, 8);
  client.dispose();
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(project)).toBeNull();
});
it.each([0, -1, 1.5, Number.MAX_SAFE_INTEGER + 1, NaN])(
  "rejects invalid credential revision %s",
  async (revision) => {
    const { client } = await setup();
    expect(() =>
      client.beginModelCredentialAttempt(project, key, revision),
    ).toThrow();
  },
);
it.each(["short", "original-operation-key\n", "original-operation/key"])(
  "rejects invalid opaque key %s",
  async (invalid) => {
    const { client } = await setup();
    expect(() =>
      client.beginModelCredentialAttempt(project, invalid, 1),
    ).toThrow();
  },
);
it("hides all outcomes from a different principal or tenant and preserves independent federation behavior", async () => {
  const { client, view } = await setup();
  const model = client.beginModelCredentialAttempt(tenant, key, 1);
  const federation = client.beginFederationUpload("provider-one", key);
  view.principal_id = "other-person";
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(tenant)).toBeNull();
  expect(client.federationUpload("provider-one")).toBeNull();
  view.principal_id = "person-one";
  view.tenant_id = "other-tenant";
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(tenant)).toBeNull();
  view.tenant_id = "tenant-one";
  await client.bootstrap("project-one");
  expect(client.modelCredentialAttempt(tenant)).toBe(model);
  client.recordFederationGeneration("provider-one", federation.operation, 2);
  client.resolveFederationUpload("provider-one", federation.operation);
  expect(client.federationUpload("provider-one")).toBeNull();
  expect(client.modelCredentialAttempt(tenant)).toBe(model);
});
it("retains file uncertainty without bodies, ignores an older response, and separates readiness from publication", async () => {
  const { client } = await setup();
  const attempt = client.beginWorkspaceUpload(
    "workspace-one",
    key,
    "a".repeat(64),
  );
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "admitted",
  });
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "content_unknown",
    contentKey: "original-content-key",
  });
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "admitted",
  });
  expect(client.workspaceUpload("workspace-one")?.phase).toBe(
    "content_unknown",
  );
  await client.bootstrap("project-one");
  expect(client.workspaceUpload("workspace-one")?.phase).toBe(
    "content_unknown",
  );
  expect(() =>
    client.beginWorkspaceUpload("workspace-one", key, "a".repeat(64)),
  ).toThrow();
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "upload-one",
    phase: "ready",
  });
  expect(client.workspacePublication("workspace-one")).toBeNull();
  const publication = client.beginWorkspacePublication(
    "workspace-one",
    "original-publication-key",
    null,
    "b".repeat(64),
  );
  client.resolveWorkspacePublication("workspace-one", Symbol());
  expect(client.workspacePublication("workspace-one")).toBe(publication);
  client.resolveWorkspacePublication("workspace-one", publication.operation);
  client.resolveWorkspaceUpload(
    "workspace-one",
    attempt.operation,
    "published",
  );
  const next = client.beginWorkspaceUpload(
    "workspace-one",
    key,
    "c".repeat(64),
  );
  client.recordWorkspaceUpload("workspace-one", attempt.operation, {
    uploadId: "old-upload",
    phase: "ready",
  });
  expect(client.workspaceUpload("workspace-one")).toBe(next);
});

it("shares the tenant-access barrier with role outcomes without retaining bodies", async () => {
  const { client, view } = await setup();
  view.governance_permissions.push("tenant.access.manage");
  await client.bootstrap("project-one");
  const input = {
    kind: "update" as const,
    roleId: "role-one",
    expectedRevision: 2,
    requestDigest: "a".repeat(64),
    operationKey: key,
  };
  const settle = client.beginCreate("tenant-access");
  expect(() => client.beginTenantRole(input)).toThrow();
  settle();
  const attempt = client.beginTenantRole(input);
  expect(Object.keys(attempt).sort()).toEqual([
    "expectedRevision",
    "kind",
    "operation",
    "operationKey",
    "requestDigest",
    "roleId",
  ]);
  expect(client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  expect(() => client.beginCreate("tenant-access")).toThrow();
  expect(() => client.beginTenantRole(input)).toThrow();
  client.resolveTenantRole(Symbol());
  expect(client.tenantRole()).toBe(attempt);
  await client.bootstrap("project-one");
  expect(client.tenantRole()).toBe(attempt);
  view.governance_permissions = [];
  await client.bootstrap("project-one");
  expect(client.tenantRole()).toBeNull();
  view.governance_permissions.push("tenant.access.manage");
  await client.bootstrap("project-one");
  expect(client.tenantRole()).toBe(attempt);
  client.clearAccess();
  client.resolveTenantRole(attempt.operation);
  await client.bootstrap("project-one");
  expect(client.tenantRole()).toBeNull();
  expect(client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});

it("checks tenant extension access independently of project presence but fences current authorization", async () => {
  const { client, view, replace } = await setup();
  let next = {
    ...view,
    governance_permissions: ["tenant.tools.manage" as const],
    project_permissions: null,
  };
  replace(next);
  const observed = await client.bootstrap();
  const scope: ExtensionScope = {
    kind: "tenant",
    principal: observed.principal_id,
    tenant: observed.tenant_id!,
    project: null,
  };
  for (const permission of [undefined, "read", "install", "manage"] as const)
    expect(client.hasExtensionAccess(observed, scope, permission)).toBe(true);
  expect(
    client.hasExtensionAccess(observed, { ...scope, principal: "other" }),
  ).toBe(false);
  expect(
    client.hasExtensionAccess(observed, { ...scope, tenant: "other" }),
  ).toBe(false);
  expect(
    client.hasExtensionAccess(observed, {
      ...scope,
      kind: "project",
      project: "project-one",
    }),
  ).toBe(false);
  replace({
    ...next,
    project_permissions: {
      application_project_id: "project-one",
      authorization_revision: 99,
      permissions: ["project.tools.read"],
    },
  });
  await client.bootstrap("project-one");
  expect(client.hasExtensionAccess(observed, scope, "install")).toBe(true);
  next = {
    ...next,
    authorization_revision: observed.authorization_revision + 1,
  };
  replace(next);
  const fresh = await client.bootstrap();
  expect(client.hasExtensionAccess(observed, scope, "install")).toBe(false);
  expect(client.hasExtensionAccess(fresh, scope, "install")).toBe(true);
  replace({ ...next, governance_permissions: ["tenant.access.manage"] });
  await client.bootstrap();
  expect(client.hasExtensionAccess(fresh, scope, "install")).toBe(false);
});

it("keeps project extension authorization revisions and independent rights after adding tenant scopes", async () => {
  const { client, view, replace } = await setup();
  view.project_permissions!.permissions = ["project.tools.read"];
  const observed = await client.bootstrap("project-one");
  const scope: ExtensionScope = {
    kind: "project",
    principal: observed.principal_id,
    tenant: observed.tenant_id!,
    project: "project-one",
  };
  expect(client.hasExtensionAccess(observed, scope, "read")).toBe(true);
  expect(client.hasExtensionAccess(observed, scope, "install")).toBe(false);
  expect(client.hasExtensionAccess(observed, scope, "manage")).toBe(false);
  replace({
    ...view,
    governance_permissions: ["tenant.tools.manage"],
    project_permissions: {
      ...view.project_permissions!,
      authorization_revision:
        observed.project_permissions!.authorization_revision + 1,
    },
  });
  const fresh = await client.bootstrap("project-one");
  expect(client.hasExtensionAccess(observed, scope, "read")).toBe(false);
  expect(client.hasExtensionAccess(fresh, scope, "read")).toBe(true);
  expect(client.hasExtensionAccess(fresh, scope, "install")).toBe(false);
});
