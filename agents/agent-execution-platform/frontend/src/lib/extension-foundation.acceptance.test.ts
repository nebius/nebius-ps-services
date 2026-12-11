import { QueryClient } from "@tanstack/react-query";
import { bytesToHex } from "@noble/hashes/utils.js";
import { sha256 } from "@noble/hashes/sha2.js";
import { afterEach, expect, it, vi } from "vitest";
import type { SessionView } from "./contracts";
import { createSessionClient, type ResponseResult } from "./session";
import {
  commandReceipt,
  evidencePath,
  installCommand,
  installation,
  installationPage,
  lifecycleCommand,
  qualificationEvidence,
  toolsPath,
  type ExtensionPackage,
  type Installation,
  type QualificationEvidence,
} from "./extension-installation";
import { federationSession } from "../test/federation-fixtures";

// Local literals deliberately keep the predecessor refusal oracle independent
// of the new module's existence and of its scope derivation implementation.
const tenant = { kind: "tenant", tenant: "tenant-one" } as const;
const project = {
  kind: "project",
  tenant: "tenant-one",
  project: "project-one",
} as const;
type Target =
  | { kind: "tenant"; tenant: string }
  | { kind: "project"; tenant: string; project: string };
function scope(target: Target) {
  return target.kind === "tenant"
    ? { ...target, principal: "person-one", project: null }
    : { ...target, principal: "person-one" };
}
const tenantScope = {
  kind: "tenant",
  principal: "person-one",
  tenant: "tenant-one",
  project: null,
} as const;
const projectScope = {
  kind: "project",
  principal: "person-one",
  tenant: "tenant-one",
  project: "project-one",
} as const;
const base = "/v1/tenants/tenant-one/foundation";
const payload = new Uint8Array([80, 75, 1, 2, 3]);
const carrierDigest = bytesToHex(sha256(payload));
function receipt(target: Target = tenant) {
  return {
    artifact_id: "artifact-one",
    tenant_id: target.tenant,
    application_project_id: target.kind === "project" ? target.project : null,
    sha256: carrierDigest,
    size_bytes: payload.length,
    expires_at: "2099-01-01T00:00:00Z",
  };
}
const source = {
  kind: "upload" as const,
  reference: "artifact-one",
  digest: carrierDigest,
  commit: null,
};
function record(target: Target = tenant): Installation {
  return {
    installation_id: "installation-one",
    tenant_id: target.tenant,
    application_project_id: target.kind === "project" ? target.project : null,
    scope: target.kind,
    kind: "skill",
    revision: 1,
    scope_revision: 4,
    state: "uploaded",
    package_digest: null,
    bundle_digest: null,
    policy_revision: 1,
    source: { ...source },
    access: {
      eligible_role_ids: ["agent-role-one"],
      destination_binding_ids: [],
      credential_connection_ids: [],
      execution_profile_id: "instruction-only-v1",
    },
    mandatory: target.kind === "tenant",
    evidence_ids: [],
    reason_code: null,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
    display_name: "Instruction candidate",
    version: "1.0",
    component_ids: [],
  };
}
function manifest(): ExtensionPackage {
  return {
    schema_version: 1,
    namespace: "tenant/tenant-one",
    name: "Instruction candidate",
    version: "1.0",
    source: { ...source },
    artifact_digest: carrierDigest,
    provenance_artifact_id: "provenance",
    dependency_inventory_artifact_id: "inventory",
    components: [
      {
        skill_id: "skill-one",
        version: "1.0",
        metadata: {
          owner: "author",
          source_commit: null,
          license: "MIT",
          provenance_ref: "provenance",
          compatibility_evidence_ids: ["unverified-compatibility"],
          evaluation_evidence_ids: ["unverified-evaluation"],
          revocation_key: "revoke",
        },
        artifact_id: "artifact-one",
        artifact_digest: carrierDigest,
        entrypoint: "SKILL.md",
        files: [{ path: "SKILL.md", sha256: "b".repeat(64) }],
        depends_on_skill_ids: [],
        required_tool_profile_ids: [],
        allow_implicit_invocation: false,
        content_kind: "instruction_only",
      },
    ],
  };
}
function qualified(): Installation {
  return {
    ...record(),
    state: "ready_to_activate",
    revision: 5,
    scope_revision: 8,
    package_digest: "c".repeat(64),
    bundle_digest: carrierDigest,
    component_ids: ["skill-one"],
    evidence_ids: ["evidence-one"],
    reason_code: "instruction_only_qualified",
  };
}
function evidence(): QualificationEvidence {
  return {
    evidence_id: "evidence-one",
    tenant_id: "tenant-one",
    application_project_id: null,
    installation_id: "installation-one",
    validated_revision: 3,
    testing_revision: 4,
    qualified_revision: 5,
    package_digest: "c".repeat(64),
    bundle_digest: carrierDigest,
    inventory_digest: "d".repeat(64),
    order_digest: "e".repeat(64),
    file_count: 1,
    skill_count: 1,
    policy_revision: 1,
    profile: "instruction-only-v1",
    scope: "instruction-only-content-qualification",
    qualified_for_runtime: false,
    checks: [
      "carrier_custody",
      "archive_structure",
      "complete_inventory",
      "instruction_text",
      "entrypoints",
      "dependency_order",
    ],
    not_applicable_checks: ["mcp_discovery", "script_execution", "hook_events"],
    created_at: "2026-12-08T00:00:01Z",
  };
}
function json(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
function zip() {
  const file = new File([payload], "instruction.zip");
  Object.defineProperty(file, "stream", {
    value: () => new Response(payload).body,
  });
  return file;
}
function session(target: Target = tenant): SessionView {
  return {
    ...federationSession(["tenant.tools.manage"]),
    tenant_id: target.tenant,
    project_permissions:
      target.kind === "project"
        ? {
            application_project_id: target.project,
            authorization_revision: 1,
            permissions: [
              "project.tools.read",
              "project.tools.install",
              "project.tools.manage",
            ],
          }
        : null,
  };
}
const close: (() => void)[] = [];
afterEach(() => {
  close.splice(0).forEach((dispose) => dispose());
});
function rig(response: typeof fetch = async () => json({}, 503)) {
  let current = session();
  const fetcher = vi.fn<typeof fetch>((input, init) =>
    String(input).startsWith("/v1/session")
      ? Promise.resolve(json(current))
      : response(input, init),
  );
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const client = createSessionClient(cache, fetcher);
  close.push(() => {
    client.dispose();
    cache.clear();
  });
  return {
    client,
    fetcher,
    async access(view: SessionView) {
      current = view;
      return client.bootstrap(
        view.project_permissions?.application_project_id ?? null,
      );
    },
  };
}

it("rejects a mandatory project installation while accepting the same ordinary project record", () => {
  expect(installation(record(project), projectScope)).toEqual(record(project));
  expect(() =>
    installation({ ...record(project), mandatory: true }, projectScope),
  ).toThrow();
});

it("keeps tenant authority independent of selected project and of tenant access administration", async () => {
  const r = rig();
  const tenantOnly = await r.access(session());
  for (const permission of ["read", "install", "manage"] as const)
    expect(
      r.client.hasExtensionAccess(tenantOnly, tenantScope, permission),
    ).toBe(true);
  expect(r.client.hasExtensionAccess(tenantOnly, projectScope, "install")).toBe(
    false,
  );
  const projectReadOnly = await r.access({
    ...session(project),
    project_permissions: {
      ...session(project).project_permissions!,
      permissions: ["project.tools.read"],
    },
  });
  expect(
    r.client.hasExtensionAccess(projectReadOnly, tenantScope, "manage"),
  ).toBe(true);
  expect(
    r.client.hasExtensionAccess(projectReadOnly, projectScope, "read"),
  ).toBe(true);
  expect(
    r.client.hasExtensionAccess(projectReadOnly, projectScope, "install"),
  ).toBe(false);
  expect(
    r.client.hasExtensionAccess(projectReadOnly, projectScope, "manage"),
  ).toBe(false);
  const adminOnly = await r.access({
    ...session(),
    governance_permissions: ["tenant.access.manage"],
  });
  expect(r.client.hasExtensionAccess(adminOnly, tenantScope)).toBe(false);
  expect(toolsPath(tenantScope)).toBe(base);
  expect(toolsPath(projectScope)).toBe(
    "/v1/tenants/tenant-one/projects/project-one/tools",
  );
});

it.each([
  { tenant_id: "tenant-two" },
  { application_project_id: "project-one" },
  { scope: "project" },
  { mandatory: false },
])("rejects a tenant list with substituted identity %j", (change) => {
  expect(installation(record(), tenantScope)).toEqual(record());
  expect(() =>
    installationPage(
      {
        items: [{ ...record(), ...change }],
        next_cursor: null,
        scope_revision: 4,
      },
      tenantScope,
    ),
  ).toThrow();
});

it("binds Foundation admission to the tenant manifest, carrier and mandatory response", () => {
  const command = installCommand(
    tenantScope,
    manifest(),
    receipt(),
    "skill",
    ["agent-role-one"],
    3,
  );
  expect(command.path).toBe(base);
  expect(command.body).toMatchObject({
    expected_scope_revision: 3,
    external_manifest: { namespace: "tenant/tenant-one" },
  });
  expect(command.body).not.toHaveProperty("mandatory");
  const response: ResponseResult<unknown> = {
    status: 201,
    value: record(),
    retryWindow: null,
    actions: { location: base + "/installation-one" },
  };
  expect(commandReceipt(response, command)).toEqual(record());
  for (const change of [
    { kind: "plugin" },
    { mandatory: false },
    { application_project_id: "project-one" },
  ])
    expect(() =>
      commandReceipt(
        { ...response, value: { ...record(), ...change } },
        command,
      ),
    ).toThrow();
  expect(() =>
    commandReceipt(
      {
        ...response,
        actions: { location: toolsPath(projectScope, "installation-one") },
      },
      command,
    ),
  ).toThrow();
  expect(() =>
    installCommand(
      tenantScope,
      { ...manifest(), namespace: "project/project-one" },
      receipt(),
      "skill",
      [],
      3,
    ),
  ).toThrow();
  expect(() =>
    installCommand(tenantScope, manifest(), receipt(project), "skill", [], 3),
  ).toThrow();
});

it("accepts only original tenant evidence, including historical disabled and removed candidates", () => {
  for (const state of ["ready_to_activate", "disabled", "removed"] as const) {
    const row = {
      ...qualified(),
      state,
      revision: state === "ready_to_activate" ? 5 : 7,
    };
    expect(
      qualificationEvidence(evidence(), tenantScope, row, "evidence-one")
        .qualified_for_runtime,
    ).toBe(false);
    expect(evidencePath(tenantScope, row)).toBe(
      base + "/installation-one/evidence/evidence-one",
    );
    for (const change of [
      { tenant_id: "tenant-two" },
      { application_project_id: "project-one" },
      { installation_id: "another-candidate" },
      { evidence_id: "another-evidence" },
    ])
      expect(() =>
        qualificationEvidence(
          { ...evidence(), ...change },
          tenantScope,
          row,
          "evidence-one",
        ),
      ).toThrow();
  }
});

it("blocks dispatch after permission loss and ignores an old upload reply after access refresh", async () => {
  let release!: (value: Response) => void;
  const r = rig(
    () =>
      new Promise<Response>((resolve) => {
        release = resolve;
      }),
  );
  const original = await r.access(session());
  await r.client.extensionUpload.select(zip(), tenant);
  const pending = r.client.extensionUpload.submit(tenant);
  await vi.waitFor(() => expect(release).toBeDefined());
  await r.access({
    ...session(),
    authorization_revision: 2,
    governance_permissions: [],
  });
  expect(r.client.hasExtensionAccess(original, tenantScope, "install")).toBe(
    false,
  );
  await expect(r.client.extensionUpload.submit(tenant)).rejects.toThrow();
  release(json(receipt(), 201));
  await pending;
  await r.access({ ...session(), authorization_revision: 3 });
  expect(r.client.extensionUpload.snapshot(tenant)).toMatchObject({
    phase: "unconfirmed",
    receipt: null,
    fileAvailable: false,
  });
  expect(
    r.fetcher.mock.calls.filter(([url]) => String(url).endsWith("/uploads")),
  ).toHaveLength(1);
});

it("does not give a tenant selection to a project submitter and keeps only one physical upload owner", async () => {
  const r = rig(async () => json(receipt(project), 201));
  await r.access(session(project));
  await r.client.extensionUpload.select(zip(), tenant);
  await expect(r.client.extensionUpload.submit(project)).rejects.toThrow();
  await r.client.extensionUpload.select(zip(), project);
  expect(r.client.extensionUpload.snapshot(tenant)?.fileAvailable).toBe(false);
  await expect(r.client.extensionUpload.submit(tenant)).rejects.toThrow();
  await r.client.extensionUpload.submit(project);
  expect(r.client.extensionUpload.snapshot(project)?.receipt).toEqual(
    receipt(project),
  );
  expect(
    r.fetcher.mock.calls
      .filter(([url]) => String(url).endsWith("/uploads"))
      .map(([url]) => String(url)),
  ).toEqual([toolsPath(projectScope) + "/uploads"]);
});

it.each(["tenant", "project"] as const)(
  "keeps a foreign %s upload receipt unconfirmed",
  async (foreign) => {
    const r = rig(async () =>
      json(
        foreign === "project"
          ? receipt(project)
          : { ...receipt(), tenant_id: "tenant-two" },
        201,
      ),
    );
    await r.access(session());
    await r.client.extensionUpload.select(zip(), tenant);
    const original = r.client.extensionUpload.snapshot(tenant)!;
    await r.client.extensionUpload.submit(tenant);
    expect(r.client.extensionUpload.snapshot(tenant)).toMatchObject({
      operation: original.operation,
      operationKey: original.operationKey,
      phase: "unconfirmed",
      receipt: null,
    });
  },
);

it("preserves an original command symbol across GETs, navigation and authority revisions", async () => {
  const r = rig(async () =>
    json({ items: [], next_cursor: null, scope_revision: 4 }),
  );
  await r.access(session());
  const command = lifecycleCommand(tenantScope, record(), "disable");
  const input = {
    operationKey: "original-foundation-key",
    action: command.action,
    installationId: command.installationId,
    expectedRevision: command.expectedRevision,
    requestDigest: command.requestDigest,
  };
  const original = r.client.beginExtension(tenantScope, input);
  await r.client.query(["acceptance-inventory"], base);
  expect(r.client.extensionAttempt(tenantScope)?.operation).toBe(
    original.operation,
  );
  expect(() =>
    r.client.beginExtension(tenantScope, {
      ...input,
      operationKey: "replacement-foundation-key",
    }),
  ).toThrow();
  await r.access(session(project));
  expect(r.client.extensionAttempt(projectScope)).toBeNull();
  await r.access({
    ...session(),
    authorization_revision: 2,
    governance_permissions: [],
  });
  expect(() => r.client.beginExtension(tenantScope, input)).toThrow();
  await r.access({ ...session(), authorization_revision: 3 });
  expect(r.client.extensionAttempt(tenantScope)).toEqual(original);
  r.client.resolveExtension(Symbol("not the original capability"));
  expect(r.client.extensionAttempt(tenantScope)).toEqual(original);
  r.client.resolveExtension(original.operation);
  expect(r.client.extensionAttempt(tenantScope)).toBeNull();
});

it("shares the 32 unresolved command slots across tenant and project scopes", async () => {
  const r = rig();
  let first!: ReturnType<typeof r.client.beginExtension>;
  for (let index = 0; index < 32; index++) {
    const target: Target =
      index % 2 === 0
        ? { kind: "tenant", tenant: `tenant-${Math.floor(index / 2)}` }
        : {
            kind: "project",
            tenant: `tenant-${Math.floor(index / 2)}`,
            project: "same-project",
          };
    await r.access(session(target));
    const attempt = r.client.beginExtension(scope(target), {
      operationKey: `foundation-slot-${index}`,
      action: "install",
      installationId: null,
      expectedRevision: 0,
      requestDigest: "a".repeat(64),
    });
    if (index === 0) first = attempt;
  }
  await r.access(session());
  const input = {
    operationKey: "foundation-overflow-key",
    action: "install" as const,
    installationId: null,
    expectedRevision: 0,
    requestDigest: "a".repeat(64),
  };
  expect(() => r.client.beginExtension(tenantScope, input)).toThrow();
  r.client.resolveExtension(first.operation);
  expect(r.client.beginExtension(tenantScope, input).operationKey).toBe(
    input.operationKey,
  );
});

it("shares the 64 unresolved upload slots across both scope kinds without replacement", async () => {
  const r = rig();
  for (let index = 0; index < 64; index++) {
    const target: Target =
      index % 2 === 0
        ? { kind: "tenant", tenant: `tenant-${Math.floor(index / 2)}` }
        : {
            kind: "project",
            tenant: `tenant-${Math.floor(index / 2)}`,
            project: "same-project",
          };
    await r.access(session(target));
    await r.client.extensionUpload.select(zip(), target);
    await r.client.extensionUpload.submit(target);
    expect(r.client.extensionUpload.snapshot(target)?.phase).toBe(
      "unconfirmed",
    );
  }
  await r.access(session());
  await expect(
    r.client.extensionUpload.select(zip(), tenant),
  ).rejects.toThrow();
  expect(
    r.fetcher.mock.calls.filter(([url]) => String(url).endsWith("/uploads")),
  ).toHaveLength(64);
  const first: Target = { kind: "tenant", tenant: "tenant-0" };
  await r.access(session(first));
  const original = r.client.extensionUpload.snapshot(first)!;
  await r.client.extensionUpload.select(zip(), first);
  expect(r.client.extensionUpload.snapshot(first)).toMatchObject({
    operation: original.operation,
    operationKey: original.operationKey,
  });
});
