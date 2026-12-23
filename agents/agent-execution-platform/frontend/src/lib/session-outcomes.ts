import type { SessionView } from "./contracts";
import {
  extensionScope,
  extensionScopeKey,
  type ExtensionScope,
  type ExtensionPermission,
} from "./extension-scope";
import type { components } from "./generated/api";

export type FederationUpload = {
  readonly operation: symbol;
  readonly generation: number | null;
  readonly operationKey: string | null;
};
export type ModelCredentialTarget =
  | { owner: "tenant"; connectionId: string }
  | { owner: "project"; projectId: string; connectionId: string };
export type ModelCredentialAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  revision: number;
  operationId: string | null;
  state:
    | "unconfirmed"
    | "accepted"
    | "reconciliation_required"
    | "succeeded"
    | "failed";
}>;
export type ModelCatalogAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  revision: number;
  credentialOperationId: string;
  stagedGeneration: number | null;
  operationId: string | null;
  state: ModelCredentialAttempt["state"] | "running";
  observation:
    | (Readonly<
        Omit<components["schemas"]["ModelCatalogObservation"], "model_ids">
      > & { readonly model_ids: readonly string[] })
    | null;
}>;
export type WorkspaceUploadAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  intentDigest: string;
  uploadId: string | null;
  contentKey: string | null;
  completionKey: string | null;
  previousCompletionKey: string | null;
  phase:
    | "admitting"
    | "admitted"
    | "content_unknown"
    | "uploaded"
    | "completion_unknown"
    | "scanning"
    | "ready"
    | "blocked"
    | "expired";
}>;
export type WorkspacePublication = Readonly<{
  operation: symbol;
  operationKey: string;
  expectedHead: string | null;
  manifestDigest: string;
}>;
export type WorkspaceLifecycleAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  state: "unconfirmed" | "suspended";
}>;
export type CaseCancellationAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  generation: number;
  objectiveRevision: number;
  state: "unconfirmed" | "received";
}>;
export type ProjectLifecycleAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  revision: number;
  authorization: number;
  requestDigest: string;
  receiptId: string | null;
}>;
export type TenantRoleAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  kind: "create" | "update" | "delete";
  roleId: string | null;
  expectedRevision: number | null;
  requestDigest: string;
}>;
export type ExtensionAttempt = Readonly<{
  operation: symbol;
  operationKey: string;
  action: "install" | "validate" | "test" | "disable" | "remove";
  installationId: string | null;
  expectedRevision: number;
  requestDigest: string;
}>;
export type AgentEditAttempt = Readonly<{
  operation: symbol;
  kind: "save" | "disable";
  revision: number;
  candidateDigest: string;
  createdAt: string;
}>;
export type ToolSetupAttempt = Readonly<{
  operation: symbol;
  expectedRevision: number;
}>;
type OutcomeValues = {
  "agent-edit": AgentEditAttempt;
  "tool-setup": ToolSetupAttempt;
  extension: ExtensionAttempt;
  "tenant-role": TenantRoleAttempt;
  federation: FederationUpload;
  model: ModelCredentialAttempt;
  "model-catalog": ModelCatalogAttempt;
  "workspace-upload": WorkspaceUploadAttempt;
  "workspace-publication": WorkspacePublication;
  "workspace-lifecycle": WorkspaceLifecycleAttempt;
  "case-cancellation": CaseCancellationAttempt;
  "project-lifecycle": ProjectLifecycleAttempt;
};
type Outcome = {
  [K in keyof OutcomeValues]: { kind: K; value: OutcomeValues[K] };
}[keyof OutcomeValues];

export function opaqueKey(value: string): boolean {
  return (
    typeof value === "string" &&
    value.length >= 16 &&
    value.length <= 128 &&
    !/[^A-Za-z0-9_-]/.test(value)
  );
}
export function opaqueIdentity(value: string): boolean {
  return (
    typeof value === "string" &&
    value.length > 0 &&
    Array.from(value).length <= 512 &&
    value !== "." &&
    value !== ".." &&
    !/[\\/\u0000-\u001f\u007f]/.test(value) &&
    !Array.from(value).some((c) => {
      const point = c.codePointAt(0)!;
      return point >= 0xd800 && point <= 0xdfff;
    })
  );
}
function digest(value: string): boolean {
  return (
    typeof value === "string" && value.length === 64 && !/[^a-f0-9]/.test(value)
  );
}

