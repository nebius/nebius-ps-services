import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import schema from "./generated/runtime.schema.json";
import type { components } from "./generated/api";
import { extensionScopeKey, type ExtensionScope } from "./extension-scope";
import type { ExtensionReceipt } from "./extension-upload";
import type { ResponseResult } from "./session";
import { opaqueIdentity, type ExtensionAttempt } from "./session-outcomes";

export const MAX_MANIFEST_BYTES = 1024 * 1024;
export const MAX_INSTALL_BODY_BYTES = 2 * MAX_MANIFEST_BYTES;
export type ExtensionPackage = components["schemas"]["ExtensionPackage"];
export type Installation = components["schemas"]["ExtensionInstallation"];
export type QualificationEvidence =
  components["schemas"]["ExtensionQualificationEvidence"];
type ProjectInstallRequest = components["schemas"]["ExtensionInstallRequest"];
type FoundationInstallRequest =
  components["schemas"]["FoundationInstallRequest"];
type InstallRequest = ProjectInstallRequest | FoundationInstallRequest;
type Lifecycle = components["schemas"]["ExtensionLifecycleCommand"];
type RevisionCommand = components["schemas"]["ExtensionRevisionCommand"];
type Page = components["schemas"]["ExtensionInstallationPage"];
type ScopeView = components["schemas"]["ExtensionScopeView"];
export type ExtensionCommand = Readonly<{
  scope: ExtensionScope;
  path: string;
  body: InstallRequest | Lifecycle | RevisionCommand;
  action: ExtensionAttempt["action"];
  installationId: string | null;
  expectedRevision: number;
  requestDigest: string;
  previous: Installation | null;
}>;
const encoder = new TextEncoder();
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const compile = <T>(name: string) =>
  ajv.compile<T>({ ...schema, $ref: `#/$defs/${name}` });
const packageValidator = compile<ExtensionPackage>("ExtensionPackage");
const requestValidator = compile<ProjectInstallRequest>(
  "ExtensionInstallRequest",
);
const foundationRequestValidator = compile<FoundationInstallRequest>(
  "FoundationInstallRequest",
);
const lifecycleValidator = compile<Lifecycle>("ExtensionLifecycleCommand");
const revisionValidator = compile<RevisionCommand>("ExtensionRevisionCommand");
const evidenceValidator = compile<QualificationEvidence>(
  "ExtensionQualificationEvidence",
);
const installationValidator = compile<Installation>("ExtensionInstallation");
const pageValidator = compile<Page>("ExtensionInstallationPage");
const scopeValidator = compile<ScopeView>("ExtensionScopeView");
const invalidManifest = () =>
  new Error(
    "Choose a valid, bounded UTF-8 JSON extension manifest without duplicate keys.",
  );
const scalarString = (value: string) =>
  !Array.from(value).some((c) => {
    const point = c.codePointAt(0)!;
    return point >= 0xd800 && point <= 0xdfff;
  });

