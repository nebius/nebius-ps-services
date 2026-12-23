import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter, useOutletContext } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { FoundationPage } from "./FoundationPage";
import { ProductLanding } from "./ProductLanding";
import type { createSessionClient } from "./lib/session";

const caches: QueryClient[] = [];
const routers: ReturnType<typeof createMemoryRouter>[] = [];
const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const project = (id: string) => ({
  tenant_id: "tenant-one",
  application_project_id: id,
  display_name: id,
  status: "provisioning",
  revision: 1,
  authorization_revision: 1,
  creation_receipt_id: "receipt",
  execution_binding_id: null,
  blocking_codes: [],
});
function session(selected: string | null) {
  return {
    principal_display_name: "Protected person",
    tenant_display_name: "Protected tenant",
    tenant_slug: "example-tenant",
    csrf_token: "fixture-csrf",
    expires_at: "2099-01-01T01:00:00Z",
    principal_id: "person-one",
    tenant_id: "tenant-one",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2099-01-01T00:00:00Z",
    reauthentication_due_at: "2099-01-01T01:00:00Z",
    access_state: "active",
    identity_provider_id: "issuer-one",
    governance_permissions: ["tenant.projects.create"],
    project_permissions: selected
      ? {
          application_project_id: selected,
          authorization_revision: 1,
          permissions: ["project.view"],
        }
      : null,
    contract_identity: {
      release_id: "fixture",
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
      mandatory_duty_policy_sha256:
        "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
    },
  };
}
function Child() {
  const { client, refreshAccess, refreshTenantAccess } = useOutletContext<{
    client: ReturnType<typeof createSessionClient>;
    refreshAccess: () => Promise<void>;
    refreshTenantAccess: () => Promise<void>;
  }>();
  return (
    <>
      <ProductLanding area="execution" />
      <button onClick={() => void refreshAccess()}>
        Refresh access fixture
      </button>
      <button onClick={() => void refreshTenantAccess()}>
        Refresh tenant fixture
      </button>
      <button
        onClick={() =>
          void client
            .query(["protected"], "/v1/protected")
            .catch(() => undefined)
        }
      >
        Check access
      </button>
    </>
  );
}
async function setup(
  response: (url: URL, init?: RequestInit) => Promise<Response>,
  bootstrap = session,
  initialPath = "/execution",
) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "https://example.invalid");
      if (url.pathname === "/v1/session")
        return json(bootstrap(url.searchParams.get("application_project_id")));
      return response(url, init);
    }),
  );
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const router = createMemoryRouter(
    [
      {
        path: "*",
        element: <FoundationPage />,
        children: [{ path: "*", element: <Child /> }],
      },
    ],
    { initialEntries: [initialPath] },
  );
  routers.push(router);
  render(
    <QueryClientProvider client={cache}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await screen.findByRole("option", { name: "project-one" });
  return router;
}
afterEach(() => {
  cleanup();
  for (const router of routers.splice(0)) router.dispose();
  for (const cache of caches.splice(0)) cache.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each([
  [["tenant.tools.manage"], true],
  [["tenant.access.manage"], false],
  [["tenant.projects.create"], false],
  [[], false],
] as const)(
  "gates Foundation navigation on the tenant extension permission: %j",
  async (permissions, visible) => {
    await setup(
      async () => json({ items: [project("project-one")], next_cursor: null }),
      () => ({ ...session(null), governance_permissions: [...permissions] }),
    );
    const link = screen.queryByRole("link", {
      name: "Settings · Tenant Foundation",
    });
    if (visible)
      expect(link).toHaveAttribute("href", "/t/tenant-one/settings/foundation");
    else expect(link).toBeNull();
    expect(screen.getByRole("combobox", { name: "Project" })).toHaveValue("");
  },
);

it.each(["", "/tool-setup"])(
  "retains the exact agent return route after explicit project selection %s",
  async (suffix) => {
    const path =
      "/t/tenant-one/p/project-one/execution/agents/agent-one" + suffix;
    const router = await setup(
      async () => json({ items: [project("project-one")], next_cursor: null }),
      (selected) => {
        const value = session(selected);
        value.project_permissions?.permissions.push("project.agents.read");
        return value;
      },
      path,
    );
    fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
      target: { value: "project-one" },
    });
    await waitFor(() =>
      expect(screen.queryByText("Refreshing access…")).not.toBeInTheDocument(),
    );
    expect(router.state.location.pathname).toBe(path);
  },
);

it("blocks a new project request after an unconfirmed create", async () => {
  const keys: string[] = [];
  await setup(async (_url, init) => {
    if (init?.method === "POST") {
      keys.push(new Headers(init.headers).get("Idempotency-Key") ?? "");
      throw new TypeError("Response lost after server commit");
    }
    return json({ items: [project("project-one")], next_cursor: null });
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Project name" }), {
    target: { value: "New project" },
  });
  const button = screen.getByRole("button", { name: "Create project" });
  fireEvent.click(button);
  await screen.findByText(/could not be confirmed/);
  expect(button).toBeDisabled();
  fireEvent.submit(button.closest("form")!);
  expect(keys).toHaveLength(1);
});

