import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { createSessionClient, MAX_WORKSPACE_FILE_BYTES } from "./session";
import { federationJson, federationSession } from "../test/federation-fixtures";
const base =
  "/v1/tenants/tenant-one/projects/project-one/workspaces/workspace-one";
const text = new TextEncoder().encode("Private synthetic text\n");
const expected = { bytes: text.byteLength, sha256: bytesToHex(sha256(text)) };
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
async function setup(fetcher: typeof fetch, write = true) {
  const queries = new QueryClient();
  caches.push(queries);
  const view = federationSession([]);
  view.project_permissions = {
    application_project_id: "project-one",
    authorization_revision: 1,
    permissions: write
      ? ["project.workspaces.read", "project.workspaces.write"]
      : ["project.workspaces.read"],
  };
  const client = createSessionClient(queries, (input, init) =>
    String(input).startsWith("/v1/session")
      ? Promise.resolve(federationJson(view))
      : fetcher(input, init),
  );
  clients.push(client);
  await client.bootstrap("project-one");
  return { client, queries, view };
}
function binary(
  body: BodyInit = text,
  extra: Record<string, string | undefined> = {},
) {
  const additions = Object.fromEntries(
    Object.entries(extra).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  );
  return new Response(body, {
    headers: {
      "Content-Type": "application/octet-stream",
      "Content-Disposition": "attachment; filename=unsafe.html",
      "X-Content-Type-Options": "nosniff",
      "Content-Length": String(expected.bytes),
      ...additions,
    },
  });
}
afterEach(() => {
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.useRealTimers();
});

it("sends binary content once with current CSRF/identity, no redirect and no cache", async () => {
  const fetcher = vi.fn(
    async (_input: RequestInfo | URL, _init?: RequestInit) => {
      throw new Error("lost response");
    },
  );
  const { client, queries } = await setup(fetcher);
  const body = new Blob([text]);
  await expect(
    client.uploadWorkspaceContent(
      `${base}/uploads/upload-one/content`,
      body,
      "original-content-key",
      new AbortController().signal,
    ),
  ).rejects.toThrow();
  expect(fetcher).toHaveBeenCalledTimes(1);
  const init = fetcher.mock.calls[0][1]!;
  expect(init).toMatchObject({
    method: "PUT",
    body,
    redirect: "error",
    cache: "no-store",
    credentials: "same-origin",
  });
  expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("fixture-csrf");
  expect(new Headers(init.headers).get("X-AEP-Contract-Identity")).toMatch(
    /^[a-f0-9]{64}$/,
  );
  expect(new Headers(init.headers).get("Idempotency-Key")).toBe(
    "original-content-key",
  );
  expect(queries.getQueryCache().getAll()).toHaveLength(0);
});
it.each([
  base.replace("tenant-one", "foreign") + "/files/file-one/content",
  base.replace("project-one", "foreign") + "/files/file-one/content",
  `${base}/files/file-one/content?revision=other`,
  `${base}/files/file-one/content#other`,
  `${base}/files/%2Fescape/content`,
  `${base}/files/../content`,
])(
  "rejects a foreign or injected download path before fetch: %s",
  async (path) => {
    const fetcher = vi.fn(async () => binary());
    const { client } = await setup(fetcher);
    await expect(
      client.downloadWorkspaceFile(
        path,
        expected,
        new AbortController().signal,
      ),
    ).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
  },
);
it("keeps independent read/write permission and rejects oversize/empty file inputs before fetch", async () => {
  const fetcher = vi.fn(async () => binary());
  const { client } = await setup(fetcher, false);
  await expect(
    client.uploadWorkspaceContent(
      `${base}/uploads/upload-one/content`,
      new Blob([text]),
      "original-content-key",
      new AbortController().signal,
    ),
  ).rejects.toThrow();
  for (const bytes of [0, MAX_WORKSPACE_FILE_BYTES + 1, 1.5])
    await expect(
      client.downloadWorkspaceFile(
        `${base}/files/file-one/content`,
        { ...expected, bytes },
        new AbortController().signal,
      ),
    ).rejects.toThrow();
  expect(fetcher).not.toHaveBeenCalled();
});
it("verifies the full expected length/digest before returning a download outside query cache", async () => {
  const fetcher = vi.fn(async () => binary());
  const { client, queries } = await setup(fetcher);
  const result = await client.downloadWorkspaceFile(
    `${base}/files/file-one/content`,
    expected,
    new AbortController().signal,
  );
  expect(result.value.size).toBe(expected.bytes);
  expect(result.value.type).toBe("application/octet-stream");
  expect(fetcher.mock.calls).toHaveLength(1);
  expect(queries.getQueryCache().getAll()).toHaveLength(0);
});
it.each([
  { bytes: text, headers: { "Content-Type": "text/html" } },
  { bytes: text, headers: { "Content-Disposition": "inline" } },
  { bytes: text, headers: { "X-Content-Type-Options": "" } },
  { bytes: text, headers: { "Content-Length": "1" } },
  { bytes: new Uint8Array(text.length).fill(120), headers: {} },
  { bytes: text.slice(1), headers: {} },
  { bytes: new Uint8Array(text.length + 1), headers: {} },
])(
  "refuses unsafe, truncated, excessive or changed download bytes",
  async ({ bytes, headers }) => {
    const { client } = await setup(async () => binary(bytes, headers));
    await expect(
      client.downloadWorkspaceFile(
        `${base}/files/file-one/content`,
        expected,
        new AbortController().signal,
      ),
    ).rejects.toThrow();
  },
);
it.each(["component", "access", "deadline"] as const)(
  "cancels an unfinished download on %s and never returns partial content",
  async (cause) => {
    if (cause === "deadline") vi.useFakeTimers();
    let canceled = 0;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(text.slice(0, 1));
      },
      cancel() {
        canceled++;
      },
    });
    const { client } = await setup(async () => binary(body));
    const owner = new AbortController();
    const pending = client
      .downloadWorkspaceFile(
        `${base}/files/file-one/content`,
        expected,
        owner.signal,
      )
      .catch((error) => error);
    await Promise.resolve();
    await Promise.resolve();
    if (cause === "component") owner.abort();
    else if (cause === "access") await client.bootstrap("project-one");
    else await vi.advanceTimersByTimeAsync(10 * 60 * 1000);
    expect(await pending).toBeInstanceOf(Error);
    expect(canceled).toBe(1);
  },
);
it("keeps original JSON limits while allowing only a bounded workspace revision envelope", async () => {
  const value = { text: "x".repeat(1024 * 1024 + 1) };
  const { client } = await setup(async () => federationJson(value));
  await expect(client.query(["ordinary"], "/v1/ordinary")).rejects.toThrow();
  expect(
    (await client.query(["revision"], `${base}/revisions/revision-one`)).value,
  ).toEqual(value);
});
