import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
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
import { ProjectAccess } from "./ProjectAccess";
import type { SessionView } from "./lib/contracts";
import { createSessionClient } from "./lib/session";
import type {
  AccessAssignment,
  AccessGroup,
  AccessRole,
  Catalog,
} from "./lib/project-access";

const base = "/v1/tenants/tenant/projects/project/access";
const route = "/t/tenant/p/project/settings/access";
const group: AccessGroup = {
  tenant_id: "tenant",
  group_id: "group",
  name: "Review team",
  revision: 3,
  owner_scope: { kind: "project", application_project_id: "project" },
};
const role: AccessRole = {
  tenant_id: null,
  role_id: "approver",
  name: "Approver",
  kind: "builtin",
  scope: "project",
  permissions: ["approval.decide", "project.view"],
  revision: 0,
};
const assignment: AccessAssignment = {
  tenant_id: "tenant",
  assignment_id: "assignment",
  group_id: "group",
  role_id: "approver",
  scope: group.owner_scope,
  revision: 1,
};
const expiry = "2099-01-01T00:00:00Z";
type Write = {
  path: string;
  body: Record<string, unknown>;
  key: string | null;
  headers: Headers;
};
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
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
    governance_permissions: [],
    project_permissions: {
      application_project_id: "project",
      authorization_revision: 1,
      permissions: ["project.access.manage"],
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
function json(value: unknown, status = 200, location?: string, window = false) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(location ? { Location: location } : {}),
      ...(window ? { "Idempotency-Key-Expires-At": expiry } : {}),
    },
  });
}
async function setup(
  options: {
    identity?: SessionView;
    path?: string;
    refreshFails?: boolean;
    post?: (write: Write, number: number) => Promise<Response> | Response;
    read?: (
      path: string,
      signal?: AbortSignal | null,
    ) => Promise<Response> | Response | undefined;
    list?: (catalog: Catalog, cursor: string | null) => unknown;
  } = {},
) {
  let identity = options.identity ?? view();
  const writes: Write[] = [],
    reads: string[] = [];
  const query = new QueryClient();
  caches.push(query);
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (path.startsWith("/v1/session")) return json(identity);
      if (path === "/auth/logout") return new Response(null, { status: 204 });
      if (init?.method === "POST") {
        const headers = new Headers(init.headers);
        const write = {
          path,
          body: JSON.parse(String(init.body)) as Record<string, unknown>,
          headers,
          key: headers.get("Idempotency-Key"),
        };
        writes.push(write);
        if (options.post) return options.post(write, writes.length);
        identity = {
          ...identity,
          authorization_revision: identity.authorization_revision + 1,
        };
        if (path.endsWith("/members"))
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
        if (path === base + "/groups")
          return json(
            {
              ...group,
              group_id: "new-group",
              name: write.body.name,
              revision: 1,
            },
            200,
            base + "/groups/new-group",
            true,
          );
        if (path === base + "/groups/group")
          return json(
            { ...group, name: write.body.name, revision: 4 },
            200,
            base + "/groups/group",
            true,
          );
        if (path.endsWith("/revoke"))
          return json(
            {
              resource_id: "assignment",
              revision: 2,
              authorization_revision: 2,
            },
            200,
            base + "/role-assignments/assignment",
            true,
          );
        return json(
          assignment,
          200,
          base + "/role-assignments/assignment",
          true,
        );
      }
      reads.push(path);
      const custom = options.read?.(path, init?.signal);
      if (custom !== undefined) return await custom;
      const url = new URL(path, "https://fixture.invalid");
      if (url.pathname.endsWith("/members"))
        return json({
          items: [
            {
              tenant_id: "tenant",
              group_id: url.pathname.split("/").at(-2),
              user_id: "member",
              display_name: "Current member",
              revision: 7,
            },
          ],
          next_cursor: null,
        });
      if (url.pathname.endsWith("/member-candidates"))
        return json({
          items: [{ user_id: "teammate", display_name: "Eligible person" }],
        });
      const catalog = url.pathname.split("/").at(-1) as Catalog;
      const value = options.list?.(catalog, url.searchParams.get("cursor")) ?? {
        items:
          catalog === "groups"
            ? [group]
            : catalog === "roles"
              ? [role]
              : [assignment],
        next_cursor: null,
      };
      return json(value);
    },
  );
  const client = createSessionClient(query, fetcher);
  clients.push(client);
  const initial = await client.bootstrap("project");
  let update: (session: SessionView) => void = () => undefined;
  const refreshAccess = vi.fn(async () => {
    if (options.refreshFails) throw new Error("refresh unavailable");
    update(await client.bootstrap("project"));
  });
  function Harness() {
    const [session, setSession] = useState(initial);
    update = setSession;
    return (
      <Outlet
        context={{
          session,
          selected: "project",
          projects: [],
          client,
          refreshAccess,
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
              path="/t/:tenantId/p/:projectId/settings/access"
              element={<ProjectAccess />}
            />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
  }
  const rendered = mount();
  return {
    client,
    writes,
    reads,
    fetcher,
    refreshAccess,
    rendered,
    mount,
    setIdentity(value: SessionView) {
      identity = value;
    },
  };
}
async function ready() {
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh current access and lists" }),
    ).toBeEnabled(),
  );
}
async function chooseAction(
  kind:
    "create" | "rename" | "grant" | "revoke" | "add-member" | "remove-member",
) {
  await ready();
  if (kind === "create") {
    fireEvent.change(screen.getByLabelText("New group name"), {
      target: { value: "New team" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create group" }));
  } else if (kind === "revoke") {
    fireEvent.click(screen.getByRole("button", { name: "Review revocation" }));
    expect(
      within(
        screen.getByRole("region", { name: "Revocation review" }),
      ).getByText(/approval.decide/),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Revoke role" }));
  } else {
    fireEvent.click(screen.getByRole("button", { name: "Review team" }));
    await ready();
    if (kind === "add-member") {
      await searchPeople("Eligible");
      fireEvent.click(
        within(
          screen.getByRole("list", { name: "Eligible search results" }),
        ).getByRole("button", { name: "Eligible person" }),
      );
      fireEvent.click(screen.getByRole("button", { name: "Add member" }));
    } else if (kind === "remove-member") {
      fireEvent.click(
        screen.getByRole("button", {
          name: "Review removal of Current member",
        }),
      );
      fireEvent.click(screen.getByRole("button", { name: "Remove member" }));
    } else if (kind === "rename") {
      fireEvent.change(screen.getByLabelText("Group name"), {
        target: { value: "Renamed team" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Rename group" }));
    } else {
      fireEvent.click(screen.getByRole("button", { name: "Approver" }));
      expect(
        within(screen.getByRole("region", { name: "Grant review" })).getByText(
          /approval.decide/,
        ),
      ).toBeVisible();
      fireEvent.click(screen.getByRole("button", { name: "Grant role" }));
    }
  }
}
async function selectGroup(name = "Review team") {
  await ready();
  fireEvent.click(screen.getByRole("button", { name }));
  await ready();
}
async function searchPeople(query: string) {
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: query },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Search eligible people" }),
  );
  await ready();
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each([
  "create",
  "rename",
  "grant",
  "revoke",
  "add-member",
  "remove-member",
] as const)(
  "performs named %s through current session headers and refreshes authority",
  async (kind) => {
    const state = await setup();
    await chooseAction(kind);
    await waitFor(() => expect(state.refreshAccess).toHaveBeenCalledOnce());
    await ready();
    expect(state.writes).toHaveLength(1);
    const write = state.writes[0]!;
    expect(write.headers.get("X-CSRF-Token")).toBe("test-csrf");
    expect(write.headers.get("X-AEP-Contract-Identity")).toMatch(
      /^[a-f0-9]{64}$/,
    );
    expect(write.key).toMatch(/^[a-z0-9-]{36}$/);
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(false);
    await waitFor(() =>
      expect(state.reads).toHaveLength(
        kind === "add-member"
          ? 8
          : ["rename", "grant", "remove-member"].includes(kind)
            ? 7
            : 6,
      ),
    );
    expect(
      state.reads.every(
        (path) =>
          new URL(path, "https://fixture.invalid").searchParams.get("limit") ===
          (path.includes("member-candidates") ? "20" : "50"),
      ),
    ).toBe(true);
    if (kind === "rename")
      expect(write.body).toEqual({
        name: "Renamed team",
        expected_revision: 3,
      });
    if (kind === "revoke") expect(write.body).toEqual({ expected_revision: 1 });
    if (kind === "add-member")
      expect(write.body).toEqual({
        user_id: "teammate",
        member: true,
        expected_revision: 0,
      });
    if (kind === "remove-member")
      expect(write.body).toEqual({
        user_id: "member",
        member: false,
        expected_revision: 7,
      });
    if (kind.endsWith("member")) {
      expect(write.path).toBe(base + "/groups/group/members");
      expect(
        screen.queryByRole("region", { name: "Group members" }),
      ).not.toBeInTheDocument();
    }
  },
);
it.each(["permission", "tenant", "project", "awaiting"] as const)(
  "does not discover hidden items for %s mismatch",
  async (kind) => {
    const identity = view();
    if (kind === "permission")
      identity.project_permissions!.permissions = ["project.view"];
    if (kind === "awaiting") {
      identity.access_state = "awaiting_assignment";
      identity.project_permissions = null;
    }
    // Bootstrap needs the exact requested project; route mismatches exercise deep-link fencing.
    if (kind === "awaiting") {
      const state = await setup({
        identity: {
          ...identity,
          project_permissions: view().project_permissions,
        },
      });
      expect(state.reads).toEqual([]);
      return;
    }
    const state = await setup({
      identity,
      path:
        kind === "tenant"
          ? route.replace("tenant", "foreign")
          : kind === "project"
            ? route.replace("/project/", "/other/")
            : route,
    });
    expect(state.reads).toEqual([]);
    expect(screen.queryByText("Review team")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Create group" }),
    ).not.toBeInTheDocument();
  },
);
it("shows duplicate names with separate read-only details and no raw-ID input", async () => {
  await setup({
    list: (catalog) =>
      catalog === "groups"
        ? {
            items: [group, { ...group, group_id: "second" }],
            next_cursor: null,
          }
        : undefined,
  });
  await ready();
  expect(screen.getAllByRole("button", { name: "Review team" })).toHaveLength(
    2,
  );
  expect(screen.getByText("Group identifier: second")).toBeInTheDocument();
  expect(
    screen.queryByRole("textbox", { name: /identifier|id/i }),
  ).not.toBeInTheDocument();
});
it("keeps forward pagination beyond the name cache and never acts on unresolved joins", async () => {
  const state = await setup({
    list: (catalog, cursor) => {
      if (catalog !== "groups") return undefined;
      const page = Number(cursor ?? "0");
      return {
        items: Array.from({ length: 50 }, (_, index) => ({
          ...group,
          group_id: "group-" + (page * 50 + index),
          name: "Team " + (page * 50 + index),
        })),
        next_cursor: page < 11 ? String(page + 1) : null,
      };
    },
  });
  await ready();
  expect(screen.getByText("Group name not loaded — Approver")).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Review revocation" }),
  ).not.toBeInTheDocument();
  for (let page = 1; page <= 11; page += 1) {
    const next = screen.getByRole("button", { name: "Next groups" });
    next.focus();
    fireEvent.click(next);
    await screen.findByRole("button", { name: "Team " + page * 50 });
    await ready();
    expect(
      screen.getByRole("heading", { name: "Project-owned groups" }),
    ).toHaveFocus();
  }
  expect(screen.getByRole("button", { name: "Team 599" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Next groups" })).toBeDisabled();
  expect(screen.getAllByText(/Group identifier: group-/)).toHaveLength(50);
  expect(state.reads.filter((path) => path.includes("/groups?"))).toHaveLength(
    12,
  );
});
it.each([
  "create",
  "rename",
  "grant",
  "revoke",
  "add-member",
  "remove-member",
] as const)(
  "retains an unknown %s barrier across navigation and access refresh",
  async (kind) => {
    const state = await setup({
      post: () => {
        throw new Error("lost response");
      },
    });
    await chooseAction(kind);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry exact command" }),
      ).toBeDisabled(),
    );
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
    state.rendered.unmount();
    state.mount();
    await ready();
    expect(screen.getByRole("button", { name: "Create group" })).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Retry exact command" }),
    ).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh current access and lists" }),
    );
    await waitFor(() => expect(state.refreshAccess).toHaveBeenCalledOnce());
    // Teardown briefly exposes only the refresh control while bootstrap is pending.
    // Await the protected catalog/editor returning, not that control's enabled state.
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Create group" }),
      ).toBeDisabled(),
    );
    expect(state.writes).toHaveLength(1);
  },
);
it("retries only the exact original body and key inside the observed window", async () => {
  const state = await setup({
    post: (write, count) =>
      count === 1
        ? json({}, 200, undefined, true)
        : json(
            { ...group, name: write.body.name, revision: 1 },
            200,
            base + "/groups/group",
            true,
          ),
  });
  await chooseAction("create");
  const retry = await screen.findByRole("button", {
    name: "Retry exact command",
  });
  await waitFor(() => expect(retry).toBeEnabled());
  fireEvent.click(retry);
  await waitFor(() => expect(state.refreshAccess).toHaveBeenCalledOnce());
  expect(state.writes).toHaveLength(2);
  expect(state.writes[1]!.body).toEqual(state.writes[0]!.body);
  expect(state.writes[1]!.key).toBe(state.writes[0]!.key);
  expect(state.client.hasUnconfirmedCreate("project-access")).toBe(false);
});
it.each([400, 403, 404, 422])(
  "does not let retry denial %s erase an earlier unknown send",
  async (status) => {
    const state = await setup({
      post: (_write, count) =>
        count === 1 ? json({}, 200, undefined, true) : json({}, status),
    });
    await chooseAction("rename");
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry exact command" }),
      ).toBeEnabled(),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Retry exact command" }),
    );
    await waitFor(() => expect(state.writes).toHaveLength(2));
    await act(async () => {
      await state.refreshAccess();
    });
    await ready();
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
    expect(screen.getByRole("button", { name: "Create group" })).toBeDisabled();
  },
);
it.each([400, 404, 413, 422])(
  "resolves first definite no-effect denial %s",
  async (status) => {
    const state = await setup({ post: () => json({}, status) });
    await chooseAction("create");
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Create group" }),
      ).toBeEnabled(),
    );
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(false);
  },
);
it.each([409, 410, 500, 503])(
  "retains unknown/conflict %s without claiming a last-admin cause",
  async (status) => {
    const state = await setup({ post: () => json({}, status) });
    await chooseAction("revoke");
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry exact command" }),
      ).toBeDisabled(),
    );
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
    expect(
      screen.queryByText(
        /rejected because.*last|last administrator.*rejected/i,
      ),
    ).not.toBeInTheDocument();
  },
);
it("invalidates an observed retry window on page lifecycle changes", async () => {
  const state = await setup({ post: () => json({}, 200, undefined, true) });
  await chooseAction("create");
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Retry exact command" }),
    ).toBeEnabled(),
  );
  fireEvent(window, new Event("pagehide"));
  expect(
    screen.getByRole("button", { name: "Retry exact command" }),
  ).toBeDisabled();
  expect(state.writes).toHaveLength(1);
});

