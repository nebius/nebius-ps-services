import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceAccess } from "./WorkspaceAccess";
import { WorkspaceMetadata } from "./WorkspaceMetadata";
import type { SessionView } from "./lib/contracts";
import { createSessionClient } from "./lib/session";
import type { CloudWorkspace } from "./lib/workspaces";
import { federationSession } from "./test/federation-fixtures";

vi.mock("./WorkspaceFiles", () => ({ WorkspaceFiles: () => null }));
const scope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const base = "/v1/tenants/tenant-one/projects/project-one/workspaces";
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
function view(): SessionView {
  return {
    ...federationSession([]),
    project_permissions: {
      application_project_id: scope.project,
      authorization_revision: 1,
      permissions: ["project.view", "project.workspaces.read"],
    },
  };
}
function workspace(id = "workspace-one"): CloudWorkspace {
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: id,
    owner_principal_id: scope.principal,
    name: id,
    visibility: "private",
    state: "active",
    head_revision_id: null,
    accepted_specification_head: null,
    capability_selection_revision: 3,
    lifecycle_revision: 0,
    created_at: "2026-12-04T12:00:00Z",
  };
}
function members(id = "workspace-one") {
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: id,
    revision: 2,
    members: [
      { principal_id: scope.principal, role: "owner" },
      { principal_id: "person-two", role: "viewer" },
    ],
  };
}
function selection(id = "workspace-one") {
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: id,
    revision: 3,
    installation_ids: [],
    tool_selections: [],
    digest: "b".repeat(64),
    denial_generation: 0,
  };
}
function json(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
async function setup(
  options: {
    session?: SessionView;
    read?: (
      path: string,
      signal: AbortSignal | null | undefined,
    ) => Promise<Response>;
    parent?: boolean;
    create?: boolean;
  } = {},
) {
  const calls: {
    path: string;
    method: string;
    signal: AbortSignal | null | undefined;
  }[] = [];
  const current = options.session ?? view();
  if (options.create)
    current.project_permissions!.permissions.push("project.workspaces.create");
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    const path = url.pathname;
    if (path === "/v1/session") return json(current);
    calls.push({ path, method: init?.method ?? "GET", signal: init?.signal });
    if (options.read) return options.read(path, init?.signal);
    if (init?.method === "POST")
      return json(
        {
          ...workspace("workspace-new"),
          name: "Created workspace",
          capability_selection_revision: 1,
        },
        201,
      );
    if (path === base) return json({ items: [workspace()], next_cursor: null });
    if (path.endsWith("/members")) return json(members());
    if (path.endsWith("/capability-selection")) return json(selection());
    if (path === `${base}/workspace-one`) return json(workspace());
    throw new Error("Unexpected fixture endpoint");
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  const session = await client.bootstrap(
    current.project_permissions?.application_project_id ?? null,
  );
  const element = (s = session, record = workspace(), binding = scope) => (
    <WorkspaceAccess
      client={client}
      session={s}
      scope={binding}
      workspace={record}
    />
  );
  const rendered = render(
    options.parent ? (
      <WorkspaceMetadata
        client={client}
        session={session}
        projectId={scope.project}
        refreshAccess={async () => undefined}
      />
    ) : (
      element()
    ),
  );
  return { ...rendered, client, session, calls, element };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
});

