import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { ExtensionUpload } from "./ExtensionUpload";
import { ProductLanding, type WorkspaceContext } from "./ProductLanding";
import { createSessionClient } from "./lib/session";
import { MAX_EXTENSION_BYTES } from "./lib/extension-upload";
import { modelSession } from "./test/model-configuration-fixtures";

const projectTarget = {
  kind: "project",
  tenant: "tenant-one",
  project: "project-one",
} as const;
const payload = new Uint8Array([80, 75, 1, 2, 3]);
const path = "/v1/tenants/tenant-one/projects/project-one/tools/uploads";
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
function receipt() {
  return {
    artifact_id: "artifact-one",
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    sha256: bytesToHex(sha256(payload)),
    size_bytes: payload.length,
    expires_at: "2099-01-01T00:00:00Z",
  };
}
function zip() {
  const value = new File([payload], "extension.zip", {
    type: "application/zip",
  });
  Object.defineProperty(value, "stream", {
    value: () => new Response(payload).body,
  });
  return value;
}
async function setup(fetcher: typeof fetch = async () => json(receipt(), 201)) {
  const queries = new QueryClient();
  const view = modelSession(["project.tools.install"]);
  const client = createSessionClient(queries, (input, init) =>
    String(input).startsWith("/v1/session")
      ? Promise.resolve(json(view))
      : fetcher(input, init),
  );
  clients.push(client);
  caches.push(queries);
  await client.bootstrap("project-one");
  return {
    client,
    view,
    queries,
    element: (
      <ExtensionUpload client={client} session={view} target={projectTarget} />
    ),
  };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.useRealTimers();
});

it("sends one raw ZIP with scoped CSRF and contract identity, outside caches", async () => {
  const fetcher = vi.fn<typeof fetch>(async () => json(receipt(), 201));
  const { client, queries, element } = await setup(fetcher);
  render(element);
  const file = zip();
  fireEvent.change(screen.getByLabelText("Choose a ZIP file"), {
    target: { files: [file] },
  });
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Upload ZIP" })).toBeEnabled(),
  );
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Upload ZIP" }));
  await screen.findByRole("heading", { name: "Quarantine receipt" });
  expect(fetcher).toHaveBeenCalledTimes(1);
  const [url, init] = fetcher.mock.calls[0]!;
  expect(url).toBe(path);
  expect(init).toMatchObject({
    method: "POST",
    body: file,
    credentials: "same-origin",
    redirect: "error",
    cache: "no-store",
  });
  const headers = new Headers(init!.headers);
  expect(headers.get("Content-Type")).toBe("application/zip");
  expect(headers.get("X-CSRF-Token")).toBe("fixture-csrf");
  expect(headers.get("X-AEP-Contract-Identity")).toMatch(/^[a-f0-9]{64}$/);
  expect(headers.get("Idempotency-Key")).toBe(
    client.extensionUpload.snapshot(projectTarget)!.operationKey,
  );
  expect(queries.getQueryCache().getAll()).toHaveLength(0);
  expect(queries.getMutationCache().getAll()).toHaveLength(0);
  expect(
    screen.getByText(/does not confirm current availability after expiry/),
  ).toBeVisible();
});

