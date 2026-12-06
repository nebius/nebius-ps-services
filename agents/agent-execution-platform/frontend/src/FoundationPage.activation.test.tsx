import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter, Route, Routes, useOutletContext } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { useEffect } from "react";
import { FoundationPage } from "./FoundationPage";
import { FederationSettings } from "./FederationSettings";
import type { WorkspaceContext } from "./ProductLanding";
import {
  federationBase as base,
  federationDetail as detail,
  federationJson as json,
  federationMetadata as metadata,
  federationRecord as record,
  federationSession as session,
} from "./test/federation-fixtures";

const caches: QueryClient[] = [];
afterEach(() => {
  cleanup();
  caches.splice(0).forEach((q) => q.clear());
  vi.unstubAllGlobals();
});
const candidate = () =>
  record({
    state: "tested",
    test_receipt_id: "passed-public-receipt",
    credential: metadata("staged", 1),
  });
const published = () => ({
  ...candidate(),
  state: "active" as const,
  active_revision: 2,
  first_activated_at: "2026-01-01T00:00:00Z",
  credential: metadata("verified", 1),
});
async function setup(
  options: {
    self?: boolean;
    status?: number;
    deniedGet?: number;
    delayed?: boolean;
  } = {},
) {
  const calls: { path: string; method: string }[] = [];
  let gets = 0,
    release: (response: Response) => void = () => undefined;
  let context: WorkspaceContext;
  const teardownReasons: (401 | 403 | undefined)[] = [];
  let captured: ReturnType<WorkspaceContext["captureFederationHandoff"]> = () =>
    undefined;
  const queries = new QueryClient();
  caches.push(queries);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input),
        method = init?.method ?? "GET";
      calls.push({ path, method });
      if (path.startsWith("/v1/session")) {
        const project = new URL(
          path,
          "https://example.invalid",
        ).searchParams.get("application_project_id");
        return json({
          ...session(),
          identity_provider_id: options.self ? "provider-one" : "issuer-one",
          project_permissions: project
            ? {
                application_project_id: project,
                authorization_revision: 1,
                permissions: ["project.view"],
              }
            : null,
        });
      }
      if (path === "/v1/tenants/tenant-one/projects")
        return json({
          items: [
            {
              application_project_id: "project-one",
              display_name: "Example project",
              status: "active",
            },
          ],
        });
      if (path.startsWith(base + "?"))
        return json({ items: [candidate()], next_cursor: null });
      if (path === detail) {
        gets++;
        return options.deniedGet === gets
          ? json({}, options.status ?? 401)
          : json(candidate());
      }
      if (path === detail + "/activate") {
        if (options.delayed)
          return new Promise<Response>((resolve) => {
            release = resolve;
          });
        return options.status && !options.deniedGet
          ? json({}, options.status)
          : json(published(), 200, detail);
      }
      if (path === "/auth/logout") return new Response(null, { status: 204 });
      throw new Error("Unexpected endpoint");
    }),
  );
  function Probe() {
    context = useOutletContext<WorkspaceContext>();
    useEffect(
      () =>
        context.client.registerTeardown((reason) => {
          teardownReasons.push(reason);
        }),
      [context.client, context.session],
    );
    return (
      <>
        <button
          onClick={() => {
            captured = context.captureFederationHandoff(
              "tenant-one",
              "provider-one",
            );
          }}
        >
          Capture handoff
        </button>
        <button onClick={() => captured("unconfirmed", false)}>
          Deliver old handoff
        </button>
        <button onClick={() => void context.refreshTenantAccess()}>
          Refresh tenant context
        </button>
      </>
    );
  }
  const view = render(
    <QueryClientProvider client={queries}>
      <MemoryRouter
        initialEntries={["/t/tenant-one/settings/identity-providers"]}
      >
        <Routes>
          <Route element={<FoundationPage />}>
            <Route
              path="/t/:tenantId/settings/identity-providers"
              element={
                <>
                  <Probe />
                  <FederationSettings />
                </>
              }
            />
            <Route path="/execution" element={<Probe />} />
            <Route
              path="/t/:tenantId/p/:projectId/execution"
              element={<Probe />}
            />
            <Route path="/" element={<p>Home</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Example sign-in" }),
  );
  await screen.findByRole("button", { name: "Activate tested settings" });
  teardownReasons.length = 0;
  return {
    calls,
    queries,
    release: (response: Response) => release(response),
    context: () => context!,
    captured: () => captured,
    view,
    teardownReasons,
  };
}
function activate() {
  fireEvent.click(
    screen.getByRole("button", { name: "Activate tested settings" }),
  );
}
it("self-activation clears protected parent views, resolves the marker and offers ordinary target login without navigation", async () => {
  const t = await setup({ self: true });
  const client = t.context().client;
  activate();
  await screen.findByText(
    "Activation confirmed. Sign in again to check current settings.",
  );
  expect(screen.queryByText("Tenant administrator")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Sign out" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("heading", { name: "Identity providers" }),
  ).not.toBeInTheDocument();
  const href = screen
    .getByRole("link", { name: "Sign in with this provider" })
    .getAttribute("href")!;
  const url = new URL(href, "https://app.example.invalid");
  expect([...url.searchParams]).toEqual([
    ["tenant", "example-tenant"],
    ["connection_id", "provider-one"],
    ["purpose", "login"],
  ]);
  expect(t.calls.filter((c) => c.method !== "GET")).toEqual([
    { path: detail + "/activate", method: "POST" },
  ]);
  expect(t.calls.filter((c) => c.path === detail)).toHaveLength(2);
  expect(t.teardownReasons).toEqual([undefined]);
  await act(async () => {
    await client.bootstrap();
  });
  expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
});
it.each([401, 403])(
  "actual POST %s clears parent views but retains uncertain activation",
  async (status) => {
    const t = await setup({ status });
    const client = t.context().client;
    activate();
    await screen.findByText(
      "Activation could not be confirmed. Sign in to check current settings.",
    );
    expect(screen.queryByText("Tenant administrator")).not.toBeInTheDocument();
    expect(t.teardownReasons).toEqual([status]);
    await act(async () => {
      await client.bootstrap();
    });
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(true);
    expect(t.calls.filter((c) => c.method !== "GET")).toHaveLength(1);
  },
);
it.each([401, 403])(
  "actual fresh GET %s after a receipt preserves confirmed handoff across query cancellation",
  async (status) => {
    const t = await setup({ status, deniedGet: 3 });
    const client = t.context().client;
    activate();
    await screen.findByText(
      "Activation confirmed. Sign in again to check current settings.",
    );
    expect(screen.queryByText("Tenant administrator")).not.toBeInTheDocument();
    expect(t.teardownReasons).toEqual([status]);
    await act(async () => {
      await client.bootstrap();
    });
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
  },
);
it.each([401, 403])(
  "preflight GET %s reports no activation sent and creates no marker",
  async (status) => {
    const t = await setup({ status, deniedGet: 2 });
    const client = t.context().client;
    activate();
    await screen.findByText(
      "Current access is unavailable. No activation was sent. Sign in to check current settings.",
    );
    expect(t.calls.filter((c) => c.method !== "GET")).toEqual([]);
    expect(t.teardownReasons).toEqual([status]);
    await act(async () => {
      await client.bootstrap();
    });
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
  },
);
it("ordinary GET failure does not clear the parent or manufacture access loss", async () => {
  await setup({ status: 503, deniedGet: 3 });
  activate();
  await screen.findByText(
    "Activation confirmed. Current provider settings could not be checked; open the provider again before another change.",
  );
  expect(screen.getByText("Tenant administrator")).toBeInTheDocument();
  expect(
    screen.queryByRole("link", { name: "Sign in with this provider" }),
  ).not.toBeInTheDocument();
});
it.each(["refresh", "tenant-refresh", "project", "logout", "unmount"])(
  "rejects a captured old handoff after %s",
  async (action) => {
    const t = await setup();
    fireEvent.click(screen.getByRole("button", { name: "Capture handoff" }));
    const old = t.captured();
    if (action === "refresh")
      fireEvent.click(
        screen.getByRole("button", { name: "Refresh current access" }),
      );
    if (action === "tenant-refresh")
      fireEvent.click(
        screen.getByRole("button", { name: "Refresh tenant context" }),
      );
    if (action === "project")
      fireEvent.change(screen.getByLabelText("Project"), {
        target: { value: "project-one" },
      });
    if (action === "logout")
      fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    if (action === "unmount") t.view.unmount();
    await act(async () => {
      await Promise.resolve();
      old("unconfirmed", false);
    });
    expect(
      screen.queryByText(
        "Activation could not be confirmed. Sign in to check current settings.",
      ),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Sign in with this provider" }),
    ).not.toBeInTheDocument();
  },
);
it("a late response cannot clear refreshed parent access or resume the original operation", async () => {
  const t = await setup({ delayed: true });
  const client = t.context().client;
  activate();
  await waitFor(() =>
    expect(t.calls.some((c) => c.path.endsWith("/activate"))).toBe(true),
  );
  await act(async () => {
    await t.context().refreshTenantAccess();
  });
  await act(async () => {
    t.release(json({}, 401));
    await Promise.resolve();
  });
  expect(screen.getByText("Tenant administrator")).toBeInTheDocument();
  expect(
    screen.queryByRole("link", { name: "Sign in with this provider" }),
  ).not.toBeInTheDocument();
  expect(client.hasUnconfirmedCreate("federation-activation")).toBe(true);
});
