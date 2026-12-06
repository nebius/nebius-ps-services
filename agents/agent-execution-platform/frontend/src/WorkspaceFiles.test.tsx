import { createHash } from "node:crypto";
import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceFiles } from "./WorkspaceFiles";
import { createSessionClient } from "./lib/session";
import type {
  Admission,
  Revision,
  RevisionBody,
  WorkspaceFileContracts,
} from "./lib/workspace-files";
import type { CloudWorkspace } from "./lib/workspaces";
import { federationSession } from "./test/federation-fixtures";

const scope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const base =
  "/v1/tenants/tenant-one/projects/project-one/workspaces/workspace-one";
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  return value && typeof value === "object"
    ? Object.fromEntries(
        Object.entries(value)
          .sort()
          .map(([key, item]) => [key, canonical(item)]),
      )
    : value;
}
const digest = (value: unknown) =>
  createHash("sha256")
    .update(JSON.stringify(canonical(value)))
    .digest("hex");
const json = (
  value: unknown,
  status = 200,
  headers: Record<string, string> = {},
) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
function file(name = "notes.txt", text = "hello\n") {
  const value = new File([text], name, { type: "text/plain" });
  Object.defineProperty(value, "stream", {
    value: () => new Response(text).body,
  });
  return value;
}
type Call = { path: string; method: string; key: string | null; body: unknown };
type Hooks = {
  workspace?: () => Response | Promise<Response>;
  admission?: (value: Admission) => Response | Promise<Response>;
  content?: (value: Admission) => Response | Promise<Response>;
  complete?: (value: Admission) => Response | Promise<Response>;
  publication?: (value: Revision, call: Call) => Response | Promise<Response>;
  download?: () => Response | Promise<Response>;
};
async function setup(
  options: {
    write?: boolean;
    hooks?: Hooks;
    initial?: Revision;
    specifications?: boolean;
  } = {},
) {
  const view = federationSession([]);
  view.project_permissions = {
    application_project_id: "project-one",
    authorization_revision: 1,
    permissions:
      options.write === false
        ? ["project.workspaces.read"]
        : ["project.workspaces.read", "project.workspaces.write"],
  };
  const workspace: CloudWorkspace = {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: "workspace-one",
    name: "Private preparation",
    owner_principal_id: scope.principal,
    visibility: "private",
    state: "active",
    lifecycle_revision: 0,
    capability_selection_revision: 1,
    head_revision_id: options.initial?.revision_id ?? null,
    accepted_specification_head: null,
    created_at: "2026-12-01T00:00:00Z",
  };
  const calls: Call[] = [];
  const state: { admission: Admission | null; revision: Revision | null } = {
    admission: null,
    revision: options.initial ?? null,
  };
  const receipts = new Map<string, Revision>();
  const queries = new QueryClient();
  caches.push(queries);
  let uploadCounter = 0,
    revisionCounter = options.initial ? 1 : 0;
  const client = createSessionClient(queries, async (input, init) => {
    const path = String(input),
      method = init?.method ?? "GET";
    if (path.startsWith("/v1/session")) return json(view);
    if (path === "/auth/logout") return new Response(null, { status: 204 });
    const headers = new Headers(init?.headers);
    const body =
      typeof init?.body === "string"
        ? JSON.parse(init.body)
        : (init?.body ?? null);
    const call = { path, method, body, key: headers.get("Idempotency-Key") };
    calls.push(call);
    if (path === base && method === "GET")
      return (
        options.hooks?.workspace?.() ??
        json({
          ...workspace,
          head_revision_id: state.revision?.revision_id ?? null,
        })
      );
    if (path.startsWith(`${base}/files?`) && method === "GET")
      return json({
        items: (state.revision?.manifest.entries ?? []).map((entry) => ({
          file_id: entry.file_id,
          artifact_id: entry.artifact_id,
          sha256: entry.sha256,
          bytes: entry.bytes,
          media_type: "text/plain",
          display_name: entry.logical_path,
          lineage_id: entry.lineage_id,
          logical_path: entry.logical_path,
        })),
        next_cursor: null,
      });
    if (path.startsWith(`${base}/revisions/`) && method === "GET")
      return state.revision ? json(state.revision) : json({}, 404);
    if (path === `${base}/uploads` && method === "POST") {
      const request = body as WorkspaceFileContracts["UploadAdmissionCreate"];
      const number = ++uploadCounter;
      state.admission = {
        tenant_id: scope.tenant,
        application_project_id: scope.project,
        cloud_workspace_id: workspace.cloud_workspace_id,
        upload_id: `upload-${number}`,
        state: "staged",
        expires_at: "2099-01-01T00:00:00Z",
        staging_artifact_id: `artifact-${number}`,
        file_id: null,
        ready_artifact: null,
        blocking_codes: [],
        admitted_request: request,
        admitted_request_digest: digest(request),
        initiating_principal_id: scope.principal,
      };
      return (
        options.hooks?.admission?.(state.admission) ??
        json(state.admission, 201)
      );
    }
    if (
      path === `${base}/uploads/${state.admission?.upload_id}` &&
      method === "GET"
    )
      return json(state.admission);
    if (
      path === `${base}/uploads/${state.admission?.upload_id}/content` &&
      method === "PUT"
    ) {
      state.admission = { ...state.admission!, state: "uploaded" };
      return (
        options.hooks?.content?.(state.admission) ?? json(state.admission, 201)
      );
    }
    if (
      path === `${base}/uploads/${state.admission?.upload_id}/complete` &&
      method === "POST"
    ) {
      const admission = state.admission!;
      state.admission = {
        ...admission,
        state: "ready",
        file_id: `file-${uploadCounter}`,
        ready_artifact: {
          artifact_id: admission.staging_artifact_id,
          tenant_id: scope.tenant,
          application_project_id: scope.project,
          object_version: `opaque-version-${uploadCounter}`,
          sha256: admission.admitted_request.sha256,
          bytes: admission.admitted_request.bytes,
          media_type: admission.admitted_request.media_type,
          classification: "private",
          lineage_id: `lineage-${uploadCounter}`,
        },
      };
      return (
        options.hooks?.complete?.(state.admission) ?? json(state.admission, 201)
      );
    }
    if (path === `${base}/revisions` && method === "POST") {
      if (call.key && receipts.has(call.key))
        return json(receipts.get(call.key), 201);
      const request = body as RevisionBody;
      if (
        request.expected_head_revision_id !==
        (state.revision?.revision_id ?? null)
      )
        return json({}, 409);
      state.revision = {
        tenant_id: scope.tenant,
        application_project_id: scope.project,
        cloud_workspace_id: workspace.cloud_workspace_id,
        revision_id: `revision-${++revisionCounter}`,
        parent_revision_id: request.expected_head_revision_id,
        manifest_artifact_id: `manifest-${revisionCounter}`,
        manifest_digest: digest(request.manifest),
        created_at: "2026-12-04T01:00:00Z",
        manifest: request.manifest,
      };
      if (call.key) receipts.set(call.key, state.revision);
      return (
        options.hooks?.publication?.(state.revision, call) ??
        json(state.revision, 201)
      );
    }
    if (path.includes("/files/") && path.endsWith("/content"))
      return (
        options.hooks?.download?.() ??
        new Response("hello\n", {
          headers: {
            "Content-Type": "application/octet-stream",
            "Content-Disposition": "attachment; filename=ignored.html",
            "X-Content-Type-Options": "nosniff",
            "Content-Length": "6",
          },
        })
      );
    return json({}, 404);
  });
  clients.push(client);
  await client.bootstrap("project-one");
  const onPublished = vi.fn();
  const component = () => (
    <WorkspaceFiles
      client={client}
      scope={scope}
      workspace={workspace}
      canWrite={options.write !== false}
      canReadSpecifications={false}
      canCreateSpecifications={options.specifications === true}
      canAcceptSpecifications={false}
      refreshSpecificationMetadata={async () => workspace}
      onPublished={onPublished}
    />
  );
  const rendered = render(component());
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh saved files" }),
    ).toBeEnabled(),
  );
  return { client, calls, state, view, rendered, component, onPublished };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