/** Closed, in-memory outcomes. File bytes, credentials and retry bodies never enter it. */
export function createOutcomeRegistry(session: () => SessionView | null) {
  const records = new Map<string, Outcome>();
  const listeners = new Set<() => void>();
  function notify() {
    for (const listener of listeners) listener();
  }
  function subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }
  function base(): [SessionView, string, string] | null {
    const current = session();
    return current?.access_state === "active" &&
      current.principal_id &&
      current.tenant_id
      ? [current, current.principal_id, current.tenant_id]
      : null;
  }
  function federationScope(provider: string): string | null {
    const active = base();
    return active &&
      opaqueIdentity(provider) &&
      active[0].governance_permissions.includes("tenant.federation.manage")
      ? JSON.stringify(["federation", active[1], active[2], provider])
      : null;
  }
  function modelScope(target: ModelCredentialTarget): string | null {
    const active = base();
    if (!active || !opaqueIdentity(target.connectionId)) return null;
    const [current, principal, tenant] = active;
    if (target.owner === "tenant") {
      if (!current.governance_permissions.includes("tenant.credentials.manage"))
        return null;
      return JSON.stringify([
        "model",
        principal,
        tenant,
        "tenant",
        null,
        target.connectionId,
      ]);
    }
    if (
      !opaqueIdentity(target.projectId) ||
      current.project_permissions?.application_project_id !==
        target.projectId ||
      !current.project_permissions.permissions.includes(
        "project.credentials.manage",
      )
    )
      return null;
    return JSON.stringify([
      "model",
      principal,
      tenant,
      "project",
      target.projectId,
      target.connectionId,
    ]);
  }
  function catalogScope(target: ModelCredentialTarget): string | null {
    const scope = modelScope(target);
    return scope &&
      target.owner === "project" &&
      session()?.project_permissions?.permissions.includes(
        "project.models.manage",
      )
      ? JSON.stringify(["model-catalog", scope])
      : null;
  }
  function caseScope(
    caseId: string,
    generation: number,
    write = false,
  ): string | null {
    const active = base();
    const project = active?.[0].project_permissions;
    if (
      !active ||
      !project ||
      active[0].principal_type !== "tenant_user" ||
      !opaqueIdentity(caseId) ||
      !Number.isSafeInteger(generation) ||
      generation < 1 ||
      !project.permissions.includes("case.read") ||
      (write && !project.permissions.includes("task.cancel"))
    )
      return null;
    return JSON.stringify([
      "case-cancellation",
      active[1],
      active[2],
      project.application_project_id,
      caseId,
      generation,
    ]);
  }
  function workspaceScope(
    workspace: string,
    kind: "workspace-upload" | "workspace-publication" | "workspace-lifecycle",
    write = false,
  ): string | null {
    const active = base();
    const project = active?.[0].project_permissions;
    if (
      !active ||
      !project ||
      !opaqueIdentity(workspace) ||
      !project.permissions.includes("project.workspaces.read") ||
      (write &&
        !project.permissions.includes(
          kind === "workspace-lifecycle"
            ? "project.workspaces.manage"
            : "project.workspaces.write",
        ))
    )
      return null;
    return JSON.stringify([
      kind,
      active[1],
      active[2],
      project.application_project_id,
      workspace,
    ]);
  }
  function get<K extends keyof OutcomeValues>(
    scope: string | null,
    kind: K,
  ): OutcomeValues[K] | null {
    const value = scope === null ? undefined : records.get(scope);
    return value?.kind === kind ? (value.value as OutcomeValues[K]) : null;
  }
  function lifecycleScope(project: string): string | null {
    const active = base();
    if (
      !active ||
      !opaqueIdentity(project) ||
      active[0].project_permissions?.application_project_id !== project ||
      !(
        active[0].governance_permissions.includes("tenant.projects.manage") ||
        active[0].project_permissions.permissions.includes(
          "project.lifecycle.manage",
        )
      )
    )
      return null;
    return JSON.stringify(["project-lifecycle", active[1], active[2], project]);
  }
  function agentKey(
    kind: "agent-edit" | "tool-setup",
    expected: SessionView | null,
    agent: string,
  ): string | null {
    const active = base();
    const project = expected?.project_permissions;
    if (
      !active ||
      active[0] !== expected ||
      !project ||
      !opaqueIdentity(agent) ||
      !opaqueIdentity(project.application_project_id) ||
      !project.permissions.includes("project.agents.read") ||
      !project.permissions.includes("project.agents.manage")
    )
      return null;
    return JSON.stringify([
      kind,
      active[1],
      active[2],
      project.application_project_id,
      agent,
    ]);
  }
  function extensionKey(
    scope: ExtensionScope,
    permission?: ExtensionPermission,
  ): string | null {
    const current = extensionScope(session(), scope, permission);
    return current && extensionScopeKey(current) === extensionScopeKey(scope)
      ? JSON.stringify(["extension", extensionScopeKey(scope)])
      : null;
  }
  function tenantRoleScope(): string | null {
    const active = base();
    return active &&
      active[0].governance_permissions.includes("tenant.access.manage")
      ? JSON.stringify(["tenant-role", active[1], active[2]])
      : null;
  }
  return {
    notify,
    clear() {
      records.clear();
      notify();
    },
    subscribeAgentEdits: subscribe,
    agentEdit(expected: SessionView, agent: string) {
      return get(agentKey("agent-edit", expected, agent), "agent-edit");
    },
    beginAgentEdit(
      expected: SessionView,
      agent: string,
      input: Omit<AgentEditAttempt, "operation">,
    ): AgentEditAttempt {
      const scope = agentKey("agent-edit", expected, agent);
      const { kind, revision, candidateDigest, createdAt } = input;
      if (
        scope === null ||
        records.has(scope) ||
        (kind !== "save" && kind !== "disable") ||
        !Number.isSafeInteger(revision) ||
        revision < 1 ||
        !digest(candidateDigest) ||
        typeof createdAt !== "string" ||
        createdAt.length > 64 ||
        !Number.isFinite(Date.parse(createdAt)) ||
        [...records.values()].filter((record) => record.kind === "agent-edit")
          .length >= 32
      )
        throw new Error("Cannot reserve this draft command");
      const value = Object.freeze({
        operation: Symbol(),
        kind,
        revision,
        candidateDigest,
        createdAt,
      });
      records.set(scope, { kind: "agent-edit", value });
      notify();
      return value;
    },
    resolveAgentEdit(operation: symbol) {
      for (const [scope, record] of records) {
        if (
          record.kind === "agent-edit" &&
          record.value.operation === operation
        ) {
          records.delete(scope);
          notify();
          return true;
        }
      }
      return false;
    },
    subscribeToolSetup: subscribe,
    toolSetupAttempt(expected: SessionView | null, agent: string) {
      return get(agentKey("tool-setup", expected, agent), "tool-setup");
    },
    beginToolSetup(
      expected: SessionView,
      agent: string,
      expectedRevision: number,
    ): ToolSetupAttempt {
      const scope = agentKey("tool-setup", expected, agent);
      if (
        scope === null ||
        records.has(scope) ||
        !Number.isSafeInteger(expectedRevision) ||
        expectedRevision < 0 ||
        expectedRevision >= Number.MAX_SAFE_INTEGER ||
        [...records.values()].filter((record) => record.kind === "tool-setup")
          .length >= 32
      )
        throw new Error("Cannot reserve this tool setup save");
      // Revision and operation identity only. The editor owns all retry material.
      const value = Object.freeze({ operation: Symbol(), expectedRevision });
      records.set(scope, { kind: "tool-setup", value });
      notify();
      return value;
    },
    resolveToolSetup(operation: symbol) {
      for (const [scope, record] of records) {
        if (
          record.kind === "tool-setup" &&
          record.value.operation === operation
        ) {
          records.delete(scope);
          notify();
          return true;
        }
      }
      return false;
    },
    subscribeExtensions: subscribe,
    extensionAttempt(scope: ExtensionScope) {
      return get(extensionKey(scope), "extension");
    },
    beginExtension(
      target: ExtensionScope,
      input: Omit<ExtensionAttempt, "operation">,
    ): ExtensionAttempt {
      const permission =
        input.action === "install" ||
        input.action === "validate" ||
        input.action === "test"
          ? "install"
          : "manage";
      const scope = extensionKey(target, permission);
      if (
        scope === null ||
        records.has(scope) ||
        [...records.values()].filter((record) => record.kind === "extension")
          .length >= 32 ||
        !opaqueKey(input.operationKey) ||
        !digest(input.requestDigest) ||
        !["install", "validate", "test", "disable", "remove"].includes(
          input.action,
        ) ||
        !Number.isSafeInteger(input.expectedRevision) ||
        input.expectedRevision < 0 ||
        input.expectedRevision >= Number.MAX_SAFE_INTEGER ||
        (input.action === "install"
          ? input.installationId !== null
          : input.installationId === null ||
            !opaqueIdentity(input.installationId) ||
            input.expectedRevision < 1)
      )
        throw new Error(
          "Resolve the previous extension command first; unresolved slots cannot be replaced",
        );
      const value = Object.freeze({
        operation: Symbol(),
        operationKey: input.operationKey,
        action: input.action,
        installationId: input.installationId,
        expectedRevision: input.expectedRevision,
        requestDigest: input.requestDigest,
      });
      records.set(scope, { kind: "extension", value });
      notify();
      return value;
    },
    resolveExtension(operation: symbol) {
      // Only the original operation capability may settle its own receipt, even after navigation.
      for (const [scope, record] of records) {
        if (
          record.kind === "extension" &&
          record.value.operation === operation
        ) {
          records.delete(scope);
          notify();
          return;
        }
      }
    },
    subscribeTenantRoles: subscribe,
    tenantRole() {
      return get(tenantRoleScope(), "tenant-role");
    },
    beginTenantRole(
      input: Omit<TenantRoleAttempt, "operation">,
    ): TenantRoleAttempt {
      const scope = tenantRoleScope();
      if (
        scope === null ||
        records.has(scope) ||
        !opaqueKey(input.operationKey) ||
        !digest(input.requestDigest) ||
        !["create", "update", "delete"].includes(input.kind) ||
        (input.kind === "create"
          ? input.roleId !== null || input.expectedRevision !== null
          : input.roleId === null ||
            !opaqueIdentity(input.roleId) ||
            input.expectedRevision === null ||
            !Number.isSafeInteger(input.expectedRevision) ||
            input.expectedRevision < 1 ||
            input.expectedRevision >= Number.MAX_SAFE_INTEGER)
      )
        throw new Error("Resolve the previous tenant access command first");
      const value = Object.freeze({
        operation: Symbol(),
        operationKey: input.operationKey,
        kind: input.kind,
        roleId: input.roleId,
        expectedRevision: input.expectedRevision,
        requestDigest: input.requestDigest,
      });
      records.set(scope, { kind: "tenant-role", value });
      notify();
      return value;
    },
    resolveTenantRole(operation: symbol) {
      // The operation capability may settle a definite rejection after session teardown.
      for (const [scope, record] of records) {
        if (
          record.kind === "tenant-role" &&
          record.value.operation === operation
        ) {
          records.delete(scope);
          notify();
          return;
        }
      }
    },
    subscribeFederationUploads: subscribe,
    subscribeProjectLifecycle: subscribe,
    projectLifecycle(project: string) {
      return get(lifecycleScope(project), "project-lifecycle");
    },
    beginProjectLifecycle(
      project: string,
      input: Omit<ProjectLifecycleAttempt, "operation" | "receiptId">,
    ): ProjectLifecycleAttempt {
      const scope = lifecycleScope(project);
      if (
        scope === null ||
        records.has(scope) ||
        !opaqueKey(input.operationKey) ||
        !digest(input.requestDigest) ||
        ![input.revision, input.authorization].every(
          (n) =>
            Number.isSafeInteger(n) && n >= 0 && n < Number.MAX_SAFE_INTEGER,
        )
      )
        throw new Error("Resolve the previous lifecycle command first");
      const value = Object.freeze({
        operation: Symbol(),
        operationKey: input.operationKey,
        revision: input.revision,
        authorization: input.authorization,
        requestDigest: input.requestDigest,
        receiptId: null,
      });
      records.set(scope, { kind: "project-lifecycle", value });
      notify();
      return value;
    },
    recordProjectLifecycleReceipt(
      project: string,
      operation: symbol,
      receiptId: string,
    ) {
      const scope = lifecycleScope(project),
        previous = get(scope, "project-lifecycle");
      if (
        scope === null ||
        previous?.operation !== operation ||
        !opaqueIdentity(receiptId) ||
        (previous.receiptId !== null && previous.receiptId !== receiptId)
      )
        throw new Error("Invalid lifecycle receipt identity");
      const value = Object.freeze({ ...previous, receiptId });
      records.set(scope, { kind: "project-lifecycle", value });
      notify();
    },
    resolveProjectLifecycle(project: string, operation: symbol) {
      const scope = lifecycleScope(project);
      if (
        scope !== null &&
        get(scope, "project-lifecycle")?.operation === operation
      ) {
        records.delete(scope);
        notify();
      }
    },
    federationUpload(provider: string) {
      return get(federationScope(provider), "federation");
    },
    beginFederationUpload(
      provider: string,
      operationKey: string | null,
    ): FederationUpload {
      const scope = federationScope(provider);
      if (
        scope === null ||
        records.has(scope) ||
        (operationKey !== null && !opaqueKey(operationKey))
      )
        throw new Error("Resolve the previous credential submission first");
      const value = Object.freeze({
        operation: Symbol(),
        generation: null,
        operationKey,
      });
      records.set(scope, { kind: "federation", value });
      notify();
      return value;
    },
    recordFederationGeneration(
      provider: string,
      operation: symbol,
      generation: number,
    ) {
      const scope = federationScope(provider),
        value = get(scope, "federation");
      if (
        scope === null ||
        !value ||
        value.operation !== operation ||
        !Number.isSafeInteger(generation) ||
        generation <= 0 ||
        (value.generation !== null && value.generation !== generation)
      )
        return;
      records.set(scope, {
        kind: "federation",
        value: Object.freeze({ ...value, generation }),
      });
      notify();
    },
    resolveFederationUpload(provider: string, operation: symbol) {
      const scope = federationScope(provider);
      if (scope !== null && get(scope, "federation")?.operation === operation) {
        records.delete(scope);
        notify();
      }
    },
    subscribeModelCredentialAttempts: subscribe,
    subscribeModelCatalogAttempts: subscribe,
    modelCatalogAttempt(target: ModelCredentialTarget) {
      return get(catalogScope(target), "model-catalog");
    },
    beginModelCatalogAttempt(
      target: ModelCredentialTarget,
      operationKey: string,
      revision: number,
      credentialOperationId: string,
    ): ModelCatalogAttempt {
      const scope = catalogScope(target),
        previous = get(scope, "model-catalog");
      if (
        scope === null ||
        !opaqueKey(operationKey) ||
        !Number.isSafeInteger(revision) ||
        revision <= 0 ||
        !opaqueIdentity(credentialOperationId) ||
        (previous && !["succeeded", "failed"].includes(previous.state))
      )
        throw new Error("Resolve the original catalog check first");
      const value: ModelCatalogAttempt = Object.freeze({
        operation: Symbol(),
        operationKey,
        revision,
        credentialOperationId,
        stagedGeneration: null,
        operationId: null,
        state: "unconfirmed",
        observation: null,
      });
      records.set(scope, { kind: "model-catalog", value });
      notify();
      return value;
    },
    recordModelCatalogOperation(
      target: ModelCredentialTarget,
      operation: symbol,
      update: {
        operationId: string;
        state: Exclude<ModelCatalogAttempt["state"], "unconfirmed">;
        stagedGeneration: number;
        observation: ModelCatalogAttempt["observation"];
      },
    ) {
      const scope = catalogScope(target),
        value = get(scope, "model-catalog");
      if (
        !Number.isSafeInteger(update.stagedGeneration) ||
        update.stagedGeneration < 1 ||
        (value?.operation === operation &&
          value.stagedGeneration !== null &&
          value.stagedGeneration !== update.stagedGeneration)
      )
        throw new Error("Catalog credential generation differs");
      const states = [
        "accepted",
        "running",
        "reconciliation_required",
        "succeeded",
        "failed",
      ];
      if (
        scope === null ||
        !value ||
        value.operation !== operation ||
        !opaqueIdentity(update.operationId) ||
        !states.includes(update.state) ||
        (value.operationId !== null &&
          value.operationId !== update.operationId) ||
        (["succeeded", "failed", "reconciliation_required"].includes(
          value.state,
        ) &&
          value.state !== update.state) ||
        (value.state === "running" && update.state === "accepted")
      )
        return;
      const observation =
        update.observation === null
          ? null
          : Object.freeze({
              outcome: update.observation.outcome,
              attempted_sends: update.observation.attempted_sends,
              http_status: update.observation.http_status,
              model_ids: Object.freeze([...update.observation.model_ids]),
              credential_access: update.observation.credential_access,
              identity_and_billing: update.observation.identity_and_billing,
              runtime_qualification: update.observation.runtime_qualification,
              credential_promotion: update.observation.credential_promotion,
            });
      if (
        ["succeeded", "failed", "reconciliation_required"].includes(
          value.state,
        ) &&
        JSON.stringify(value.observation) !== JSON.stringify(observation)
      )
        return;
      records.set(scope, {
        kind: "model-catalog",
        value: Object.freeze({
          ...value,
          operationId: update.operationId,
          state: update.state,
          stagedGeneration: update.stagedGeneration,
          observation,
        }),
      });
      notify();
    },
    modelCredentialAttempt(target: ModelCredentialTarget) {
      return get(modelScope(target), "model");
    },
    beginModelCredentialAttempt(
      target: ModelCredentialTarget,
      operationKey: string,
      revision: number,
    ): ModelCredentialAttempt {
      const scope = modelScope(target);
      if (
        scope === null ||
        records.has(scope) ||
        !opaqueKey(operationKey) ||
        !Number.isSafeInteger(revision) ||
        revision <= 0
      )
        throw new Error("Resolve the previous credential submission first");
      const value: ModelCredentialAttempt = Object.freeze({
        operation: Symbol(),
        operationKey,
        revision,
        operationId: null,
        state: "unconfirmed",
      });
      records.set(scope, { kind: "model", value });
      notify();
      return value;
    },
    recordModelCredentialOperation(
      target: ModelCredentialTarget,
      operation: symbol,
      update: {
        operationId: string;
        state: Exclude<ModelCredentialAttempt["state"], "unconfirmed">;
      },
    ) {
      const scope = modelScope(target),
        value = get(scope, "model");
      if (
        scope === null ||
        !value ||
        value.operation !== operation ||
        !opaqueIdentity(update.operationId) ||
        ![
          "accepted",
          "reconciliation_required",
          "succeeded",
          "failed",
        ].includes(update.state) ||
        (value.operationId !== null &&
          value.operationId !== update.operationId) ||
        (["succeeded", "failed"].includes(value.state) &&
          value.state !== update.state) ||
        (value.state === "reconciliation_required" &&
          update.state === "accepted")
      )
        return;
      records.set(scope, {
        kind: "model",
        value: Object.freeze({
          ...value,
          operationId: update.operationId,
          state: update.state,
        }),
      });
      notify();
    },
    subscribeCaseCancellation: subscribe,
    caseCancellation(caseId: string, generation: number) {
      return get(caseScope(caseId, generation), "case-cancellation");
    },
    beginCaseCancellation(
      caseId: string,
      generation: number,
      objectiveRevision: number,
      operationKey: string,
    ): CaseCancellationAttempt {
      const scope = caseScope(caseId, generation, true);
      if (
        scope === null ||
        records.has(scope) ||
        generation !== 1 ||
        !Number.isSafeInteger(objectiveRevision) ||
        objectiveRevision < 1 ||
        !opaqueKey(operationKey)
      )
        throw new Error("Resolve the existing Case cancellation first");
      const value = Object.freeze({
        operation: Symbol(),
        operationKey,
        generation,
        objectiveRevision,
        state: "unconfirmed" as const,
      });
      records.set(scope, { kind: "case-cancellation", value });
      notify();
      return value;
    },
    settleCaseCancellation(operation: symbol, received: boolean) {
      for (const [scope, record] of records) {
        if (
          record.kind !== "case-cancellation" ||
          record.value.operation !== operation
        )
          continue;
        if (received)
          records.set(scope, {
            kind: "case-cancellation",
            value: Object.freeze({ ...record.value, state: "received" }),
          });
        else if (record.value.state === "unconfirmed") records.delete(scope);
        notify();
        return;
      }
    },
    subscribeWorkspaceFiles: subscribe,
    subscribeWorkspaceLifecycle: subscribe,
    workspaceLifecycle(workspace: string) {
      return get(
        workspaceScope(workspace, "workspace-lifecycle"),
        "workspace-lifecycle",
      );
    },
    hasWorkspaceLifecycle() {
      const active = base();
      const project = active?.[0].project_permissions?.application_project_id;
      return (
        !!active &&
        !!project &&
        [...records.entries()].some(([key, record]) => {
          const scope = JSON.parse(key) as unknown[];
          return (
            record.kind === "workspace-lifecycle" &&
            record.value.state === "unconfirmed" &&
            scope[1] === active[1] &&
            scope[2] === active[2] &&
            scope[3] === project
          );
        })
      );
    },
    beginWorkspaceLifecycle(
      workspace: string,
      operationKey: string,
    ): WorkspaceLifecycleAttempt {
      const scope = workspaceScope(workspace, "workspace-lifecycle", true);
      if (
        scope === null ||
        records.has(scope) ||
        !opaqueKey(operationKey) ||
        get(
          workspaceScope(workspace, "workspace-upload"),
          "workspace-upload",
        ) ||
        get(
          workspaceScope(workspace, "workspace-publication"),
          "workspace-publication",
        )
      )
        throw new Error("Resolve workspace writers before suspension");
      const value = Object.freeze({
        operation: Symbol(),
        operationKey,
        state: "unconfirmed" as const,
      });
      records.set(scope, { kind: "workspace-lifecycle", value });
      notify();
      return value;
    },
    settleWorkspaceLifecycle(operation: symbol, suspended: boolean) {
      for (const [scope, record] of records) {
        if (
          record.kind !== "workspace-lifecycle" ||
          record.value.operation !== operation
        )
          continue;
        if (suspended)
          records.set(scope, {
            kind: "workspace-lifecycle",
            value: Object.freeze({ ...record.value, state: "suspended" }),
          });
        else if (record.value.state !== "suspended") records.delete(scope);
        notify();
        return;
      }
    },
    workspaceUpload(workspace: string) {
      return get(
        workspaceScope(workspace, "workspace-upload"),
        "workspace-upload",
      );
    },
    beginWorkspaceUpload(
      workspace: string,
      operationKey: string,
      intentDigest: string,
    ): WorkspaceUploadAttempt {
      const scope = workspaceScope(workspace, "workspace-upload", true);
      if (
        scope === null ||
        records.has(scope) ||
        !opaqueKey(operationKey) ||
        !digest(intentDigest) ||
        get(
          workspaceScope(workspace, "workspace-lifecycle"),
          "workspace-lifecycle",
        ) ||
        get(
          workspaceScope(workspace, "workspace-publication"),
          "workspace-publication",
        )
      )
        throw new Error("Resolve the previous file operation first");
      const value: WorkspaceUploadAttempt = Object.freeze({
        operation: Symbol(),
        operationKey,
        intentDigest,
        uploadId: null,
        contentKey: null,
        completionKey: null,
        previousCompletionKey: null,
        phase: "admitting",
      });
      records.set(scope, { kind: "workspace-upload", value });
      notify();
      return value;
    },
    recordWorkspaceUpload(
      workspace: string,
      operation: symbol,
      update: {
        uploadId: string;
        phase: WorkspaceUploadAttempt["phase"];
        contentKey?: string;
        completionKey?: string;
        receiptKey?: string;
        observed?: true;
      },
    ) {
      const scope = workspaceScope(workspace, "workspace-upload"),
        value = get(scope, "workspace-upload");
      if (
        scope === null ||
        !value ||
        value.operation !== operation ||
        !opaqueIdentity(update.uploadId) ||
        (value.uploadId !== null && value.uploadId !== update.uploadId) ||
        (update.contentKey !== undefined &&
          (!opaqueKey(update.contentKey) ||
            (value.contentKey !== null &&
              value.contentKey !== update.contentKey))) ||
        (update.completionKey !== undefined &&
          (!opaqueKey(update.completionKey) ||
            (value.completionKey !== null &&
              value.completionKey !== update.completionKey &&
              !(
                ["scanning", "uploaded"].includes(value.phase) &&
                update.phase === "completion_unknown"
              )))) ||
        (update.phase === "scanning" &&
          update.observed !== true &&
          (value.completionKey === null ||
            update.receiptKey !== value.completionKey)) ||
        (["ready", "blocked", "expired"].includes(value.phase) &&
          update.phase !== value.phase &&
          !(value.phase === "ready" && update.phase === "expired")) ||
        (value.phase !== "admitting" && update.phase === "admitting") ||
        ([
          "content_unknown",
          "uploaded",
          "completion_unknown",
          "scanning",
        ].includes(value.phase) &&
          update.phase === "admitted") ||
        (value.phase === "completion_unknown" &&
          (update.phase === "content_unknown" ||
            (update.phase === "uploaded" && update.observed !== true)))
      )
        return;
      records.set(scope, {
        kind: "workspace-upload",
        value: Object.freeze({
          ...value,
          uploadId: update.uploadId,
          phase: update.phase,
          contentKey: update.contentKey ?? value.contentKey,
          completionKey: update.completionKey ?? value.completionKey,
          previousCompletionKey:
            update.completionKey !== undefined &&
            update.completionKey !== value.completionKey
              ? value.completionKey
              : value.previousCompletionKey,
        }),
      });
      notify();
    },
    resolveWorkspaceUpload(
      workspace: string,
      operation: symbol,
      reason: "rejected" | "published" | "terminal",
    ) {
      const scope = workspaceScope(workspace, "workspace-upload"),
        value = get(scope, "workspace-upload");
      if (
        scope === null ||
        !value ||
        value.operation !== operation ||
        !(
          (reason === "rejected" && value.phase === "admitting") ||
          (reason === "published" && value.phase === "ready") ||
          (reason === "terminal" &&
            ["blocked", "expired"].includes(value.phase))
        )
      )
        return;
      records.delete(scope);
      notify();
    },
    workspacePublication(workspace: string) {
      return get(
        workspaceScope(workspace, "workspace-publication"),
        "workspace-publication",
      );
    },
    beginWorkspacePublication(
      workspace: string,
      operationKey: string,
      expectedHead: string | null,
      manifestDigest: string,
    ): WorkspacePublication {
      const scope = workspaceScope(workspace, "workspace-publication", true);
      if (
        scope === null ||
        records.has(scope) ||
        !opaqueKey(operationKey) ||
        !digest(manifestDigest) ||
        get(
          workspaceScope(workspace, "workspace-lifecycle"),
          "workspace-lifecycle",
        ) ||
        (expectedHead !== null && !opaqueIdentity(expectedHead))
      )
        throw new Error("Resolve the previous revision first");
      const value = Object.freeze({
        operation: Symbol(),
        operationKey,
        expectedHead,
        manifestDigest,
      });
      records.set(scope, { kind: "workspace-publication", value });
      notify();
      return value;
    },
    resolveWorkspacePublication(workspace: string, operation: symbol) {
      const scope = workspaceScope(workspace, "workspace-publication"),
        value = get(scope, "workspace-publication");
      if (scope !== null && value?.operation === operation) {
        records.delete(scope);
        notify();
      }
    },
  };
}
