import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import catalog from "../../docs/contracts/agent-templates.json";
import { routes } from "./router";

const caches: QueryClient[] = [];
const routers: ReturnType<typeof createMemoryRouter>[] = [];
const profiles = catalog.profiles;
const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
function session(project: string | null, permission = true) {
  return {
    principal_display_name: "Catalog user",
    tenant_display_name: "Catalog tenant",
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
    project_permissions: project
      ? {
          application_project_id: project,
          authorization_revision: 1,
          permissions: [
            "project.view",
            ...(permission ? ["project.agents.read"] : []),
          ],
        }
      : null,
    contract_identity: {
      release_id: "fixture",
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
    },
  };
}
async function setup({
  permission = true,
  response = () =>
    Promise.resolve(json({ items: profiles, next_cursor: null })),
}: {
  permission?: boolean;
  response?: (url: URL) => Promise<Response>;
} = {}) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "https://example.invalid");
      calls.push(url.pathname + url.search);
      if (
        url.pathname === "/v1/tenants/tenant-one/projects" &&
        init?.method === "POST"
      )
        return json({}, 401);
      expect(init?.method ?? "GET").toBe(
        url.pathname === "/auth/logout" ? "POST" : "GET",
      );
      if (url.pathname === "/v1/session")
        return json(
          session(url.searchParams.get("application_project_id"), permission),
        );
      if (url.pathname === "/auth/logout")
        return new Response(null, { status: 204 });
      if (url.pathname === "/v1/tenants/tenant-one/projects")
        return json({
          items: ["project-one", "project-two"].map((id) => ({
            tenant_id: "tenant-one",
            application_project_id: id,
            display_name: id,
            status: "provisioning",
            revision: 1,
            authorization_revision: 1,
            creation_receipt_id: "receipt",
            execution_binding_id: null,
            blocking_codes: [],
          })),
          next_cursor: null,
        });
      if (url.pathname.endsWith("/agent-profiles")) return response(url);
      throw new Error("Unexpected API call");
    }),
  );
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(queryClient);
  const router = createMemoryRouter(routes, { initialEntries: ["/execution"] });
  routers.push(router);
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await screen.findByRole("option", { name: "project-one" });
  expect(calls.some((path) => path.includes("agent-profiles"))).toBe(false);
  fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
    target: { value: "project-one" },
  });
  await waitFor(() =>
    expect(router.state.location.pathname).toBe(
      "/t/tenant-one/p/project-one/execution",
    ),
  );
  return { calls, router };
}
afterEach(() => {
  cleanup();
  for (const router of routers.splice(0)) router.dispose();
  for (const cache of caches.splice(0)) cache.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
it("loads the catalog after explicit scope and previews without mutations", async () => {
  const { calls } = await setup();
  const select = await screen.findByRole("combobox", { name: "Agent profile" });
  for (const profile of profiles)
    expect(screen.getByRole("option", { name: profile.name })).toBeVisible();
  fireEvent.change(select, { target: { value: profiles[0].profile_id } });
  expect(screen.getByText(profiles[0].purpose)).toBeVisible();
  expect(screen.getByText("Not evaluated")).toBeVisible();
  expect(screen.getByText(/Selecting a profile previews/)).toBeVisible();
  fireEvent.change(select, { target: { value: "custom" } });
  expect(screen.getByText(/blank General agent/)).toBeVisible();
  expect(calls.filter((path) => path.includes("agent-profiles"))).toHaveLength(
    1,
  );
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(
    screen.queryByRole("combobox", { name: "Agent profile" }),
  ).not.toBeInTheDocument();
});
it("does not fetch profiles without the category permission", async () => {
  const { calls } = await setup({ permission: false });
  expect(
    await screen.findByText(
      /Agent profiles are unavailable with your current project access/,
    ),
  ).toBeVisible();
  expect(
    screen.queryByRole("combobox", { name: "Agent profile" }),
  ).not.toBeInTheDocument();
  expect(calls.some((path) => path.includes("agent-profiles"))).toBe(false);
});
it("clears a resolved preview when another shared request invalidates access", async () => {
  await setup();
  fireEvent.change(
    await screen.findByRole("combobox", { name: "Agent profile" }),
    {
      target: { value: profiles[0].profile_id },
    },
  );
  expect(screen.getByText(profiles[0].purpose)).toBeVisible();
  fireEvent.change(screen.getByRole("textbox", { name: "Project name" }), {
    target: { value: "Denied project" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create project" }));
  await screen.findByRole("button", { name: "Reload current access" });
  expect(
    screen.queryByRole("combobox", { name: "Project" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText(profiles[0].purpose)).not.toBeInTheDocument();
  expect(
    screen.queryByRole("combobox", { name: "Agent profile" }),
  ).not.toBeInTheDocument();
});
it.each(["malformed", "denied"])("rejects %s catalogs", async (failure) => {
  await setup({
    response: async () =>
      failure === "denied"
        ? json({}, 403)
        : json({
            items: [{ ...profiles[0], credential: "untrusted" }],
            next_cursor: null,
          }),
  });
  if (failure === "denied") {
    expect(
      await screen.findByRole("button", { name: "Reload current access" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("combobox", { name: "Project" }),
    ).not.toBeInTheDocument();
  } else {
    expect(await screen.findByText(/Profiles are unavailable/)).toBeVisible();
  }
  expect(
    screen.queryByRole("combobox", { name: "Agent profile" }),
  ).not.toBeInTheDocument();
});
it("pages through the API and clears the previous selection", async () => {
  const { calls } = await setup({
    response: async (url) =>
      json(
        url.searchParams.has("cursor")
          ? { items: profiles.slice(1), next_cursor: null }
          : { items: profiles.slice(0, 1), next_cursor: "opaque-fixture" },
      ),
  });
  fireEvent.change(
    await screen.findByRole("combobox", { name: "Agent profile" }),
    { target: { value: profiles[0].profile_id } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Next profiles" }));
  await screen.findByRole("option", { name: profiles[1].name });
  expect(screen.queryByText(profiles[0].purpose)).not.toBeInTheDocument();
  expect(calls.some((path) => path.includes("cursor=opaque-fixture"))).toBe(
    true,
  );
});
it("ignores a late catalog after a project switch", async () => {
  let release: (value: Response) => void = () => {
    throw new Error("No request");
  };
  const late = new Promise<Response>((resolve) => {
    release = resolve;
  });
  const { calls } = await setup({
    response: async (url) =>
      url.pathname.includes("project-one")
        ? late
        : json({ items: profiles.slice(1), next_cursor: null }),
  });
  await waitFor(() =>
    expect(
      calls.some((path) => path.includes("project-one/agent-profiles")),
    ).toBe(true),
  );
  fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
    target: { value: "project-two" },
  });
  await screen.findByRole("option", { name: profiles[1].name });
  release(json({ items: profiles.slice(0, 1), next_cursor: null }));
  await waitFor(() =>
    expect(
      screen.queryByRole("option", { name: profiles[0].name }),
    ).not.toBeInTheDocument(),
  );
});
