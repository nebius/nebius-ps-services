import { createHash } from "node:crypto";
import { expect, it } from "vitest";
import {
  fileDigest,
  filePath,
  logicalPath,
  MAX_FILE_BYTES,
  readFileIntent,
  revisionBody,
  safeDownloadName,
  validateAdmission,
  validateFilePage,
  validateRevision,
} from "./workspace-files";
import type { Admission, FileScope, Revision } from "./workspace-files";

const scope: FileScope = {
  tenant: "tenant",
  project: "project",
  principal: "person",
  workspace: "workspace",
};
const content = new TextEncoder().encode("hello\n");
const sha = createHash("sha256").update(content).digest("hex");
const request = {
  display_name: "notes.txt",
  media_type: "text/plain",
  bytes: content.length,
  sha256: sha,
  purpose: "task_input" as const,
};
function ready(): Admission {
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: scope.workspace,
    upload_id: "upload",
    state: "ready",
    expires_at: "2099-01-01T00:00:00Z",
    staging_artifact_id: "artifact",
    file_id: "file",
    blocking_codes: [],
    admitted_request: { ...request },
    admitted_request_digest: fileDigest(request),
    initiating_principal_id: scope.principal,
    ready_artifact: {
      artifact_id: "artifact",
      tenant_id: scope.tenant,
      application_project_id: scope.project,
      object_version: "opaque-version",
      sha256: sha,
      bytes: content.length,
      media_type: "text/plain",
      classification: "private",
      lineage_id: "lineage",
    },
  };
}
function revision(): Revision {
  const body = revisionBody(null, ready(), "folder/notes.txt", new Set());
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: scope.workspace,
    revision_id: "revision",
    parent_revision_id: null,
    manifest_artifact_id: "manifest",
    manifest_digest: fileDigest(body.manifest),
    created_at: "2026-12-04T00:00:00Z",
    manifest: body.manifest,
  };
}
function streamed(
  chunks: Uint8Array[],
  size = chunks.reduce((sum, chunk) => sum + chunk.length, 0),
): File {
  const file = new File([], "notes.txt");
  Object.defineProperties(file, {
    size: { value: size },
    stream: {
      value: () =>
        new ReadableStream<Uint8Array>({
          start(controller) {
            chunks.forEach((chunk) => controller.enqueue(chunk));
            controller.close();
          },
        }),
    },
  });
  return file;
}