/** Parse before JSON.parse can discard decoded duplicate keys. No input enters errors. */
export function parseManifestJSON(bytes: Uint8Array): unknown {
  if (bytes.byteLength > MAX_MANIFEST_BYTES) throw invalidManifest();
  let source: string;
  try {
    source = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    throw invalidManifest();
  }
  let cursor = 0,
    nodes = 0;
  const whitespace = () => {
    while (/[\x20\t\r\n]/.test(source[cursor] ?? "x")) cursor++;
  };
  function string(): string {
    const start = cursor++;
    while (cursor < source.length) {
      const char = source[cursor++];
      if (char === "\\") {
        cursor++;
        continue;
      }
      if (char === '"') {
        let value: unknown;
        try {
          value = JSON.parse(source.slice(start, cursor));
        } catch {
          throw invalidManifest();
        }
        if (typeof value !== "string" || !scalarString(value))
          throw invalidManifest();
        return value;
      }
    }
    throw invalidManifest();
  }
  function value(depth: number): unknown {
    if (depth > 32 || ++nodes > 100000) throw invalidManifest();
    whitespace();
    const char = source[cursor];
    if (char === '"') return string();
    if (char === "{" || char === "[") {
      cursor++;
      const object: Record<string, unknown> = {};
      const array: unknown[] = [],
        keys = new Set<string>();
      const close = char === "{" ? "}" : "]";
      whitespace();
      if (source[cursor] === close) {
        cursor++;
        return char === "{" ? object : array;
      }
      for (;;) {
        whitespace();
        if (char === "{") {
          if (source[cursor] !== '"') throw invalidManifest();
          const key = string();
          if (++nodes > 100000 || keys.has(key)) throw invalidManifest();
          keys.add(key);
          whitespace();
          if (source[cursor++] !== ":") throw invalidManifest();
          // Match JSON object semantics for schema equality without invoking
          // prototype setters for untrusted keys such as __proto__.
          Object.defineProperty(object, key, {
            value: value(depth + 1),
            enumerable: true,
            writable: true,
            configurable: true,
          });
        } else array.push(value(depth + 1));
        whitespace();
        const separator = source[cursor++];
        if (separator === close) return char === "{" ? object : array;
        if (separator !== ",") throw invalidManifest();
      }
    }
    for (const [literal, result] of [
      ["true", true],
      ["false", false],
      ["null", null],
    ] as const) {
      if (source.startsWith(literal, cursor)) {
        cursor += literal.length;
        return result;
      }
    }
    const number = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(
      source.slice(cursor),
    )?.[0];
    if (!number) throw invalidManifest();
    cursor += number.length;
    const result = Number(number);
    if (
      !Number.isFinite(result) ||
      (Number.isInteger(result) && !Number.isSafeInteger(result))
    )
      throw invalidManifest();
    return result;
  }
  const result = value(0);
  whitespace();
  if (cursor !== source.length) throw invalidManifest();
  return result;
}
export function canonicalJSON(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJSON).join(",")}]`;
  if (value !== null && typeof value === "object")
    return `{${Object.keys(value)
      .sort()
      .map(
        (key) =>
          `${JSON.stringify(key)}:${canonicalJSON((value as Record<string, unknown>)[key])}`,
      )
      .join(",")}}`;
  return JSON.stringify(value);
}
function freeze<T>(value: T): T {
  if (value && typeof value === "object") {
    Object.values(value).forEach(freeze);
    Object.freeze(value);
  }
  return value;
}
export function parseManifest(bytes: Uint8Array): ExtensionPackage {
  const value = parseManifestJSON(bytes);
  if (
    !packageValidator(value) ||
    encoder.encode(canonicalJSON(value)).byteLength > MAX_MANIFEST_BYTES
  )
    throw invalidManifest();
  return freeze(value);
}
export async function readManifestFile(
  file: File,
  signal: AbortSignal,
): Promise<ExtensionPackage> {
  if (file.size < 1 || file.size > MAX_MANIFEST_BYTES || signal.aborted)
    throw invalidManifest();
  const reader = file.stream().getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  const cancel = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    for (;;) {
      const next = await reader.read();
      if (signal.aborted) throw invalidManifest();
      if (next.done) break;
      size += next.value.byteLength;
      if (size > file.size || size > MAX_MANIFEST_BYTES)
        throw invalidManifest();
      chunks.push(next.value);
    }
    if (size !== file.size) throw invalidManifest();
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.byteLength;
    }
    return parseManifest(bytes);
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
    reader.releaseLock();
  }
}
const segment = (value: string) =>
  encodeURIComponent(value).replace(
    /[!'()*]/g,
    (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`,
  );
