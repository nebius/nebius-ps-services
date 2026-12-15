import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import { useState } from "react";
import {
  createMemoryRouter,
  MemoryRouter,
  Outlet,
  Route,
  Routes,
} from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { TenantMembership } from "./TenantMembership";
import type { SessionView } from "./lib/contracts";
import { createSessionClient } from "./lib/session";
import type {
  AccessGroup,
  AccessRole,
  AccessAssignment,
} from "./lib/project-access";
import type { TenantProject } from "./lib/tenant-membership";

const base = "/v1/tenants/tenant/access",
  route = "/t/tenant/settings/members",
  expiry = "2099-01-01T00:00:00Z";
const group: AccessGroup = {
  tenant_id: "tenant",
  group_id: "group",
  name: "Tenant reviewers",
  revision: 3,
  owner_scope: { kind: "tenant", application_project_id: null },
};
const member = {
  tenant_id: "tenant",
  group_id: "group",
  user_id: "member",
  display_name: "Current member",
  revision: 7,
};
const tenantRole: AccessRole = {
  tenant_id: null,
  role_id: "tenant-administrator",
  name: "Tenant Administrator",
  kind: "builtin",
  scope: "tenant",
  permissions: [
    "tenant.access.manage",
    "tenant.federation.manage",
    "tenant.audit.read",
    "tenant.projects.create",
    "tenant.projects.manage",
    "tenant.tools.manage",
  ],
  revision: 0,
};
const projectRole: AccessRole = {
  tenant_id: null,
  role_id: "approver",
  name: "Approver",
  kind: "builtin",
  scope: "project",
  permissions: ["approval.decide", "project.view"],
  revision: 0,
};
const namedProject: TenantProject = {
  tenant_id: "tenant",
  application_project_id: "named-project",
  display_name: "Named project",
  status: "suspended",
  revision: 1,
  authorization_revision: 1,
  creation_receipt_id: "receipt",
  execution_binding_id: null,
  blocking_codes: [],
};
const roleAssignment: AccessAssignment = {
  tenant_id: "tenant",
  assignment_id: "assignment",
  group_id: "group",
  role_id: "tenant-administrator",
  scope: { kind: "tenant", application_project_id: null },
  revision: 1,
};
function view(): SessionView {
  return {
    principal_display_name: "Administrator",
    tenant_display_name: "Tenant",
    tenant_slug: "example-tenant",
    csrf_token: "test-csrf",
    expires_at: expiry,
    principal_id: "person",
    tenant_id: "tenant",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2026-12-01T00:00:00Z",
    reauthentication_due_at: expiry,
    access_state: "active",
    identity_provider_id: "issuer",
    governance_permissions: ["tenant.access.manage"],
    project_permissions: null,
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
function json(value: unknown, status = 200, location?: string, retry = false) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(location ? { Location: location } : {}),
      ...(retry ? { "Idempotency-Key-Expires-At": expiry } : {}),
    },
  });
}
type Write = {
  path: string;
  body: Record<string, unknown>;
  key: string | null;
  headers: Headers;
};
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
async function setup(
  options: {
    identity?: SessionView;
    path?: string;
    refreshFails?: boolean;
    read?: (
      path: string,
      signal?: AbortSignal | null,
    ) => Response | Promise<Response> | undefined;
    post?: (write: Write, count: number) => Response | Promise<Response>;
  } = {},
) {
  let identity = options.identity ?? view();
  const writes: Write[] = [],
    reads: string[] = [],
    sessions: string[] = [];
  const cache = new QueryClient();
  caches.push(cache);
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (path.startsWith("/v1/session")) {
        sessions.push(path);
        const project = new URL(
          path,
          "https://fixture.invalid",
        ).searchParams.get("application_project_id");
        return json({
          ...identity,
          project_permissions: project
            ? {
                application_project_id: project,
                authorization_revision: 1,
                permissions: identity.project_permissions?.permissions ?? [],
              }
            : null,
        });
      }
      if (path === "/auth/logout") return new Response(null, { status: 204 });
      if (init?.method === "POST") {
        const headers = new Headers(init.headers),
          write = {
            path,
            body: JSON.parse(String(init.body)) as Record<string, unknown>,
            key: headers.get("Idempotency-Key"),
            headers,
          };
        writes.push(write);
        if (options.post) return options.post(write, writes.length);
        identity = {
          ...identity,
          authorization_revision: identity.authorization_revision + 1,
        };
        return json(
          {
            resource_id: "group",
            revision: write.body.member
              ? 3
              : Number(write.body.expected_revision) + 1,
            authorization_revision: 2,
          },
          200,
          path,
          true,
        );
      }
      reads.push(path);
      const custom = options.read?.(path, init?.signal);
      if (custom !== undefined) return custom;
      const url = new URL(path, "https://fixture.invalid");
      if (url.pathname.endsWith("/roles"))
        return json({ items: [tenantRole, projectRole], next_cursor: null });
      if (url.pathname.endsWith("/role-assignments"))
        return json({ items: [roleAssignment], next_cursor: null });
      if (url.pathname.endsWith("/projects"))
        return json({
          items: identity.governance_permissions.includes(
            "tenant.projects.manage",
          )
            ? [namedProject]
            : [],
          next_cursor: null,
        });
      if (url.pathname.endsWith("/members"))
        return json({
          items: [{ ...member, group_id: url.pathname.split("/").at(-2) }],
          next_cursor: null,
        });
      if (url.pathname.endsWith("/member-candidates"))
        return json({
          items: [{ user_id: "eligible", display_name: "Eligible person" }],
        });
      return json({ items: [group], next_cursor: null });
    },
  );
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  const initial = await client.bootstrap(
    identity.project_permissions?.application_project_id ?? null,
  );
  let update: (session: SessionView) => void = () => undefined;
  const refreshTenantAccess = vi.fn(async () => {
    if (options.refreshFails) {
      await client.bootstrap(null);
      throw new Error("refresh failed");
    }
    update(await client.bootstrap(null));
  });
  function Harness() {
    const [session, setSession] = useState(initial);
    update = setSession;
    return (
      <Outlet
        context={{
          session,
          selected: session.project_permissions?.application_project_id ?? "",
          projects: [],
          client,
          refreshAccess: vi.fn(),
          refreshTenantAccess,
        }}
      />
    );
  }
  function mount() {
    return render(
      <MemoryRouter initialEntries={[options.path ?? route]}>
        <Routes>
          <Route element={<Harness />}>
            <Route
              path="/t/:tenantId/settings/members"
              element={<TenantMembership />}
            />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
  }
  return {
    client,
    writes,
    reads,
    sessions,
    refreshTenantAccess,
    fetcher,
    rendered: mount(),
    mount,
    setIdentity(value: SessionView) {
      identity = value;
    },
    async publish(value: SessionView) {
      identity = value;
      update(
        await client.bootstrap(
          value.project_permissions?.application_project_id ?? null,
        ),
      );
    },
  };
}
async function select() {
  fireEvent.click(
    await screen.findByRole("button", { name: "Tenant reviewers" }),
  );
  await screen.findByRole("button", {
    name: "Review removal of Current member",
  });
}
async function reviewAdd() {
  await select();
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "Eligible" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Search eligible people" }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Eligible person" }),
  );
}
async function add() {
  await reviewAdd();
  fireEvent.click(screen.getByRole("button", { name: "Add member" }));
}

