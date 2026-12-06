import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import { opaqueIdentity } from "./session-outcomes";
import type { WorkspaceUploadAttempt } from "./session-outcomes";
import { workspacePath } from "./workspaces";
import type { WorkspaceScope } from "./workspaces";
import {
  MAX_WORKSPACE_FILE_BYTES,
  MAX_WORKSPACE_MANIFEST_BYTES,
} from "./session";

const names = [
  "UploadAdmissionCreate",
  "UploadAdmission",
  "UploadComplete",
  "WorkspaceRevisionCreate",
  "WorkspaceRevision",
  "WorkspaceFilePage",
] as const;
export type WorkspaceFileContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
export type Admission = WorkspaceFileContracts["UploadAdmission"];
export type Revision = WorkspaceFileContracts["WorkspaceRevision"];
export type RevisionBody = WorkspaceFileContracts["WorkspaceRevisionCreate"];
export type ManifestEntry = components["schemas"]["WorkspaceManifestEntry"];
export type FileScope = WorkspaceScope & { workspace: string };
export const MAX_FILE_BYTES = MAX_WORKSPACE_FILE_BYTES;
export const MAX_MANIFEST_BYTES = MAX_WORKSPACE_MANIFEST_BYTES;
export type TextMedia = "text/plain" | "text/markdown";
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);
function validate<Name extends keyof WorkspaceFileContracts>(
  name: Name,
  value: unknown,
): WorkspaceFileContracts[Name] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid workspace file contract");
  return value as WorkspaceFileContracts[Name];
}
function exactDigest(value: string): boolean {
  return value.length === 64 && !/[^a-f0-9]/.test(value);
}
function canonical(value: unknown): unknown {
  // These closed contracts have ASCII keys and safe integers. RFC 8785 also
  // rejects lone UTF-16 surrogates instead of hashing JSON's escaped fallback.
  if (typeof value === "string")
    for (const point of value) {
      const code = point.codePointAt(0)!;
      if (code >= 0xd800 && code <= 0xdfff)
        throw new Error("Invalid Unicode file metadata");
    }
  if (Array.isArray(value)) return value.map(canonical);
  if (value !== null && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([key, entry]) => [key, canonical(entry)]),
    );
  if (typeof value === "number" && !Number.isSafeInteger(value))
    throw new Error("Invalid file count");
  return value;
}
export function fileDigest(value: unknown): string {
  return bytesToHex(
    sha256(new TextEncoder().encode(JSON.stringify(canonical(value)))),
  );
}
export function filePath(
  scope: FileScope,
  kind: "uploads" | "revisions" | "files",
  id?: string,
  action?: "content" | "complete",
): string {
  if ((id !== undefined && !opaqueIdentity(id)) || (action && id === undefined))
    throw new Error("Invalid file path");
  return (
    workspacePath(scope, scope.workspace) +
    `/${kind}` +
    (id === undefined ? "" : `/${encodeURIComponent(id)}`) +
    (action ? `/${action}` : "")
  );
}
export function logicalPath(value: string): string {
  const path = value.normalize("NFC");
  if (
    !path ||
    Array.from(path).length > 1024 ||
    /[\\\u0000-\u001f\u007f-\u009f]/.test(path) ||
    path
      .split("/")
      .some(
        (part) =>
          !part ||
          part === "." ||
          part === ".." ||
          /[:]/.test(part) ||
          /[. ]$/.test(part) ||
          /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(part),
      )
  )
    throw new Error("Choose a relative file path without reserved names");
  return path;
}
export async function readFileIntent(
  file: File,
  media: TextMedia,
  purpose: "task_input" | "specification",
  signal: AbortSignal,
): Promise<WorkspaceFileContracts["UploadAdmissionCreate"]> {
  if (
    !Number.isSafeInteger(file.size) ||
    file.size < 1 ||
    file.size > MAX_FILE_BYTES ||
    !["text/plain", "text/markdown"].includes(media)
  )
    throw new Error("Choose a text or Markdown file of at most 100 MiB");
  const hash = sha256.create(),
    decoder = new TextDecoder("utf-8", { fatal: true });
  const reader = file.stream().getReader();
  let total = 0;
  const abort = () => {
    void reader.cancel().catch(() => undefined);
  };
  const checkText = (text: string) => {
    if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/.test(text))
      throw new Error("Choose UTF-8 text without control characters");
  };
  signal.addEventListener("abort", abort, { once: true });
  try {
    if (signal.aborted) throw new Error("File reading canceled");
    for (;;) {
      const next = await reader.read();
      if (signal.aborted) throw new Error("File reading canceled");
      if (next.done) break;
      total += next.value.byteLength;
      if (total > file.size || total > MAX_FILE_BYTES)
        throw new Error("File length changed");
      hash.update(next.value);
      checkText(decoder.decode(next.value, { stream: true }));
    }
    checkText(decoder.decode());
    if (total !== file.size) throw new Error("File length changed");
    return validate("UploadAdmissionCreate", {
      display_name: file.name,
      media_type: media,
      bytes: total,
      sha256: bytesToHex(hash.digest()),
      purpose,
    });
  } finally {
    signal.removeEventListener("abort", abort);
    void reader.cancel().catch(() => undefined);
    reader.releaseLock();
    hash.destroy();
  }
}
export function validateAdmission(
  value: unknown,
  scope: FileScope,
  attempt: Pick<WorkspaceUploadAttempt, "intentDigest" | "uploadId">,
): Admission {
  const record = validate("UploadAdmission", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.application_project_id !== scope.project ||
    record.cloud_workspace_id !== scope.workspace ||
    record.initiating_principal_id !== scope.principal ||
    !opaqueIdentity(record.upload_id) ||
    !opaqueIdentity(record.staging_artifact_id) ||
    (attempt.uploadId !== null && record.upload_id !== attempt.uploadId) ||
    !exactDigest(record.admitted_request.sha256) ||
    !exactDigest(record.admitted_request_digest) ||
    record.admitted_request_digest !== fileDigest(record.admitted_request) ||
    record.admitted_request_digest !== attempt.intentDigest ||
    !["text/plain", "text/markdown"].includes(
      record.admitted_request.media_type,
    )
  )
    throw new Error("Upload identity differs");
  if (record.state === "ready") {
    const artifact = record.ready_artifact;
    if (
      !artifact ||
      !record.file_id ||
      !opaqueIdentity(record.file_id) ||
      artifact.artifact_id !== record.staging_artifact_id ||
      artifact.tenant_id !== scope.tenant ||
      artifact.application_project_id !== scope.project ||
      artifact.sha256 !== record.admitted_request.sha256 ||
      artifact.bytes !== record.admitted_request.bytes ||
      artifact.media_type !== record.admitted_request.media_type ||
      record.blocking_codes.length !== 0
    )
      throw new Error("Ready file identity differs");
  }
  return record;
}
function validateManifest(entries: ManifestEntry[], totalBytes: number) {
  const paths = new Set<string>();
  let total = 0;
  for (const entry of entries) {
    if (
      logicalPath(entry.logical_path) !== entry.logical_path ||
      !opaqueIdentity(entry.file_id) ||
      !opaqueIdentity(entry.artifact_id) ||
      !exactDigest(entry.sha256) ||
      !Number.isSafeInteger(entry.bytes) ||
      entry.bytes < 1 ||
      entry.bytes > MAX_FILE_BYTES
    )
      throw new Error("Invalid saved file");
    // The server owns full Unicode case-fold collision policy. Obvious collisions fail locally too.
    const folded = entry.logical_path.toLowerCase();
    if (paths.has(folded)) throw new Error("Choose different file paths");
    paths.add(folded);
    total += entry.bytes;
  }
  if (!Number.isSafeInteger(total) || total !== totalBytes)
    throw new Error("File total differs");
}
export function validateRevision(
  value: unknown,
  scope: FileScope,
  id?: string,
): Revision {
  const record = validate("WorkspaceRevision", value);
  if (
    record.tenant_id !== scope.tenant ||
    record.application_project_id !== scope.project ||
    record.cloud_workspace_id !== scope.workspace ||
    !opaqueIdentity(record.revision_id) ||
    (id !== undefined && record.revision_id !== id) ||
    !exactDigest(record.manifest_digest) ||
    fileDigest(record.manifest) !== record.manifest_digest
  )
    throw new Error("Revision identity differs");
  validateManifest(record.manifest.entries, record.manifest.total_bytes);
  if (
    new TextEncoder().encode(JSON.stringify(canonical(record.manifest)))
      .byteLength > MAX_MANIFEST_BYTES
  )
    throw new Error("Manifest exceeds limit");
  return record;
}
export function revisionBody(
  base: Revision | null,
  admission: Admission | null,
  path: string,
  removed: ReadonlySet<string>,
): RevisionBody {
  const entries = (base?.manifest.entries ?? [])
    .filter((entry) => !removed.has(entry.logical_path))
    .map((entry) => ({ ...entry }));
  if (admission) {
    if (
      admission.state !== "ready" ||
      !admission.ready_artifact ||
      !admission.file_id ||
      Date.parse(admission.expires_at) <= Date.now()
    )
      throw new Error("The upload is not ready for publication");
    const artifact = admission.ready_artifact;
    entries.push({
      logical_path: logicalPath(path),
      file_id: admission.file_id,
      artifact_id: artifact.artifact_id,
      sha256: artifact.sha256,
      bytes: artifact.bytes,
      classification: artifact.classification,
      lineage_id: artifact.lineage_id,
    });
  }
  const manifest = {
    schema_version: 1 as const,
    entries,
    total_bytes: entries.reduce((sum, entry) => sum + entry.bytes, 0),
    path_policy: "nfc-posix-relative-no-links-v1" as const,
  };
  validateManifest(entries, manifest.total_bytes);
  const body = validate("WorkspaceRevisionCreate", {
    expected_head_revision_id: base?.revision_id ?? null,
    manifest,
  });
  if (
    new TextEncoder().encode(JSON.stringify(body)).byteLength >
    MAX_MANIFEST_BYTES
  )
    throw new Error("The complete file list exceeds the publication limit");
  return body;
}
export function validateFilePage(value: unknown, after: string | null) {
  const page = validate("WorkspaceFilePage", value);
  const paths = new Set<string>();
  for (const entry of page.items) {
    if (
      !opaqueIdentity(entry.file_id) ||
      !opaqueIdentity(entry.artifact_id) ||
      !exactDigest(entry.sha256) ||
      !Number.isSafeInteger(entry.bytes) ||
      entry.bytes < 1 ||
      entry.bytes > MAX_FILE_BYTES ||
      !["text/plain", "text/markdown"].includes(entry.media_type) ||
      logicalPath(entry.logical_path) !== entry.logical_path ||
      paths.has(entry.logical_path.toLowerCase())
    )
      throw new Error("Invalid file page");
    paths.add(entry.logical_path.toLowerCase());
  }
  if (
    page.next_cursor !== null &&
    (!page.items.length || page.next_cursor === after)
  )
    throw new Error("Invalid file continuation");
  return page;
}
export function safeDownloadName(path: string, media: TextMedia): string {
  const base =
    (path.split("/").at(-1) ?? "file")
      .replace(/[^A-Za-z0-9._ -]/g, "_")
      .replace(/^[. ]+|[. ]+$/g, "")
      .slice(0, 120) || "file";
  const extension = media === "text/markdown" ? ".md" : ".txt";
  return base.toLowerCase().endsWith(extension) ? base : base + extension;
}
