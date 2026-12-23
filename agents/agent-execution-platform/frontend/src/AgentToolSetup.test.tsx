import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, Outlet } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import platform from "../../docs/contracts/fixtures/platform.json";
import { AgentDrafts } from "./AgentDrafts";
import { AgentToolSetupAction } from "./AgentToolSetupAction";
import { AgentDraftPage, AgentToolSetupPage } from "./AgentToolSetupPage";
import type { WorkspaceContext } from "./ProductLanding";
import { createSessionClient } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import {
  agentEditorPath,
  setupRecord,
  setupWrite,
  toolSetupScope,
  toolSetupSelectionPath,
} from "./lib/agent-tool-setup";
import type { SavedAgent, ToolSetup } from "./lib/agent-tool-setup";

const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
const routers: ReturnType<typeof createMemoryRouter>[] = [];
const base = "/v1/tenants/tenant-one/projects/project-one/agents";
const expiry = "2099-01-01T00:00:00Z";
function view() {
  return {
    principal_display_name: "Author",
    tenant_display_name: "Tenant",
    tenant_slug: "tenant",
    csrf_token: "fixture",
    expires_at: expiry,
    principal_id: "person-one",
    tenant_id: "tenant-one",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2098-01-01T00:00:00Z",
    reauthentication_due_at: expiry,
    access_state: "active",
    identity_provider_id: "issuer",
    governance_permissions: [],
    project_permissions: {
      application_project_id: "project-one",
      authorization_revision: 1,
      permissions: [
        "project.view",
        "project.agents.read",
        "project.agents.manage",
        "project.tools.install",
      ],
    },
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
function agent(): SavedAgent {
  const settings = validateSpecialistContract(
    "AgentSettings",
    structuredClone(
      platform.schemas.find((v) => v.name === "general-agent-settings")?.value,
    ),
  );
  settings.name = "Recoverable helper";
  return {
    agent_definition_id: "agent-one",
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    revision: 1,
    active_revision: null,
    candidate_digest: "a".repeat(64),
    state: "draft",
    settings,
    blocking_codes: ["configuration_not_checked"],
    created_at: "2026-01-01T00:00:00Z",
  };
}
function record(a = agent(), revision = 1): ToolSetup {
  return {
    tenant_id: a.tenant_id,
    application_project_id: a.application_project_id,
    initiating_principal_id: "person-one",
    setup_revision: revision,
    context: setupWrite(a, revision - 1).context,
    updated_at: "2026-12-06T00:00:00Z",
  };
}
function json(value: unknown, status = 200, receipt = false) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(receipt ? { "Idempotency-Key-Expires-At": expiry } : {}),
    },
  });
}
async function fixture(
  options: {
    get?: () => Promise<Response>;
    put?: (body: unknown, call: number) => Promise<Response>;
    currentAgent?: SavedAgent;
    session?: ReturnType<typeof view>;
  } = {},
) {
  const cache = new QueryClient();
  caches.push(cache);
  const currentAgent = options.currentAgent ?? agent();
  const writes: {
    body: unknown;
    key: string | null;
    headers: Headers;
    method: string;
  }[] = [];
  const reads: string[] = [];
  const client = createSessionClient(cache, async (input, init) => {
    const path = new URL(String(input), "https://example.invalid").pathname;
    if (path === "/v1/session") return json(options.session ?? view());
    if (init?.method === "PUT") {
      const headers = new Headers(init.headers),
        body: unknown = JSON.parse(String(init.body));
      writes.push({
        body,
        key: headers.get("Idempotency-Key"),
        headers,
        method: init.method,
      });
      expect(path).toBe(base + "/agent-one/tool-setup");
      return options.put
        ? options.put(body, writes.length)
        : json(record(currentAgent), 200, true);
    }
    if (init?.method && init.method !== "GET")
      throw new Error("Unexpected mutation");
    reads.push(path);
    if (path.endsWith("/tool-setup"))
      return options.get ? options.get() : json({}, 404);
    if (path === base + "/agent-one") return json(currentAgent);
    if (path === base)
      return json({ items: [currentAgent], next_cursor: null });
    return json({}, 503);
  });
  clients.push(client);
  const session = await client.bootstrap("project-one");
  const scope = toolSetupScope(session)!;
  const lockEditor = vi.fn();
  const context: WorkspaceContext = {
    session,
    client,
    selected: "project-one",
    refreshAccess: vi.fn(async () => {}),
    refreshTenantAccess: vi.fn(async () => {}),
    captureFederationHandoff: () => () => {},
    projects: [
      {
        tenant_id: "tenant-one",
        application_project_id: "project-one",
        display_name: "Project",
        status: "provisioning",
        revision: 1,
        authorization_revision: 1,
        creation_receipt_id: "receipt",
        execution_binding_id: null,
        blocking_codes: [],
      },
    ],
  };
  return {
    client,
    session,
    scope,
    writes,
    reads,
    lockEditor,
    context,
    agent: currentAgent,
  };
}
function action(f: Awaited<ReturnType<typeof fixture>>, disabled = false) {
  return render(
    <MemoryRouter>
      <AgentToolSetupAction
        client={f.client}
        session={f.session}
        agent={f.agent}
        disabled={disabled}
        lockEditor={f.lockEditor}
      />
    </MemoryRouter>,
  );
}
function page(f: Awaited<ReturnType<typeof fixture>>, path?: string) {
  const router = createMemoryRouter(
    [
      {
        element: <Outlet context={f.context} />,
        children: [
          {
            path: "/t/:tenantId/p/:projectId/execution/agents/:agentId/tool-setup",
            element: <AgentToolSetupPage />,
          },
          {
            path: "/t/:tenantId/p/:projectId/execution/agents/:agentId",
            element: <AgentDraftPage />,
          },
        ],
      },
    ],
    {
      initialEntries: [
        path ?? agentEditorPath(f.scope, "agent-one") + "/tool-setup",
      ],
    },
  );
  routers.push(router);
  return render(<RouterProvider router={router} />);
}
afterEach(() => {
  cleanup();
  routers.splice(0).forEach((r) => r.dispose());
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.restoreAllMocks();
});

