/** Parent-owned W-01-C1 oracle. Client exports are the foundation test seams. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { validateRunEvent } from "../lib/contracts";
import { createSessionClient } from "../lib/session";

const identity = {
  release_id: "fixture-release",
  api_schema_digest: "a".repeat(64),
  runtime_event_schema_digest: "b".repeat(64),
  ui_contract_digest: "c".repeat(64),
  mandatory_duty_policy_sha256:
    "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
};
function session(project: string | null = null, revision = 1) {
  return {
    principal_display_name: "Fixture Person",
    tenant_display_name: "Fixture Tenant",
    tenant_slug: "example-tenant",
    csrf_token: "fixture-in-memory-csrf",
    expires_at: "2099-01-01T01:00:00Z",
    principal_id: "person-one",
    tenant_id: "tenant-one",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: revision,
    identity_validated_at: "2099-01-01T00:00:00Z",
    reauthentication_due_at: "2099-01-01T01:00:00Z",
    access_state: "active",
    identity_provider_id: "issuer-one",
    governance_permissions: ["tenant.projects.create"],
    project_permissions:
      project === null
        ? null
        : {
            application_project_id: project,
            authorization_revision: revision,
            permissions: ["project.view"],
          },
    contract_identity: identity,
  };
}
const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const caches: QueryClient[] = [];
function cache() {
  const result = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(result);
  return result;
}
afterEach(() => {
  cleanup();
  for (const item of caches.splice(0)) item.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("scope-bound session client", () => {
  it("uses explicit project bootstrap and all four query identity dimensions", async () => {
    const requests: { url: string; init?: RequestInit }[] = [];
    const fetcher = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        requests.push({ url, init });
        return json(
          url.startsWith("/v1/session")
            ? session("project-one")
            : { receipt_id: "receipt-one" },
        );
      },
    );
    const queries = cache();
    const client = createSessionClient(queries, fetcher);
    await client.bootstrap("project-one");
    await client.query(["receipt", "receipt-one"], "/v1/fixture-receipt");
    expect(requests[0]?.url).toBe(
      "/v1/session?application_project_id=project-one",
    );
    expect(
      requests.every(({ init }) => init?.credentials === "same-origin"),
    ).toBe(true);
    const key = queries
      .getQueryCache()
      .getAll()
      .find((q) =>
        JSON.stringify(q.queryKey).includes("receipt-one"),
      )?.queryKey;
    expect(key).toBeDefined();
    for (const field of ["person-one", "tenant-one", "project-one", 1])
      expect(JSON.stringify(key)).toContain(JSON.stringify(field));
    expect(JSON.stringify(key)).not.toContain("fixture-in-memory-csrf");
  });

  it.each(["principal", "tenant", "project", "revision", "logout"] as const)(
    "aborts and rejects late data after %s changes",
    async (change) => {
      let current = session("project-one");
      let finish: ((value: Response) => void) | undefined;
      let requestSignal: AbortSignal | null | undefined;
      const fetcher = vi.fn(
        (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
          if (String(input).startsWith("/v1/session"))
            return Promise.resolve(json(current));
          if (String(input) === "/auth/logout")
            return Promise.resolve(new Response(null, { status: 204 }));
          requestSignal = init?.signal;
          return new Promise((resolve) => {
            finish = resolve;
          });
        },
      );
      const queries = cache();
      const client = createSessionClient(queries, fetcher);
      await client.bootstrap("project-one");
      const old = client.query(["private-data"], "/v1/slow");
      // Attach a rejection observer before changing scope; no unhandled-rejection race.
      const observed = old.then(
        () => "accepted",
        () => "rejected",
      );
      await vi.waitFor(() => expect(finish).toBeDefined());
      if (change === "logout") await client.logout();
      else {
        current = session(
          change === "project" ? "project-two" : "project-one",
          change === "revision" ? 2 : 1,
        );
        if (change === "principal") current.principal_id = "person-two";
        if (change === "tenant") current.tenant_id = "tenant-two";
        await client.bootstrap(
          current.project_permissions?.application_project_id,
        );
      }
      expect(requestSignal?.aborted).toBe(true);
      finish?.(json({ forbidden_old_data: true }));
      expect(await observed).toBe("rejected");
      expect(
        JSON.stringify(
          queries
            .getQueryCache()
            .getAll()
            .map((q) => q.state.data),
        ),
      ).not.toContain("forbidden_old_data");
      expect(localStorage.length).toBe(0);
      expect(sessionStorage.length).toBe(0);
    },
  );

  it("rejects an older bootstrap response after a newer scope has completed", async () => {
    let finish: ((value: Response) => void) | undefined;
    const fetcher = vi.fn((input: RequestInfo | URL): Promise<Response> => {
      if (String(input).includes("project-one"))
        return new Promise((resolve) => {
          finish = resolve;
        });
      return Promise.resolve(
        json(
          String(input).startsWith("/v1/session")
            ? session("project-two")
            : { current: true },
        ),
      );
    });
    const queries = cache();
    const client = createSessionClient(queries, fetcher);
    const older = client.bootstrap("project-one").then(
      () => "accepted",
      () => "rejected",
    );
    await vi.waitFor(() => expect(finish).toBeDefined());
    await client.bootstrap("project-two");
    finish?.(json(session("project-one")));
    expect(await older).toBe("rejected");
    await client.query(["current-scope"], "/v1/current");
    const key = queries
      .getQueryCache()
      .getAll()
      .find((query) =>
        JSON.stringify(query.queryKey).includes("current-scope"),
      )?.queryKey;
    expect(JSON.stringify(key)).toContain("project-two");
    expect(JSON.stringify(key)).not.toContain("project-one");
  });

  it("keeps CSRF in memory and binds mutations to contract identity and retry key", async () => {
    const fetcher = vi.fn(async (input: RequestInfo | URL) =>
      json(
        String(input).startsWith("/v1/session")
          ? session()
          : { state: "accepted" },
        String(input).startsWith("/v1/session") ? 200 : 202,
      ),
    );
    const client = createSessionClient(cache(), fetcher);
    await client.bootstrap();
    await client.mutate(
      "/v1/tenants/tenant-one/projects",
      { display_name: "Pending" },
      "fixture-retry-key-0001",
    );
    const init = (
      fetcher.mock.calls.at(-1) as unknown as [unknown, RequestInit]
    )[1];
    const headers = new Headers(init.headers);
    expect(headers.get("X-CSRF-Token")).toBe("fixture-in-memory-csrf");
    expect(headers.get("Idempotency-Key")).toBe("fixture-retry-key-0001");
    expect(headers.get("X-AEP-Contract-Identity")).toMatch(/^[a-f0-9]{64}$/);
    expect(init.credentials).toBe("same-origin");
    expect(headers.has("Authorization")).toBe(false);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });
});

describe("canonical event validation", () => {
  const scope = {
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    run_id: "run-one",
  };
  const event = {
    schema_version: 1,
    event_id: "event-one",
    ...scope,
    case_id: null,
    sequence: 1,
    event_type: "run_changed",
    observed_at: "2026-11-25T00:00:00Z",
    committed_at: "2026-11-25T00:00:00Z",
    actor_kind: "system",
    correlation_id: "correlation-one",
    causation_id: "cause-one",
    projection_version: 1,
    summary: "Changed",
    resource_refs: [],
  };
  it("accepts the exact source shape and scope", () =>
    expect(validateRunEvent(event, scope)).toEqual(event));
  it.each([
    { ...event, sequence: "1" },
    { ...event, unexpected: true },
    { ...event, event_type: "invented" },
    { ...event, tenant_id: "tenant-two" },
    { ...event, application_project_id: "project-two" },
    { ...event, run_id: "run-two" },
    { ...event, observed_at: "yesterday" },
    { ...event, sequence: 0 },
  ])("rejects malformed or foreign-scope events", (value) =>
    expect(() => validateRunEvent(value, scope)).toThrow(),
  );
});

it("renders current access, requires explicit project scope, and shows a pending receipt", async () => {
  const project = {
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    display_name: "Foundation project",
    status: "provisioning",
    revision: 1,
    authorization_revision: 1,
    creation_receipt_id: "receipt-one",
    execution_binding_id: null,
    blocking_codes: [],
  };
  const receipt = {
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    receipt_id: "receipt-one",
    request_digest: "d".repeat(64),
    requester_id: "person-one",
    expected_project_revision: 1,
    expected_authorization_revision: 1,
    state: "accepted",
    bootstrap_assignment_ids: ["owner-admin", "owner-user"],
    blocking_codes: [],
    operation: "create",
  };
  let submitted = false;
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = input instanceof Request ? input.url : String(input);
      const parsed = new URL(url, "https://example.invalid");
      calls.push(parsed.pathname + parsed.search);
      if (parsed.pathname === "/v1/session")
        return json(session(parsed.searchParams.get("application_project_id")));
      if (parsed.pathname.endsWith("/projects") && init?.method === "POST") {
        expect(JSON.parse(String(init.body))).toEqual({
          display_name: "Foundation project",
        });
        submitted = true;
        return new Response(JSON.stringify(receipt), {
          status: 202,
          headers: {
            "Content-Type": "application/json",
            Location:
              "/v1/tenants/tenant-one/projects/project-one/provisioning/receipt-one",
          },
        });
      }
      if (parsed.pathname.endsWith("/projects"))
        return json({ items: submitted ? [project] : [], next_cursor: null });
      if (parsed.pathname.endsWith("/provisioning/receipt-one"))
        return json(receipt);
      if (parsed.pathname.endsWith("/projects/project-one"))
        return json(project);
      throw new Error("Undeclared foundation UI request");
    }),
  );
  const { routes } = await import("../router");
  const router = createMemoryRouter(routes, { initialEntries: ["/"] });
  render(
    createElement(QueryClientProvider, {
      client: cache(),
      children: createElement(RouterProvider, { router }),
    }),
  );
  expect(await screen.findByText("Fixture Person")).toBeInTheDocument();
  expect(calls.some((path) => path.includes("application_project_id="))).toBe(
    false,
  );
  fireEvent.change(
    await screen.findByRole("textbox", { name: /project name/i }),
    { target: { value: "Foundation project" } },
  );
  fireEvent.click(screen.getByRole("button", { name: /create project/i }));
  expect(await screen.findByText(/pending provisioning/i)).toBeInTheDocument();
  expect(submitted).toBe(true);
  fireEvent.click(screen.getByRole("link", { name: "ASA · AI Support" }));
  expect(
    await screen.findByRole("heading", { name: "AI Support · Tickets" }),
  ).toBeInTheDocument();
  expect(screen.getByText(/pending provisioning/i)).toBeInTheDocument();
  expect(calls.filter((path) => path.startsWith("/v1/session"))).toHaveLength(
    1,
  );
  fireEvent.click(screen.getByRole("link", { name: "AEP · Agent Execution" }));
  fireEvent.change(
    await screen.findByRole("combobox", { name: /^project$/i }),
    { target: { value: "project-one" } },
  );
  await vi.waitFor(() =>
    expect(calls).toContain("/v1/session?application_project_id=project-one"),
  );
  expect(screen.queryByText(/ready to run/i)).not.toBeInTheDocument();
  router.dispose();
});

it.each([
  "/",
  "/t/foreign-tenant/p/project-one/support",
  "/t/tenant-one/p/foreign-project/execution",
])(
  "shares area scope, requires explicit selection and clears both areas on logout from %s",
  async (initialPath) => {
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "https://example.invalid");
        calls.push(url.pathname + url.search);
        if (url.pathname === "/v1/session")
          return json(session(url.searchParams.get("application_project_id")));
        if (url.pathname === "/auth/logout")
          return new Response(null, { status: 204 });
        if (url.pathname === "/v1/tenants/tenant-one/projects")
          return json({
            items: [
              {
                tenant_id: "tenant-one",
                application_project_id: "project-one",
                display_name: "Visible project",
                status: "provisioning",
                revision: 1,
                authorization_revision: 1,
                creation_receipt_id: "receipt-one",
                execution_binding_id: null,
                blocking_codes: [],
              },
            ],
            next_cursor: null,
          });
        throw new Error("Unsupported workflow request");
      }),
    );
    const { routes } = await import("../router");
    const router = createMemoryRouter(routes, {
      initialEntries: [initialPath],
    });
    render(
      createElement(QueryClientProvider, {
        client: cache(),
        children: createElement(RouterProvider, { router }),
      }),
    );
    await screen.findByText("Fixture Person");
    expect(
      screen.getByRole("link", { name: "AEP · Agent Execution" }),
    ).toBeVisible();
    expect(
      screen.getByRole("link", { name: "ASA · AI Support" }),
    ).toBeVisible();
    expect(calls.some((path) => path.includes("application_project_id="))).toBe(
      false,
    );
    if (initialPath !== "/")
      expect(
        screen.getByText(
          initialPath.endsWith("/support")
            ? /Choose the matching authorized project above to open Support tickets/
            : /does not match your current project access/,
        ),
      ).toBeVisible();
    await screen.findByRole("option", { name: "Visible project" });
    fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
      target: { value: "project-one" },
    });
    await vi.waitFor(() =>
      expect(router.state.location.pathname).toContain(
        "/t/tenant-one/p/project-one/",
      ),
    );
    const bootstrapCount = calls.filter((path) =>
      path.startsWith("/v1/session"),
    ).length;
    fireEvent.click(screen.getByRole("link", { name: "ASA · AI Support" }));
    expect(
      await screen.findByRole("heading", { name: "AI Support · Tickets" }),
    ).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Project" })).toHaveValue(
      "project-one",
    );
    expect(router.state.location.pathname).toBe(
      "/t/tenant-one/p/project-one/support",
    );
    fireEvent.click(
      screen.getByRole("link", { name: "AEP · Agent Execution" }),
    );
    expect(
      await screen.findByRole("heading", { name: "Agent Execution" }),
    ).toBeVisible();
    expect(
      screen.getByText(/not available in this foundation build/),
    ).toBeVisible();
    expect(calls.filter((path) => path.startsWith("/v1/session"))).toHaveLength(
      bootstrapCount,
    );
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await vi.waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    expect(screen.queryByText("Fixture Person")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    router.dispose();
  },
);

it("keeps both sections discoverable while access assignment is pending", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      expect(String(input)).toBe("/v1/session");
      return json({
        ...session(),
        access_state: "awaiting_assignment",
        governance_permissions: [],
      });
    }),
  );
  const { routes } = await import("../router");
  const router = createMemoryRouter(routes);
  render(
    createElement(QueryClientProvider, {
      client: cache(),
      children: createElement(RouterProvider, { router }),
    }),
  );
  await screen.findByText("Fixture Person");
  fireEvent.click(screen.getByRole("link", { name: "ASA · AI Support" }));
  expect(
    await screen.findByRole("heading", { name: "AI Support · Tickets" }),
  ).toBeVisible();
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "AEP · Agent Execution" }),
  ).toBeVisible();
  router.dispose();
});