it.each([401, 403])(
  "clears foundation protected state after a shared %s denial",
  async (status) => {
    await setup(async (url) =>
      url.pathname === "/v1/protected"
        ? json({}, status)
        : json({ items: [project("project-one")], next_cursor: null }),
    );
    expect(screen.getByText("Protected person")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Check access" }));
    await waitFor(() =>
      expect(screen.queryByText("Protected person")).not.toBeInTheDocument(),
    );
    expect(screen.queryByText("Protected tenant")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "Project" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Reload current access" }),
    ).toBeVisible();
  },
);

it("allows selecting a project from the next authorized page", async () => {
  const cursors: (string | null)[] = [];
  await setup(async (url) => {
    if (url.pathname.endsWith("/project-fifty-one"))
      return json(project("project-fifty-one"));
    cursors.push(url.searchParams.get("cursor"));
    return url.searchParams.has("cursor")
      ? json({ items: [project("project-fifty-one")], next_cursor: null })
      : json({
          items: [
            project("project-one"),
            ...Array.from({ length: 49 }, (_, i) => project(`page-one-${i}`)),
          ],
          next_cursor: "opaque-cursor",
        });
  });
  fireEvent.click(screen.getByRole("button", { name: "Next projects" }));
  await screen.findByRole("option", { name: "project-fifty-one" });
  fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
    target: { value: "project-fifty-one" },
  });
  await waitFor(() =>
    expect(routers[0].state.location.pathname).toBe(
      "/t/tenant-one/p/project-fifty-one/execution",
    ),
  );
  expect(cursors).toContain("opaque-cursor");
  fireEvent.click(screen.getByRole("button", { name: "First projects" }));
  await screen.findByRole("option", { name: "project-one" });
  expect(screen.getByText(/Current project: project-fifty-one/)).toBeVisible();
});

it("allows paging after switching projects during a pending page request", async () => {
  let finish: ((response: Response) => void) | undefined;
  await setup(async (url) =>
    url.searchParams.has("cursor")
      ? new Promise<Response>((resolve) => {
          finish = resolve;
        })
      : json({ items: [project("project-one")], next_cursor: "page-two" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Next projects" }));
  await waitFor(() => expect(finish).toBeDefined());
  fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
    target: { value: "project-one" },
  });
  await screen.findByRole("combobox", { name: "Project" });
  finish!(json({ items: [project("stale-project")], next_cursor: null }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Next projects" })).toBeEnabled(),
  );
  expect(
    screen.queryByRole("option", { name: "stale-project" }),
  ).not.toBeInTheDocument();
});

it("reuses an uncertain project's key and body only inside its advertised retry window", async () => {
  const writes: { key: string | null; body: BodyInit | null | undefined }[] =
    [];
  await setup(async (_url, init) => {
    if (init?.method === "POST") {
      writes.push({
        key: new Headers(init.headers).get("Idempotency-Key"),
        body: init.body,
      });
      return new Response(JSON.stringify({ malformed: true }), {
        status: 200,
        headers: {
          "Content-Type": "application/json",
          Date: new Date().toUTCString(),
          "Idempotency-Key-Expires-At": new Date(
            Date.now() + 60000,
          ).toISOString(),
        },
      });
    }
    return json({ items: [project("project-one")], next_cursor: null });
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Project name" }), {
    target: { value: "Original project" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create project" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry same project request" }),
  );
  await waitFor(() => expect(writes).toHaveLength(2));
  expect(writes[1]).toEqual(writes[0]);
  fireEvent(window, new Event("pagehide"));
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "Retry same project request" }),
    ).not.toBeInTheDocument(),
  );
  expect(screen.getByRole("button", { name: "Create project" })).toBeDisabled();
});

it("clears access on logout and shows the signed-out state", async () => {
  await setup(async (url) =>
    url.pathname === "/auth/logout"
      ? new Response(null, { status: 204 })
      : json({ items: [project("project-one")], next_cursor: null }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  await screen.findByText(/Signed out/);
  expect(screen.queryByText("Protected person")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Reload current access" }),
  ).not.toBeInTheDocument();
});

it("clears old project metadata before displaying a refreshed identity", async () => {
  let bootstraps = 0;
  await setup(
    async () =>
      bootstraps > 1
        ? json({}, 500)
        : json({
            items: [project("project-one")],
            next_cursor: "old-principal-cursor",
          }),
    (selected) => ({
      ...session(selected),
      principal_display_name:
        ++bootstraps > 1 ? "New person" : "Protected person",
      principal_id: bootstraps > 1 ? "person-two" : "person-one",
    }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh access fixture" }),
  );
  await screen.findByText("New person");
  expect(
    screen.queryByRole("option", { name: "project-one" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Next projects" })).toBeNull();
  expect(screen.queryByRole("button", { name: "First projects" })).toBeNull();
});

it("revokes project retry permission on tenant refresh while preserving uncertainty", async () => {
  let writes = 0;
  await setup(async (_url, init) => {
    if (init?.method === "POST") {
      writes += 1;
      return new Response("{}", {
        status: 503,
        headers: {
          "Content-Type": "application/json",
          Date: new Date().toUTCString(),
          "Idempotency-Key-Expires-At": new Date(
            Date.now() + 60000,
          ).toISOString(),
        },
      });
    }
    return json({ items: [project("project-one")], next_cursor: null });
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Project name" }), {
    target: { value: "Pending" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create project" }));
  await screen.findByRole("button", { name: "Retry same project request" });
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh tenant fixture" }),
  );
  await screen.findByRole("option", { name: "project-one" });
  expect(
    screen.queryByRole("button", { name: "Retry same project request" }),
  ).toBeNull();
  expect(screen.getByRole("button", { name: "Create project" })).toBeDisabled();
  expect(writes).toBe(1);
});