it("uses tenant authority without any selected project, named candidates, exact add0 and re-add revision3", async () => {
  const state = await setup();
  await add();
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes).toHaveLength(1);
  const write = state.writes[0]!;
  expect(write.path).toBe(base + "/groups/group/members");
  expect(write.body).toEqual({
    user_id: "eligible",
    member: true,
    expected_revision: 0,
  });
  expect(write.headers.get("X-CSRF-Token")).toBe("test-csrf");
  expect(write.key).toBeTruthy();
  expect(
    state.sessions.every((path) => !path.includes("application_project_id")),
  ).toBe(true);
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
  expect(state.reads.every((path) => !path.includes("/projects/"))).toBe(true);
});
it("removes the selected immutable membership revision and refreshes authority", async () => {
  const state = await setup();
  await select();
  fireEvent.click(
    screen.getByRole("button", { name: "Review removal of Current member" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Remove member" }));
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes[0]!.body).toEqual({
    user_id: "member",
    member: false,
    expected_revision: 7,
  });
});
it.each(["project-only", "pending", "foreign-route"])(
  "makes no tenant requests for %s",
  async (kind) => {
    const identity = view();
    if (kind === "project-only") {
      identity.governance_permissions = [];
      identity.project_permissions = {
        application_project_id: "project",
        authorization_revision: 1,
        permissions: ["project.access.manage"],
      };
    }
    if (kind === "pending") identity.access_state = "awaiting_assignment";
    const state = await setup({
      identity,
      path: kind === "foreign-route" ? "/t/foreign/settings/members" : route,
    });
    expect(
      screen.getByText(/unavailable for your current tenant access/),
    ).toBeInTheDocument();
    expect(state.reads).toEqual([]);
    expect(state.writes).toEqual([]);
  },
);
it.each([
  { ...group, tenant_id: "foreign" },
  {
    ...group,
    owner_scope: { kind: "project", application_project_id: "project" },
  },
  {
    ...group,
    owner_scope: { kind: "tenant", application_project_id: "project" },
  },
])("rejects foreign or malformed tenant group ownership", async (wrong) => {
  const state = await setup({
    read: (path) =>
      path.includes("/groups?")
        ? json({ items: [wrong], next_cursor: null })
        : undefined,
  });
  await screen.findByText(/Tenant groups are unavailable/);
  expect(
    screen.queryByRole("button", { name: group.name }),
  ).not.toBeInTheDocument();
  expect(state.writes).toEqual([]);
});
it("forward-pages groups and members with bounded limits, and displays duplicate names with IDs", async () => {
  const state = await setup({
    read: (path) => {
      const url = new URL(path, "https://fixture.invalid");
      if (url.pathname.endsWith("/groups"))
        return json({
          items: [
            {
              ...group,
              group_id: url.searchParams.has("cursor") ? "second" : "group",
            },
          ],
          next_cursor: url.searchParams.has("cursor") ? null : "group-next",
        });
      if (url.pathname.endsWith("/members"))
        return json({
          items: [
            {
              ...member,
              group_id: "second",
              user_id: url.searchParams.has("cursor")
                ? "second-person"
                : "member",
            },
          ],
          next_cursor: url.searchParams.has("cursor") ? null : "member-next",
        });
      if (url.pathname.endsWith("/member-candidates"))
        return json({
          items: [
            { user_id: "one", display_name: "Same name" },
            { user_id: "two", display_name: "Same name" },
          ],
        });
    },
  });
  await screen.findByRole("button", { name: group.name });
  fireEvent.click(screen.getByRole("button", { name: "Next groups" }));
  await waitFor(() =>
    expect(screen.getByText("Group identifier: second")).toBeInTheDocument(),
  );
  await select();
  fireEvent.click(screen.getByRole("button", { name: "Next members" }));
  await screen.findByText("Person identifier: second-person");
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "Same%_" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Search eligible people" }),
  );
  await waitFor(() =>
    expect(screen.getAllByRole("button", { name: "Same name" })).toHaveLength(
      2,
    ),
  );
  expect(screen.getByText("Person identifier: one")).toBeInTheDocument();
  expect(screen.getByText("Person identifier: two")).toBeInTheDocument();
  expect(state.reads).toContain(base + "/groups?limit=50&cursor=group-next");
  expect(state.reads).toContain(
    base + "/groups/second/members?limit=50&cursor=member-next",
  );
  expect(state.reads).toContain(
    base + "/member-candidates?query=Same%25_&limit=20",
  );
});
it.each(["ab", "😀".repeat(121)])(
  "rejects search outside Unicode bounds without a request",
  async (value) => {
    const state = await setup();
    await select();
    fireEvent.change(screen.getByLabelText("Member name search"), {
      target: { value },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Search eligible people" }),
    );
    expect(screen.getByText(/Enter a literal name search/)).toBeInTheDocument();
    expect(state.reads.some((path) => path.includes("member-candidates"))).toBe(
      false,
    );
  },
);
it("aborts superseded search and cannot install its late response", async () => {
  let release!: (response: Response) => void,
    signal: AbortSignal | null | undefined;
  await setup({
    read: (path, abort) => {
      if (path.includes("member-candidates")) {
        signal = abort;
        return new Promise((resolve) => {
          release = resolve;
        });
      }
    },
  });
  await select();
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "First" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Search eligible people" }),
  );
  await waitFor(() => expect(release).toBeTypeOf("function"));
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "Second" },
  });
  expect(signal?.aborted).toBe(true);
  await act(async () =>
    release(
      json({ items: [{ user_id: "late", display_name: "Late person" }] }),
    ),
  );
  expect(screen.queryByText("Late person")).not.toBeInTheDocument();
});
it("retries only original body/key inside an observed server window and accepts a historical receipt", async () => {
  const state = await setup({
    post: (write, count) =>
      count === 1
        ? json({}, 503, undefined, true)
        : json(
            { resource_id: "group", revision: 5, authorization_revision: 2 },
            200,
            write.path,
            true,
          ),
  });
  await add();
  const retry = await screen.findByRole("button", {
    name: "Retry exact tenant command",
  });
  await waitFor(() => expect(retry).toBeEnabled());
  fireEvent.click(retry);
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes).toHaveLength(2);
  expect(state.writes[1]!.body).toEqual(state.writes[0]!.body);
  expect(state.writes[1]!.key).toBe(state.writes[0]!.key);
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});
it.each([409, 403])(
  "does not clear an unknown original command after retry %s",
  async (status) => {
    const state = await setup({
      post: (_, count) => json({}, count === 1 ? 503 : status, undefined, true),
    });
    await add();
    const retry = await screen.findByRole("button", {
      name: "Retry exact tenant command",
    });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    await waitFor(() => expect(state.writes).toHaveLength(2));
    await act(async () => state.refreshTenantAccess());
    await screen.findByRole("button", { name: group.name });
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
    await select();
    expect(
      screen.getByRole("button", { name: "Review removal of Current member" }),
    ).toBeDisabled();
    expect(state.writes).toHaveLength(2);
  },
);
it("preserves unknown across remount and project changes, without retaining retry intent", async () => {
  const state = await setup({
    post: () => {
      throw new TypeError("lost");
    },
  });
  await add();
  await screen.findByText(/The command outcome is unconfirmed/);
  expect(
    screen.getByRole("button", { name: "Retry exact tenant command" }),
  ).toBeDisabled();
  state.rendered.unmount();
  await state.client.bootstrap("unrelated-project");
  state.mount();
  await screen.findByRole("button", { name: group.name });
  expect(screen.getByText(/An earlier tenant command/)).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Retry exact tenant command" }),
  ).not.toBeInTheDocument();
  expect(state.client.hasUnconfirmedCreate("tenant-model")).toBe(false);
  expect(state.writes).toHaveLength(1);
});
it.each(["pagehide", "visibilitychange"])(
  "invalidates retry authority on %s",
  async (event) => {
    const state = await setup({ post: () => json({}, 503, undefined, true) });
    await add();
    const retry = await screen.findByRole("button", {
      name: "Retry exact tenant command",
    });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent(event === "pagehide" ? window : document, new Event(event));
    expect(retry).toBeDisabled();
    fireEvent.click(retry);
    expect(state.writes).toHaveLength(1);
  },
);
it("keeps confirmed receipt distinct from a failed tenant authority refresh", async () => {
  const state = await setup({ refreshFails: true });
  await add();
  await screen.findByText(
    /Command confirmed, but current tenant access could not be refreshed/,
  );
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
  expect(
    screen.queryByRole("button", { name: "Retry exact tenant command" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Member name search")).not.toBeInTheDocument();
  expect(state.writes).toHaveLength(1);
});
it.each(["foreign-location", "wrong-group", "unsafe-revision"])(
  "leaves invalid %s success uncertain",
  async (kind) => {
    const state = await setup({
      post: (write) =>
        json(
          {
            resource_id: kind === "wrong-group" ? "foreign" : "group",
            revision:
              kind === "unsafe-revision" ? Number.MAX_SAFE_INTEGER + 1 : 3,
            authorization_revision: 2,
          },
          200,
          kind === "foreign-location"
            ? "/v1/tenants/foreign/access/groups/group/members"
            : write.path,
          true,
        ),
    });
    await add();
    await screen.findByText(/The command outcome is unconfirmed/);
    expect(state.refreshTenantAccess).not.toHaveBeenCalled();
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  },
);
it("fences late mutation after permission loss and clears protected view", async () => {
  let release!: (response: Response) => void;
  const state = await setup({
    post: () =>
      new Promise((resolve) => {
        release = resolve;
      }),
  });
  await add();
  await waitFor(() => expect(release).toBeTypeOf("function"));
  await act(async () =>
    state.publish({ ...view(), governance_permissions: [] }),
  );
  expect(screen.queryByLabelText("Member name search")).not.toBeInTheDocument();
  await act(async () =>
    release(
      json(
        { resource_id: "group", revision: 3, authorization_revision: 2 },
        200,
        base + "/groups/group/members",
        true,
      ),
    ),
  );
  expect(state.refreshTenantAccess).not.toHaveBeenCalled();
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  await act(async () => state.client.logout());
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});
it("scopes tenant-access markers across project changes, distinct kinds, principals, and tenants", async () => {
  const state = await setup();
  const resolve = state.client.beginCreate("tenant-access");
  expect(state.client.hasUnconfirmedCreate("tenant-model")).toBe(false);
  await act(async () =>
    state.publish({
      ...view(),
      project_permissions: {
        application_project_id: "one",
        authorization_revision: 2,
        permissions: ["project.access.manage"],
      },
    }),
  );
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  expect(() => state.client.beginCreate("tenant-access")).toThrow();
  await act(async () => state.publish({ ...view(), principal_id: "other" }));
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
  await act(async () => state.publish({ ...view(), tenant_id: "other" }));
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
  await act(async () => state.publish(view()));
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  act(resolve);
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});

it.each([false, true])(
  "Foundation refresh uses bootstrap(null), clears selected project and propagates failure=%s",
  async (fails) => {
    const { routes } = await import("./router");
    let changed = false;
    const sessions: string[] = [],
      writes: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input),
          url = new URL(path, "https://fixture.invalid");
        if (path.startsWith("/v1/session")) {
          sessions.push(path);
          if (changed && fails) return json({}, 503);
          const session = view();
          if (url.searchParams.has("application_project_id"))
            session.project_permissions = {
              application_project_id: "project",
              authorization_revision: 1,
              permissions: ["project.view"],
            };
          return json({ ...session, authorization_revision: changed ? 2 : 1 });
        }
        if (init?.method === "POST") {
          writes.push(path);
          changed = true;
          return json(
            { resource_id: "group", revision: 3, authorization_revision: 2 },
            200,
            path,
          );
        }
        if (path.endsWith("/projects"))
          return json({
            items: [
              {
                application_project_id: "project",
                display_name: "Selected project",
                status: "provisioning",
                tenant_id: "tenant",
                revision: 1,
                authorization_revision: 1,
                creation_receipt_id: "receipt",
                execution_binding_id: null,
                blocking_codes: [],
              },
            ],
            next_cursor: null,
          });
        if (path.includes("member-candidates"))
          return json({
            items: [{ user_id: "eligible", display_name: "Eligible person" }],
          });
        if (url.pathname.endsWith("/members"))
          return json({ items: [member], next_cursor: null });
        if (url.pathname.endsWith("/groups"))
          return json({ items: [group], next_cursor: null });
        return json({ items: [], next_cursor: null });
      }),
    );
    const cache = new QueryClient();
    caches.push(cache);
    const router = createMemoryRouter(routes, { initialEntries: [route] });
    render(
      <QueryClientProvider client={cache}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    await screen.findByRole("option", { name: "Selected project" });
    fireEvent.change(screen.getByLabelText("Project"), {
      target: { value: "project" },
    });
    await waitFor(() =>
      expect(
        sessions.some((path) =>
          path.includes("application_project_id=project"),
        ),
      ).toBe(true),
    );
    await act(async () => {
      await router.navigate(route);
    });
    await add();
    if (fails) await screen.findByText(/Current tenant access is unavailable/);
    else await waitFor(() => expect(sessions).toHaveLength(3));
    expect(writes).toHaveLength(1);
    expect(sessions.at(-1)).toBe("/v1/session");
    if (fails) {
      expect(screen.queryByLabelText("Project")).not.toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Reload current access" }),
      ).toBeVisible();
      expect(
        screen.queryByLabelText("Member name search"),
      ).not.toBeInTheDocument();
    } else {
      expect(screen.getByLabelText("Project")).toHaveValue("");
      expect(
        screen.getByRole("link", { name: "Settings · Tenant members" }),
      ).toHaveAttribute("href", route);
    }
  },
);