it("does not reclassify a confirmed command when access refresh fails", async () => {
  const state = await setup({ refreshFails: true });
  await chooseAction("create");
  await screen.findByText(
    /Command confirmed, but current access could not be refreshed/,
  );
  expect(state.client.hasUnconfirmedCreate("project-access")).toBe(false);
  expect(
    screen.queryByRole("button", { name: "Retry exact command" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("Review team")).not.toBeInTheDocument();
});

it("checks expiration again at retry dispatch without changing the original key", async () => {
  const clock = vi.spyOn(performance, "now").mockReturnValue(1);
  const state = await setup({ post: () => json({}, 200, undefined, true) });
  await chooseAction("create");
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Retry exact command" }),
    ).toBeEnabled(),
  );
  clock.mockReturnValue(Number.MAX_SAFE_INTEGER);
  fireEvent.click(screen.getByRole("button", { name: "Retry exact command" }));
  expect(state.writes).toHaveLength(1);
  expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
});

it.each(["scope", "location", "revision", "name"] as const)(
  "keeps malformed %s acknowledgement unresolved",
  async (change) => {
    const state = await setup({
      post: (write) =>
        json(
          {
            ...group,
            name: change === "name" ? "Different name" : write.body.name,
            revision: change === "revision" ? 2 : 1,
            tenant_id: change === "scope" ? "foreign" : "tenant",
          },
          200,
          change === "location"
            ? "https://other.invalid/receipt"
            : base + "/groups/group",
          true,
        ),
    });
    await chooseAction("create");
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry exact command" }),
      ).toBeEnabled(),
    );
    expect(state.refreshAccess).not.toHaveBeenCalled();
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
  },
);

