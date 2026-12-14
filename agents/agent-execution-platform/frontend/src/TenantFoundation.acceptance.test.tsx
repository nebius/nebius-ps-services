import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { routes } from "./router";
import {
  commandReceipt,
  installation,
  installationPage,
  lifecycleCommand,
  type Installation,
} from "./lib/extension-installation";
import { federationSession } from "./test/federation-fixtures";

const page = "/t/tenant-one/settings/foundation";
const base = "/v1/tenants/tenant-one/foundation";
const close: (() => void)[] = [];
afterEach(() => {
  cleanup();
  close.splice(0).forEach((dispose) => dispose());
  vi.unstubAllGlobals();
});

function json(value: unknown, status = 200, location?: string) {
  const now = new Date();
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: now.toUTCString(),
      "Idempotency-Key-Expires-At": new Date(
        now.getTime() + 60_000,
      ).toISOString(),
      ...(location ? { Location: location } : {}),
    },
  });
}

function candidate(name = "Tenant instruction candidate"): Installation {
  return {
    installation_id: "foundation-one",
    tenant_id: "tenant-one",
    application_project_id: null,
    scope: "tenant",
    kind: "skill",
    revision: 1,
    scope_revision: 4,
    state: "uploaded",
    package_digest: null,
    bundle_digest: null,
    policy_revision: 1,
    source: {
      kind: "upload",
      reference: "tenant-carrier",
      digest: "a".repeat(64),
      commit: null,
    },
    access: {
      eligible_role_ids: ["agent-role-unverified"],
      destination_binding_ids: [],
      credential_connection_ids: [],
      execution_profile_id: "instruction-only-v1",
    },
    mandatory: true,
    evidence_ids: [],
    reason_code: null,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
    display_name: name,
    version: "1.0",
    component_ids: [],
  };
}

function inventory(row = candidate()) {
  return { items: [row], next_cursor: null, scope_revision: 4 };
}

function disabledCandidate(): Installation {
  return {
    ...candidate(),
    state: "disabled",
    revision: 2,
    scope_revision: 5,
  };
}

async function refreshInventory() {
  fireEvent.click(
    await screen.findByRole("button", { name: "Refresh Foundation" }),
  );
}

function setup(
  response: (path: string, init?: RequestInit) => Promise<Response>,
  rights = federationSession(["tenant.tools.manage"]),
  initialPath = page,
) {
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return json(rights);
    if (url.pathname === "/v1/tenants/tenant-one/projects")
      return json({ items: [], next_cursor: null });
    if (url.pathname === base + "/scope")
      return json({
        tenant_id: "tenant-one",
        application_project_id: null,
        scope_revision: 4,
      });
    return response(url.pathname, init);
  });
  vi.stubGlobal("fetch", fetcher);
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(routes, {
    initialEntries: [initialPath],
  });
  close.push(() => {
    router.dispose();
    cache.clear();
  });
  render(
    <QueryClientProvider client={cache}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, fetcher };
}

it("validates every intended-valid component fixture before exercising the UI", async () => {
  const scope = {
    kind: "tenant",
    principal: "person-one",
    tenant: "tenant-one",
    project: null,
  } as const;
  for (const name of [
    "Tenant instruction candidate",
    "Late private candidate",
    "Current authorized candidate",
  ]) {
    const row = candidate(name);
    expect(installation(row, scope)).toEqual(row);
    expect(installationPage(inventory(row), scope).items).toEqual([row]);
  }
  const response = json(disabledCandidate(), 202, base + "/foundation-one");
  expect(
    commandReceipt(
      {
        status: response.status,
        value: await response.json(),
        retryWindow: null,
        actions: { location: response.headers.get("Location") },
      },
      lifecycleCommand(scope, candidate(), "disable"),
    ),
  ).toEqual(disabledCandidate());
});

it("opens the exported tenant Foundation route with only tenant.tools.manage and no project", async () => {
  const { fetcher } = setup(async (path) => {
    if (path === base) return json(inventory());
    throw new Error("Unexpected acceptance route");
  });
  await screen.findByRole("heading", { name: "Tenant Foundation" });
  await refreshInventory();
  expect(
    await screen.findByRole("button", {
      name: /Tenant instruction candidate/,
    }),
  ).toBeEnabled();
  expect(screen.getByLabelText("Project")).toHaveValue("");
  expect(
    screen.getByRole("link", { name: "Settings · Tenant Foundation" }),
  ).toHaveAttribute("href", page);
  expect(
    fetcher.mock.calls.some(([url]) =>
      String(url).includes("application_project_id="),
    ),
  ).toBe(false);
  expect(
    fetcher.mock.calls.some(([url]) =>
      /\/projects\/[^/]+\/tools/.test(String(url)),
    ),
  ).toBe(false);
});