async function upload(name = "notes.txt") {
  fireEvent.change(screen.getByLabelText("Text file"), {
    target: { files: [file(name)] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload selected file" }));
  await screen.findByText(
    "File received. Check the uploaded file before reviewing a revision.",
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Check uploaded file" }),
    ).toBeEnabled(),
  );
}
async function ready() {
  fireEvent.click(screen.getByRole("button", { name: "Check uploaded file" }));
  await screen.findByText(
    "File checks passed. Review a file revision to add it to this workspace.",
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Review file revision" }),
    ).toBeEnabled(),
  );
}
async function save() {
  fireEvent.click(screen.getByRole("button", { name: "Review file revision" }));
  fireEvent.click(screen.getByRole("button", { name: "Save file revision" }));
  await screen.findByText(
    "File revision saved. No specification was accepted and no work was started.",
  );
}

it("keeps upload, current status, ready state and explicit complete-manifest publication separate", async () => {
  const { calls, state } = await setup();
  await upload();
  expect(
    calls.filter((call) => call.method !== "GET").map((call) => call.method),
  ).toEqual(["POST", "PUT"]);
  expect(state.revision).toBeNull();
  await ready();
  expect(state.revision).toBeNull();
  const completion = calls.findIndex((call) => call.path.endsWith("/complete"));
  expect(calls[completion - 1]).toMatchObject({
    method: "GET",
    path: `${base}/uploads/upload-1`,
  });
  await save();
  expect(state.revision?.manifest.entries).toEqual([
    {
      logical_path: "notes.txt",
      file_id: "file-1",
      artifact_id: "artifact-1",
      sha256: createHash("sha256").update("hello\n").digest("hex"),
      bytes: 6,
      classification: "private",
      lineage_id: "lineage-1",
    },
  ]);
  expect(
    calls.find((call) => call.path === `${base}/revisions`)?.body,
  ).toMatchObject({
    expected_head_revision_id: null,
    manifest: { total_bytes: 6, path_policy: "nfc-posix-relative-no-links-v1" },
  });
});
it("preserves the entire previous manifest when publishing a second file revision", async () => {
  const { calls, state } = await setup();
  await upload();
  await ready();
  await save();
  const first = structuredClone(state.revision!);
  await upload("second.txt");
  await ready();
  await save();
  expect(state.revision?.manifest.entries).toHaveLength(2);
  expect(state.revision?.manifest.entries[0]).toEqual(
    first.manifest.entries[0],
  );
  expect(state.revision?.parent_revision_id).toBe(first.revision_id);
  expect(
    calls
      .filter((call) => call.path === `${base}/revisions`)
      .map((call) => (call.body as RevisionBody).expected_head_revision_id),
  ).toEqual([null, "revision-1"]);
});
it("allows read-only browsing without rendering upload or publication controls", async () => {
  const { calls } = await setup({ write: false });
  expect(screen.queryByLabelText("Text file")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Upload selected file" }),
  ).toBeNull();
  expect(calls.every((call) => call.method === "GET")).toBe(true);
});
it("never resends uncertain binary content and requires a fresh observation before explicit completion", async () => {
  const { client, calls, rendered, component } = await setup({
    hooks: {
      content: async () => {
        throw new Error("lost content reply");
      },
    },
  });
  fireEvent.change(screen.getByLabelText("Text file"), {
    target: { files: [file()] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload selected file" }));
  await screen.findByText(/The file operation could not be confirmed/);
  expect(client.workspaceUpload("workspace-one")?.phase).toBe(
    "content_unknown",
  );
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(1);
  rendered.unmount();
  render(component());
  await screen.findByText(
    "File received. Check the uploaded file before reviewing a revision.",
  );
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(1);
  await ready();
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(1);
  expect(calls.filter((call) => call.path.endsWith("/complete"))).toHaveLength(
    1,
  );
});
it("retains an admission lost before its ID and retry window without allowing a replacement", async () => {
  const { client, calls, rendered, component } = await setup({
    hooks: {
      admission: async () => {
        throw new Error("lost admission reply");
      },
    },
  });
  fireEvent.change(screen.getByLabelText("Text file"), {
    target: { files: [file()] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload selected file" }));
  await screen.findByText(/The file operation could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry same admission" }),
  ).toBeDisabled();
  expect((screen.getByLabelText("Text file") as HTMLInputElement).value).toBe(
    "",
  );
  expect(client.workspaceUpload("workspace-one")).toMatchObject({
    phase: "admitting",
    uploadId: null,
  });
  rendered.unmount();
  render(component());
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh saved files" }),
    ).toBeEnabled(),
  );
  expect(screen.getByLabelText("Text file")).toBeDisabled();
  expect(calls.filter((call) => call.path === `${base}/uploads`)).toHaveLength(
    1,
  );
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(0);
});
it("does not transfer or publish a foreign admission even when its JSON shape is valid", async () => {
  const { calls } = await setup({
    hooks: {
      admission: (value) =>
        json({ ...value, tenant_id: "foreign-tenant" }, 201),
    },
  });
  fireEvent.change(screen.getByLabelText("Text file"), {
    target: { files: [file()] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload selected file" }));
  await screen.findByText(/The file operation could not be confirmed/);
  expect(
    calls.filter(
      (call) => call.method === "PUT" || call.path === `${base}/revisions`,
    ),
  ).toHaveLength(0);
});
it("observes a lost scanning reply and reconciles explicitly with a fresh completion key", async () => {
  let first = true;
  const hooks: Hooks = {
    complete: (value) => {
      if (first) {
        first = false;
        value.state = "scanning";
        value.file_id = null;
        value.ready_artifact = null;
        throw new Error("lost scanning receipt");
      }
      return json(value, 201);
    },
  };
  const { calls, client } = await setup({ hooks });
  await upload();
  fireEvent.click(screen.getByRole("button", { name: "Check uploaded file" }));
  await screen.findByText(/The file operation could not be confirmed/);
  const oldKey = client.workspaceUpload("workspace-one")?.completionKey;
  await ready();
  const completions = calls.filter((call) => call.path.endsWith("/complete"));
  expect(completions).toHaveLength(2);
  expect(completions[1].key).not.toBe(completions[0].key);
  expect(completions[1].body).toEqual(completions[0].body);
  expect(client.workspaceUpload("workspace-one")).toMatchObject({
    phase: "ready",
    previousCompletionKey: oldKey,
  });
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(1);
});
it("dismisses a server-observed expired unpublished file without publishing it", async () => {
  const { state, client, calls } = await setup();
  await upload();
  await ready();
  state.admission = {
    ...state.admission!,
    state: "expired",
    file_id: null,
    ready_artifact: null,
  };
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh upload status" }),
  );
  await screen.findByText(
    "This unpublished upload expired. Its files were not added to the workspace.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Dismiss ended upload" }));
  expect(client.workspaceUpload("workspace-one")).toBeNull();
  expect(calls.some((call) => call.path === `${base}/revisions`)).toBe(false);
});
it("does not clear an uncertain publication from a matching current head and retries only the exact body/key", async () => {
  const now = new Date(),
    until = new Date(now.getTime() + 60_000);
  const { client, calls } = await setup({
    hooks: {
      publication: () =>
        new Response("{", {
          status: 201,
          headers: {
            "Content-Type": "application/json",
            Date: now.toUTCString(),
            "Idempotency-Key-Expires-At": until.toISOString(),
          },
        }),
    },
  });
  await upload();
  await ready();
  fireEvent.click(screen.getByRole("button", { name: "Review file revision" }));
  fireEvent.click(screen.getByRole("button", { name: "Save file revision" }));
  await screen.findByText(/The file operation could not be confirmed/);
  expect(client.workspacePublication("workspace-one")).not.toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Refresh saved files" }));
  await screen.findByText("Current file revision: revision-1");
  expect(client.workspacePublication("workspace-one")).not.toBeNull();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Retry same file revision" }),
    ).toBeEnabled(),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Retry same file revision" }),
  );
  await screen.findByText(
    "File revision saved. No specification was accepted and no work was started.",
  );
  const writes = calls.filter((call) => call.path === `${base}/revisions`);
  expect(writes).toHaveLength(2);
  expect(writes[1]).toEqual(writes[0]);
  expect(client.workspacePublication("workspace-one")).toBeNull();
});
it("prepares only a verified download with a safe name and releases its object URL on unmount", async () => {
  const NativeURL = URL,
    createObjectURL = vi.fn((_blob: Blob) => "blob:synthetic-file"),
    revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "URL",
    class extends NativeURL {
      static createObjectURL = createObjectURL;
      static revokeObjectURL = revokeObjectURL;
    },
  );
  const names: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    names.push(this.download);
  });
  const { rendered } = await setup();
  await upload();
  await ready();
  await save();
  fireEvent.click(screen.getByRole("button", { name: "Download notes.txt" }));
  await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
  expect(names).toEqual(["notes.txt"]);
  expect(createObjectURL.mock.calls[0][0].size).toBe(6);
  rendered.unmount();
  expect(revokeObjectURL).toHaveBeenCalledWith("blob:synthetic-file");
});
it("clears selected input and protected views on access refresh without losing an unknown upload marker", async () => {
  const { client } = await setup({
    hooks: {
      content: async () => {
        throw new Error("lost reply");
      },
    },
  });
  fireEvent.change(screen.getByLabelText("Text file"), {
    target: { files: [file()] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload selected file" }));
  await screen.findByText(/The file operation could not be confirmed/);
  await act(async () => {
    await client.bootstrap("project-one");
  });
  expect(screen.queryByLabelText("Text file")).toBeNull();
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Current file access changed",
  );
  expect(client.workspaceUpload("workspace-one")?.phase).toBe(
    "content_unknown",
  );
  await act(async () => {
    await client.logout();
    await client.bootstrap("project-one");
  });
  expect(client.workspaceUpload("workspace-one")).toBeNull();
});

it("requires fresh review after a rejected head comparison and preserves the complete concurrent revision", async () => {
  const { state, calls, client } = await setup();
  await upload();
  await ready();
  await save();
  await upload("second.txt");
  await ready();
  // Declared synthetic concurrent writer: the UI must observe this complete head before retrying.
  const concurrent = structuredClone(state.revision!);
  concurrent.revision_id = "concurrent-revision";
  concurrent.parent_revision_id = state.revision!.revision_id;
  concurrent.manifest.entries.push({
    ...concurrent.manifest.entries[0],
    logical_path: "concurrent.txt",
    file_id: "concurrent-file",
    artifact_id: "concurrent-artifact",
    classification: "retained-classification",
  });
  concurrent.manifest.total_bytes += 6;
  concurrent.manifest_digest = digest(concurrent.manifest);
  state.revision = concurrent;
  fireEvent.click(screen.getByRole("button", { name: "Review file revision" }));
  fireEvent.click(screen.getByRole("button", { name: "Save file revision" }));
  await screen.findByText(/The revision was not saved/);
  expect(client.workspacePublication("workspace-one")).toBeNull();
  expect(
    screen.getByRole("button", { name: "Review file revision" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Refresh saved files" }));
  await screen.findByText("Current file revision: concurrent-revision");
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Review file revision" }),
    ).toBeEnabled(),
  );
  await save();
  expect(state.revision!.manifest.entries.slice(0, 2)).toEqual(
    concurrent.manifest.entries,
  );
  expect(state.revision!.manifest.entries).toHaveLength(3);
  expect(state.revision!.parent_revision_id).toBe("concurrent-revision");
  const writes = calls.filter((call) => call.path === `${base}/revisions`);
  expect(writes).toHaveLength(3);
  expect(writes[2].key).not.toBe(writes[1].key);
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(2);
});
it("ignores a late admission after navigation and never sends its content", async () => {
  let resolve!: (value: Response) => void;
  let received: Admission | null = null;
  const { rendered, calls, client } = await setup({
    hooks: {
      admission: (value) => {
        received = value;
        return new Promise<Response>((done) => {
          resolve = done;
        });
      },
    },
  });
  fireEvent.change(screen.getByLabelText("Text file"), {
    target: { files: [file()] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload selected file" }));
  await waitFor(() => expect(received).not.toBeNull());
  rendered.unmount();
  await act(async () => {
    resolve(json(received, 201));
  });
  expect(calls.filter((call) => call.method === "PUT")).toHaveLength(0);
  expect(client.workspaceUpload("workspace-one")).toMatchObject({
    phase: "admitting",
    uploadId: null,
  });
});
it("rejects invalid local content without creating server uncertainty", async () => {
  const { client, calls } = await setup();
  fireEvent.change(screen.getByLabelText("Text file"), {
    target: { files: [file("invalid.txt", "\0")] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload selected file" }));
  await screen.findByText(/The selected file could not be read/);
  expect(calls.every((call) => call.method === "GET")).toBe(true);
  expect(client.workspaceUpload("workspace-one")).toBeNull();
});
it("never creates a download URL for bytes that differ from the exact revision entry", async () => {
  const create = vi.fn();
  const NativeURL = URL;
  vi.stubGlobal(
    "URL",
    class extends NativeURL {
      static createObjectURL = create;
    },
  );
  const { calls } = await setup({
    hooks: {
      download: () =>
        new Response("wrong\n", {
          headers: {
            "Content-Type": "application/octet-stream",
            "Content-Disposition": "attachment",
            "X-Content-Type-Options": "nosniff",
            "Content-Length": "6",
          },
        }),
    },
  });
  await upload();
  await ready();
  await save();
  fireEvent.click(screen.getByRole("button", { name: "Download notes.txt" }));
  await screen.findByText(/The file operation could not be confirmed/);
  expect(create).not.toHaveBeenCalled();
  expect(
    calls.filter((call) => call.path.endsWith("/files/file-1/content")),
  ).toHaveLength(1);
});

it.each([false, true])(
  "settles a historical save receipt separately from the current head (fresh read unavailable: %s)",
  async (readUnavailable) => {
    const now = new Date(),
      until = new Date(now.getTime() + 60_000);
    const hooks: Hooks = {
      publication: () =>
        new Response("{", {
          status: 201,
          headers: {
            "Content-Type": "application/json",
            Date: now.toUTCString(),
            "Idempotency-Key-Expires-At": until.toISOString(),
          },
        }),
    };
    const { client, state, calls, onPublished } = await setup({ hooks });
    onPublished.mockClear();
    await upload();
    await ready();
    fireEvent.click(
      screen.getByRole("button", { name: "Review file revision" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Save file revision" }));
    await screen.findByText(/The file operation could not be confirmed/);
    const savedReceipt = structuredClone(state.revision!);
    // The first immutable receipt remains historical while a competing writer advances the head.
    const newer = structuredClone(savedReceipt);
    newer.revision_id = "newer-revision";
    newer.parent_revision_id = savedReceipt.revision_id;
    newer.manifest.entries.push({
      ...newer.manifest.entries[0],
      logical_path: "other-writer.txt",
      file_id: "other-file",
      artifact_id: "other-artifact",
    });
    newer.manifest.total_bytes += 6;
    newer.manifest_digest = digest(newer.manifest);
    state.revision = newer;
    if (readUnavailable) hooks.workspace = () => json({}, 503);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry same file revision" }),
      ).toBeEnabled(),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Retry same file revision" }),
    );
    await waitFor(() =>
      expect(client.workspacePublication("workspace-one")).toBeNull(),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Refresh saved files" }),
      ).toBeEnabled(),
    );
    expect(
      screen.queryByText(`Current file revision: ${savedReceipt.revision_id}`),
    ).toBeNull();
    expect(client.workspaceUpload("workspace-one")).toBeNull();
    const writes = calls.filter((call) => call.path === `${base}/revisions`);
    expect(writes).toHaveLength(2);
    expect(writes[1]).toEqual(writes[0]);
    if (readUnavailable) {
      expect(onPublished).not.toHaveBeenCalled();
      expect(screen.getByLabelText("Text file")).toBeDisabled();
      expect(screen.queryByText(/Current file revision:/)).toBeNull();
      await screen.findByText(/File revision saved. Refresh/);
      delete hooks.workspace;
      fireEvent.click(
        screen.getByRole("button", { name: "Refresh saved files" }),
      );
      await screen.findByText("Current file revision: newer-revision");
      expect(onPublished).toHaveBeenLastCalledWith("newer-revision");
    } else {
      expect(
        screen.getByText("Current file revision: newer-revision"),
      ).toBeInTheDocument();
      expect(onPublished).toHaveBeenLastCalledWith("newer-revision");
      await upload("after-recovery.txt");
      await ready();
      fireEvent.click(
        screen.getByRole("button", { name: "Review file revision" }),
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Save file revision" }),
      );
      await waitFor(() =>
        expect(
          calls.filter((call) => call.path === `${base}/revisions`),
        ).toHaveLength(3),
      );
      const next = calls.filter((call) => call.path === `${base}/revisions`)[2]
        .body as RevisionBody;
      expect(next.expected_head_revision_id).toBe("newer-revision");
      expect(next.manifest.entries.slice(0, 2)).toEqual(newer.manifest.entries);
    }
  },
);

it("makes only a committed loaded revision available to specification preparation", async () => {
  await setup({ specifications: true });
  expect(
    screen.getByRole("button", { name: "New specification draft" }),
  ).toBeDisabled();
  await upload();
  await ready();
  expect(
    screen.getByRole("button", { name: "New specification draft" }),
  ).toBeDisabled();
  await save();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "New specification draft" }),
    ).toBeEnabled(),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "New specification draft" }),
  );
  expect(screen.getByLabelText("Requirements document")).toHaveTextContent(
    "notes.txt",
  );
});