it("fences late acknowledgements and clears protected views on logout", async () => {
  let finish: (response: Response) => void = () => undefined;
  const state = await setup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await chooseAction("grant");
  await waitFor(() => expect(state.writes).toHaveLength(1));
  await act(async () => {
    await state.client.logout();
  });
  expect(screen.queryByText("Review team")).not.toBeInTheDocument();
  await act(async () => {
    finish(json(assignment, 200, base + "/role-assignments/assignment", true));
  });
  expect(state.refreshAccess).not.toHaveBeenCalled();
  expect(
    screen.queryByRole("button", { name: "Grant role" }),
  ).not.toBeInTheDocument();
});
it("clears protected data after self-revocation and rejects late list effects", async () => {
  const state = await setup();
  await ready();
  const denied = view();
  denied.project_permissions!.permissions = [];
  state.setIdentity(denied);
  await chooseAction("revoke");
  await waitFor(() => expect(state.refreshAccess).toHaveBeenCalledOnce());
  expect(screen.queryByText("Review team")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Create group" }),
  ).not.toBeInTheDocument();
});
it("adds Settings navigation only after explicit project selection and current permission", async () => {
  const fetcher = vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input);
    if (path.startsWith("/v1/session"))
      return json({
        ...view(),
        project_permissions: path.includes("?")
          ? view().project_permissions
          : null,
      });
    if (path === "/v1/tenants/tenant/projects")
      return json({
        items: [
          {
            tenant_id: "tenant",
            application_project_id: "project",
            display_name: "Named project",
            status: "provisioning",
            revision: 1,
            authorization_revision: 1,
            creation_receipt_id: "receipt",
            execution_binding_id: null,
            blocking_codes: [],
          },
        ],
        next_cursor: null,
      });
    if (path.includes("/access/"))
      return json({ items: [], next_cursor: null });
    return json({}, 404);
  });
  vi.stubGlobal("fetch", fetcher);
  const query = new QueryClient();
  caches.push(query);
  const { routes } = await import("./router");
  const router = createMemoryRouter(routes, { initialEntries: ["/"] });
  render(
    <QueryClientProvider client={query}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await screen.findByText("Named project");
  expect(
    screen.queryByRole("link", { name: "Settings · Groups and roles" }),
  ).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Project"), {
    target: { value: "project" },
  });
  const link = await screen.findByRole("link", {
    name: "Settings · Groups and roles",
  });
  expect(link).toHaveAttribute("href", route);
  fireEvent.click(link);
  await screen.findByRole("region", { name: "Groups and roles" });
  expect(router.state.location.pathname).toBe(route);
  router.dispose();
});