it.each([
  [
    "tenant.access.manage alone",
    federationSession(["tenant.access.manage"]),
    page,
  ],
  [
    "a foreign route tenant",
    federationSession(["tenant.tools.manage"]),
    "/t/tenant-two/settings/foundation",
  ],
] as const)(
  "refuses Foundation reads for %s",
  async (_name, session, route) => {
    const { fetcher } = setup(
      async () => {
        throw new Error("Foundation access must be refused before transport");
      },
      session,
      route,
    );
    await screen.findByText(session.principal_display_name);
    await act(async () => undefined);
    expect(
      screen.queryByLabelText("Choose a ZIP file"),
    ).not.toBeInTheDocument();
    expect(
      fetcher.mock.calls.filter(([url]) => String(url).includes("/foundation")),
    ).toHaveLength(0);
  },
);

it("discards a list that arrives after navigating to another tenant route", async () => {
  let release!: (response: Response) => void;
  let lists = 0;
  const { router } = setup(async (path) => {
    if (path !== base) throw new Error("Unexpected acceptance route");
    if (++lists === 1)
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    return json(inventory(candidate("Current authorized candidate")));
  });
  await refreshInventory();
  await waitFor(() => expect(release).toBeDefined());
  await act(async () => {
    await router.navigate("/t/tenant-two/settings/foundation");
  });
  await act(async () => {
    release(json(inventory(candidate("Late private candidate"))));
  });
  expect(screen.queryByText(/Late private candidate/)).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Choose a ZIP file")).not.toBeInTheDocument();
  await act(async () => {
    await router.navigate(page);
  });
  await refreshInventory();
  await screen.findByRole("button", { name: /Current authorized candidate/ });
  expect(screen.queryByText(/Late private candidate/)).not.toBeInTheDocument();
});

it("keeps an unknown mutation through GET refresh and retries only the original path, body and key", async () => {
  const writes: {
    path: string;
    body: BodyInit | null | undefined;
    key: string | null;
  }[] = [];
  const { fetcher } = setup(async (path, init) => {
    if (init?.method === "POST") {
      writes.push({
        path,
        body: init.body,
        key: new Headers(init.headers).get("Idempotency-Key"),
      });
      if (writes.length === 1) return json({}, 503);
      return json(disabledCandidate(), 202, base + "/foundation-one");
    }
    if (path === base) return json(inventory());
    if (path === base + "/foundation-one") return json(candidate());
    throw new Error("Unexpected acceptance route");
  });
  await refreshInventory();
  fireEvent.click(
    await screen.findByRole("button", { name: /Tenant instruction candidate/ }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Disable candidate" }),
  );
  await screen.findByRole("button", {
    name: "Retry original Foundation command",
  });
  expect(writes).toHaveLength(1);
  const before = fetcher.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Refresh Foundation" }));
  await waitFor(() =>
    expect(fetcher.mock.calls.length).toBeGreaterThan(before),
  );
  expect(writes).toHaveLength(1);
  expect(
    screen.getByRole("button", { name: "Retry original Foundation command" }),
  ).toBeEnabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original Foundation command" }),
  );
  await waitFor(() => expect(writes).toHaveLength(2));
  expect(writes[0]).toEqual(writes[1]);
  expect(writes[0]).toMatchObject({
    path: base + "/foundation-one/disable",
    body: JSON.stringify({ expected_revision: 1 }),
  });
  expect(writes[0]!.key).toMatch(/^[A-Za-z0-9_.~-]{16,128}$/);
  await waitFor(() =>
    expect(
      screen.queryByRole("button", {
        name: "Retry original Foundation command",
      }),
    ).not.toBeInTheDocument(),
  );
});

it("retains the unknown-command barrier after leaving and returning, without persisting its body", async () => {
  let writes = 0;
  const { router } = setup(async (path, init) => {
    if (init?.method === "POST") {
      writes++;
      return json({}, 503);
    }
    if (path === base) return json(inventory());
    if (path === base + "/foundation-one") return json(candidate());
    throw new Error("Unexpected acceptance route");
  });
  await refreshInventory();
  fireEvent.click(
    await screen.findByRole("button", { name: /Tenant instruction candidate/ }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Disable candidate" }),
  );
  await screen.findByRole("button", {
    name: "Retry original Foundation command",
  });
  await act(async () => {
    await router.navigate("/execution");
  });
  await act(async () => {
    await router.navigate(page);
  });
  await screen.findByText(
    /original request body is no longer available after navigation/i,
  );
  expect(
    screen.queryByRole("button", { name: "Retry original Foundation command" }),
  ).not.toBeInTheDocument();
  await refreshInventory();
  fireEvent.click(
    await screen.findByRole("button", { name: /Tenant instruction candidate/ }),
  );
  expect(
    await screen.findByRole("button", { name: "Disable candidate" }),
  ).toBeDisabled();
  expect(writes).toBe(1);
});