it("uses canonical PUT, scoped pins and shared headers before exposing navigation", async () => {
  const f = await fixture();
  action(f);
  expect(
    screen.queryByRole("link", { name: "Open project tools" }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  const link = await screen.findByRole("link", { name: "Open project tools" });
  expect(link).toHaveAttribute(
    "href",
    agentEditorPath(f.scope, "agent-one") + "/tool-setup",
  );
  expect(f.writes).toHaveLength(1);
  expect(f.writes[0].body).toEqual(setupWrite(f.agent, 0));
  expect(f.writes[0].headers.get("X-CSRF-Token")).toBe("fixture");
  expect(f.writes[0].headers.get("X-AEP-Contract-Identity")).toMatch(
    /^[a-f0-9]{64}$/,
  );
  expect(f.writes[0].key).toMatch(/^[a-z0-9-]{36}$/);
  expect(f.lockEditor.mock.calls).toEqual([[true], [false]]);
});

it("recovers an already-current context without another mutation", async () => {
  const f = await fixture({ get: async () => json(record()) });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByRole("link", { name: "Open project tools" });
  expect(f.writes).toHaveLength(0);
});

it("binds a deliberate refresh to the observed stale setup revision", async () => {
  const previous = record();
  previous.context.expected_revision = 9;
  const f = await fixture({
    get: async () => json(previous),
    put: async () => json(record(agent(), 2), 200, true),
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByRole("link", { name: "Open project tools" });
  expect(f.writes[0].body).toEqual(setupWrite(f.agent, 1));
});

it("blocks leaving a draft with unsaved changes or an existing pending operation", async () => {
  const f = await fixture();
  action(f, true);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  expect(f.reads).toEqual([]);
  expect(f.writes).toEqual([]);
});

it("recovers an uncertain saved context without issuing a fresh command", async () => {
  let saved = false;
  const f = await fixture({
    get: async () => (saved ? json(record()) : json({}, 404)),
    put: async () => {
      saved = true;
      throw new TypeError("Lost response");
    },
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Tool setup could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original tool setup" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Check saved tool setup" }),
  );
  await screen.findByRole("link", { name: "Open project tools" });
  expect(f.writes).toHaveLength(1);
});

it("keeps exact key and payload when retrying an advertised uncertain response", async () => {
  const f = await fixture({
    put: async (_body, call) =>
      call === 1 ? json({}, 500, true) : json(record(), 200, true),
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Tool setup could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original tool setup" }),
  );
  await screen.findByRole("link", { name: "Open project tools" });
  expect(f.writes).toHaveLength(2);
  expect(f.writes[0].key).toBe(f.writes[1].key);
  expect(f.writes[0].body).toEqual(f.writes[1].body);
});

it.each([403, 409, 410, 422])(
  "does not navigate or retry after HTTP %i",
  async (status) => {
    const f = await fixture({ put: async () => json({}, status) });
    action(f);
    fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
    await screen.findByText(
      status === 403
        ? /Refresh current access before continuing/
        : /The setup was not admitted/,
    );
    expect(
      screen.queryByRole("link", { name: "Open project tools" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Retry original tool setup" }),
    ).not.toBeInTheDocument();
  },
);

it.each([
  "tenant_id",
  "application_project_id",
  "initiating_principal_id",
] as const)(
  "rejects another %s before writing or revealing navigation",
  async (field) => {
    const wrong = { ...record(), [field]: "foreign" };
    const f = await fixture({ get: async () => json(wrong) });
    action(f);
    fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
    await screen.findByText(/Saved tool setup is unavailable/);
    expect(f.writes).toHaveLength(0);
    expect(
      screen.queryByRole("link", { name: "Open project tools" }),
    ).not.toBeInTheDocument();
  },
);

it("does not reveal a late response after current access is cleared", async () => {
  let resolve!: (r: Response) => void;
  const f = await fixture({
    get: () =>
      new Promise((done) => {
        resolve = done;
      }),
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await waitFor(() => expect(resolve).toBeTypeOf("function"));
  act(() => f.client.clearAccess());
  await act(async () => {
    resolve(json(record()));
  });
  expect(f.writes).toHaveLength(0);
  expect(
    screen.queryByRole("link", { name: "Open project tools" }),
  ).not.toBeInTheDocument();
});

it("reloads private context from the API and exposes only existing tools", async () => {
  const f = await fixture({ get: async () => json(record()) });
  const mounted = page(f);
  await screen.findByText("Recoverable helper");
  expect(
    screen.getByRole("heading", { name: "Project tool setup" }),
  ).toHaveFocus();
  expect(
    screen.getByRole("heading", { name: "Upload an extension ZIP" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "Return to agent tools & knowledge" }),
  ).toHaveAttribute("href", agentEditorPath(f.scope, "agent-one"));
  mounted.unmount();
  page(f);
  await screen.findByText("Recoverable helper");
  expect(f.reads.filter((v) => v.endsWith("/tool-setup"))).toHaveLength(2);
  expect(f.writes).toHaveLength(0);
});

it("keeps stale context visible but withholds setup controls", async () => {
  const currentAgent = {
    ...agent(),
    revision: 2,
    candidate_digest: "b".repeat(64),
  };
  const f = await fixture({ currentAgent, get: async () => json(record()) });
  page(f);
  await screen.findByRole("alert");
  expect(screen.getByText(/refers to draft revision 1/)).toBeInTheDocument();
  expect(
    screen.queryByRole("heading", { name: "Upload an extension ZIP" }),
  ).not.toBeInTheDocument();
});

it("admits one writer and keeps its frozen revision private to the active session and agent", async () => {
  const f = await fixture();
  const first = f.client.beginToolSetup(f.session, "agent-one", 3);
  expect(Object.isFrozen(first)).toBe(true);
  expect(Object.keys(first).sort()).toEqual(["expectedRevision", "operation"]);
  expect(f.client.toolSetupAttempt(f.session, "agent-one")).toBe(first);
  expect(() => f.client.beginToolSetup(f.session, "agent-one", 99)).toThrow();
  expect(f.client.toolSetupAttempt(f.session, "agent-two")).toBeNull();
  for (const bad of [-1, 0.5, Number.MAX_SAFE_INTEGER, NaN]) {
    expect(() =>
      f.client.beginToolSetup(f.session, "agent-two", bad),
    ).toThrow();
  }
  expect(() => f.client.beginToolSetup(f.session, "..", 1)).toThrow();
  const next = await f.client.bootstrap("project-one");
  expect(f.client.toolSetupAttempt(f.session, "agent-one")).toBeNull();
  expect(() => f.client.beginToolSetup(f.session, "agent-two", 1)).toThrow();
  expect(f.client.toolSetupAttempt(next, "agent-one")).toBe(first);
  expect(f.client.resolveToolSetup(Symbol())).toBe(false);
  expect(f.client.resolveToolSetup(first.operation)).toBe(true);
  const second = f.client.beginToolSetup(next, "agent-one", 4);
  expect(f.client.resolveToolSetup(first.operation)).toBe(false);
  expect(f.client.toolSetupAttempt(next, "agent-one")).toBe(second);
});

it.each([200, 409, 503])(
  "settles only the old operation after a late %i PUT",
  async (status) => {
    let resolve!: (response: Response) => void;
    const f = await fixture({
      put: () =>
        new Promise((done) => {
          resolve = done;
        }),
    });
    const first = action(f);
    fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
    await waitFor(() => expect(f.writes).toHaveLength(1));
    first.unmount();
    const next = action(f);
    expect(
      screen.getByRole("button", { name: "Check saved tool setup" }),
    ).toBeEnabled();
    await act(async () => {
      resolve(json(record(), status, true));
    });
    expect(
      screen.queryByRole("link", { name: "Open project tools" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Retry original tool setup" }),
    ).toBeNull();
    if (status === 503) {
      expect(
        screen.queryByRole("button", { name: "Save tool setup" }),
      ).toBeNull();
      expect(
        screen.getByRole("button", { name: "Check saved tool setup" }),
      ).toBeEnabled();
    } else {
      expect(
        screen.getByRole("button", { name: "Save tool setup" }),
      ).toBeEnabled();
      expect(f.lockEditor).toHaveBeenLastCalledWith(false);
    }
    next.unmount();
    expect(f.writes).toHaveLength(1);
  },
);

it("does not reacquire a retry window while the editor is hidden", async () => {
  let resolve!: (response: Response) => void;
  const f = await fixture({
    put: () =>
      new Promise((done) => {
        resolve = done;
      }),
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await waitFor(() => expect(f.writes).toHaveLength(1));
  fireEvent(window, new Event("pagehide"));
  await act(async () => {
    resolve(json({}, 503, true));
  });
  await screen.findByText(/Tool setup could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original tool setup" }),
  ).toBeDisabled();
  expect(f.writes).toHaveLength(1);
});

it("does not let a later response reset the original retry deadline", async () => {
  const f = await fixture({
    put: async (_, call) => {
      const response = json({}, 503, true);
      if (call === 1)
        response.headers.set(
          "Idempotency-Key-Expires-At",
          new Date(Date.now() + 30000).toISOString(),
        );
      return response;
    },
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Tool setup could not be confirmed/);
  const retry = screen.getByRole("button", {
    name: "Retry original tool setup",
  });
  fireEvent.click(retry);
  await waitFor(() => expect(f.writes).toHaveLength(2));
  await screen.findByText(/Tool setup could not be confirmed/);
  vi.spyOn(Date, "now").mockReturnValue(Date.now() + 60000);
  await act(async () => {
    fireEvent.click(retry);
  });
  expect(f.writes).toHaveLength(2);
});

it("hides an earlier link while a new status read fails", async () => {
  let calls = 0;
  const f = await fixture({
    get: async () => (++calls === 1 ? json(record()) : json({}, 503)),
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByRole("link", { name: "Open project tools" });
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Saved tool setup is unavailable/);
  expect(screen.queryByRole("link", { name: "Open project tools" })).toBeNull();
  expect(f.writes).toEqual([]);
});

it("keeps draft controls locked on return while the saved context is unresolved", async () => {
  let done = false;
  const f = await fixture({
    get: async () => (done ? json(record()) : json({}, 404)),
    put: async () => json({}, 503, true),
  });
  const first = action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Tool setup could not be confirmed/);
  first.unmount();
  page(f, agentEditorPath(f.scope, "agent-one"));
  const recover = await screen.findByRole("button", {
    name: "Check saved tool setup",
  });
  const edit = screen.getByRole("button", { name: "Back to purpose" });
  await waitFor(() => expect(edit).toBeDisabled());
  expect(recover).toBeEnabled();
  done = true;
  fireEvent.click(recover);
  await screen.findByRole("link", { name: "Open project tools" });
  expect(edit).toBeEnabled();
  expect(f.writes).toHaveLength(1);
});

it.each([404, 409, 503, 202, 200])(
  "keeps an uncertain save across navigation and a non-advancing GET %i",
  async (status) => {
    let reads = 0;
    const prior = record({ ...agent(), candidate_digest: "b".repeat(64) }, 3);
    const f = await fixture({
      get: async () =>
        ++reads === 1
          ? json(prior)
          : reads === 2
            ? json(record(agent(), status === 200 ? 3 : 4), status, true)
            : json(record(agent(), 4)),
      put: async () => json({}, 503, true),
    });
    const first = action(f);
    fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
    await screen.findByText(/Tool setup could not be confirmed/);
    first.unmount();
    const second = action(f);
    expect(
      screen.queryByRole("button", { name: "Save tool setup" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Retry original tool setup" }),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Check saved tool setup" }),
    );
    await waitFor(() =>
      expect(screen.queryByText(/Checking and saving/)).toBeNull(),
    );
    expect(
      screen.queryByRole("link", { name: "Open project tools" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Save tool setup" }),
    ).toBeNull();
    second.unmount();
    action(f);
    fireEvent.click(
      screen.getByRole("button", { name: "Check saved tool setup" }),
    );
    await screen.findByRole("link", { name: "Open project tools" });
    expect(f.writes).toHaveLength(1);
    expect(f.writes[0].body).toEqual(setupWrite(f.agent, 3));
  },
);

it("keeps an ambiguous HTTP timeout through access loss and rechecks only the original scope", async () => {
  const session = view();
  const f = await fixture({ session, put: async () => json({}, 408) });
  const first = action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await waitFor(() => expect(f.writes).toHaveLength(1));
  await waitFor(() =>
    expect(screen.queryByText(/Checking and saving/)).toBeNull(),
  );
  expect(screen.queryByRole("button", { name: "Save tool setup" })).toBeNull();
  first.unmount();
  f.client.clearAccess();
  session.principal_id = "person-two";
  const other = action({
    ...f,
    session: await f.client.bootstrap("project-one"),
  });
  expect(screen.getByRole("button", { name: "Save tool setup" })).toBeEnabled();
  other.unmount();
  session.principal_id = "person-one";
  action({ ...f, session: await f.client.bootstrap("project-one") });
  expect(
    screen.getByRole("button", { name: "Check saved tool setup" }),
  ).toBeEnabled();
  expect(f.writes).toHaveLength(1);
});

it("requires an advancing setup revision before a deep link can expose project tools", async () => {
  let reads = 0;
  const prior = record({ ...agent(), candidate_digest: "b".repeat(64) }, 2);
  const f = await fixture({
    get: async () =>
      ++reads === 1 ? json(prior) : json(record(agent(), reads)),
    put: async () => json({}, 500, true),
  });
  const first = action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Tool setup could not be confirmed/);
  first.unmount();
  const tools = page(f);
  await waitFor(() =>
    expect(screen.queryByText(/Recovering your saved tool setup/)).toBeNull(),
  );
  expect(
    screen.queryByRole("heading", { name: "Upload an extension ZIP" }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Reload saved tool setup" }),
  );
  await screen.findByRole("heading", { name: "Upload an extension ZIP" });
  tools.unmount();
  action(f);
  expect(screen.getByRole("button", { name: "Save tool setup" })).toBeEnabled();
  expect(f.writes).toHaveLength(1);
});

it("reconciles a superseding context without claiming the old draft was saved", async () => {
  const next = record(
    { ...agent(), revision: 2, candidate_digest: "b".repeat(64) },
    1,
  );
  let saved = false;
  const f = await fixture({
    get: async () => (saved ? json(next) : json({}, 404)),
    put: async () => json({}, 503, true),
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Tool setup could not be confirmed/);
  saved = true;
  fireEvent.click(
    screen.getByRole("button", { name: "Check saved tool setup" }),
  );
  await waitFor(() =>
    expect(screen.queryByText(/Checking and saving/)).toBeNull(),
  );
  expect(screen.queryByRole("link", { name: "Open project tools" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Retry original tool setup" }),
  ).toBeNull();
  expect(screen.getByText(/newer setup/)).toBeVisible();
  expect(f.lockEditor).toHaveBeenLastCalledWith(false);
  expect(f.writes).toHaveLength(1);
});

it("does not extend an uncertain retry when a later response shortens the window", async () => {
  const f = await fixture({
    put: async (_, call) => {
      const response = json({}, 503, true);
      if (call === 2)
        response.headers.set(
          "Idempotency-Key-Expires-At",
          "2000-01-01T00:00:00Z",
        );
      return response;
    },
  });
  action(f);
  fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
  await screen.findByText(/Tool setup could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original tool setup" }),
  );
  await waitFor(() => expect(f.writes).toHaveLength(2));
  await waitFor(() =>
    expect(screen.queryByText(/Checking and saving/)).toBeNull(),
  );
  expect(
    screen.getByRole("button", { name: "Retry original tool setup" }),
  ).toBeDisabled();
  expect(f.writes[0].key).toBe(f.writes[1].key);
});

it.each([409, 410, 422, 503])(
  "keeps the previous outcome uncertain after a recovery read returns %i",
  async (status) => {
    let reads = 0;
    const f = await fixture({
      get: async () =>
        ++reads === 1
          ? json({}, 404)
          : reads === 2
            ? json({}, status, true)
            : json(record()),
      put: async () => {
        throw new TypeError("lost response");
      },
    });
    action(f);
    fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
    await screen.findByText(/Tool setup could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Check saved tool setup" }),
    );
    await waitFor(() =>
      expect(screen.queryByText(/Checking and saving/)).toBeNull(),
    );
    expect(
      screen.queryByRole("button", { name: "Save tool setup" }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Retry original tool setup" }),
    ).toBeDisabled();
    expect(f.lockEditor).not.toHaveBeenCalledWith(false);
    fireEvent.click(
      screen.getByRole("button", { name: "Check saved tool setup" }),
    );
    await screen.findByRole("link", { name: "Open project tools" });
    expect(f.writes).toHaveLength(1);
  },
);
it.each([409, 410, 422])(
  "keeps recovery available after an uncertain PUT and rejected retry %i",
  async (status) => {
    let confirmed = false;
    const f = await fixture({
      get: async () => (confirmed ? json(record()) : json({}, 404)),
      put: async (_, call) => json({}, call === 1 ? 500 : status, true),
    });
    action(f);
    fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
    await screen.findByText(/Tool setup could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original tool setup" }),
    );
    await waitFor(() => expect(f.writes).toHaveLength(2));
    await waitFor(() =>
      expect(screen.queryByText(/Checking and saving/)).toBeNull(),
    );
    expect(
      screen.queryByRole("button", { name: "Save tool setup" }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Retry original tool setup" }),
    ).toBeDisabled();
    expect(f.lockEditor).not.toHaveBeenCalledWith(false);
    confirmed = true;
    fireEvent.click(
      screen.getByRole("button", { name: "Check saved tool setup" }),
    );
    await screen.findByRole("link", { name: "Open project tools" });
    expect(f.writes).toHaveLength(2);
    expect(f.writes[1].key).toBe(f.writes[0].key);
  },
);
it.each(["read", "save", "route"])(
  "withholds tools on a nonfinal %s response",
  async (mode) => {
    const f = await fixture({
      get: async () => (mode === "save" ? json({}, 404) : json(record(), 202)),
      put: async () => json(record(), 202, true),
    });
    if (mode === "route") {
      page(f);
      await waitFor(() =>
        expect(
          screen.queryByText(/Recovering your saved tool setup/),
        ).toBeNull(),
      );
      expect(screen.queryByText("Recoverable helper")).toBeNull();
      expect(screen.getByText(/saved tool setup is unavailable/)).toBeVisible();
    } else {
      action(f);
      fireEvent.click(screen.getByRole("button", { name: "Save tool setup" }));
      await waitFor(() =>
        expect(screen.queryByText(/Checking and saving/)).toBeNull(),
      );
      expect(
        screen.queryByRole("link", { name: "Open project tools" }),
      ).toBeNull();
    }
    expect(f.writes).toHaveLength(mode === "save" ? 1 : 0);
  },
);

it.each(["tenant-two", "project-two"])(
  "does not query a mismatched deep link %s",
  async (foreign) => {
    const f = await fixture();
    page(
      f,
      agentEditorPath(f.scope, "agent-one").replace(
        foreign.startsWith("tenant") ? "tenant-one" : "project-one",
        foreign,
      ) + "/tool-setup",
    );
    await screen.findByText(/Select the matching authorized project/);
    expect(f.reads).toEqual([]);
  },
);

it("returns directly to the saved agent's capabilities without changing it", async () => {
  const f = await fixture();
  page(f, agentEditorPath(f.scope, "agent-one"));
  await screen.findByRole("button", { name: "Save tool setup" });
  expect(
    screen.getByRole("heading", {
      name: "Agent tools & knowledge",
    }),
  ).toHaveFocus();
  expect(screen.getByText("Recoverable helper")).toBeInTheDocument();
  expect(
    screen
      .getByRole("list", { name: "Draft authoring steps" })
      .querySelector('[aria-current="step"]'),
  ).toHaveTextContent("Capabilities");
  expect(f.writes).toEqual([]);
});

it("locks editor changes until the setup request is resolved", async () => {
  let resolve!: (r: Response) => void;
  const f = await fixture({
    put: () =>
      new Promise((done) => {
        resolve = done;
      }),
  });
  render(
    <MemoryRouter>
      <AgentDrafts
        client={f.client}
        session={f.session}
        refreshAccess={vi.fn(async () => {})}
        requestedAgentId="agent-one"
      />
    </MemoryRouter>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Save tool setup" }),
  );
  await waitFor(() => expect(resolve).toBeTypeOf("function"));
  expect(
    screen.getByRole("button", { name: "Check saved tool setup" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Back to purpose" }),
  ).toBeDisabled();
  expect(screen.getByRole("button", { name: "Review draft" })).toBeDisabled();
  await act(async () => {
    resolve(json(record(), 200, true));
  });
  await screen.findByRole("link", { name: "Open project tools" });
});

it("rejects unsafe identity, integer and installed-version claims at the consumer", async () => {
  const f = await fixture();
  expect(() => agentEditorPath(f.scope, "..")).toThrow();
  expect(() => setupWrite(f.agent, 2 ** 53)).toThrow();
  const bad = structuredClone(record());
  bad.context.installation = {
    installation_id: "claimed",
    revision: 1,
    package_digest: "b".repeat(64),
  };
  expect(() => setupRecord(bad, f.scope, "agent-one")).toThrow();
});

it.each(["", "/tool-setup"])(
  "preserves only the exact authorized return path %s",
  async (suffix) => {
    const f = await fixture();
    const path = agentEditorPath(f.scope, "agent-one") + suffix;
    expect(toolSetupSelectionPath(path, f.session, f.scope.project)).toBe(path);
    expect(toolSetupSelectionPath(path, f.session, "foreign")).toBeNull();
    expect(
      toolSetupSelectionPath(
        path.replace("tenant-one", "foreign"),
        f.session,
        f.scope.project,
      ),
    ).toBeNull();
    expect(
      toolSetupSelectionPath(path + "/extra", f.session, f.scope.project),
    ).toBeNull();
    expect(
      toolSetupSelectionPath(
        path.replaceAll("agent-one", "%2e%2e"),
        f.session,
        f.scope.project,
      ),
    ).toBeNull();
  },
);

it("recovers a context with read access without exposing setup controls", async () => {
  const session = view();
  session.project_permissions.permissions = [
    "project.view",
    "project.agents.read",
  ];
  const f = await fixture({ session, get: async () => json(record()) });
  page(f);
  await screen.findByText(/Your current access allows recovery only/);
  expect(
    screen.queryByRole("heading", { name: "Upload an extension ZIP" }),
  ).not.toBeInTheDocument();
  expect(f.writes).toEqual([]);
});

it("clears recovered context and tool controls when access is lost", async () => {
  const f = await fixture({ get: async () => json(record()) });
  page(f);
  await screen.findByText("Recoverable helper");
  act(() => f.client.clearAccess());
  expect(screen.queryByText("Recoverable helper")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("heading", { name: "Upload an extension ZIP" }),
  ).not.toBeInTheDocument();
});

it("ignores a late context page response after access is lost", async () => {
  let resolve!: (r: Response) => void;
  const f = await fixture({
    get: () =>
      new Promise((done) => {
        resolve = done;
      }),
  });
  page(f);
  await waitFor(() => expect(resolve).toBeTypeOf("function"));
  act(() => f.client.clearAccess());
  await act(async () => {
    resolve(json(record()));
  });
  expect(screen.queryByText("Recoverable helper")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("heading", { name: "Upload an extension ZIP" }),
  ).not.toBeInTheDocument();
});