it.each([400, 401, 403, 404, 413, 422])(
  "settles a first definite no-effect rejection %s after refresh",
  async (status) => {
    const state = await setup({ post: () => json({}, status) });
    await add();
    await waitFor(() => expect(state.writes).toHaveLength(1));
    await act(async () => state.refreshTenantAccess());
    await screen.findByRole("button", { name: group.name });
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
    expect(state.writes).toHaveLength(1);
  },
);
it("cancels an old member page when another named group is selected", async () => {
  let release!: (response: Response) => void,
    signal: AbortSignal | null | undefined;
  await setup({
    read: (path, abort) => {
      if (path.includes("/groups?"))
        return json({
          items: [
            group,
            { ...group, group_id: "second", name: "Other tenant group" },
          ],
          next_cursor: null,
        });
      if (path.includes("/groups/group/members")) {
        signal = abort;
        return new Promise((resolve) => {
          release = resolve;
        });
      }
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: group.name }));
  await waitFor(() => expect(release).toBeTypeOf("function"));
  fireEvent.click(screen.getByRole("button", { name: "Other tenant group" }));
  await screen.findByRole("button", {
    name: "Review removal of Current member",
  });
  expect(signal?.aborted).toBe(true);
  await act(async () =>
    release(
      json({
        items: [{ ...member, display_name: "Late old group member" }],
        next_cursor: null,
      }),
    ),
  );
  expect(screen.queryByText("Late old group member")).not.toBeInTheDocument();
  expect(
    screen.getByRole("heading", { name: "Members of Other tenant group" }),
  ).toBeInTheDocument();
});
it("accepts three supplementary Unicode characters as a literal candidate query", async () => {
  const state = await setup();
  await select();
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "😀😀😀" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Search eligible people" }),
  );
  await screen.findByRole("button", { name: "Eligible person" });
  const path = state.reads.find((path) => path.includes("member-candidates"))!;
  expect(
    new URL(path, "https://fixture.invalid").searchParams.get("query"),
  ).toBe("😀😀😀");
});