it("reads exact metadata with independent read permission and labels only the current principal You", async () => {
  const trial = await setup();
  expect(await screen.findByText("You — owner")).toBeVisible();
  expect(screen.getByText("person-two — viewer")).toBeVisible();
  expect(await screen.findByText("Selection revision 3")).toBeVisible();
  expect(screen.getByText("No saved installation requests.")).toBeVisible();
  expect(screen.getByText(/do not guarantee/)).toBeVisible();
  expect(trial.calls.map(({ path, method }) => [path, method])).toEqual([
    [`${base}/workspace-one/members`, "GET"],
    [`${base}/workspace-one/capability-selection`, "GET"],
  ]);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
it("shows requested components and exact connection references without claiming runtime readiness", async () => {
  await setup({
    read: async (path) =>
      json(
        path.endsWith("/members")
          ? members()
          : {
              ...selection(),
              installation_ids: ["install-one"],
              tool_selections: [
                {
                  installation_id: "install-one",
                  component_id: "component-one",
                  operation_ids: ["read"],
                  target_scope_ids: ["scope-one"],
                  connection_binding: {
                    connection_id: "connection-one",
                    configuration_revision: 4,
                    principal_binding: "project_service",
                  },
                },
              ],
            },
      ),
  });
  expect(await screen.findByText("component-one")).toBeVisible();
  expect(
    screen.getByText(
      /connection-one, configuration revision 4, project service/,
    ),
  ).toBeVisible();
  expect(screen.getByText("scope-one")).toBeVisible();
  expect(
    screen.queryByRole("button", {
      name: /install|test|activate|execute|share/i,
    }),
  ).not.toBeInTheDocument();
});
it("distinguishes a genuine empty membership from unavailable data", async () => {
  await setup({
    read: async (path) =>
      json(
        path.endsWith("/members") ? { ...members(), members: [] } : selection(),
      ),
  });
  expect(await screen.findByText("No saved members.")).toBeVisible();
  expect(
    screen.queryByText(/Workspace access is unavailable/),
  ).not.toBeInTheDocument();
});
it.each([404, 500])(
  "keeps independent saved selections when membership fails with %s",
  async (status) => {
    await setup({
      read: async (path) =>
        path.endsWith("/members") ? json({}, status) : json(selection()),
    });
    expect(
      await screen.findByText(/Workspace access is unavailable/),
    ).toBeVisible();
    expect(await screen.findByText("Selection revision 3")).toBeVisible();
    expect(screen.queryByText("No saved members.")).not.toBeInTheDocument();
  },
);
it.each([401, 403])(
  "clears both reads on current transport authorization loss %s",
  async (status) => {
    await setup({
      read: async (path) =>
        path.endsWith("/members") ? json({}, status) : json(selection()),
    });
    expect(
      await screen.findByText(/Workspace access is unavailable/),
    ).toBeVisible();
    expect(screen.getByText(/Saved selections are unavailable/)).toBeVisible();
    expect(screen.queryByText("Selection revision 3")).not.toBeInTheDocument();
  },
);
it("rejects a selection that does not match the explicitly selected head", async () => {
  await setup({
    read: async (path) =>
      json(
        path.endsWith("/members") ? members() : { ...selection(), revision: 4 },
      ),
  });
  expect(
    await screen.findByText(/Saved selections are unavailable/),
  ).toBeVisible();
  expect(await screen.findByText("You — owner")).toBeVisible();
  expect(
    screen.queryByText("No saved tool component requests."),
  ).not.toBeInTheDocument();
});
it.each([201, 202])(
  "rejects a non-200 metadata response (%s) without fabricating emptiness",
  async (status) => {
    await setup({
      read: async (path) =>
        json(path.endsWith("/members") ? members() : selection(), status),
    });
    expect(
      await screen.findByText(/Workspace access is unavailable/),
    ).toBeVisible();
    expect(
      await screen.findByText(/Saved selections are unavailable/),
    ).toBeVisible();
    expect(screen.queryByText("No saved members.")).not.toBeInTheDocument();
  },
);
it.each(["permission", "principal", "tenant", "project", "inactive"])(
  "does not read with a mismatched or unavailable %s",
  async (change) => {
    const session = view();
    if (change === "permission")
      session.project_permissions!.permissions = [
        "project.view",
        "project.workspaces.create",
      ];
    if (change === "principal") session.principal_id = "person-other";
    if (change === "tenant") session.tenant_id = "tenant-other";
    if (change === "project")
      session.project_permissions!.application_project_id = "project-other";
    if (change === "inactive") session.access_state = "suspended";
    const trial = await setup({ session });
    expect(trial.calls).toEqual([]);
    expect(
      screen.queryByRole("region", { name: "Workspace access" }),
    ).not.toBeInTheDocument();
  },
);
it("clears old data immediately on loss of read permission", async () => {
  const trial = await setup();
  await screen.findByText("You — owner");
  const session = {
    ...trial.session,
    project_permissions: {
      ...trial.session.project_permissions!,
      permissions: [],
    },
  };
  trial.rerender(trial.element(session));
  expect(screen.queryByText("You — owner")).not.toBeInTheDocument();
});
it.each(["tenant", "project", "principal", "authorization", "head"])(
  "clears displayed metadata before a changed %s can finish reading",
  async (change) => {
    let hold = false;
    const trial = await setup({
      read: async (path) =>
        hold
          ? new Promise(() => undefined)
          : json(path.endsWith("/members") ? members() : selection()),
    });
    await screen.findByText("You — owner");
    await screen.findByText("Selection revision 3");
    hold = true;
    const session = {
      ...trial.session,
      project_permissions: { ...trial.session.project_permissions! },
    };
    const binding = { ...scope };
    const record = workspace();
    if (change === "tenant")
      session.tenant_id = record.tenant_id = binding.tenant = "tenant-two";
    if (change === "project")
      session.project_permissions.application_project_id =
        record.application_project_id =
        binding.project =
          "project-two";
    if (change === "principal")
      session.principal_id =
        record.owner_principal_id =
        binding.principal =
          "person-two";
    if (change === "authorization") session.authorization_revision += 1;
    if (change === "head") record.capability_selection_revision = 4;
    trial.rerender(trial.element(session, record, binding));
    expect(screen.queryByText("You — owner")).not.toBeInTheDocument();
    expect(screen.queryByText("Selection revision 3")).not.toBeInTheDocument();
    expect(screen.getByText("Loading saved selections…")).toBeVisible();
  },
);
it("does not restore old workspace results after a new detail selection", async () => {
  const releases: (() => void)[] = [];
  const trial = await setup({
    read: (path) =>
      path.includes("workspace-one")
        ? new Promise((resolve) =>
            releases.push(() =>
              resolve(
                json(path.endsWith("/members") ? members() : selection()),
              ),
            ),
          )
        : Promise.resolve(
            json(
              path.endsWith("/members")
                ? {
                    ...members("workspace-two"),
                    members: [{ principal_id: "new-person", role: "viewer" }],
                  }
                : selection("workspace-two"),
            ),
          ),
  });
  await waitFor(() => expect(releases).toHaveLength(2));
  trial.rerender(trial.element(trial.session, workspace("workspace-two")));
  expect(await screen.findByText("new-person — viewer")).toBeVisible();
  await act(async () => releases.forEach((release) => release()));
  expect(screen.queryByText("You — owner")).not.toBeInTheDocument();
  expect(trial.calls.slice(0, 2).every((call) => call.signal?.aborted)).toBe(
    true,
  );
});
it("clears data at client teardown and rereads after a verified session refresh", async () => {
  const trial = await setup();
  await screen.findByText("You — owner");
  let session: SessionView;
  await act(async () => {
    session = await trial.client.bootstrap(scope.project);
  });
  expect(screen.queryByText("You — owner")).not.toBeInTheDocument();
  trial.rerender(trial.element(session!));
  expect(await screen.findByText("You — owner")).toBeVisible();
  expect(trial.calls).toHaveLength(4);
});
it("aborts pending reads on unmount", async () => {
  const trial = await setup({ read: async () => new Promise(() => undefined) });
  await waitFor(() => expect(trial.calls).toHaveLength(2));
  trial.unmount();
  expect(trial.calls.every((call) => call.signal?.aborted)).toBe(true);
});
it("only reads metadata after explicit parent detail selection", async () => {
  const trial = await setup({ parent: true });
  const button = await screen.findByRole("button", { name: "workspace-one" });
  expect(trial.calls.map((call) => call.path)).toEqual([base]);
  fireEvent.click(button);
  expect(await screen.findByText("You — owner")).toBeVisible();
  expect(
    within(screen.getByRole("region", { name: "Workspace details" })).getByRole(
      "region",
      { name: "Saved capability selection" },
    ),
  ).toBeVisible();
});
it("restores the parent read view after verified same-authority refresh and requires explicit reselection", async () => {
  const trial = await setup({ parent: true });
  fireEvent.click(await screen.findByRole("button", { name: "workspace-one" }));
  await screen.findByText("You — owner");
  let session: SessionView;
  await act(async () => {
    session = await trial.client.bootstrap(scope.project);
  });
  trial.rerender(
    <WorkspaceMetadata
      client={trial.client}
      session={session!}
      projectId={scope.project}
      refreshAccess={async () => undefined}
    />,
  );
  const button = await screen.findByRole("button", { name: "workspace-one" });
  expect(screen.queryByText("You — owner")).not.toBeInTheDocument();
  expect(
    trial.calls.filter((call) =>
      /\/members$|\/capability-selection$/.test(call.path),
    ),
  ).toHaveLength(2);
  fireEvent.click(button);
  expect(await screen.findByText("You — owner")).toBeVisible();
  expect(
    trial.calls.filter((call) =>
      /\/members$|\/capability-selection$/.test(call.path),
    ),
  ).toHaveLength(4);
});
it.each(["suspended", "no-read"])(
  "keeps the parent closed after a verified %s refresh",
  async (change) => {
    const current = view();
    const trial = await setup({ parent: true, session: current });
    fireEvent.click(
      await screen.findByRole("button", { name: "workspace-one" }),
    );
    await screen.findByText("You — owner");
    const count = trial.calls.length;
    if (change === "suspended") current.access_state = "suspended";
    else
      current.project_permissions!.permissions = [
        "project.view",
        "project.workspaces.create",
      ];
    let session: SessionView;
    await act(async () => {
      session = await trial.client.bootstrap(scope.project);
    });
    trial.rerender(
      <WorkspaceMetadata
        client={trial.client}
        session={session!}
        projectId={scope.project}
        refreshAccess={async () => undefined}
      />,
    );
    expect(screen.queryByText("You — owner")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Workspace details" }),
    ).not.toBeInTheDocument();
    expect(trial.calls).toHaveLength(count);
  },
);
it("does not automatically read access metadata from a create receipt", async () => {
  const trial = await setup({ parent: true, create: true });
  await screen.findByRole("button", { name: "workspace-one" });
  fireEvent.change(screen.getByRole("textbox", { name: /workspace name/i }), {
    target: { value: "Created workspace" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Create private workspace" }),
  );
  await screen.findByText("Private workspace created. No work has started.");
  expect(
    trial.calls.filter((call) =>
      /\/members$|\/capability-selection$/.test(call.path),
    ),
  ).toEqual([]);
});