it("retains a selected File across editor unmount and settles a reply while unmounted", async () => {
  let settle!: (value: Response) => void;
  const fetcher = vi.fn<typeof fetch>(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  const { client, element } = await setup(fetcher);
  const first = render(element);
  fireEvent.change(screen.getByLabelText("Choose a ZIP file"), {
    target: { files: [zip()] },
  });
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Upload ZIP" })).toBeEnabled(),
  );
  first.unmount();
  const second = render(element);
  expect(screen.getByRole("button", { name: "Upload ZIP" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Upload ZIP" }));
  second.unmount();
  settle(json(receipt(), 201));
  await waitFor(() =>
    expect(client.extensionUpload.snapshot(projectTarget)?.phase).toBe(
      "quarantined",
    ),
  );
  render(element);
  expect(
    screen.getByRole("heading", { name: "Quarantine receipt" }),
  ).toBeVisible();
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it.each([409, 503])(
  "requires explicit original-key retry after %s without a retry header or status GET",
  async (status) => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(json({}, status))
      .mockResolvedValueOnce(json(receipt(), 201));
    const { client, element } = await setup(fetcher);
    render(element);
    await act(async () => {
      await client.extensionUpload.select(zip(), projectTarget);
      await client.extensionUpload.submit(projectTarget);
    });
    expect(
      screen.getByRole("button", { name: "Retry original upload" }),
    ).toBeEnabled();
    expect(screen.getByLabelText("Reselect the original ZIP")).toBeDisabled();
    expect(fetcher).toHaveBeenCalledTimes(1);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original upload" }),
    );
    await screen.findByRole("heading", { name: "Quarantine receipt" });
    const requests = fetcher.mock.calls.map(([url, init]) => [
      url,
      init?.method,
      init?.body,
      new Headers(init?.headers).get("Idempotency-Key"),
    ]);
    expect(requests).toHaveLength(2);
    expect(requests[0]).toEqual(requests[1]);
  },
);

it("bounds upload time even when the fetcher ignores abort and discards its late receipt", async () => {
  let settle!: (value: Response) => void;
  const fetcher = vi.fn<typeof fetch>(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  const { client } = await setup(fetcher);
  await client.extensionUpload.select(zip(), projectTarget);
  vi.useFakeTimers();
  const pending = client.extensionUpload.submit(projectTarget);
  await vi.advanceTimersByTimeAsync(600_000);
  await pending;
  expect(fetcher.mock.calls[0]![1]!.signal!.aborted).toBe(true);
  expect(client.extensionUpload.snapshot(projectTarget)?.phase).toBe(
    "unconfirmed",
  );
  settle(json(receipt(), 201));
  await vi.advanceTimersByTimeAsync(0);
  expect(client.extensionUpload.snapshot(projectTarget)?.phase).toBe(
    "unconfirmed",
  );
});

it("aborts access invalidation, hides foreign scope and retains original metadata only", async () => {
  let settle!: (value: Response) => void;
  const fetcher = vi.fn<typeof fetch>(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  const { client, view } = await setup(fetcher);
  await client.extensionUpload.select(zip(), projectTarget);
  const key = client.extensionUpload.snapshot(projectTarget)!.operationKey;
  const pending = client.extensionUpload.submit(projectTarget);
  client.clearAccess();
  await pending;
  expect(fetcher.mock.calls[0]![1]!.signal!.aborted).toBe(true);
  expect(client.extensionUpload.snapshot(projectTarget)).toBeNull();
  view.principal_id = "another-person";
  await client.bootstrap("project-one");
  expect(client.extensionUpload.snapshot(projectTarget)).toBeNull();
  settle(json(receipt(), 201));
  view.principal_id = "person-one";
  await client.bootstrap("project-one");
  expect(client.extensionUpload.snapshot(projectTarget)).toMatchObject({
    operationKey: key,
    phase: "unconfirmed",
    fileAvailable: false,
    receipt: null,
  });
  await expect(client.extensionUpload.submit(projectTarget)).rejects.toThrow();
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it("rejects invalid inputs before hashing or dispatch", async () => {
  const fetcher = vi.fn<typeof fetch>(async () => json(receipt(), 201));
  const { client } = await setup(fetcher);
  const invalid = [
    new File([], "empty.zip"),
    new File([payload], "plain.txt"),
    zip(),
  ];
  Object.defineProperty(invalid[2], "size", { value: MAX_EXTENSION_BYTES + 1 });
  for (const file of invalid)
    await expect(
      client.extensionUpload.select(file, projectTarget),
    ).rejects.toThrow();
  expect(client.extensionUpload.snapshot(projectTarget)).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});

it.each(["logout", "dispose"] as const)(
  "clears upload ownership on %s and rejects a late receipt",
  async (action) => {
    let settle!: (value: Response) => void;
    const fetcher = vi.fn<typeof fetch>((input) =>
      String(input) === "/auth/logout"
        ? Promise.resolve(new Response(null, { status: 204 }))
        : new Promise((resolve) => {
            settle = resolve;
          }),
    );
    const { client } = await setup(fetcher);
    await client.extensionUpload.select(zip(), projectTarget);
    const pending = client.extensionUpload.submit(projectTarget);
    await client[action]();
    await pending;
    settle(json(receipt(), 201));
    await client.bootstrap("project-one");
    expect(client.extensionUpload.snapshot(projectTarget)).toBeNull();
    await expect(
      client.extensionUpload.submit(projectTarget),
    ).rejects.toThrow();
  },
);

it.each(["active", "suspended"] as const)(
  "integrates tool-only permission in the %s project view",
  async (status) => {
    const fetcher = vi.fn<typeof fetch>(async () => {
      throw new Error("Undeclared request");
    });
    const { client, view } = await setup(fetcher);
    const context: WorkspaceContext = {
      session: view,
      selected: "project-one",
      client,
      projects: [
        {
          tenant_id: "tenant-one",
          application_project_id: "project-one",
          display_name: "Tools only",
          status,
          revision: 1,
          authorization_revision: 1,
          creation_receipt_id: "receipt-one",
          execution_binding_id: null,
          blocking_codes: [],
        },
      ],
      refreshAccess: async () => {},
      refreshTenantAccess: async () => {},
      captureFederationHandoff: () => () => {},
    };
    render(
      <MemoryRouter initialEntries={["/t/tenant-one/p/project-one/execution"]}>
        <Routes>
          <Route element={<Outlet context={context} />}>
            <Route
              path="/t/:tenantId/p/:projectId/execution"
              element={<ProductLanding area="execution" />}
            />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    expect(
      screen.queryByRole("heading", { name: "Upload an extension ZIP" }) !==
        null,
    ).toBe(status === "active");
    expect(fetcher).not.toHaveBeenCalled();
  },
);