it("shows duplicate and long names on bounded member pages and uses literal explicit searches", async () => {
  const long = "😀".repeat(512);
  const state = await setup({
    read: (path) => {
      const url = new URL(path, "https://fixture.invalid");
      if (url.pathname.endsWith("/members"))
        return json({
          items: [
            {
              tenant_id: "tenant",
              group_id: "group",
              user_id: url.searchParams.has("cursor") ? "later" : "first",
              display_name: long,
              revision: 3,
            },
          ],
          next_cursor: url.searchParams.has("cursor") ? null : "next",
        });
      if (url.pathname.endsWith("/member-candidates"))
        return json({
          items: [
            { user_id: "one", display_name: long },
            { user_id: "two", display_name: long },
          ],
        });
    },
  });
  await selectGroup();
  expect(
    within(screen.getByRole("list", { name: "Existing members" })).getByText(
      long,
    ),
  ).toBeVisible();
  const nextMembers = screen.getByRole("button", { name: "Next members" });
  nextMembers.focus();
  fireEvent.click(nextMembers);
  await ready();
  expect(state.reads.some((path) => path.includes("cursor=next"))).toBe(true);
  expect(
    screen.getByRole("heading", { name: "Members of Review team" }),
  ).toHaveFocus();
  expect(screen.getByRole("button", { name: "Next members" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: " %_ " },
  });
  expect(state.reads.some((path) => path.includes("member-candidates"))).toBe(
    false,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Search eligible people" }),
  );
  await ready();
  expect(
    new URL(state.reads.at(-1)!, "https://fixture.invalid").searchParams.get(
      "query",
    ),
  ).toBe(" %_ ");
  expect(
    within(
      screen.getByRole("list", { name: "Eligible search results" }),
    ).getAllByRole("button", { name: long }),
  ).toHaveLength(2);
  expect(screen.getByText("Person identifier: one")).toBeInTheDocument();
  expect(screen.getByText("Person identifier: two")).toBeInTheDocument();
  expect(
    screen.getByText(/does not prove that a person is absent/),
  ).toBeVisible();
  expect(state.writes).toEqual([]);
});
it.each(["ab", "😀".repeat(121), "a\ud800b"])(
  "rejects invalid search before HTTP %j",
  async (query) => {
    const state = await setup();
    await selectGroup();
    await searchPeople(query);
    expect(state.reads.some((path) => path.includes("member-candidates"))).toBe(
      false,
    );
    expect(screen.getByText(/Enter a literal name search/)).toBeVisible();
  },
);
it("clears candidate selection on query edits without sending an automatic request", async () => {
  const state = await setup();
  await selectGroup();
  await searchPeople("Eligible");
  fireEvent.click(screen.getByRole("button", { name: "Eligible person" }));
  expect(screen.getByRole("button", { name: "Add member" })).toBeEnabled();
  const reads = state.reads.length;
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "Changed" },
  });
  expect(
    screen.queryByRole("button", { name: "Add member" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("list", { name: "Eligible search results" }),
  ).not.toBeInTheDocument();
  expect(state.reads).toHaveLength(reads);
  expect(state.writes).toEqual([]);
});
it("aborts a prior group read and rejects late data after selecting another group", async () => {
  let finish: (response: Response) => void = () => undefined;
  let signal: AbortSignal | null | undefined;
  await setup({
    list: (catalog) =>
      catalog === "groups"
        ? {
            items: [
              group,
              { ...group, group_id: "second", name: "Other team" },
            ],
            next_cursor: null,
          }
        : undefined,
    read: (path, ownedSignal) =>
      path.includes("/groups/group/members")
        ? new Promise((resolve) => {
            finish = resolve;
            signal = ownedSignal;
          })
        : undefined,
  });
  await ready();
  fireEvent.click(screen.getByRole("button", { name: "Review team" }));
  await waitFor(() => expect(signal).toBeDefined());
  fireEvent.click(screen.getByRole("button", { name: "Other team" }));
  await ready();
  expect(signal?.aborted).toBe(true);
  await act(async () => {
    finish(
      json({
        items: [
          {
            tenant_id: "tenant",
            group_id: "group",
            user_id: "late",
            display_name: "Old group person",
            revision: 1,
          },
        ],
        next_cursor: null,
      }),
    );
  });
  expect(screen.queryByText("Old group person")).not.toBeInTheDocument();
  expect(
    screen.getByRole("heading", { name: "Members of Other team" }),
  ).toBeVisible();
});
it("aborts prior search results on query changes and rejects late responses", async () => {
  let finish: (response: Response) => void = () => undefined;
  let signal: AbortSignal | null | undefined;
  await setup({
    read: (path, ownedSignal) =>
      path.includes("member-candidates")
        ? new Promise((resolve) => {
            finish = resolve;
            signal = ownedSignal;
          })
        : undefined,
  });
  await selectGroup();
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "Earlier" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Search eligible people" }),
  );
  await waitFor(() => expect(signal).toBeDefined());
  fireEvent.change(screen.getByLabelText("Member name search"), {
    target: { value: "Current" },
  });
  expect(signal?.aborted).toBe(true);
  await act(async () => {
    finish(
      json({ items: [{ user_id: "late", display_name: "Late candidate" }] }),
    );
  });
  expect(screen.queryByText("Late candidate")).not.toBeInTheDocument();
});
it.each(["add-member", "remove-member"] as const)(
  "retains exact %s body and key across group/query changes, without another action",
  async (kind) => {
    const state = await setup({
      post: (_write, count) =>
        count === 1
          ? json({}, 502, undefined, true)
          : json(
              {
                resource_id: "group",
                revision: kind === "add-member" ? 3 : 8,
                authorization_revision: 2,
              },
              200,
              base + "/groups/group/members",
              true,
            ),
    });
    await chooseAction(kind);
    await ready();
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
    expect(screen.getByRole("button", { name: "Create group" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Rename group" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approver" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review revocation" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review removal of Current member" }),
    ).toBeDisabled();
    await selectGroup();
    await searchPeople("Changed");
    expect(
      screen.getByRole("button", { name: "Eligible person" }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: "Retry exact command" }),
    );
    await waitFor(() => expect(state.refreshAccess).toHaveBeenCalledOnce());
    expect(state.writes).toHaveLength(2);
    expect(state.writes[1]!.body).toEqual(state.writes[0]!.body);
    expect(state.writes[1]!.key).toBe(state.writes[0]!.key);
  },
);
it.each(["add-member", "remove-member"] as const)(
  "does not clear unknown %s on a retry denial",
  async (kind) => {
    const state = await setup({
      post: (_write, count) =>
        count === 1 ? json({}, 502, undefined, true) : json({}, 403),
    });
    await chooseAction(kind);
    await ready();
    fireEvent.click(
      screen.getByRole("button", { name: "Retry exact command" }),
    );
    await waitFor(() => expect(state.writes).toHaveLength(2));
    // A 403 clears current scope, not the retained command marker. Re-establish
    // current authority before asking the scoped registry whether it is blocked.
    await act(async () => {
      await state.refreshAccess();
    });
    await ready();
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
  },
);
it.each([409, 503])(
  "retains membership conflict/unknown %s without making an absence or last-admin claim",
  async (status) => {
    const state = await setup({ post: () => json({}, status) });
    await chooseAction("add-member");
    await ready();
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Retry exact command" }),
    ).toBeDisabled();
    expect(state.refreshAccess).not.toHaveBeenCalled();
  },
);
it.each(["resource", "revision", "location"] as const)(
  "rejects malformed membership acknowledgement %s",
  async (kind) => {
    const state = await setup({
      post: () =>
        json(
          {
            resource_id: kind === "resource" ? "teammate" : "group",
            revision: kind === "revision" ? 0 : 3,
            authorization_revision: 2,
          },
          200,
          kind === "location"
            ? base + "/groups/group"
            : base + "/groups/group/members",
          true,
        ),
    });
    await chooseAction("add-member");
    await ready();
    expect(state.refreshAccess).not.toHaveBeenCalled();
    expect(state.client.hasUnconfirmedCreate("project-access")).toBe(true);
  },
);
it("clears protected member data after self-removal loses current access", async () => {
  const state = await setup();
  const denied = view();
  denied.project_permissions!.permissions = [];
  state.setIdentity(denied);
  await chooseAction("remove-member");
  await waitFor(() => expect(state.refreshAccess).toHaveBeenCalledOnce());
  await waitFor(() =>
    expect(
      screen.queryByRole("region", { name: "Group members" }),
    ).not.toBeInTheDocument(),
  );
  expect(screen.queryByText("Current member")).not.toBeInTheDocument();
});

