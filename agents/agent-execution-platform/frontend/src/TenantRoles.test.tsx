import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useState } from "react";
import { createMemoryRouter, Outlet } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { TenantRoles } from "./TenantRoles";
import { createSessionClient } from "./lib/session";
import { federationSession } from "./test/federation-fixtures";
import type { AccessRole } from "./lib/project-access";

const base = "/v1/tenants/tenant-one/access/roles",
  route = "/t/tenant-one/settings/roles";
const custom: AccessRole = {
  tenant_id: "tenant-one",
  role_id: "role-one",
  name: "Readers",
  kind: "custom",
  scope: "project",
  permissions: ["case.read"],
  revision: 3,
};
const builtin: AccessRole = {
  tenant_id: null,
  role_id: "auditor",
  name: "Auditor",
  kind: "builtin",
  scope: "tenant",
  permissions: ["tenant.audit.read"],
  revision: 1,
};
type Write = {
  path: string;
  key: string | null;
  body: Record<string, unknown>;
};
const owners: (() => void)[] = [];
afterEach(() => {
  cleanup();
  owners.splice(0).forEach((close) => close());
});
function json(value: unknown, status = 200, location?: string, retry = false) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(location ? { Location: location } : {}),
      ...(retry
        ? {
            "Idempotency-Key-Expires-At": new Date(
              Date.now() + 60_000,
            ).toISOString(),
          }
        : {}),
    },
  });
}
async function setup(
  options: {
    reply?: (write: Write, index: number) => Promise<Response> | Response;
    refreshFails?: boolean;
    foreign?: boolean;
  } = {},
) {
  const queries = new QueryClient();
  const view = federationSession(["tenant.access.manage"]);
  view.project_permissions = null;
  let roles = [structuredClone(custom), structuredClone(builtin)];
  const writes: Write[] = [],
    reads: string[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const path = String(input);
    if (path === "/v1/session") return json(view);
    if (init?.method === "POST") {
      const write = {
        path,
        key: new Headers(init.headers).get("Idempotency-Key"),
        body: JSON.parse(String(init.body)),
      };
      writes.push(write);
      if (options.reply) return options.reply(write, writes.length);
      view.authorization_revision += 1;
      if (path.endsWith("/delete")) {
        roles = roles.filter((r) => r.role_id !== "role-one");
        return json(
          {
            resource_id: "role-one",
            revision: 4,
            authorization_revision: view.authorization_revision,
          },
          200,
          base + "/role-one",
        );
      }
      const value: AccessRole = {
        tenant_id: view.tenant_id,
        role_id: path === base ? "role-created" : "role-one",
        kind: "custom",
        name: String(write.body.name),
        scope: write.body.scope as "project",
        permissions: write.body.permissions as AccessRole["permissions"],
        revision: path === base ? 1 : 4,
      };
      roles = [...roles.filter((r) => r.role_id !== value.role_id), value];
      return json(value, 200, base + "/" + value.role_id);
    }
    reads.push(path);
    return json({ items: roles, next_cursor: null });
  };
  const client = createSessionClient(queries, fetcher);
  const initial = await client.bootstrap(null);
  let replace = (_value: typeof initial) => {};
  const refreshTenantAccess = vi.fn(async () => {
    if (options.refreshFails) throw new Error("Declared refresh fault");
    replace(await client.bootstrap(null));
  });
  function Harness() {
    const [session, setSession] = useState(initial);
    replace = setSession;
    return (
      <Outlet
        context={{
          session,
          client,
          selected: "",
          projects: [],
          refreshAccess: vi.fn(),
          refreshTenantAccess,
        }}
      />
    );
  }
  const router = createMemoryRouter(
    [
      {
        element: <Harness />,
        children: [
          { path: "/t/:tenantId/settings/roles", element: <TenantRoles /> },
          { path: "/away", element: <p>Away</p> },
        ],
      },
    ],
    { initialEntries: [options.foreign ? "/t/foreign/settings/roles" : route] },
  );
  render(
    <QueryClientProvider client={queries}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  owners.push(() => {
    router.dispose();
    client.dispose();
    queries.clear();
  });
  if (!options.foreign)
    await screen.findByRole("option", { name: "Readers · project · custom" });
  return { client, router, writes, reads, view, refreshTenantAccess };
}
function reviewCreate() {
  fireEvent.change(screen.getByLabelText("Role name"), {
    target: { value: "New readers" },
  });
  fireEvent.click(screen.getByRole("checkbox", { name: "case.read" }));
  fireEvent.click(screen.getByRole("button", { name: "Review new role" }));
}
function submit() {
  fireEvent.click(screen.getByRole("button", { name: "Confirm role change" }));
}

it("creates only after explicit review, refreshes authority, and keeps builtins immutable", async () => {
  const app = await setup();
  fireEvent.change(screen.getByLabelText("Current role"), {
    target: { value: "auditor" },
  });
  expect(screen.getByLabelText("Role name")).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Review role deletion" }),
  ).toBeNull();
  fireEvent.change(screen.getByLabelText("Current role"), {
    target: { value: "" },
  });
  reviewCreate();
  expect(app.writes).toHaveLength(0);
  submit();
  await screen.findByRole("option", { name: "New readers · project · custom" });
  expect(app.writes).toHaveLength(1);
  expect(app.writes[0].body).toEqual({
    name: "New readers",
    scope: "project",
    permissions: ["case.read"],
  });
  expect(app.refreshTenantAccess).toHaveBeenCalledOnce();
  expect(app.client.hasUnconfirmedCreate("tenant-access")).toBe(false);
});
it("updates and deletes the exact selected revision after review", async () => {
  const app = await setup();
  fireEvent.change(screen.getByLabelText("Current role"), {
    target: { value: "role-one" },
  });
  fireEvent.change(screen.getByLabelText("Role name"), {
    target: { value: "Changed" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review role changes" }));
  submit();
  await screen.findByRole("option", { name: "Changed · project · custom" });
  expect(app.writes[0]).toMatchObject({
    path: base + "/role-one",
    body: { expected_revision: 3, name: "Changed" },
  });
});
it("deletes only after an explicit deletion review", async () => {
  const app = await setup();
  fireEvent.change(screen.getByLabelText("Current role"), {
    target: { value: "role-one" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review role deletion" }));
  expect(app.writes).toHaveLength(0);
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm role deletion" }),
  );
  await waitFor(() => expect(app.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(app.writes[0]).toMatchObject({
    path: base + "/role-one/delete",
    body: { expected_revision: 3 },
  });
});
it("a first conflict is refused and requires fresh access and review", async () => {
  const app = await setup({ reply: () => json({}, 409) });
  reviewCreate();
  submit();
  await screen.findByText(/role changed or still has assignments/);
  expect(app.client.tenantRole()).toBeNull();
  expect(screen.getByLabelText("Role name")).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh tenant access" }),
  );
  await waitFor(() => expect(screen.getByLabelText("Role name")).toBeEnabled());
  expect(app.writes).toHaveLength(1);
});
it("malformed success survives navigation and blocks other tenant-access changes", async () => {
  const app = await setup({
    reply: () => json({}, 200, base + "/role-created", true),
  });
  reviewCreate();
  submit();
  await screen.findByText(/earlier role change remains unconfirmed/);
  expect(() => app.client.beginCreate("tenant-access")).toThrow();
  await act(async () => {
    await app.router.navigate("/away");
  });
  await act(async () => {
    await app.router.navigate(route);
  });
  await screen.findByText(/original request body is no longer available/);
  expect(
    screen.queryByRole("button", { name: "Retry original role change" }),
  ).toBeNull();
  expect(app.writes).toHaveLength(1);
});
it("retries only the exact original body and key after explicit action", async () => {
  const app = await setup({
    reply: (write, index) =>
      index === 1
        ? json({}, 200, base + "/role-created", true)
        : json(
            {
              ...custom,
              role_id: "role-created",
              name: write.body.name,
              permissions: write.body.permissions,
              revision: 1,
            },
            200,
            base + "/role-created",
          ),
  });
  reviewCreate();
  submit();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry original role change" }),
  );
  await waitFor(() => expect(app.refreshTenantAccess).toHaveBeenCalledOnce());
  expect(app.writes).toHaveLength(2);
  expect(app.writes[1]).toEqual(app.writes[0]);
});
it("a denied retry preserves the earlier unknown attempt", async () => {
  const app = await setup({
    reply: (_write, index) =>
      index === 1 ? json({}, 200, base + "/role-created", true) : json({}, 409),
  });
  reviewCreate();
  submit();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry original role change" }),
  );
  await waitFor(() => expect(app.writes).toHaveLength(2));
  expect(app.client.tenantRole()).not.toBeNull();
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "Retry original role change" }),
    ).toBeNull(),
  );
});
it("page lifecycle changes prevent a late reply from restoring a retry window", async () => {
  let resolve!: (value: Response) => void;
  const reply = new Promise<Response>((done) => {
    resolve = done;
  });
  const app = await setup({ reply: () => reply });
  reviewCreate();
  submit();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  fireEvent(window, new Event("pagehide"));
  await act(async () => resolve(json({}, 200, base + "/role-created", true)));
  await screen.findByText(/earlier role change remains unconfirmed/);
  expect(
    screen.queryByRole("button", { name: "Retry original role change" }),
  ).toBeNull();
});
it("confirmed command with failed access refresh pauses writes without inventing uncertainty", async () => {
  const app = await setup({ refreshFails: true });
  reviewCreate();
  submit();
  await screen.findByText(
    /Role change confirmed, but current access could not be refreshed/,
  );
  expect(app.client.tenantRole()).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Confirm role change" }),
  ).toBeNull();
});
it("a foreign tenant route performs no role reads or writes", async () => {
  const app = await setup({ foreign: true });
  await screen.findByText(/unavailable for your current tenant access/);
  expect(app.reads).toEqual([]);
  expect(app.writes).toEqual([]);
});
