import { describe, expect, it } from "vitest";
import { File as NativeFile } from "node:buffer";
import { createOutcomeRegistry } from "./session-outcomes";
import {
  extensionScope,
  extensionScopeKey,
  type ExtensionTarget,
  type ExtensionScope,
} from "./extension-scope";
import { modelSession } from "../test/model-configuration-fixtures";
import {
  MAX_MANIFEST_BYTES,
  canonicalJSON,
  commandReceipt,
  evidencePath,
  installCommand,
  installation,
  installationPage,
  lifecycleCommand,
  parseManifest,
  parseManifestJSON,
  readManifestFile,
  qualificationEvidence,
  scopeView,
  testCommand,
  type ExtensionPackage,
  type Installation,
  type QualificationEvidence,
} from "./extension-installation";

const scope = {
  kind: "project" as const,
  principal: "person-one",
  tenant: "tenant-one",
  project: "project-one",
};
const receipt = {
  artifact_id: "artifact-one",
  tenant_id: scope.tenant,
  application_project_id: scope.project,
  sha256: "a".repeat(64),
  size_bytes: 100,
  expires_at: "2099-01-01T00:00:00Z",
};
const source = {
  kind: "upload" as const,
  reference: receipt.artifact_id,
  digest: receipt.sha256,
  commit: null,
};
function manifest(): ExtensionPackage {
  return {
    schema_version: 1,
    namespace: "project/project-one",
    name: "A <script>alert(1)</script> skill",
    version: "1.0",
    source: { ...source },
    artifact_digest: receipt.sha256,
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
          compatibility_evidence_ids: ["unverified"],
          evaluation_evidence_ids: ["unverified"],
          revocation_key: "revoke",
        },
        artifact_id: receipt.artifact_id,
        artifact_digest: receipt.sha256,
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
const bytes = (value: unknown) =>
  new TextEncoder().encode(JSON.stringify(value));
function record(): Installation {
  return {
    installation_id: "installation-one",
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    scope: "project",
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
    mandatory: false,
    evidence_ids: [],
    reason_code: null,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
    display_name: manifest().name,
    version: "1.0",
    component_ids: [],
  };
}
const path =
  "/v1/tenants/tenant-one/projects/project-one/tools/installation-one";

function validatedRecord(): Installation {
  return {
    ...record(),
    state: "validated",
    revision: 3,
    scope_revision: 6,
    package_digest: "c".repeat(64),
    component_ids: ["skill-one"],
    reason_code: "instruction_only_structure",
  };
}
function qualifiedRecord(): Installation {
  return {
    ...validatedRecord(),
    state: "ready_to_activate",
    revision: 5,
    scope_revision: 8,
    bundle_digest: source.digest,
    evidence_ids: ["evidence-one"],
    reason_code: "instruction_only_qualified",
  };
}
function evidence(): QualificationEvidence {
  return {
    evidence_id: "evidence-one",
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    installation_id: "installation-one",
    validated_revision: 3,
    testing_revision: 4,
    qualified_revision: 5,
    package_digest: "c".repeat(64),
    bundle_digest: source.digest,
    inventory_digest: "d".repeat(64),
    order_digest: "e".repeat(64),
    file_count: 2,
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

describe("instruction-only qualification", () => {
  it("binds the test command to the current validated revision, manifest and policy", () => {
    const command = testCommand(scope, validatedRecord());
    expect(command.path).toBe(path + "/test");
    expect(command.body).toEqual({
      expected_revision: 3,
      package_digest: "c".repeat(64),
      policy_revision: 1,
    });
    expect(Object.isFrozen(command.body)).toBe(true);
    for (const state of [
      "uploaded",
      "testing",
      "ready_to_activate",
      "disabled",
      "removed",
    ] as const)
      expect(() =>
        testCommand(scope, { ...validatedRecord(), state }),
      ).toThrow();
    expect(() =>
      testCommand(scope, {
        ...validatedRecord(),
        revision: Number.MAX_SAFE_INTEGER - 1,
      }),
    ).toThrow();
  });
  it("accepts only the original testing receipt, never the current terminal result", () => {
    const command = testCommand(scope, validatedRecord());
    const result = {
      ...validatedRecord(),
      state: "testing" as const,
      revision: 4,
      scope_revision: 7,
      reason_code: "instruction_only_testing",
    };
    const response = {
      status: 202,
      value: result,
      actions: { location: path },
      retryWindow: null,
    };
    expect(commandReceipt(response, command)).toEqual(result);
    for (const change of [
      { reason_code: null },
      { package_digest: "f".repeat(64) },
      { policy_revision: 2 },
      { revision: 5 },
      { bundle_digest: source.digest },
      { evidence_ids: ["evidence-one"] },
      { state: "ready_to_activate" },
    ])
      expect(() =>
        commandReceipt(
          { ...response, value: { ...result, ...change } },
          command,
        ),
      ).toThrow();
    expect(() =>
      commandReceipt({ ...response, value: qualifiedRecord() }, command),
    ).toThrow();
  });
  it("reads exact historical evidence and preserves it through disable and removal receipts", () => {
    const current = qualifiedRecord();
    expect(installation(current, scope)).toEqual(current);
    expect(evidencePath(scope, current)).toBe(path + "/evidence/evidence-one");
    expect(
      qualificationEvidence(evidence(), scope, current, "evidence-one"),
    ).toEqual(evidence());
    expect(
      Object.isFrozen(
        qualificationEvidence(evidence(), scope, current, "evidence-one"),
      ),
    ).toBe(true);
    for (const action of ["disable", "remove"] as const) {
      const command = lifecycleCommand(scope, current, action);
      const next = {
        ...current,
        state:
          action === "disable" ? ("disabled" as const) : ("removed" as const),
        revision: 6,
        scope_revision: 9,
        reason_code: null,
      };
      const response = {
        status: 202,
        value: next,
        actions: { location: path },
        retryWindow: null,
      };
      expect(commandReceipt(response, command)).toEqual(next);
      expect(
        qualificationEvidence(evidence(), scope, next, "evidence-one"),
      ).toEqual(evidence());
      expect(() =>
        commandReceipt(
          {
            ...response,
            value: { ...next, bundle_digest: null, evidence_ids: [] },
          },
          command,
        ),
      ).toThrow();
    }
  });
  it.each([
    { tenant_id: "other" },
    { application_project_id: "other" },
    { application_project_id: null },
    { installation_id: "other" },
    { evidence_id: "other" },
    { package_digest: "f".repeat(64) },
    { bundle_digest: "f".repeat(64) },
    { inventory_digest: "not-a-digest" },
    { order_digest: "not-a-digest" },
    { validated_revision: 2 },
    { testing_revision: 3 },
    { qualified_revision: 6 },
    { qualified_revision: Number.MAX_SAFE_INTEGER + 1 },
    { skill_count: 2 },
    { file_count: 0 },
    { policy_revision: 2 },
    { qualified_for_runtime: true },
    { profile: "executable" },
    { checks: ["mcp_discovery"] },
    { not_applicable_checks: [] },
    { storage_version: "private" },
    { created_at: "not-a-time" },
  ])("rejects substituted or incomplete evidence: %j", (change) => {
    expect(() =>
      qualificationEvidence(
        { ...evidence(), ...change },
        scope,
        qualifiedRecord(),
        "evidence-one",
      ),
    ).toThrow();
  });
  it("rejects qualification fields on prequalification records and mismatched archive identity", () => {
    expect(() =>
      installation(
        {
          ...record(),
          bundle_digest: source.digest,
          evidence_ids: ["evidence-one"],
        },
        scope,
      ),
    ).toThrow();
    expect(() =>
      installation(
        { ...qualifiedRecord(), bundle_digest: "f".repeat(64) },
        scope,
      ),
    ).toThrow();
    expect(() => evidencePath(scope, validatedRecord())).toThrow();
    expect(() =>
      qualificationEvidence(
        evidence(),
        scope,
        { ...qualifiedRecord(), evidence_ids: ["different"] },
        "evidence-one",
      ),
    ).toThrow();
    const missing = { ...evidence() } as Partial<QualificationEvidence>;
    delete missing.order_digest;
    expect(() =>
      qualificationEvidence(missing, scope, qualifiedRecord(), "evidence-one"),
    ).toThrow();
  });
});

describe("strict bounded manifest parsing", () => {
  it.each([
    '{"name":"first","name":"second"}',
    '{"name":"first","\\u006eame":"second"}',
    '{"a":{"x":1,"\\u0078":2}}',
    '{"a":[{"x":1,"x":2}]}',
    '{"__proto__":1,"\\u005f_proto__":2}',
    '{"constructor":1,"\\u0063onstructor":2}',
    '{"valueOf":1,"\\u0076alueOf":2}',
    '{"value":"\\ud800"}',
    '{"\\udfff":1}',
    '{"number":9007199254740992}',
    '{"number":1e309}',
    '{"a":1,}',
    "[1,]",
    "01",
    "{} {}",
    '"bad\nstring"',
  ])("rejects ambiguous or invalid JSON: %s", (text) => {
    expect(() => parseManifestJSON(new TextEncoder().encode(text))).toThrow(
      "bounded UTF-8",
    );
  });
  it("rejects invalid UTF-8, byte overflow, nesting and node overflow", () => {
    for (const input of [
      new Uint8Array([0xff]),
      new Uint8Array(MAX_MANIFEST_BYTES + 1),
      new TextEncoder().encode("[".repeat(34) + "0" + "]".repeat(34)),
      new TextEncoder().encode("[" + "0,".repeat(100000) + "0]"),
    ])
      expect(() => parseManifestJSON(input)).toThrow();
  });
  it("preserves legal scalars and treats __proto__ as an own property", () => {
    const value = parseManifestJSON(
      new TextEncoder().encode(
        '{"__proto__":{"polluted":true},"constructor":"data","valueOf":123,"emoji":"\\ud83d\\ude80","number":1.5}',
      ),
    ) as Record<string, unknown>;
    expect(Object.getPrototypeOf(value)).toBe(Object.prototype);
    expect(Object.hasOwn(value, "__proto__")).toBe(true);
    expect(Object.getOwnPropertyDescriptor(value, "__proto__")).toEqual({
      value: { polluted: true },
      enumerable: true,
      writable: true,
      configurable: true,
    });
    expect(value["constructor"]).toBe("data");
    expect(value["valueOf"]).toBe(123);
    expect(value["emoji"]).toBe("🚀");
    expect({}).not.toHaveProperty("polluted");
  });
  it("validates the generated schema without coercion or dropping unknown properties", () => {
    expect(parseManifest(bytes(manifest()))).toEqual(manifest());
    for (const value of [
      { ...manifest(), schema_version: "1" },
      { ...manifest(), hidden: true },
      { ...manifest(), components: [] },
    ])
      expect(() => parseManifest(bytes(value))).toThrow();
    expect(Object.isFrozen(parseManifest(bytes(manifest())).components)).toBe(
      true,
    );
  });
  it("does not echo content into validation errors", () => {
    expect(() => parseManifest(bytes({ private: "do-not-echo-this" }))).toThrow(
      /^Choose a valid, bounded/,
    );
  });
  it("cancels reading and rejects inconsistent streamed lengths", async () => {
    const input = bytes(manifest());
    const file = new File([input], "manifest.json");
    Object.defineProperty(file, "stream", {
      value: () => new Response(input).body,
    });
    const signal = new AbortController();
    await expect(readManifestFile(file, signal.signal)).resolves.toEqual(
      manifest(),
    );
    signal.abort();
    await expect(readManifestFile(file, signal.signal)).rejects.toThrow();
    const changed = new File(["x"], "manifest.json");
    Object.defineProperty(changed, "stream", {
      value: () => new Response(input).body,
    });
    await expect(
      readManifestFile(changed, new AbortController().signal),
    ).rejects.toThrow();
  });
});
it("accepts independent read, install and manage scopes without install-gating reads", () => {
  for (const right of [
    "project.tools.read",
    "project.tools.install",
    "project.tools.manage",
  ] as const)
    expect(extensionScope(modelSession([right]), scope)).toEqual(scope);
  expect(extensionScope(modelSession(["project.view"]), scope)).toBeNull();
});
it("requires exact quarantine source, namespace, kind, profile and distinct agent-role intent", () => {
  const good = installCommand(
    scope,
    manifest(),
    receipt,
    "skill",
    ["agent-role-one"],
    3,
  );
  expect(good.body).toMatchObject({
    expected_scope_revision: 3,
    access: {
      execution_profile_id: "instruction-only-v1",
      credential_connection_ids: [],
      destination_binding_ids: [],
    },
  });
  expect(Object.isFrozen(good.body)).toBe(true);
  for (const bad of [
    { ...manifest(), namespace: "project/other" },
    { ...manifest(), source: { ...source, reference: "other" } },
    { ...manifest(), artifact_digest: "c".repeat(64) },
  ])
    expect(() =>
      installCommand(scope, bad, receipt, "skill", ["agent-role-one"], 3),
    ).toThrow();
  expect(() =>
    installCommand(scope, manifest(), receipt, "skill", [], 3),
  ).toThrow();
  expect(() =>
    installCommand(
      scope,
      manifest(),
      receipt,
      "skill",
      ["agent-role-one", "agent-role-one"],
      3,
    ),
  ).toThrow();
  expect(() =>
    installCommand(
      scope,
      manifest(),
      receipt,
      "skill",
      ["agent-role-one"],
      Number.MAX_SAFE_INTEGER,
    ),
  ).toThrow();
});
it("correlates complete admission receipts including status, Location, revision and source", () => {
  const command = installCommand(
    scope,
    manifest(),
    receipt,
    "skill",
    ["agent-role-one"],
    3,
  );
  const response = {
    status: 201,
    value: record(),
    actions: { location: path },
    retryWindow: null,
  };
  expect(commandReceipt(response, command)).toEqual(record());
  for (const responseChange of [
    { status: 202 },
    { actions: { location: "https://foreign.invalid" } },
    { actions: { location: path + "/validate" } },
  ])
    expect(() =>
      commandReceipt({ ...response, ...responseChange }, command),
    ).toThrow();
  for (const recordChange of [
    { revision: 2 },
    { scope_revision: 5 },
    { application_project_id: "other" },
    { display_name: "foreign" },
    { version: "other" },
    { package_digest: "a".repeat(64) },
    { source: { ...source, reference: "other" } },
  ])
    expect(() =>
      commandReceipt(
        { ...response, value: { ...record(), ...recordChange } },
        command,
      ),
    ).toThrow();
});
it("correlates lifecycle receipts and refuses runtime states or foreign pages", () => {
  const command = lifecycleCommand(scope, record(), "validate");
  const validated = {
    ...record(),
    state: "validating",
    revision: 2,
    scope_revision: 5,
  };
  expect(
    commandReceipt(
      {
        status: 202,
        value: validated,
        actions: { location: path },
        retryWindow: null,
      },
      command,
    ).state,
  ).toBe("validating");
  for (const change of [
    { installation_id: "other" },
    { revision: 3 },
    { state: "validated" },
    { scope_revision: 4 },
  ])
    expect(() =>
      commandReceipt(
        {
          status: 202,
          value: { ...validated, ...change },
          actions: { location: path },
          retryWindow: null,
        },
        command,
      ),
    ).toThrow();
  expect(() =>
    installationPage(
      { items: [record(), record()], next_cursor: null, scope_revision: 4 },
      scope,
    ),
  ).toThrow();
  expect(() =>
    installationPage(
      {
        items: [{ ...record(), state: "ready" }],
        next_cursor: null,
        scope_revision: 4,
      },
      scope,
    ),
  ).toThrow();
  expect(() =>
    scopeView(
      {
        tenant_id: "other",
        application_project_id: scope.project,
        scope_revision: 3,
      },
      scope,
    ),
  ).toThrow();
});
it("stores only bounded closed metadata, preserving original barriers across access and project changes", () => {
  let view = modelSession(["project.tools.install"]);
  const registry = createOutcomeRegistry(() => view);
  const input = {
    operationKey: "original-operation-key",
    action: "install" as const,
    installationId: null,
    expectedRevision: 3,
    requestDigest: "a".repeat(64),
    rawManifest: manifest(),
  };
  const first = registry.beginExtension(scope, input);
  expect(Object.keys(first).sort()).toEqual(
    [
      "operation",
      "operationKey",
      "action",
      "installationId",
      "expectedRevision",
      "requestDigest",
    ].sort(),
  );
  expect(() => registry.beginExtension(scope, input)).toThrow();
  view = modelSession(["project.tools.read"]);
  expect(registry.extensionAttempt(scope)).toBe(first);
  registry.resolveExtension(Symbol());
  expect(registry.extensionAttempt(scope)).toBe(first);
  for (let index = 1; index < 32; index++) {
    view = modelSession(["project.tools.install"], `project-${index}`);
    registry.beginExtension({ ...scope, project: `project-${index}` }, input);
  }
  view = modelSession(["project.tools.install"], "overflow");
  expect(() =>
    registry.beginExtension({ ...scope, project: "overflow" }, input),
  ).toThrow();
  registry.resolveExtension(first.operation);
  registry.beginExtension({ ...scope, project: "overflow" }, input);
  view = modelSession(["project.tools.install"]);
  expect(registry.extensionAttempt(scope)).toBeNull();
});
it("does not give read-only or install-only actors manage authority", () => {
  let view = modelSession(["project.tools.read"]);
  const registry = createOutcomeRegistry(() => view);
  const input = {
    operationKey: "original-operation-key",
    action: "install" as const,
    installationId: null,
    expectedRevision: 0,
    requestDigest: "a".repeat(64),
  };
  expect(() => registry.beginExtension(scope, input)).toThrow();
  view = modelSession(["project.tools.install"]);
  expect(() =>
    registry.beginExtension(scope, {
      ...input,
      action: "disable",
      installationId: "one",
      expectedRevision: 1,
    }),
  ).toThrow();
});
it("canonicalizes deterministically without mutating caller objects", () => {
  expect(canonicalJSON({ z: [2, 1], a: { y: true, b: null } })).toBe(
    '{"a":{"b":null,"y":true},"z":[2,1]}',
  );
});

it("can observe the maximum safe revision without granting another revision increment", () => {
  const maximum = Number.MAX_SAFE_INTEGER;
  expect(
    scopeView(
      {
        tenant_id: scope.tenant,
        application_project_id: scope.project,
        scope_revision: maximum,
      },
      scope,
    ).scope_revision,
  ).toBe(maximum);
  const last = { ...record(), revision: maximum, scope_revision: maximum };
  expect(
    installationPage(
      { items: [last], next_cursor: null, scope_revision: maximum },
      scope,
    ).items[0],
  ).toEqual(last);
  expect(() => lifecycleCommand(scope, last, "validate")).toThrow();
  const original = installCommand(
    scope,
    manifest(),
    receipt,
    "skill",
    ["agent-role-one"],
    maximum - 1,
  );
  expect(
    commandReceipt(
      {
        status: 201,
        value: { ...record(), scope_revision: maximum },
        actions: { location: path },
        retryWindow: null,
      },
      original,
    ).scope_revision,
  ).toBe(maximum);
});

function multiFileManifest(): ExtensionPackage {
  const value = manifest();
  const skill = value.components[0]!;
  if (!("skill_id" in skill))
    throw new Error("Expected the synthetic skill fixture");
  skill.files = [
    { path: "SKILL.md", sha256: "b".repeat(64) },
    { path: "references/README.md", sha256: "c".repeat(64) },
    { path: "examples/usage.txt", sha256: "d".repeat(64) },
  ];
  return value;
}
it("accepts a multi-file skill through strict parsing and Ajv uniqueItems", () => {
  const value = multiFileManifest();
  expect(parseManifest(bytes(value))).toEqual(value);
  const skill = value.components[0]!;
  if (!("skill_id" in skill))
    throw new Error("Expected the synthetic skill fixture");
  skill.files.push({ ...skill.files[0]! });
  expect(() => parseManifest(bytes(value))).toThrow(/^Choose a valid, bounded/);
});
it("reads a multi-file manifest with the native File stream without a stream shim", async () => {
  const value = multiFileManifest();
  const file = new NativeFile([bytes(value)], "external-manifest.json", {
    type: "application/json",
  });
  // The browser-only relative-path field is irrelevant to this stream contract.
  await expect(
    readManifestFile(file as File, new AbortController().signal),
  ).resolves.toEqual(value);
});
it.each(["__proto__", "constructor", "valueOf"])(
  "rejects untrusted %s metadata without invoking prototype behavior",
  (key) => {
    const value = multiFileManifest();
    const skill = value.components[0]!;
    if (!("skill_id" in skill))
      throw new Error("Expected the synthetic skill fixture");
    for (const item of skill.files)
      Object.defineProperty(item, key, {
        value: { polluted: true },
        enumerable: true,
      });
    expect(() => parseManifest(bytes(value))).toThrow(
      /^Choose a valid, bounded/,
    );
    expect({}).not.toHaveProperty("polluted");
  },
);

const tenantTarget = { kind: "tenant", tenant: scope.tenant } as const;
const tenantScope = { ...scope, kind: "tenant", project: null } as const;
function tenantSession() {
  const view = modelSession([]);
  view.project_permissions = null;
  view.governance_permissions = ["tenant.tools.manage"];
  return view;
}
function tenantRecord(): Installation {
  return {
    ...record(),
    scope: "tenant",
    application_project_id: null,
    mandatory: true,
  };
}

it("requires an explicit exact target and separates tenant governance from project rights", () => {
  const view = tenantSession();
  for (const permission of [undefined, "read", "install", "manage"] as const)
    expect(extensionScope(view, tenantTarget, permission)).toEqual(tenantScope);
  expect(extensionScope(view, scope)).toBeNull();
  expect(
    extensionScope(view, undefined as unknown as ExtensionTarget),
  ).toBeNull();
  expect(extensionScope(view, { kind: "tenant", tenant: "other" })).toBeNull();
  expect(
    extensionScope(view, {
      kind: "project",
      tenant: scope.tenant,
      project: "",
    }),
  ).toBeNull();
  expect(
    extensionScope({ ...view, principal_id: "../bad" }, tenantTarget),
  ).toBeNull();
  expect(
    extensionScope(
      { ...view, access_state: "awaiting_assignment" },
      tenantTarget,
    ),
  ).toBeNull();
  view.governance_permissions = ["tenant.access.manage"];
  expect(extensionScope(view, tenantTarget)).toBeNull();
  for (const permission of ["read", "install", "manage"] as const) {
    const project = modelSession([`project.tools.${permission}`]);
    expect(extensionScope(project, scope, permission)).toEqual(scope);
    expect(extensionScope(project, tenantTarget, permission)).toBeNull();
    for (const other of ["read", "install", "manage"] as const)
      if (other !== permission)
        expect(extensionScope(project, scope, other)).toBeNull();
  }
  expect(extensionScopeKey(tenantScope)).not.toBe(extensionScopeKey(scope));
  expect(() =>
    extensionScopeKey({
      ...tenantScope,
      project: scope.project,
    } as unknown as ExtensionScope),
  ).toThrow();
});

it("binds tenant installation commands, receipts and evidence to null project and mandatory scope", () => {
  const metadata = { ...manifest(), namespace: `tenant/${scope.tenant}` };
  const upload = { ...receipt, application_project_id: null };
  const command = installCommand(
    tenantScope,
    metadata,
    upload,
    "skill",
    ["agent-role-one"],
    3,
  );
  expect(command.path).toBe("/v1/tenants/tenant-one/foundation");
  expect(
    commandReceipt(
      {
        status: 201,
        value: tenantRecord(),
        retryWindow: null,
        actions: { location: command.path + "/installation-one" },
      },
      command,
    ),
  ).toEqual(tenantRecord());
  expect(() =>
    installCommand(
      tenantScope,
      manifest(),
      upload,
      "skill",
      ["agent-role-one"],
      3,
    ),
  ).toThrow();
  expect(() =>
    installCommand(
      tenantScope,
      metadata,
      receipt,
      "skill",
      ["agent-role-one"],
      3,
    ),
  ).toThrow();
  for (const changed of [
    { application_project_id: scope.project },
    { mandatory: false },
    { scope: "project" },
    { tenant_id: "other" },
  ]) {
    expect(() =>
      installation({ ...tenantRecord(), ...changed }, tenantScope),
    ).toThrow();
    expect(() =>
      installationPage(
        {
          items: [{ ...tenantRecord(), ...changed }],
          scope_revision: 4,
          next_cursor: null,
        },
        tenantScope,
      ),
    ).toThrow();
  }
  expect(() => installation({ ...record(), mandatory: true }, scope)).toThrow();
  const qualified = {
    ...qualifiedRecord(),
    scope: "tenant" as const,
    application_project_id: null,
    mandatory: true,
  };
  const proof = { ...evidence(), application_project_id: null };
  expect(
    qualificationEvidence(proof, tenantScope, qualified, "evidence-one"),
  ).toEqual(proof);
  expect(evidencePath(tenantScope, qualified)).toBe(
    command.path + "/installation-one/evidence/evidence-one",
  );
  expect(() =>
    qualificationEvidence(evidence(), tenantScope, qualified, "evidence-one"),
  ).toThrow();
  expect(() =>
    qualificationEvidence(proof, scope, qualified, "evidence-one"),
  ).toThrow();
  expect(
    scopeView(
      {
        tenant_id: scope.tenant,
        application_project_id: null,
        scope_revision: 8,
      },
      tenantScope,
    ).scope_revision,
  ).toBe(8);
  expect(() =>
    scopeView(
      {
        tenant_id: scope.tenant,
        application_project_id: scope.project,
        scope_revision: 8,
      },
      tenantScope,
    ),
  ).toThrow();
});

it("retains tenant uncertainty through permission loss and navigation, with one combined command bound", () => {
  let view = tenantSession();
  const registry = createOutcomeRegistry(() => view);
  const input = {
    operationKey: "original-operation-key",
    action: "install" as const,
    installationId: null,
    expectedRevision: 0,
    requestDigest: "a".repeat(64),
  };
  const first = registry.beginExtension(tenantScope, input);
  view.governance_permissions = [];
  expect(() => registry.beginExtension(tenantScope, input)).toThrow();
  view = modelSession(["project.tools.install"]);
  const project = registry.beginExtension(scope, input);
  expect(registry.extensionAttempt(scope)).toBe(project);
  view = tenantSession();
  expect(registry.extensionAttempt(tenantScope)).toBe(first);
  expect(() =>
    registry.beginExtension({ ...tenantScope, principal: "other" }, input),
  ).toThrow();
  for (let index = 2; index < 32; index++) {
    view = modelSession(["project.tools.install"], `project-${index}`);
    registry.beginExtension({ ...scope, project: `project-${index}` }, input);
  }
  view = { ...tenantSession(), tenant_id: "other-tenant" };
  const otherScope = { ...tenantScope, tenant: "other-tenant" };
  expect(() => registry.beginExtension(otherScope, input)).toThrow();
  registry.resolveExtension(Symbol());
  expect(() => registry.beginExtension(otherScope, input)).toThrow();
  registry.resolveExtension(first.operation);
  registry.beginExtension(otherScope, input);
  view = modelSession(["project.tools.read"]);
  expect(registry.extensionAttempt(scope)).toBe(project);
  view = tenantSession();
  expect(registry.extensionAttempt(tenantScope)).toBeNull();
});