async function reviewCreate(name = "  New tenant team 😀  ") {
  await screen.findByRole("button", { name: group.name });
  fireEvent.change(screen.getByLabelText("New tenant group name"), {
    target: { value: name },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review new group" }));
  await screen.findByRole("region", { name: "Create group review" });
}
async function reviewRename(name = "  Renamed tenant team 😀  ") {
  await select();
  fireEvent.change(screen.getByLabelText("New name for selected group"), {
    target: { value: name },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review rename" }));
  await screen.findByRole("region", { name: "Rename group review" });
}
it("creates a reviewed literal tenant group with no project and refreshes current authority", async () => {
  const name = "  New tenant team 😀  ";
  const state = await setup({
    post: (write) =>
      json(
        { ...group, group_id: "created", name: write.body.name, revision: 1 },
        200,
        base + "/groups/created",
        true,
      ),
  });
  await reviewCreate(name);
  expect(state.writes).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Create group" }));
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes[0]!.path).toBe(base + "/groups");
  expect(state.writes[0]!.body).toEqual({ name });
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});
it("renames only the reviewed named group at its selected revision", async () => {
  const name = "  Renamed tenant team 😀  ";
  const state = await setup({
    post: (write) =>
      json(
        { ...group, name: write.body.name, revision: 4 },
        200,
        write.path,
        true,
      ),
  });
  await reviewRename(name);
  expect(state.writes).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Rename group" }));
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes[0]!.path).toBe(base + "/groups/group");
  expect(state.writes[0]!.body).toEqual({ name, expected_revision: 3 });
});

it.each(["create", "rename"] as const)(
  "retries original %s then reads the newer current catalog instead of installing its historical reply",
  async (action) => {
    let current = { ...group };
    const name = "Original reviewed name";
    const state = await setup({
      read: (path) =>
        path.includes("/groups?")
          ? json({ items: [current], next_cursor: null })
          : undefined,
      post: (write, count) => {
        current = {
          ...group,
          name: "Newer name from another writer",
          revision: action === "create" ? 2 : 5,
        };
        return count === 1
          ? json({}, 503, undefined, true)
          : json(
              {
                ...group,
                name: write.body.name,
                revision: action === "create" ? 1 : 4,
              },
              200,
              base + "/groups/group",
              true,
            );
      },
    });
    if (action === "create") await reviewCreate(name);
    else await reviewRename(name);
    fireEvent.click(
      screen.getByRole("button", {
        name: action === "create" ? "Create group" : "Rename group",
      }),
    );
    const retry = await screen.findByRole("button", {
      name: "Retry exact tenant command",
    });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    await screen.findByRole("button", {
      name: "Newer name from another writer",
    });
    expect(state.writes).toHaveLength(2);
    expect(state.writes[1]!.body).toEqual(state.writes[0]!.body);
    expect(state.writes[1]!.key).toBe(state.writes[0]!.key);
    expect(
      screen.queryByLabelText("New name for selected group"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Create group review" }),
    ).not.toBeInTheDocument();
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
  },
);
it.each(["create", "rename", "add", "remove"] as const)(
  "unknown %s blocks all four actions across reads and remount",
  async (action) => {
    const state = await setup({
      post: () => {
        throw new TypeError("response lost");
      },
    });
    if (action === "create") {
      await reviewCreate();
      fireEvent.click(screen.getByRole("button", { name: "Create group" }));
    } else if (action === "rename") {
      await reviewRename();
      fireEvent.click(screen.getByRole("button", { name: "Rename group" }));
    } else if (action === "add") await add();
    else {
      await select();
      fireEvent.click(
        screen.getByRole("button", {
          name: "Review removal of Current member",
        }),
      );
      fireEvent.click(screen.getByRole("button", { name: "Remove member" }));
    }
    await screen.findByText(/The command outcome is unconfirmed/);
    expect(
      screen.getByRole("button", { name: "Review new group" }),
    ).toBeDisabled();
    state.rendered.unmount();
    state.mount();
    await select();
    expect(
      screen.getByRole("button", { name: "Review new group" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review rename" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review removal of Current member" }),
    ).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Member name search"), {
      target: { value: "Eligible" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Search eligible people" }),
    );
    expect(
      await screen.findByRole("button", { name: "Eligible person" }),
    ).toBeDisabled();
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
    expect(state.writes).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: "Retry exact tenant command" }),
    ).not.toBeInTheDocument();
  },
);
it.each(["", "x".repeat(513), "bad\0name", "\ud800"])(
  "rejects an invalid reviewed name without mutation",
  async (name) => {
    const state = await setup();
    await screen.findByRole("button", { name: group.name });
    fireEvent.change(screen.getByLabelText("New tenant group name"), {
      target: { value: name },
    });
    fireEvent.click(screen.getByRole("button", { name: "Review new group" }));
    expect(
      screen.getByText(/Enter a literal name of 1 through 512/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Create group" }),
    ).not.toBeInTheDocument();
    expect(state.writes).toHaveLength(0);
  },
);
it("clears reviewed group drafts when selection or current authority changes", async () => {
  const state = await setup();
  await reviewCreate();
  fireEvent.click(screen.getByRole("button", { name: group.name }));
  await screen.findByRole("button", {
    name: "Review removal of Current member",
  });
  expect(screen.getByLabelText("New tenant group name")).toHaveValue("");
  expect(
    screen.queryByRole("region", { name: "Create group review" }),
  ).not.toBeInTheDocument();
  await reviewRename();
  await act(async () =>
    state.publish({ ...view(), governance_permissions: [] }),
  );
  expect(
    screen.queryByLabelText("New name for selected group"),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("region", { name: "Rename group review" }),
  ).not.toBeInTheDocument();
  expect(state.writes).toHaveLength(0);
});
it.each(["create", "rename"] as const)(
  "pauses after confirmed %s when current authority refresh fails",
  async (action) => {
    const state = await setup({
      refreshFails: true,
      post: (write) =>
        json(
          {
            ...group,
            name: write.body.name,
            revision: action === "create" ? 1 : 4,
          },
          200,
          base + "/groups/group",
          true,
        ),
    });
    if (action === "create") await reviewCreate();
    else await reviewRename();
    fireEvent.click(
      screen.getByRole("button", {
        name: action === "create" ? "Create group" : "Rename group",
      }),
    );
    await screen.findByText(
      /Command confirmed, but current tenant access could not be refreshed/,
    );
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
    expect(
      screen.queryByRole("button", { name: "Retry exact tenant command" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("New tenant group name"),
    ).not.toBeInTheDocument();
    expect(state.writes).toHaveLength(1);
  },
);
it.each(["create", "rename"] as const)(
  "rejects late %s success after permission loss without clearing original uncertainty",
  async (action) => {
    let release!: (response: Response) => void;
    const state = await setup({
      post: () =>
        new Promise((resolve) => {
          release = resolve;
        }),
    });
    if (action === "create") await reviewCreate();
    else await reviewRename();
    fireEvent.click(
      screen.getByRole("button", {
        name: action === "create" ? "Create group" : "Rename group",
      }),
    );
    await waitFor(() => expect(release).toBeTypeOf("function"));
    await act(async () =>
      state.publish({ ...view(), governance_permissions: [] }),
    );
    await act(async () =>
      release(
        json(
          {
            ...group,
            name: state.writes[0]!.body.name,
            revision: action === "create" ? 1 : 4,
          },
          200,
          base + "/groups/group",
          true,
        ),
      ),
    );
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
    expect(state.refreshTenantAccess).not.toHaveBeenCalled();
    expect(
      screen.queryByLabelText("New tenant group name"),
    ).not.toBeInTheDocument();
  },
);

async function loadRoles() {
  fireEvent.click(screen.getByRole("button", { name: "Load roles" }));
  await screen.findByRole("button", { name: "Use role Tenant Administrator" });
}
async function reviewTenantGrant() {
  await select();
  await loadRoles();
  fireEvent.click(
    screen.getByRole("button", { name: "Use role Tenant Administrator" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Review role grant" }));
  await screen.findByRole("button", { name: "Grant role" });
}
async function loadAssignments() {
  fireEvent.click(
    screen.getByRole("button", { name: "Load role assignments" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Load role assignments" }),
    ).toBeEnabled(),
  );
}
it("grants a tenant role with explicit null project using the existing authority and transport", async () => {
  const state = await setup({
    post: (write) =>
      json(
        { ...roleAssignment, ...write.body },
        200,
        base + "/role-assignments/assignment",
        true,
      ),
  });
  await reviewTenantGrant();
  expect(
    screen.getByText("Tenant scope; no project target."),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes[0]!.path).toBe(base + "/role-assignments");
  expect(state.writes[0]!.body).toEqual({
    group_id: "group",
    role_id: "tenant-administrator",
    scope: { kind: "tenant", application_project_id: null },
  });
  expect(state.writes[0]!.headers.get("X-CSRF-Token")).toBe("test-csrf");
  expect(
    state.reads.some((path) => path.startsWith("/v1/tenants/tenant/projects")),
  ).toBe(false);
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});
it("selects a named project through the existing catalog without switching the content project", async () => {
  const identity = {
    ...view(),
    governance_permissions: [
      "tenant.access.manage",
      "tenant.projects.manage",
    ] as SessionView["governance_permissions"],
    project_permissions: {
      application_project_id: "content-project",
      authorization_revision: 1,
      permissions: [],
    },
  };
  const state = await setup({
    identity,
    post: (write) =>
      json(
        { ...roleAssignment, ...write.body },
        200,
        base + "/role-assignments/assignment",
        true,
      ),
  });
  await select();
  await loadRoles();
  fireEvent.click(screen.getByRole("button", { name: "Use role Approver" }));
  expect(
    screen.getByRole("button", { name: "Review role grant" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Load project choices" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Target project Named project" }),
  );
  expect(state.sessions).toHaveLength(1);
  expect(state.sessions[0]).toContain("application_project_id=content-project");
  expect(state.reads).toContain("/v1/tenants/tenant/projects?limit=50");
  expect(state.refreshTenantAccess).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Review role grant" }));
  expect(screen.getByText("Project scope: Named project")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes[0]!.body.scope).toEqual({
    kind: "project",
    application_project_id: "named-project",
  });
});
it("does not invent project discovery for tenant access alone and leaves tenant grants available", async () => {
  const state = await setup();
  await select();
  await loadRoles();
  fireEvent.click(screen.getByRole("button", { name: "Use role Approver" }));
  fireEvent.click(screen.getByRole("button", { name: "Load project choices" }));
  await screen.findByText(/No named projects are available/);
  expect(
    screen.getByRole("button", { name: "Review role grant" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("textbox", { name: /project/i }),
  ).not.toBeInTheDocument();
  expect(state.sessions).toHaveLength(1);
  fireEvent.click(
    screen.getByRole("button", { name: "Use role Tenant Administrator" }),
  );
  expect(
    screen.getByRole("button", { name: "Review role grant" }),
  ).toBeEnabled();
  expect(state.writes).toHaveLength(0);
});
it("keeps a project revocation disabled until its named target is resolved by current authorized discovery", async () => {
  const item = {
    ...roleAssignment,
    role_id: "approver",
    scope: { kind: "project", application_project_id: "named-project" },
  };
  let available = false;
  await setup({
    read: (path) =>
      path.startsWith(base + "/role-assignments")
        ? json({ items: [item], next_cursor: null })
        : path.startsWith("/v1/tenants/tenant/projects")
          ? available
            ? json({ items: [namedProject], next_cursor: null })
            : json({}, 503)
          : undefined,
  });
  await select();
  await loadRoles();
  await loadAssignments();
  expect(
    screen.getByRole("button", { name: "Review revocation of Approver" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Load project choices" }));
  await screen.findByText(/Project choices are unavailable/);
  expect(
    screen.getByRole("button", { name: "Review revocation of Approver" }),
  ).toBeDisabled();
  available = true;
  fireEvent.click(screen.getByRole("button", { name: "Load project choices" }));
  await screen.findByRole("button", {
    name: "Review revocation of Approver for Named project",
  });
  expect(
    screen.getByRole("button", {
      name: "Review revocation of Approver for Named project",
    }),
  ).toBeEnabled();
});
it("settles a historical revoke only for its original ID, then shows a later regrant under a new ID", async () => {
  let current = roleAssignment;
  const state = await setup({
    read: (path) =>
      path.startsWith(base + "/role-assignments")
        ? json({ items: [current], next_cursor: null })
        : undefined,
    post: (_write, count) => {
      current = { ...roleAssignment, assignment_id: "regranted" };
      if (count === 1) return json({}, 503, undefined, true);
      return json(
        { resource_id: "assignment", revision: 2, authorization_revision: 2 },
        200,
        base + "/role-assignments/assignment",
        true,
      );
    },
  });
  await select();
  await loadRoles();
  await loadAssignments();
  fireEvent.click(
    screen.getByRole("button", {
      name: "Review revocation of Tenant Administrator",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Revoke role" }));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Retry exact tenant command" }),
    ).toBeEnabled(),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Retry exact tenant command" }),
  );
  await waitFor(() => expect(state.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(state.writes[1]).toEqual(state.writes[0]);
  expect(state.writes[0]!.path).toBe(
    base + "/role-assignments/assignment/revoke",
  );
  expect(state.writes[0]!.body).toEqual({ expected_revision: 1 });
  await select();
  await loadRoles();
  await loadAssignments();
  expect(
    screen.getByText("Assignment identifier: regranted"),
  ).toBeInTheDocument();
  expect(
    screen.queryByText("Assignment identifier: assignment"),
  ).not.toBeInTheDocument();
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});
it.each(["grant", "revoke"] as const)(
  "retains unknown %s across reads and remount, blocking all six actions",
  async (action) => {
    const state = await setup({ post: () => json({}, 503, undefined, true) });
    if (action === "grant") await reviewTenantGrant();
    else {
      await select();
      await loadRoles();
      await loadAssignments();
      fireEvent.click(
        screen.getByRole("button", {
          name: "Review revocation of Tenant Administrator",
        }),
      );
    }
    fireEvent.click(
      screen.getByRole("button", {
        name: action === "grant" ? "Grant role" : "Revoke role",
      }),
    );
    await screen.findByText(/The command outcome is unconfirmed/);
    expect(
      screen.getByRole("button", { name: "Review new group" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review rename" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review removal of Current member" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review role grant" }),
    ).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Member name search"), {
      target: { value: "Eligible" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Search eligible people" }),
    );
    expect(
      await screen.findByRole("button", { name: "Eligible person" }),
    ).toBeDisabled();
    await loadAssignments();
    expect(
      screen.getByRole("button", {
        name: "Review revocation of Tenant Administrator",
      }),
    ).toBeDisabled();
    state.rendered.unmount();
    state.mount();
    await select();
    await loadRoles();
    await loadAssignments();
    expect(
      screen.queryByRole("button", { name: "Retry exact tenant command" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Use role Tenant Administrator" }),
    ).toBeDisabled();
    expect(state.writes).toHaveLength(1);
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  },
);
it("does not infer a role conflict cause or clear an unknown command from a denied retry", async () => {
  const state = await setup({
    post: (_write, count) =>
      json({}, count === 1 ? 503 : 409, undefined, count === 1),
  });
  await reviewTenantGrant();
  fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Retry exact tenant command" }),
    ).toBeEnabled(),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Retry exact tenant command" }),
  );
  await screen.findByText(/conflicted with current state or policy/);
  expect(state.writes[1]).toEqual(state.writes[0]);
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  expect(
    screen.getByRole("button", { name: "Retry exact tenant command" }),
  ).toBeDisabled();
});
it("clears role, target, cursor and review state on authority refresh", async () => {
  const state = await setup({
    identity: {
      ...view(),
      governance_permissions: [
        "tenant.access.manage",
        "tenant.projects.manage",
      ],
    },
  });
  await select();
  await loadRoles();
  fireEvent.click(screen.getByRole("button", { name: "Use role Approver" }));
  fireEvent.click(screen.getByRole("button", { name: "Load project choices" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Target project Named project" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Review role grant" }));
  await act(async () =>
    state.publish({ ...view(), authorization_revision: 2 }),
  );
  expect(screen.queryByLabelText("Tenant role review")).not.toBeInTheDocument();
  await select();
  expect(
    screen.queryByRole("button", { name: "Use role Approver" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Target project Named project" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Next project choices" }),
  ).toBeDisabled();
  await loadAssignments();
  expect(
    screen.getByRole("button", {
      name: "Review revocation of unresolved role",
    }),
  ).toBeDisabled();
});
it("discards a late project catalog response after permission loss", async () => {
  let finish!: (response: Response) => void;
  let signal: AbortSignal | null | undefined;
  const state = await setup({
    read: (path, sent) =>
      path.startsWith("/v1/tenants/tenant/projects")
        ? new Promise((resolve) => {
            finish = resolve;
            signal = sent;
          })
        : undefined,
  });
  await select();
  fireEvent.click(screen.getByRole("button", { name: "Load project choices" }));
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  await act(async () =>
    state.publish({ ...view(), governance_permissions: [] }),
  );
  await act(async () =>
    finish(json({ items: [namedProject], next_cursor: null })),
  );
  expect(signal?.aborted).toBe(true);
  expect(screen.queryByLabelText("Tenant group roles")).not.toBeInTheDocument();
});
it("pauses after a confirmed role change when current authority cannot be refreshed", async () => {
  const state = await setup({
    refreshFails: true,
    post: (write) =>
      json(
        { ...roleAssignment, ...write.body },
        200,
        base + "/role-assignments/assignment",
        true,
      ),
  });
  await reviewTenantGrant();
  fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
  await screen.findByText(
    /Command confirmed, but current tenant access could not be refreshed/,
  );
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
  expect(
    screen.queryByRole("button", { name: "Grant role" }),
  ).not.toBeInTheDocument();
});
it("pages without auto-crawling and disables a project assignment after its name leaves the bounded cache", async () => {
  const pages: number[] = [];
  await setup({
    read: (path) => {
      if (path.startsWith(base + "/role-assignments"))
        return json({
          items: [
            {
              ...roleAssignment,
              role_id: "approver",
              scope: { kind: "project", application_project_id: "project-0" },
            },
          ],
          next_cursor: null,
        });
      if (!path.startsWith("/v1/tenants/tenant/projects")) return;
      const page = Number(
        new URL(path, "https://fixture.invalid").searchParams.get("cursor") ??
          0,
      );
      pages.push(page);
      return json({
        items: Array.from({ length: 50 }, (_, index) => ({
          ...namedProject,
          application_project_id: `project-${page * 50 + index}`,
          display_name: `Project ${page * 50 + index}`,
        })),
        next_cursor: page < 5 ? String(page + 1) : null,
      });
    },
  });
  await select();
  await loadRoles();
  await loadAssignments();
  fireEvent.click(screen.getByRole("button", { name: "Load project choices" }));
  await screen.findByRole("button", {
    name: "Review revocation of Approver for Project 0",
  });
  expect(pages).toEqual([0]);
  for (let page = 1; page <= 4; page++) {
    fireEvent.click(
      screen.getByRole("button", { name: "Next project choices" }),
    );
    await screen.findByRole("button", {
      name: `Target project Project ${page * 50}`,
    });
  }
  const list = within(
    screen.getByRole("list", { name: "Tenant group role assignments" }),
  );
  expect(
    list.getByRole("button", { name: "Review revocation of Approver" }),
  ).toBeDisabled();
  expect(pages).toEqual([0, 1, 2, 3, 4]);
  expect(
    screen.getByRole("button", { name: "Next project choices" }),
  ).toBeEnabled();
});

it.each([
  null,
  base + "/role-assignments/assignment/revoke",
  base + "/role-assignments/assignment?query=1",
  "https://foreign.invalid/assignment",
])(
  "does not confirm a grant with an incorrect Location %s",
  async (location) => {
    const state = await setup({
      post: (write) =>
        json(
          { ...roleAssignment, ...write.body },
          200,
          location ?? undefined,
          true,
        ),
    });
    await reviewTenantGrant();
    fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
    await screen.findByText(/The command outcome is unconfirmed/);
    expect(state.refreshTenantAccess).not.toHaveBeenCalled();
    expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  },
);
it("cannot confirm a late role response after current authority is lost", async () => {
  let finish!: (response: Response) => void;
  const state = await setup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await reviewTenantGrant();
  fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  await act(async () =>
    state.publish({ ...view(), governance_permissions: [] }),
  );
  await act(async () =>
    finish(
      json(roleAssignment, 200, base + "/role-assignments/assignment", true),
    ),
  );
  expect(state.refreshTenantAccess).not.toHaveBeenCalled();
  await act(async () => state.publish(view()));
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
});
it("does not treat an unknown group command as resolved when role catalogs load", async () => {
  const state = await setup({ post: () => json({}, 503, undefined, true) });
  await reviewCreate();
  fireEvent.click(screen.getByRole("button", { name: "Create group" }));
  await screen.findByText(/The command outcome is unconfirmed/);
  await select();
  await loadRoles();
  await loadAssignments();
  expect(
    screen.getByRole("button", { name: "Use role Tenant Administrator" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", {
      name: "Review revocation of Tenant Administrator",
    }),
  ).toBeDisabled();
  expect(state.client.hasUnconfirmedCreate("tenant-access")).toBe(true);
  expect(state.writes).toHaveLength(1);
});
it("rejects invalid role catalogs before exposing role choices", async () => {
  const state = await setup({
    read: (path) =>
      path.startsWith(base + "/roles")
        ? json({
            items: [{ ...tenantRole, tenant_id: "foreign" }],
            next_cursor: null,
          })
        : undefined,
  });
  await select();
  fireEvent.click(screen.getByRole("button", { name: "Load roles" }));
  await screen.findByText(/Role details are unavailable/);
  expect(
    screen.queryByRole("button", { name: "Use role Tenant Administrator" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Review role grant" }),
  ).toBeDisabled();
  expect(state.writes).toHaveLength(0);
});
it.each(["roles", "projects"] as const)(
  "invalidates retained %s names when a continuation is rejected",
  async (catalog) => {
    const item =
      catalog === "roles"
        ? roleAssignment
        : {
            ...roleAssignment,
            role_id: "approver",
            scope: { kind: "project", application_project_id: "named-project" },
          };
    await setup({
      read: (path) => {
        const url = new URL(path, "https://fixture.invalid");
        if (url.pathname.endsWith("/role-assignments"))
          return json({ items: [item], next_cursor: null });
        if (!url.pathname.endsWith("/" + catalog)) return;
        return url.searchParams.has("cursor")
          ? json({}, 409)
          : json({
              items:
                catalog === "roles"
                  ? [tenantRole, projectRole]
                  : [namedProject],
              next_cursor: "invalidated-cursor",
            });
      },
    });
    await select();
    await loadRoles();
    await loadAssignments();
    if (catalog === "projects") {
      fireEvent.click(
        screen.getByRole("button", { name: "Load project choices" }),
      );
      await screen.findByRole("button", {
        name: "Target project Named project",
      });
    }
    expect(
      screen.getByRole("button", { name: /Review revocation of/ }),
    ).toBeEnabled();
    fireEvent.click(
      screen.getByRole("button", {
        name: catalog === "roles" ? "Next roles" : "Next project choices",
      }),
    );
    await screen.findByText(
      catalog === "roles"
        ? /Role details are unavailable/
        : /Project choices are unavailable/,
    );
    expect(
      screen.getByRole("button", { name: /Review revocation of/ }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", {
        name: catalog === "roles" ? "Load roles" : "Load project choices",
      }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: /Review revocation of/ }),
      ).toBeEnabled(),
    );
  },
);