it.each(["members", "candidates"] as const)(
  "rejects malformed/foreign HTTP %s data without showing a person action",
  async (kind) => {
    await setup({
      read: (path) =>
        kind === "members" && path.includes("/members?")
          ? json({
              items: [
                {
                  tenant_id: "foreign",
                  group_id: "group",
                  user_id: "bad",
                  display_name: "Foreign person",
                  revision: 1,
                },
              ],
              next_cursor: null,
            })
          : kind === "candidates" && path.includes("member-candidates")
            ? json({
                items: [
                  {
                    user_id: "bad",
                    display_name: "Foreign person",
                    tenant_id: "foreign",
                  },
                ],
              })
            : undefined,
    });
    await selectGroup();
    if (kind === "candidates") await searchPeople("Foreign");
    expect(screen.queryByText("Foreign person")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Add member" }),
    ).not.toBeInTheDocument();
  },
);
it.each(["refresh", "logout"] as const)(
  "cancels candidate reads at current authority %s and rejects late data",
  async (change) => {
    let finish: (response: Response) => void = () => undefined;
    let signal: AbortSignal | null | undefined;
    const state = await setup({
      read: (path, ownedSignal) =>
        path.includes("member-candidates")
          ? new Promise((resolve) => {
              finish = resolve;
              signal = ownedSignal;
            })
          : undefined,
    });
    await selectGroup();
    fireEvent.change(screen.getByLabelText("Member name search"), {
      target: { value: "Earlier" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Search eligible people" }),
    );
    await waitFor(() => expect(signal).toBeDefined());
    await act(async () => {
      if (change === "refresh") await state.refreshAccess();
      else await state.client.logout();
    });
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      finish(
        json({
          items: [{ user_id: "old", display_name: "Old authority person" }],
        }),
      );
    });
    expect(screen.queryByText("Old authority person")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Group members" }),
    ).not.toBeInTheDocument();
  },
);
it("distinguishes duplicate built-in and custom roles through exact grant and revocation review", async () => {
  const custom: AccessRole = {
    ...role,
    tenant_id: "tenant",
    role_id: "custom-approver",
    kind: "custom",
    revision: 4,
  };
  const selected = { ...assignment, role_id: custom.role_id };
  let assigned = false;
  const state = await setup({
    list: (catalog) =>
      catalog === "roles"
        ? { items: [role, custom], next_cursor: null }
        : catalog === "role-assignments"
          ? { items: assigned ? [selected] : [], next_cursor: null }
          : undefined,
    post: (write) => {
      if (write.path.endsWith("/revoke")) {
        assigned = false;
        return json(
          {
            resource_id: selected.assignment_id,
            revision: 2,
            authorization_revision: 2,
          },
          200,
          base + "/role-assignments/assignment",
          true,
        );
      }
      assigned = true;
      return json(selected, 200, base + "/role-assignments/assignment", true);
    },
  });
  await selectGroup();
  const catalog = screen.getByRole("region", { name: "Project roles" });
  const rows = within(catalog).getAllByRole("listitem");
  const chosen = rows.find((row) =>
    within(row).queryByText("Role identifier: custom-approver"),
  )!;
  expect(chosen).toBeDefined();
  expect(
    within(chosen).getByText("Role type: Tenant custom"),
  ).toBeInTheDocument();
  expect(
    within(rows.find((row) => row !== chosen)!).getByText(
      "Role type: Built-in",
    ),
  ).toBeInTheDocument();
  fireEvent.click(within(chosen).getByRole("button", { name: "Approver" }));
  const review = screen.getByRole("region", { name: "Grant review" });
  expect(
    within(review).getByText("Role identifier: custom-approver"),
  ).toBeVisible();
  expect(within(review).getByText("Role scope: Project")).toBeVisible();
  expect(within(review).getByText("Displayed role revision: 4")).toBeVisible();
  expect(
    within(review).getByText(/Assignments follow the current role definition/),
  ).toBeVisible();
  fireEvent.click(within(review).getByRole("button", { name: "Grant role" }));
  await waitFor(() => expect(state.writes).toHaveLength(1));
  await ready();
  expect(state.writes[0].body).toEqual({
    group_id: group.group_id,
    role_id: custom.role_id,
    scope: group.owner_scope,
  });
  const assignments = await screen.findByRole("region", {
    name: "Project role assignments",
  });
  expect(
    within(assignments).getByText("Role identifier: custom-approver"),
  ).toBeInTheDocument();
  expect(
    within(assignments).getByText("Assignment revision: 1"),
  ).toBeInTheDocument();
  fireEvent.click(
    within(assignments).getByRole("button", { name: "Review revocation" }),
  );
  const revocation = screen.getByRole("region", { name: "Revocation review" });
  expect(
    within(revocation).getByText("Role identifier: custom-approver"),
  ).toBeVisible();
  expect(
    within(revocation).getByText("Assignment identifier: assignment"),
  ).toBeVisible();
  fireEvent.click(
    within(revocation).getByRole("button", { name: "Revoke role" }),
  );
  await waitFor(() => expect(state.writes).toHaveLength(2));
  expect(state.writes[1].path).toBe(
    base + "/role-assignments/assignment/revoke",
  );
  expect(state.writes[1].body).toEqual({ expected_revision: 1 });
});
it.each([{ tenant_id: "foreign" }, { scope: "tenant" }])(
  "never presents a foreign or tenant-scoped custom role %#",
  async (change) => {
    const invalid = {
      ...role,
      kind: "custom",
      tenant_id: "tenant",
      role_id: "foreign-custom",
      ...change,
    };
    const state = await setup({
      list: (catalog) =>
        catalog === "roles"
          ? { items: [invalid], next_cursor: null }
          : undefined,
    });
    await ready();
    expect(
      screen.queryByRole("button", { name: "Approver" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Role identifier: foreign-custom"),
    ).not.toBeInTheDocument();
    expect(state.writes).toHaveLength(0);
  },
);
it("clears selected custom-role identity details when project access is lost", async () => {
  const custom: AccessRole = {
    ...role,
    kind: "custom",
    tenant_id: "tenant",
    role_id: "custom-review",
    revision: 3,
  };
  const state = await setup({
    list: (catalog) =>
      catalog === "roles" ? { items: [custom], next_cursor: null } : undefined,
  });
  await selectGroup();
  fireEvent.click(screen.getByRole("button", { name: "Approver" }));
  expect(
    within(screen.getByRole("region", { name: "Grant review" })).getByText(
      "Role identifier: custom-review",
    ),
  ).toBeVisible();
  const denied = view();
  denied.project_permissions!.permissions = [];
  state.setIdentity(denied);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current access and lists" }),
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("region", { name: "Grant review" }),
    ).not.toBeInTheDocument(),
  );
  expect(
    screen.queryByText("Role identifier: custom-review"),
  ).not.toBeInTheDocument();
  expect(state.writes).toHaveLength(0);
});
