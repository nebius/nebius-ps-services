import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import schema from "./generated/runtime.schema.json";
import type { components } from "./generated/api";
import type { SessionView } from "./contracts";
import type { ResponseResult } from "./session";
import { opaqueIdentity } from "./session-outcomes";

export const MAX_EXTENSION_BYTES = 50 * 1024 * 1024;
export type ExtensionReceipt = components["schemas"]["ExtensionUploadReceipt"];
export type ExtensionUploadTransport = (
  path: string,
  file: File,
  key: string,
  signal: AbortSignal,
) => Promise<ResponseResult<unknown>>;
type Scope = Readonly<{ principal: string; tenant: string; project: string }>;
export type ExtensionUpload = Readonly<{
  scope: Scope;
  operation: symbol;
  operationKey: string;
  sha256: string | null;
  size: number;
  name: string;
  phase: "selecting" | "ready" | "uploading" | "unconfirmed" | "quarantined";
  hasSent: boolean;
  fileAvailable: boolean;
  receipt: Readonly<ExtensionReceipt> | null;
  message: string;
}>;
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const receiptValidator = ajv.compile<ExtensionReceipt>({
  ...schema,
  $ref: "#/$defs/ExtensionUploadReceipt",
});

export function extensionScope(session: SessionView | null): Scope | null {
  const project = session?.project_permissions;
  if (
    session?.access_state !== "active" ||
    !session.principal_id ||
    !session.tenant_id ||
    !project?.permissions.includes("project.tools.install") ||
    ![
      session.principal_id,
      session.tenant_id,
      project.application_project_id,
    ].every(opaqueIdentity)
  )
    return null;
  return Object.freeze({
    principal: session.principal_id,
    tenant: session.tenant_id,
    project: project.application_project_id,
  });
}
export function extensionUploadPath(scope: Scope): string {
  return `/v1/tenants/${encodeURIComponent(scope.tenant)}/projects/${encodeURIComponent(scope.project)}/tools/uploads`;
}
function scopeKey(scope: Scope): string {
  return JSON.stringify([scope.principal, scope.tenant, scope.project]);
}
async function hashFile(file: File, signal: AbortSignal): Promise<string> {
  const hash = sha256.create(),
    reader = file.stream().getReader();
  const abort = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal.addEventListener("abort", abort, { once: true });
  let size = 0;
  try {
    if (signal.aborted) throw new Error("File selection canceled");
    for (;;) {
      const next = await reader.read();
      if (signal.aborted) throw new Error("File selection canceled");
      if (next.done) break;
      size += next.value.byteLength;
      if (size > file.size || size > MAX_EXTENSION_BYTES)
        throw new Error("File length changed");
      hash.update(next.value);
    }
    if (size !== file.size) throw new Error("File length changed");
    return bytesToHex(hash.digest());
  } finally {
    signal.removeEventListener("abort", abort);
    abort();
    reader.releaseLock();
    hash.destroy();
  }
}
function receipt(
  value: unknown,
  attempt: ExtensionUpload,
): Readonly<ExtensionReceipt> {
  if (
    !receiptValidator(value) ||
    value.tenant_id !== attempt.scope.tenant ||
    value.application_project_id !== attempt.scope.project ||
    value.sha256 !== attempt.sha256 ||
    value.size_bytes !== attempt.size ||
    !opaqueIdentity(value.artifact_id) ||
    !Number.isFinite(Date.parse(value.expires_at))
  )
    throw new Error("Upload receipt differs from the original file");
  return Object.freeze({ ...value });
}