it("hashes original UTF-8 bytes across split code points without retaining content in the admission", async () => {
  const bytes = new TextEncoder().encode("café\n日本語\t");
  const value = await readFileIntent(
    streamed(Array.from(bytes, (byte) => Uint8Array.of(byte))),
    "text/markdown",
    "specification",
    new AbortController().signal,
  );
  expect(value).toEqual({
    display_name: "notes.txt",
    media_type: "text/markdown",
    purpose: "specification",
    bytes: bytes.length,
    sha256: createHash("sha256").update(bytes).digest("hex"),
  });
});
it.each([
  ["empty", [], 0],
  ["oversized", [], MAX_FILE_BYTES + 1],
  ["short stream", [content], content.length + 1],
  ["long stream", [content], content.length - 1],
  ["invalid UTF-8", [Uint8Array.of(0xc3)], 1],
  ["NUL", [Uint8Array.of(0)], 1],
  ["C1 control", [Uint8Array.of(0xc2, 0x85)], 2],
] as const)("rejects %s before admission", async (_name, chunks, size) => {
  await expect(
    readFileIntent(
      streamed([...chunks], size),
      "text/plain",
      "task_input",
      new AbortController().signal,
    ),
  ).rejects.toThrow();
});
it("does not read an already canceled file", async () => {
  const controller = new AbortController();
  controller.abort();
  await expect(
    readFileIntent(
      streamed([content]),
      "text/plain",
      "task_input",
      controller.signal,
    ),
  ).rejects.toThrow("canceled");
});
it("matches independently encoded canonical UTF-8 JSON rather than ASCII escapes", () => {
  expect(fileDigest({ z: "日本語", a: "é" })).toBe(
    createHash("sha256").update('{"a":"é","z":"日本語"}').digest("hex"),
  );
});
it.each(["\ud800", "\udfff", "prefix\ud800suffix"])(
  "rejects unsupported Unicode in canonical file metadata %j",
  (value) => expect(() => fileDigest({ display_name: value })).toThrow(),
);
it("preserves complete supplementary Unicode code points in canonical metadata", () => {
  expect(fileDigest({ display_name: "\ud83d\ude80.txt" })).toBe(
    createHash("sha256").update('{"display_name":"🚀.txt"}').digest("hex"),
  );
});
it.each([
  "../file",
  "/file",
  "a//b",
  "a\\b",
  "a/../b",
  "con.txt",
  "a/LPT1",
  "a:b",
  "a. ",
  "file\n",
  "a\u0085b",
])("rejects unsafe relative path %j", (path) => {
  expect(() => logicalPath(path)).toThrow();
});
it("normalizes display paths and encodes each opaque route identity exactly", () => {
  expect(logicalPath("folder/cafe\u0301.txt")).toBe("folder/café.txt");
  expect(filePath(scope, "uploads", "opaque?value", "content")).toContain(
    "/uploads/opaque%3Fvalue/content",
  );
  expect(() => filePath(scope, "files", "bad\n", "content")).toThrow();
});
it.each([
  "tenant_id",
  "application_project_id",
  "cloud_workspace_id",
  "initiating_principal_id",
  "upload_id",
] as const)("rejects foreign admission %s", (field) => {
  const value = ready();
  value[field] = "foreign";
  expect(() =>
    validateAdmission(value, scope, {
      intentDigest: fileDigest(request),
      uploadId: "upload",
    }),
  ).toThrow();
});
it.each([
  "artifact_id",
  "tenant_id",
  "application_project_id",
  "sha256",
  "bytes",
  "media_type",
] as const)("rejects a ready artifact with mismatched %s", (field) => {
  const value = ready();
  Object.assign(value.ready_artifact!, {
    [field]: field === "bytes" ? 99 : "foreign",
  });
  expect(() =>
    validateAdmission(value, scope, {
      intentDigest: fileDigest(request),
      uploadId: null,
    }),
  ).toThrow();
});
it("requires exact admission intent and ready-only paired identities", () => {
  const original = ready();
  expect(
    validateAdmission(original, scope, {
      intentDigest: fileDigest(request),
      uploadId: null,
    }),
  ).toBe(original);
  for (const value of [
    { ...ready(), admitted_request_digest: "0".repeat(64) },
    { ...ready(), admitted_request: { ...request, display_name: "changed" } },
    { ...ready(), ready_artifact: null },
    { ...ready(), file_id: null },
    { ...ready(), state: "uploaded" },
    { ...ready(), blocking_codes: ["blocked"] },
  ])
    expect(() =>
      validateAdmission(value, scope, {
        intentDigest: fileDigest(request),
        uploadId: null,
      }),
    ).toThrow();
});
it("preserves all exact previous entries and the expected head when appending, without mutating either input", () => {
  const base = revision();
  base.manifest.entries[0].classification = "retained-classification";
  base.manifest_digest = fileDigest(base.manifest);
  const admitted = ready(),
    before = structuredClone({ base, admitted });
  const body = revisionBody(base, admitted, "new.txt", new Set());
  expect(body.expected_head_revision_id).toBe("revision");
  expect(body.manifest.entries).toHaveLength(2);
  expect(body.manifest.entries[0]).toEqual(before.base.manifest.entries[0]);
  expect(body.manifest.total_bytes).toBe(12);
  body.manifest.entries[0].classification = "local";
  expect({ base, admitted }).toEqual(before);
});
it("rejects stale, corrupt, mismatched or ambiguous complete revision data", () => {
  const base = revision();
  expect(validateRevision(base, scope, "revision")).toBe(base);
  expect(() => validateRevision(base, scope, "another-revision")).toThrow();
  expect(() =>
    validateRevision({ ...base, manifest_digest: "0".repeat(64) }, scope),
  ).toThrow();
  const bad = structuredClone(base);
  bad.manifest.total_bytes++;
  bad.manifest_digest = fileDigest(bad.manifest);
  expect(() => validateRevision(bad, scope)).toThrow();
  expect(() =>
    revisionBody(base, ready(), "FOLDER/NOTES.TXT", new Set()),
  ).toThrow();
  const expired = ready();
  expired.expires_at = "2020-01-01T00:00:00Z";
  expect(() => revisionBody(base, expired, "new.txt", new Set())).toThrow();
});
it("accepts a reused immutable file at distinct manifest paths and rejects duplicate paths", () => {
  const entry = revision().manifest.entries[0];
  const item = {
    file_id: entry.file_id,
    artifact_id: entry.artifact_id,
    sha256: entry.sha256,
    bytes: entry.bytes,
    lineage_id: entry.lineage_id,
    logical_path: entry.logical_path,
    display_name: "notes.txt",
    media_type: "text/plain",
  };
  const page = {
    items: [item, { ...item, logical_path: "other.txt" }],
    next_cursor: null,
  };
  expect(validateFilePage(page, null)).toBe(page);
  expect(() =>
    validateFilePage(
      { ...page, items: [item, { ...item, file_id: "other-file" }] },
      null,
    ),
  ).toThrow();
  expect(() =>
    validateFilePage({ items: [], next_cursor: "cursor" }, null),
  ).toThrow();
  expect(() =>
    validateFilePage({ items: [item], next_cursor: "cursor" }, "cursor"),
  ).toThrow();
});
it("chooses a bounded safe text filename without trusting active extensions", () => {
  expect(safeDownloadName("folder/<script>.html", "text/plain")).toBe(
    "_script_.html.txt",
  );
  expect(safeDownloadName("../.hidden.md", "text/markdown")).toBe("hidden.md");
  expect(
    safeDownloadName("é".repeat(200), "text/plain").length,
  ).toBeLessThanOrEqual(124);
});