export function toolsPath(
  scope: ExtensionScope,
  installationId?: string,
): string {
  extensionScopeKey(scope);
  const base =
    `/v1/tenants/${segment(scope.tenant)}` +
    (scope.kind === "tenant"
      ? "/foundation"
      : `/projects/${segment(scope.project)}/tools`);
  return base + (installationId ? `/${segment(installationId)}` : "");
}
function revision(value: number, minimum = 0): boolean {
  return (
    Number.isSafeInteger(value) &&
    value >= minimum &&
    value <= Number.MAX_SAFE_INTEGER
  );
}
export function scopeView(value: unknown, scope: ExtensionScope): ScopeView {
  extensionScopeKey(scope);
  if (
    !scopeValidator(value) ||
    value.tenant_id !== scope.tenant ||
    value.application_project_id !== scope.project ||
    !revision(value.scope_revision)
  )
    throw new Error("Invalid Tools scope response.");
  return value;
}
export function installation(
  value: unknown,
  scope: ExtensionScope,
  id?: string,
): Installation {
  extensionScopeKey(scope);
  if (
    !installationValidator(value) ||
    value.tenant_id !== scope.tenant ||
    value.application_project_id !== scope.project ||
    value.scope !== scope.kind ||
    value.mandatory !== (scope.kind === "tenant") ||
    (id !== undefined && value.installation_id !== id) ||
    !opaqueIdentity(value.installation_id) ||
    !revision(value.revision, 1) ||
    !revision(value.scope_revision) ||
    !revision(value.policy_revision, 1) ||
    ![
      "uploaded",
      "validating",
      "validated",
      "testing",
      "ready_to_activate",
      "validation_failed",
      "configuration_required",
      "policy_denied",
      "deployment_failed",
      "disabled",
      "removed",
    ].includes(value.state) ||
    !["skill", "plugin"].includes(value.kind) ||
    value.source.kind !== "upload" ||
    (value.bundle_digest === null
      ? value.evidence_ids.length !== 0
      : !["ready_to_activate", "disabled", "removed"].includes(value.state) ||
        value.bundle_digest !== value.source.digest ||
        value.package_digest === null ||
        value.component_ids.length === 0 ||
        value.evidence_ids.length !== 1 ||
        !opaqueIdentity(value.evidence_ids[0]!)) ||
    value.access.execution_profile_id !== "instruction-only-v1" ||
    value.access.credential_connection_ids.length !== 0 ||
    value.access.destination_binding_ids.length !== 0
  )
    throw new Error("Invalid instruction-only installation response.");
  return freeze(value);
}
export function qualificationEvidence(
  value: unknown,
  scope: ExtensionScope,
  record: Installation,
  evidenceId: string,
): QualificationEvidence {
  installation(record, scope);
  if (
    !evidenceValidator(value) ||
    record.bundle_digest === null ||
    record.evidence_ids.length !== 1 ||
    record.evidence_ids[0] !== evidenceId ||
    value.evidence_id !== evidenceId ||
    value.tenant_id !== scope.tenant ||
    value.application_project_id !== scope.project ||
    value.installation_id !== record.installation_id ||
    value.package_digest !== record.package_digest ||
    value.bundle_digest !== record.bundle_digest ||
    value.bundle_digest !== record.source.digest ||
    value.policy_revision !== record.policy_revision ||
    !revision(value.validated_revision, 1) ||
    !revision(value.testing_revision, 1) ||
    !revision(value.qualified_revision, 1) ||
    value.testing_revision !== value.validated_revision + 1 ||
    value.qualified_revision !== value.testing_revision + 1 ||
    value.qualified_revision > record.revision ||
    (record.state === "ready_to_activate" &&
      value.qualified_revision !== record.revision) ||
    value.skill_count !== record.component_ids.length ||
    value.file_count < value.skill_count
  )
    throw new Error("Invalid instruction-only qualification evidence.");
  return freeze(value);
}
export function evidencePath(
  scope: ExtensionScope,
  record: Installation,
): string {
  installation(record, scope);
  if (record.bundle_digest === null || record.evidence_ids.length !== 1)
    throw new Error(
      "Refresh the candidate before reading qualification evidence.",
    );
  return `${toolsPath(scope, record.installation_id)}/evidence/${segment(record.evidence_ids[0]!)}`;
}
export function installationPage(value: unknown, scope: ExtensionScope): Page {
  extensionScopeKey(scope);
  if (!pageValidator(value) || !revision(value.scope_revision))
    throw new Error("Invalid Tools page response.");
  const ids = new Set<string>();
  for (const item of value.items) {
    installation(item, scope);
    if (
      ids.has(item.installation_id) ||
      item.scope_revision > value.scope_revision
    )
      throw new Error("Invalid Tools page response.");
    ids.add(item.installation_id);
  }
  return freeze(value);
}
function command(
  scope: ExtensionScope,
  action: ExtensionCommand["action"],
  body: ExtensionCommand["body"],
  previous: Installation | null,
): ExtensionCommand {
  extensionScopeKey(scope);
  const id = previous?.installation_id ?? null;
  const path =
    toolsPath(scope, id ?? undefined) +
    (action === "install" ? "" : `/${action}`);
  const serialized = canonicalJSON(body);
  if (
    encoder.encode(serialized).byteLength > MAX_INSTALL_BODY_BYTES ||
    encoder.encode(JSON.stringify(body)).byteLength > MAX_INSTALL_BODY_BYTES
  )
    throw new Error("Installation request is too large.");
  return freeze({
    scope,
    path,
    body,
    action,
    installationId: id,
    expectedRevision:
      "expected_scope_revision" in body
        ? body.expected_scope_revision
        : body.expected_revision,
    requestDigest: bytesToHex(
      sha256(encoder.encode(canonicalJSON({ path, body }))),
    ),
    previous,
  });
}
export function installCommand(
  scope: ExtensionScope,
  manifest: ExtensionPackage,
  receipt: ExtensionReceipt,
  kind: "skill" | "plugin",
  roles: string[],
  scopeRevision: number,
): ExtensionCommand {
  if (
    !packageValidator(manifest) ||
    !revision(scopeRevision) ||
    scopeRevision === Number.MAX_SAFE_INTEGER ||
    manifest.namespace !==
      (scope.kind === "tenant"
        ? `tenant/${scope.tenant}`
        : `project/${scope.project}`) ||
    receipt.tenant_id !== scope.tenant ||
    receipt.application_project_id !== scope.project ||
    !opaqueIdentity(receipt.artifact_id) ||
    manifest.source.kind !== "upload" ||
    manifest.source.reference !== receipt.artifact_id ||
    manifest.source.digest !== receipt.sha256 ||
    manifest.artifact_digest !== receipt.sha256 ||
    (kind === "skill" && manifest.components.length !== 1) ||
    manifest.components.some(
      (part) =>
        !("skill_id" in part) ||
        part.content_kind !== "instruction_only" ||
        part.required_tool_profile_ids.length !== 0 ||
        part.artifact_id !== receipt.artifact_id ||
        part.artifact_digest !== receipt.sha256 ||
        part.metadata.source_commit !== null,
    ) ||
    encoder.encode(canonicalJSON(manifest)).byteLength > MAX_MANIFEST_BYTES ||
    !roles.every(opaqueIdentity)
  )
    throw new Error(
      "The manifest must describe instruction-only skills and match this scope's quarantine receipt.",
    );
  const body: InstallRequest = {
    source: { ...manifest.source },
    kind,
    access: {
      eligible_role_ids: [...roles],
      credential_connection_ids: [],
      destination_binding_ids: [],
      execution_profile_id: "instruction-only-v1",
    },
    expected_scope_revision: scopeRevision,
    external_manifest: manifest,
  };
  if (
    !(scope.kind === "tenant"
      ? foundationRequestValidator(body)
      : requestValidator(body))
  )
    throw new Error(
      "Choose distinct agent-role intent IDs and a valid manifest.",
    );
  return command(scope, "install", body, null);
}
export function lifecycleCommand(
  scope: ExtensionScope,
  record: Installation,
  action: "validate" | "disable" | "remove",
): ExtensionCommand {
  installation(record, scope);
  const allowed =
    action === "validate"
      ? ["uploaded", "validation_failed", "policy_denied", "deployment_failed"]
      : action === "disable"
        ? [
            "uploaded",
            "validated",
            "ready_to_activate",
            "validation_failed",
            "configuration_required",
            "policy_denied",
            "deployment_failed",
          ]
        : [
            "uploaded",
            "validated",
            "ready_to_activate",
            "validation_failed",
            "configuration_required",
            "policy_denied",
            "deployment_failed",
            "disabled",
          ];
  if (
    !allowed.includes(record.state) ||
    record.revision === Number.MAX_SAFE_INTEGER
  )
    throw new Error("Refresh the candidate before changing its state.");
  const body = { expected_revision: record.revision };
  if (!lifecycleValidator(body))
    throw new Error("Invalid installation revision.");
  return command(scope, action, body, record);
}
export function testCommand(
  scope: ExtensionScope,
  record: Installation,
): ExtensionCommand {
  installation(record, scope);
  if (
    record.state !== "validated" ||
    record.package_digest === null ||
    record.revision >= Number.MAX_SAFE_INTEGER - 1 ||
    record.scope_revision >= Number.MAX_SAFE_INTEGER - 1
  )
    throw new Error(
      "Refresh a structurally validated candidate before testing.",
    );
  const body: RevisionCommand = {
    expected_revision: record.revision,
    package_digest: record.package_digest,
    policy_revision: record.policy_revision,
  };
  if (!revisionValidator(body))
    throw new Error("Invalid qualification revision.");
  return command(scope, "test", body, record);
}
export function commandReceipt(
  response: ResponseResult<unknown>,
  original: ExtensionCommand,
): Installation {
  const result = installation(
    response.value,
    original.scope,
    original.installationId ?? undefined,
  );
  const expectedState = {
    install: "uploaded",
    validate: "validating",
    test: "testing",
    disable: "disabled",
    remove: "removed",
  }[original.action];
  const expectedRevision =
    original.action === "install" ? 1 : original.expectedRevision + 1;
  if (
    result.reason_code !==
      (original.action === "test" ? "instruction_only_testing" : null) ||
    response.status !== (original.action === "install" ? 201 : 202) ||
    response.actions.location !==
      toolsPath(original.scope, result.installation_id) ||
    result.state !== expectedState ||
    result.revision !== expectedRevision ||
    (original.action === "install"
      ? result.scope_revision !== original.expectedRevision + 1
      : result.scope_revision <= original.previous!.scope_revision)
  )
    throw new Error(
      "The installation receipt does not match the original command.",
    );
  const source =
    original.action === "install"
      ? (original.body as InstallRequest)
      : original.previous!;
  if (
    canonicalJSON(result.source) !== canonicalJSON(source.source) ||
    canonicalJSON(result.access) !== canonicalJSON(source.access) ||
    result.kind !== source.kind
  )
    throw new Error(
      "The installation receipt does not match the original command.",
    );
  if (original.action === "install") {
    const manifest = (original.body as InstallRequest).external_manifest!;
    if (
      result.display_name !== manifest.name ||
      result.version !== manifest.version ||
      result.package_digest !== null ||
      result.component_ids.length !== 0
    )
      throw new Error(
        "The installation receipt does not match the original manifest.",
      );
  } else if (
    result.display_name !== original.previous!.display_name ||
    result.version !== original.previous!.version ||
    result.created_at !== original.previous!.created_at ||
    result.policy_revision !== original.previous!.policy_revision ||
    result.package_digest !== original.previous!.package_digest ||
    canonicalJSON(result.component_ids) !==
      canonicalJSON(original.previous!.component_ids)
  ) {
    throw new Error("The installation receipt identity changed.");
  }
  if (
    original.action === "disable" || original.action === "remove"
      ? result.bundle_digest !== original.previous!.bundle_digest ||
        canonicalJSON(result.evidence_ids) !==
          canonicalJSON(original.previous!.evidence_ids)
      : result.bundle_digest !== null || result.evidence_ids.length !== 0
  )
    throw new Error("The installation receipt qualification identity changed.");
  return result;
}