/** One volatile File, scoped bounded metadata, and no automatic network work. */
export function createExtensionUploadOwner(
  session: () => SessionView | null,
  transport: ExtensionUploadTransport,
) {
  const records = new Map<string, ExtensionUpload>();
  const listeners = new Set<() => void>();
  let file: { key: string; operation: symbol; value: File } | null = null;
  let active: AbortController | null = null;
  let selection: { key: string; prior: ExtensionUpload | undefined } | null =
    null;
  let epoch = 0;
  const notify = () => {
    for (const listener of listeners) listener();
  };
  function write(key: string, value: ExtensionUpload) {
    records.set(key, Object.freeze(value));
    notify();
  }
  function current(): { scope: Scope; key: string } {
    const scope = extensionScope(session());
    if (!scope)
      throw new Error("Current project upload permission is required");
    return { scope, key: scopeKey(scope) };
  }
  function invalidate() {
    epoch++;
    active?.abort();
    file = null;
    if (selection) {
      if (selection.prior) records.set(selection.key, selection.prior);
      else records.delete(selection.key);
      selection = null;
    }
    for (const [key, row] of records) {
      if (!row.hasSent && row.phase !== "quarantined") records.delete(key);
      else
        records.set(
          key,
          Object.freeze({
            ...row,
            fileAvailable: false,
            phase: row.phase === "uploading" ? "unconfirmed" : row.phase,
          }),
        );
    }
    notify();
  }
  return {
    snapshot(): ExtensionUpload | null {
      const scope = extensionScope(session());
      return scope ? (records.get(scopeKey(scope)) ?? null) : null;
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    invalidate,
    dispose() {
      invalidate();
      records.clear();
      notify();
    },
    async select(value: File): Promise<void> {
      const { scope, key } = current();
      if (active) throw new Error("Wait for the current upload operation");
      if (
        !(value instanceof File) ||
        !Number.isSafeInteger(value.size) ||
        value.size < 1 ||
        value.size > MAX_EXTENSION_BYTES ||
        !/\.zip$/i.test(value.name)
      )
        throw new Error("Choose a nonempty ZIP file of at most 50 MiB");
      const prior = records.get(key);
      if (!prior && records.size >= 64)
        throw new Error(
          "Resolve earlier upload outcomes before opening another upload scope",
        );
      const original =
        prior?.hasSent && prior.phase !== "quarantined" ? prior : null;
      const row: ExtensionUpload = original ?? {
        scope,
        operation: Symbol(),
        operationKey: crypto.randomUUID(),
        sha256: null,
        size: value.size,
        name: value.name,
        phase: "selecting",
        hasSent: false,
        fileAvailable: false,
        receipt: null,
        message: "Checking file identity…",
      };
      const admitted = epoch,
        controller = new AbortController();
      active = controller;
      selection = { key, prior };
      file = null;
      write(key, {
        ...row,
        phase: "selecting",
        fileAvailable: false,
        message: "Checking file identity…",
      });
      const timer = setTimeout(() => controller.abort(), 600_000);
      try {
        const digest = await hashFile(value, controller.signal);
        if (
          epoch !== admitted ||
          current().key !== key ||
          controller.signal.aborted
        )
          throw new Error("Upload access changed");
        if (
          original &&
          (original.sha256 !== digest || original.size !== value.size)
        )
          throw new Error(
            "Reselect the original ZIP; its bytes must match the uncertain upload",
          );
        file = { key, operation: row.operation, value };
        selection = null;
        write(key, {
          ...row,
          sha256: digest,
          fileAvailable: true,
          phase: original ? "unconfirmed" : "ready",
          message: original
            ? "Original file restored. Retry this upload to reconcile its outcome."
            : "Ready to upload to quarantine.",
        });
      } catch (error) {
        if (epoch === admitted) {
          if (prior) write(key, { ...prior, fileAvailable: false });
          else {
            records.delete(key);
            notify();
          }
        }
        throw error;
      } finally {
        clearTimeout(timer);
        if (active === controller) active = null;
        if (selection?.key === key) selection = null;
      }
    },
    async submit(): Promise<void> {
      const { key } = current();
      const row = records.get(key);
      if (
        active ||
        !row ||
        !row.sha256 ||
        !["ready", "unconfirmed"].includes(row.phase) ||
        !file ||
        file.key !== key ||
        file.operation !== row.operation
      )
        throw new Error("Select the original file before uploading");
      const admitted = epoch,
        controller = new AbortController(),
        body = file.value;
      active = controller;
      write(key, {
        ...row,
        hasSent: true,
        phase: "uploading",
        message: "Uploading to quarantine…",
      });
      try {
        const result = await transport(
          extensionUploadPath(row.scope),
          body,
          row.operationKey,
          controller.signal,
        );
        if (
          epoch !== admitted ||
          controller.signal.aborted ||
          current().key !== key ||
          result.status !== 201
        )
          throw new Error("Upload was not confirmed");
        const confirmed = receipt(result.value, row);
        if (records.get(key)?.operation !== row.operation)
          throw new Error("Upload owner changed");
        file = null;
        write(key, {
          ...row,
          hasSent: true,
          phase: "quarantined",
          fileAvailable: false,
          receipt: confirmed,
          message:
            "Upload confirmed. This receipt does not validate or activate the extension.",
        });
      } catch {
        const original = records.get(key);
        if (original?.operation === row.operation)
          write(key, {
            ...original,
            hasSent: true,
            phase: "unconfirmed",
            fileAvailable: file?.operation === row.operation,
            message:
              "Upload not confirmed. Retry only this original upload; no new key has been created.",
          });
      } finally {
        if (active === controller) active = null;
      }
    },
  };
}
