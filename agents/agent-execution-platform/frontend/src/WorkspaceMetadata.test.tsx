import { createHash } from "node:crypto";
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
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceMetadata } from "./WorkspaceMetadata";
import { ProductLanding } from "./ProductLanding";
import type { SessionView } from "./lib/contracts";
import { createSessionClient } from "./lib/session";
import type { CloudWorkspace } from "./lib/workspaces";
import type { Assessment, Specification } from "./lib/workspace-specifications";
import {
  validateWorkspace,
  validateWorkspaceCreated,
  validateWorkspacePage,
  workspacePath,
  workspaceSubmission,
  workspaceSuspendCommand,
} from "./lib/workspaces";

const base = "/v1/tenants/tenant-one/projects/project-one/workspaces";
const expiry = "2099-01-01T00:00:00Z";
const scope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
type Write = {
  key: string | null;
  body: { name: string };
  headers: Headers;
  path: string;
};
type Permissions = NonNullable<
  SessionView["project_permissions"]
>["permissions"];
function json(value: unknown, status = 200, expires?: string, headers = {}) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
      ...headers,
    },
  });
}
function record(overrides: Partial<CloudWorkspace> = {}): CloudWorkspace {
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    owner_principal_id: scope.principal,
    cloud_workspace_id: "workspace-one",
    name: "Private preparation",
    visibility: "private",
    state: "active",
    head_revision_id: null,
    accepted_specification_head: null,
    capability_selection_revision: 1,
    lifecycle_revision: 0,
    created_at: "2026-12-03T12:00:00Z",
    ...overrides,
  };
}
function archivedRecord(retained: boolean): CloudWorkspace {
  return record({
    state: "archived",
    lifecycle_revision: 1,
    head_revision_id: retained ? "retained-files" : null,
    accepted_specification_head: retained
      ? {
          specification_id: "retained-specification",
          revision: 1,
          digest: "b".repeat(64),
        }
      : null,
  });
}
function view(
  project = "project-one",
  permissions: Permissions = [
    "project.view",
    "project.workspaces.read",
    "project.workspaces.create",
  ],
): SessionView {
  return {
    principal_display_name: "Workspace owner",
    tenant_display_name: "Tenant",
    tenant_slug: "example-tenant",
    csrf_token: "fixture-csrf",
    expires_at: expiry,
    principal_id: scope.principal,
    tenant_id: scope.tenant,
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2026-12-03T12:00:00Z",
    reauthentication_due_at: expiry,
    access_state: "active",
    identity_provider_id: "issuer",
    governance_permissions: [],
    project_permissions: {
      application_project_id: project,
      authorization_revision: 1,
      permissions,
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
async function setup(
  options: {
    permissions?: Permissions;
    session?: Partial<SessionView>;
    records?: CloudWorkspace[];
    page?: (url: URL) => Promise<Response>;
    detail?: (url: URL) => Promise<Response>;
    specificationRead?: (url: URL) => Promise<Response>;
    mutate?: (write: Write, call: number) => Promise<Response>;
    landing?: {
      area: "execution" | "support";
      routeProject?: string;
      suspended?: boolean;
    };
  } = {},
) {
  const calls: string[] = [],
    writes: Write[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    calls.push(url.pathname + url.search);
    if (url.pathname === "/v1/session")
      return json({
        ...view(
          url.searchParams.get("application_project_id") ?? "project-one",
          options.permissions,
        ),
        ...options.session,
      });
    if (url.pathname === "/auth/logout")
      return new Response(null, { status: 204 });
    if (!url.pathname.startsWith(base))
      throw new Error(`Unexpected endpoint ${url.pathname}`);
    if (init?.method === "POST") {
      const headers = new Headers(init.headers);
      const write = {
        key: headers.get("Idempotency-Key"),
        body: JSON.parse(String(init.body)) as Write["body"],
        headers,
        path: url.pathname,
      };
      writes.push(write);
      return options.mutate
        ? options.mutate(write, writes.length)
        : json(record({ name: write.body.name }), 201, expiry, {
            Location: `${base}/workspace-one`,
          });
    }
    if (options.specificationRead && url.pathname.includes("/specifications"))
      return options.specificationRead(url);
    if (url.pathname.endsWith("/specifications"))
      return json({ items: [], next_cursor: null });
    if (url.pathname.endsWith("/members"))
      return json({
        tenant_id: scope.tenant,
        application_project_id: scope.project,
        cloud_workspace_id: "workspace-one",
        revision: 0,
        members: [{ principal_id: scope.principal, role: "owner" }],
      });
    if (url.pathname.endsWith("/capability-selection"))
      return json({
        tenant_id: scope.tenant,
        application_project_id: scope.project,
        cloud_workspace_id: "workspace-one",
        revision: 1,
        installation_ids: [],
        tool_selections: [],
        digest: "a".repeat(64),
        denial_generation: 0,
      });
    if (url.pathname !== base)
      return options.detail ? options.detail(url) : json(record());
    return options.page
      ? options.page(url)
      : json({ items: options.records ?? [record()], next_cursor: null });
  };
  const queries = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(queries);
  const client = createSessionClient(queries, fetcher);
  clients.push(client);
  const session = await client.bootstrap(
    options.session?.project_permissions === null ? null : "project-one",
  );
  const refreshAccess = vi.fn(async () => undefined);
  const component = (current = session) => (
    <WorkspaceMetadata
      client={client}
      session={current}
      projectId={
        current.project_permissions?.application_project_id ?? "project-one"
      }
      refreshAccess={refreshAccess}
    />
  );
  const rendered = options.landing
    ? render(
        <MemoryRouter
          initialEntries={[
            `/t/tenant-one/p/${options.landing.routeProject ?? "project-one"}/${options.landing.area}`,
          ]}
        >
          <Routes>
            <Route
              element={
                <Outlet
                  context={{
                    session,
                    selected: "project-one",
                    projects: [
                      {
                        application_project_id: "project-one",
                        tenant_id: "tenant-one",
                        display_name: "Project",
                        status: options.landing.suspended
                          ? "suspended"
                          : "active",
                      },
                    ],
                    client,
                    refreshAccess,
                  }}
                />
              }
            >
              <Route
                path="/t/:tenantId/p/:projectId/:area"
                element={<ProductLanding area={options.landing.area} />}
              />
            </Route>
          </Routes>
        </MemoryRouter>,
      )
    : render(component());
  return { client, calls, writes, session, component, rendered, refreshAccess };
}
function create(name = "New private workspace") {
  fireEvent.change(screen.getByLabelText("Workspace name"), {
    target: { value: name },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Create private workspace" }),
  );
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { resolve, promise };
}

it.each(["suspended", "archived"] as const)(
  "settles a historical create receipt without replacing a list-learned %s workspace",
  async (state) => {
    const historic = record({ name: "New private workspace" });
    const terminal = {
      ...historic,
      state,
      lifecycle_revision: 1,
    };
    const result = await setup({
      permissions: [
        "project.workspaces.read",
        "project.workspaces.create",
        "project.workspaces.write",
      ],
      records: [terminal],
      mutate: async (_write, call) =>
        call === 1
          ? json({}, 503, expiry)
          : json(historic, 201, expiry, {
              Location: workspacePath(scope, historic.cloud_workspace_id),
            }),
    });
    await screen.findByRole("button", { name: historic.name });
    create();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Retry same workspace create",
      }),
    );
    await waitFor(() =>
      expect(result.client.hasUnconfirmedCreate("workspace")).toBe(false),
    );
    expect(
      screen.getByRole("region", { name: "Workspace details" }),
    ).toHaveTextContent(state);
    expect(
      screen.queryByRole("region", { name: "Workspace files" }),
    ).not.toBeInTheDocument();
    expect(result.writes).toHaveLength(2);
    expect(result.writes[1].key).toBe(result.writes[0].key);
  },
);
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

function readySpecification() {
  const proposal: Specification = {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: "workspace-one",
    specification_id: "spec-ready",
    revision: 1,
    source_revision_id: "historical-files",
    requirements_digest: "a".repeat(64),
    design_digest: "b".repeat(64),
    acceptance_ids: ["AC-A"],
    state: "ready",
    digest: "c".repeat(64),
    blocking_codes: [],
  };
  const value = {
    profile: "aep-markdown-review-v1" as const,
    assessment_id: "review-ready",
    proposal: {
      tenant_id: scope.tenant,
      application_project_id: scope.project,
      cloud_workspace_id: "workspace-one",
      specification_id: proposal.specification_id,
      revision: 1,
      digest: proposal.digest,
    },
    preview_digest: "d".repeat(64),
    review: {
      dispositions: [
        {
          requirement_id: "REQ-A",
          disposition: "included" as const,
          rationale: null,
          replacement_requirement_ids: [],
        },
      ],
      questions: [],
      external_normative_dependencies: [],
      review_statement: {
        text: "Explicit human review",
        anchors: [
          {
            document: "requirements" as const,
            start_byte: 0,
            end_byte: 10,
            source_digest: proposal.requirements_digest,
            sha256: "e".repeat(64),
          },
        ],
      },
    },
    blocking_codes: [],
    reviewer: { tenant_id: scope.tenant, principal_id: scope.principal },
    created_at: "2026-12-04T00:00:00.000001Z",
  };
  function ordered(value: unknown): unknown {
    if (Array.isArray(value)) return value.map(ordered);
    return value !== null && typeof value === "object"
      ? Object.fromEntries(
          Object.entries(value)
            .sort()
            .map(([key, item]) => [key, ordered(item)]),
        )
      : value;
  }
  const assessment: Assessment = {
    ...value,
    digest: createHash("sha256")
      .update(JSON.stringify(ordered(value)))
      .digest("hex"),
  };
  return { proposal, assessment };
}

it.each([true, false])(
  "threads independent acceptance permission %s through Files and refreshes metadata without publishing files",
  async (accept) => {
    const data = readySpecification();
    const specBase = `${base}/workspace-one/specifications`;
    let accepted = false,
      metadataReads = 0;
    const prior = {
      specification_id: "prior-specification",
      revision: 1,
      digest: "f".repeat(64),
    };
    const current = {
      specification_id: data.proposal.specification_id,
      revision: 1,
      digest: data.proposal.digest,
    };
    const t = await setup({
      permissions: [
        "project.view",
        "project.workspaces.read",
        "project.specifications.read",
        ...(accept
          ? ["project.specifications.accept" as const]
          : ["project.specifications.write" as const]),
      ],
      specificationRead: async (url) =>
        url.pathname.endsWith("/readiness-assessment")
          ? json(data.assessment)
          : json({
              items: [
                { ...data.proposal, state: accepted ? "accepted" : "ready" },
              ],
              next_cursor: null,
            }),
      detail: async (url) => {
        if (url.pathname.endsWith("/files"))
          return json({ items: [], next_cursor: null });
        metadataReads++;
        return json(
          record({
            accepted_specification_head: accepted
              ? current
              : metadataReads > 2
                ? prior
                : null,
          }),
        );
      },
      mutate: async (write) => {
        expect(write.path).toBe(`${specBase}/spec-ready/accept`);
        expect(write.body).toEqual({
          expected_revision: 1,
          digest: data.proposal.digest,
          readiness_assessment_id: data.assessment.assessment_id,
          readiness_assessment_digest: data.assessment.digest,
          expected_accepted_head: prior,
        });
        accepted = true;
        return json({ ...data.proposal, state: "accepted" }, 201, expiry, {
          Location: specBase,
        });
      },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Private preparation" }),
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Select specification spec-ready",
      }),
    );
    await screen.findByRole("region", { name: "Stored final assessment" });
    if (accept) {
      fireEvent.click(
        screen.getByRole("button", { name: "Accept specification" }),
      );
      await screen.findByText(/Specification acceptance confirmed/);
      await screen.findByText("Accepted specification recorded");
      expect(metadataReads).toBe(4);
      expect(screen.getByText("No file revision")).toBeInTheDocument();
      expect(t.writes).toHaveLength(1);
    } else {
      expect(
        screen.queryByRole("button", { name: "Accept specification" }),
      ).toBeNull();
      expect(t.writes).toHaveLength(0);
    }
  },
);

it("recovers the parent accepted head after a settled receipt and failed metadata refresh without another POST", async () => {
  const data = readySpecification();
  const specBase = `${base}/workspace-one/specifications`;
  let accepted = false,
    failedRead = false;
  const t = await setup({
    permissions: [
      "project.view",
      "project.workspaces.read",
      "project.specifications.read",
      "project.specifications.accept",
    ],
    specificationRead: async (url) =>
      url.pathname.endsWith("/readiness-assessment")
        ? json(data.assessment)
        : json({
            items: [
              { ...data.proposal, state: accepted ? "accepted" : "ready" },
            ],
            next_cursor: null,
          }),
    detail: async (url) => {
      if (url.pathname.endsWith("/files"))
        return json({ items: [], next_cursor: null });
      if (accepted && !failedRead) {
        failedRead = true;
        return json({}, 503);
      }
      return json(
        record({
          accepted_specification_head: accepted
            ? {
                specification_id: data.proposal.specification_id,
                revision: 1,
                digest: data.proposal.digest,
              }
            : null,
        }),
      );
    },
    mutate: async () => {
      accepted = true;
      return json({ ...data.proposal, state: "accepted" }, 201, expiry, {
        Location: specBase,
      });
    },
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Private preparation" }),
  );
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Select specification spec-ready",
    }),
  );
  await screen.findByRole("region", { name: "Stored final assessment" });
  fireEvent.click(screen.getByRole("button", { name: "Accept specification" }));
  await screen.findByText(/Refresh saved drafts to view current state/);
  expect(screen.getByText("No accepted specification")).toBeInTheDocument();
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  expect(
    screen.queryByRole("button", {
      name: "Retry same specification acceptance",
    }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh specification drafts" }),
  );
  await screen.findByText("Accepted specification recorded");
  expect(screen.getByText("Accepted spec-ready")).toBeInTheDocument();
  expect(t.writes).toHaveLength(1);
  expect(t.writes[0]!.path).toBe(`${specBase}/spec-ready/accept`);
});

it("lists and opens only the current owner's metadata with bounded pagination", async () => {
  const second = record({
    cloud_workspace_id: "workspace-two",
    name: "Second preparation",
  });
  const result = await setup({
    page: async (url) =>
      json({
        items: [url.searchParams.has("cursor") ? second : record()],
        next_cursor: url.searchParams.has("cursor") ? null : "opaque +/ cursor",
      }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Private preparation" }),
  );
  const detail = await screen.findByRole("region", {
    name: "Workspace details",
  });
  expect(within(detail).getByText("Private")).toBeInTheDocument();
  expect(within(detail).getByText("No file revision")).toBeInTheDocument();
  expect(
    within(detail).getByText("No accepted specification"),
  ).toBeInTheDocument();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Next workspaces" }),
    ).toBeEnabled(),
  );
  fireEvent.click(screen.getByRole("button", { name: "Next workspaces" }));
  await screen.findByRole("button", { name: "Second preparation" });
  expect(result.calls).toEqual([
    "/v1/session?application_project_id=project-one",
    `${base}?limit=50`,
    `${base}/workspace-one`,
    `${base}/workspace-one/members`,
    `${base}/workspace-one/capability-selection`,
    `${base}/workspace-one`,
    `${base}/workspace-one/files?limit=50`,
    `${base}?limit=50&cursor=opaque+%2B%2F+cursor`,
  ]);
  expect(result.writes).toHaveLength(0);
});

it.each(["read", "create"] as const)(
  "keeps workspace %s permission independent",
  async (permission) => {
    const result = await setup({
      permissions: [`project.workspaces.${permission}`],
    });
    if (permission === "read") {
      await screen.findByRole("button", { name: "Private preparation" });
      expect(screen.queryByLabelText("Workspace name")).toBeNull();
      expect(result.writes).toHaveLength(0);
    } else {
      expect(result.calls).toHaveLength(1);
      create();
      await screen.findByText(
        "Private workspace created. No work has started.",
      );
      expect(result.calls).toEqual([
        "/v1/session?application_project_id=project-one",
        base,
      ]);
      expect(
        screen.queryByRole("region", { name: "Workspace details" }),
      ).toBeNull();
      expect(
        screen.queryByRole("button", { name: "Refresh workspaces" }),
      ).toBeNull();
    }
  },
);

it.each([
  {
    permissions: ["project.view"],
    session: { governance_permissions: ["tenant.projects.manage"] },
  },
  {
    session: {
      access_state: "awaiting_assignment" as const,
      project_permissions: null,
    },
  },
  { landing: { area: "support" as const } },
  { landing: { area: "execution" as const, suspended: true } },
  { landing: { area: "execution" as const, routeProject: "foreign-project" } },
] satisfies NonNullable<Parameters<typeof setup>[0]>[])(
  "does not query workspace data without the exact active execution scope %j",
  async (options) => {
    const result = await setup(options);
    expect(
      screen.queryByRole("region", { name: "Private workspaces" }),
    ).toBeNull();
    expect(result.calls).toHaveLength(1);
  },
);

it("connects the private metadata panel to the existing execution route", async () => {
  await setup({ landing: { area: "execution" } });
  await screen.findByRole("button", { name: "Private preparation" });
  expect(
    screen.getByRole("region", { name: "Private workspaces" }),
  ).toBeInTheDocument();
});

it.each([
  { tenant_id: "foreign-tenant" },
  { application_project_id: "foreign-project" },
  { owner_principal_id: "peer" },
  { cloud_workspace_id: "../private" },
  { created_at: "2026-02-30T00:00:00Z" },
  { lifecycle_revision: 9007199254740992 },
  { visibility: "public" },
  { extra: true },
])(
  "rejects an invalid or foreign workspace projection %j",
  async (overrides) => {
    await setup({
      page: async () =>
        json({ items: [{ ...record(), ...overrides }], next_cursor: null }),
    });
    await screen.findByText(
      "Workspaces are unavailable. Refresh current access to try again.",
    );
    expect(
      screen.queryByRole("button", { name: "Private preparation" }),
    ).toBeNull();
  },
);

it.each([false, true])(
  "accepts archived revision-one metadata with retained content %s without accepting it as creation or suspension",
  (retained) => {
    const archived = archivedRecord(retained);
    if (archived.accepted_specification_head)
      Object.freeze(archived.accepted_specification_head);
    Object.freeze(archived);
    expect(validateWorkspace(archived, scope, "workspace-one")).toEqual(
      archived,
    );
    expect(
      validateWorkspacePage(
        { items: [archived], next_cursor: null },
        scope,
        null,
      ),
    ).toEqual({ items: [archived], next_cursor: null });
    expect(() =>
      validateWorkspaceCreated(archived, scope, archived.name),
    ).toThrow();
    expect(() => workspaceSuspendCommand(archived)).toThrow();
  },
);

it.each([
  { tenant_id: "foreign-tenant" },
  { application_project_id: "foreign-project" },
  { owner_principal_id: "peer" },
  { cloud_workspace_id: "another-workspace" },
  { visibility: "shared" },
  { lifecycle_revision: -1 },
  { lifecycle_revision: 0.5 },
  { lifecycle_revision: true },
  { lifecycle_revision: 9007199254740992 },
  { extra: true },
])(
  "keeps archived metadata bound to its private owner, identity and valid revision %j",
  (overrides) => {
    expect(() =>
      validateWorkspace(
        { ...archivedRecord(true), ...overrides },
        scope,
        "workspace-one",
      ),
    ).toThrow();
  },
);

it.each([false, true])(
  "shows archived metadata and retained content %s without workspace mutation controls",
  async (retained) => {
    const archived = archivedRecord(retained);
    const result = await setup({
      permissions: [
        "project.view",
        "project.workspaces.read",
        "project.workspaces.write",
        "project.workspaces.manage",
        "project.specifications.read",
        "project.specifications.write",
        "project.specifications.accept",
      ],
      records: [archived],
      detail: async () => json(archived),
    });
    fireEvent.click(await screen.findByRole("button", { name: archived.name }));
    const detail = await screen.findByRole("region", {
      name: "Workspace details",
    });
    expect(
      within(detail).getByRole("heading", { name: archived.name }),
    ).toBeInTheDocument();
    expect(within(detail).getByText("Private")).toBeInTheDocument();
    expect(within(detail).getByText("archived")).toBeInTheDocument();
    expect(detail.querySelector("time")).toHaveAttribute(
      "datetime",
      archived.created_at,
    );
    expect(
      within(detail).getByText(
        retained ? "File revision recorded" : "No file revision",
      ),
    ).toBeInTheDocument();
    expect(
      within(detail).getByText(
        retained
          ? "Accepted specification recorded"
          : "No accepted specification",
      ),
    ).toBeInTheDocument();
    await within(detail).findByText("Membership revision 0");
    await within(detail).findByText("Selection revision 1");
    expect(
      within(detail).getByRole("region", { name: "Workspace access" }),
    ).toHaveTextContent("You — owner");
    expect(
      screen.queryByRole("region", { name: "Workspace files" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Specification drafts" }),
    ).not.toBeInTheDocument();
    expect(within(detail).queryAllByRole("button")).toEqual([]);
    expect(
      result.calls.filter(
        (path) => path.includes("/files") || path.includes("/specifications"),
      ),
    ).toEqual([]);
    expect(result.writes).toHaveLength(0);
    expect(
      result.client.workspaceLifecycle(archived.cloud_workspace_id),
    ).toBeNull();
  },
);

it.each([
  { response: "detail", lifecycleRevision: 0 },
  { response: "detail", lifecycleRevision: 1 },
  { response: "list", lifecycleRevision: 0 },
  { response: "list", lifecycleRevision: 1 },
] as const)(
  "rejects a later active response after observing archived metadata %j",
  async ({ response, lifecycleRevision }) => {
    const archived = archivedRecord(true);
    const stale = record({ lifecycle_revision: lifecycleRevision });
    let served = archived;
    const result = await setup({
      permissions: [
        "project.view",
        "project.workspaces.read",
        "project.workspaces.write",
        "project.workspaces.manage",
        "project.specifications.read",
        "project.specifications.write",
        "project.specifications.accept",
      ],
      page: async () => json({ items: [served], next_cursor: null }),
      detail: async () => json(served),
    });
    const open = await screen.findByRole("button", { name: archived.name });
    fireEvent.click(open);
    const detail = await screen.findByRole("region", {
      name: "Workspace details",
    });
    expect(within(detail).getByText("archived")).toBeInTheDocument();
    await within(detail).findByText("Selection revision 1");
    await waitFor(() => expect(open).toBeEnabled());

    // Both are valid wire records; the learned lifecycle observation rejects
    // the older revision and the contradictory state at the same revision.
    expect(validateWorkspace(stale, scope, "workspace-one")).toEqual(stale);
    served = stale;
    fireEvent.click(
      response === "detail"
        ? open
        : screen.getByRole("button", { name: "Refresh workspaces" }),
    );
    await screen.findByText(
      "This workspace view is unavailable. Refresh current access to try again.",
    );
    expect(
      screen.queryByRole("region", { name: "Workspace details" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Workspace files" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Review workspace suspension" }),
    ).not.toBeInTheDocument();
    expect(result.writes).toHaveLength(0);

    // A subsequent valid observation can restore the read-only archive view.
    served = archived;
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    const recovered = await screen.findByRole("region", {
      name: "Workspace details",
    });
    expect(within(recovered).getByText("archived")).toBeInTheDocument();
    expect(
      within(recovered).getByText("File revision recorded"),
    ).toBeInTheDocument();
    expect(
      within(recovered).getByText("Accepted specification recorded"),
    ).toBeInTheDocument();
    expect(within(recovered).queryAllByRole("button")).toEqual([]);
    expect(result.writes).toHaveLength(0);
    expect(
      result.client.workspaceLifecycle(archived.cloud_workspace_id),
    ).toBeNull();
  },
);

it("rejects a wrong detail identity and older lifecycle or capability projections", async () => {
  let detail = record({ cloud_workspace_id: "another-workspace" });
  const result = await setup({
    records: [
      record({ lifecycle_revision: 2, capability_selection_revision: 3 }),
    ],
    detail: async () => json(detail),
  });
  const button = await screen.findByRole("button", {
    name: "Private preparation",
  });
  for (const value of [
    detail,
    record({ lifecycle_revision: 1, capability_selection_revision: 3 }),
    record({ lifecycle_revision: 2, capability_selection_revision: 2 }),
  ]) {
    detail = value;
    fireEvent.click(button);
    await screen.findByText(
      "This workspace view is unavailable. Refresh current access to try again.",
    );
    await waitFor(() => expect(button).toBeEnabled());
    expect(
      screen.queryByRole("region", { name: "Workspace details" }),
    ).toBeNull();
  }
  expect(
    result.calls.filter((path) => path.endsWith("/workspace-one")),
  ).toHaveLength(3);
});

it("rejects duplicate identities, empty continuation pages, and cursor loops", async () => {
  expect(() =>
    validateWorkspacePage(
      { items: [record(), record({ name: "duplicate" })], next_cursor: null },
      scope,
      null,
    ),
  ).toThrow();
  expect(() =>
    validateWorkspacePage({ items: [], next_cursor: "next" }, scope, null),
  ).toThrow();
  await setup({
    page: async (url) =>
      json({
        items: [record()],
        next_cursor:
          url.searchParams.get("cursor") === "second"
            ? "first"
            : url.searchParams.has("cursor")
              ? "second"
              : "first",
      }),
  });
  for (let i = 0; i < 3; i += 1) {
    const button = await screen.findByRole("button", {
      name: "Next workspaces",
    });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
  }
  await screen.findByText(
    "This workspace view is unavailable. Refresh current access to try again.",
  );
});

it("creates one empty private workspace with a frozen name, CSRF token and key", async () => {
  const result = await setup({ records: [] });
  await screen.findByText("No private workspaces found.");
  create("  My preparation  ");
  fireEvent.click(
    screen.getByRole("button", { name: "Create private workspace" }),
  );
  await screen.findByText("Private workspace created. No work has started.");
  expect(result.writes).toHaveLength(1);
  expect(result.writes[0]?.body).toEqual({ name: "  My preparation  " });
  expect(result.writes[0]?.key).toMatch(/^[a-f0-9-]{36}$/);
  expect(result.writes[0]?.headers.get("X-CSRF-Token")).toBe("fixture-csrf");
  expect(result.client.hasUnconfirmedCreate("workspace")).toBe(false);
  expect(
    within(screen.getByRole("region", { name: "Workspace details" })).getByText(
      "No file revision",
    ),
  ).toBeInTheDocument();
});

it.each(["", "  ", "a\0b", "a".repeat(121)])(
  "rejects an invalid create name before dispatch %j",
  async (name) => {
    const result = await setup({ permissions: ["project.workspaces.create"] });
    create(name);
    await screen.findByText(
      "Enter a non-empty workspace name of at most 120 characters.",
    );
    expect(result.writes).toHaveLength(0);
    expect(result.client.hasUnconfirmedCreate("workspace")).toBe(false);
  },
);

it("accepts the schema's Unicode character limit and encodes path identities", () => {
  expect(workspaceSubmission("😀".repeat(120)).name).toHaveLength(240);
  expect(
    workspacePath({ ...scope, project: "project #?" }, "workspace #?"),
  ).toContain("/projects/project%20%23%3F/workspaces/workspace%20%23%3F");
});

it.each([413, 422])(
  "allows correction after a definitive initial HTTP %s rejection",
  async (status) => {
    const result = await setup({
      permissions: ["project.workspaces.create"],
      mutate: async () => json({}, status),
    });
    create();
    await screen.findByText(
      "The workspace was not created. Check its name before submitting again.",
    );
    expect(
      screen.getByRole("button", { name: "Create private workspace" }),
    ).toBeEnabled();
    expect(result.client.hasUnconfirmedCreate("workspace")).toBe(false);
  },
);

it("retries only explicitly with the exact key and payload after unreadable success", async () => {
  const result = await setup({
    permissions: ["project.workspaces.create"],
    mutate: async (write, call) =>
      call === 1
        ? new Response("{", {
            headers: {
              Date: new Date().toUTCString(),
              "Idempotency-Key-Expires-At": expiry,
            },
          })
        : json(record({ name: write.body.name }), 201, expiry),
  });
  create();
  const retry = await screen.findByRole("button", {
    name: "Retry same workspace create",
  });
  expect(retry).toBeEnabled();
  expect(result.writes).toHaveLength(1);
  expect(screen.getByLabelText("Workspace name")).toBeDisabled();
  fireEvent.click(retry);
  await screen.findByText("Private workspace created. No work has started.");
  expect(result.writes).toHaveLength(2);
  expect(result.writes[1]?.key).toBe(result.writes[0]?.key);
  expect(result.writes[1]?.body).toEqual(result.writes[0]?.body);
});

it.each([
  "transport",
  "missing-date",
  "expired",
  "wrong-location",
  "wrong-body",
])(
  "keeps ambiguous %s create outcomes guarded without automatic resend",
  async (failure) => {
    const result = await setup({
      permissions: ["project.workspaces.create"],
      mutate: async (write) => {
        if (failure === "transport") throw new Error("lost response");
        if (failure === "missing-date")
          return new Response("{", {
            headers: { "Idempotency-Key-Expires-At": expiry },
          });
        if (failure === "expired") return json({}, 503, "2000-01-01T00:00:00Z");
        if (failure === "wrong-location")
          return json(record({ name: write.body.name }), 201, undefined, {
            Location: "/v1/foreign",
          });
        return json(
          record({
            name: write.body.name,
            head_revision_id: "unexpected-file",
          }),
          201,
        );
      },
    });
    create();
    expect(
      await screen.findByRole("button", {
        name: "Retry same workspace create",
      }),
    ).toBeDisabled();
    expect(result.writes).toHaveLength(1);
    expect(result.client.hasUnconfirmedCreate("workspace")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Create private workspace" }),
    ).toBeDisabled();
  },
);

it.each(["pagehide", "pageshow", "visibilitychange"])(
  "invalidates a retry window on %s without resolving uncertainty",
  async (event) => {
    const result = await setup({
      permissions: ["project.workspaces.create"],
      mutate: async () => json({}, 503, expiry),
    });
    create();
    const retry = await screen.findByRole("button", {
      name: "Retry same workspace create",
    });
    expect(retry).toBeEnabled();
    fireEvent(
      event === "visibilitychange" ? document : window,
      new Event(event),
    );
    expect(retry).toBeDisabled();
    expect(result.client.hasUnconfirmedCreate("workspace")).toBe(true);
  },
);

it("does not resolve an earlier uncertain create from a retry rejection or matching list entry", async () => {
  const result = await setup({
    records: [record({ name: "New private workspace" })],
    mutate: async (_write, call) => json({}, call === 1 ? 503 : 422, expiry),
  });
  await screen.findByRole("button", { name: "New private workspace" });
  create();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry same workspace create" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Retry same workspace create" }),
    ).toBeDisabled(),
  );
  expect(result.client.hasUnconfirmedCreate("workspace")).toBe(true);
  result.rendered.unmount();
  render(result.component());
  await screen.findByText(
    "An earlier workspace create is still unconfirmed. New creates remain paused in this project for this session.",
  );
  expect(
    screen.getByRole("button", { name: "Create private workspace" }),
  ).toBeDisabled();
  expect(result.writes).toHaveLength(2);
});

it("retains the scoped pause after access refresh, without retaining a retry payload", async () => {
  const result = await setup({
    mutate: async () => {
      throw new Error("lost response");
    },
  });
  await screen.findByRole("button", { name: "Private preparation" });
  create();
  await screen.findByRole("button", { name: "Retry same workspace create" });
  let next!: SessionView;
  await act(async () => {
    next = await result.client.bootstrap("project-one");
  });
  expect(
    screen.queryByRole("button", { name: "Private preparation" }),
  ).toBeNull();
  result.rendered.unmount();
  render(result.component({ ...next, authorization_revision: 2 }));
  await screen.findByText(
    "An earlier workspace create is still unconfirmed. New creates remain paused in this project for this session.",
  );
  expect(screen.getByLabelText("Workspace name")).toHaveValue("");
  expect(
    screen.queryByRole("button", { name: "Retry same workspace create" }),
  ).toBeNull();
  expect(result.writes).toHaveLength(1);
});

it("allows validated late success to resolve only its marker after navigation", async () => {
  const response = deferred<Response>();
  const result = await setup({
    permissions: ["project.workspaces.create"],
    mutate: () => response.promise,
  });
  create();
  result.rendered.unmount();
  render(result.component());
  expect(
    screen.getByRole("button", { name: "Create private workspace" }),
  ).toBeDisabled();
  await act(async () => {
    response.resolve(
      json(record({ name: "New private workspace" }), 201, expiry),
    );
  });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Create private workspace" }),
    ).toBeEnabled(),
  );
  expect(
    screen.queryByText("Private workspace created. No work has started."),
  ).toBeNull();
  expect(result.writes).toHaveLength(1);
});

it("clears protected data and create uncertainty at explicit signout", async () => {
  const result = await setup({
    mutate: async () => {
      throw new Error("lost response");
    },
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Private preparation" }),
  );
  await screen.findByRole("region", { name: "Workspace details" });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Create private workspace" }),
    ).toBeEnabled(),
  );
  create();
  await screen.findByRole("button", { name: "Retry same workspace create" });
  await act(async () => {
    await result.client.logout();
  });
  expect(
    screen.queryByRole("region", { name: "Workspace details" }),
  ).toBeNull();
  const next = await result.client.bootstrap("project-one");
  result.rendered.unmount();
  render(result.component(next));
  expect(
    screen.getByRole("button", { name: "Create private workspace" }),
  ).toBeEnabled();
  expect(result.client.hasUnconfirmedCreate("workspace")).toBe(false);
});

it("requires exact initial creation state rather than trusting any valid workspace", () => {
  for (const changed of [
    { lifecycle_revision: 1 },
    { capability_selection_revision: 2 },
    { state: "archived" as const },
    { name: "other-name" },
  ]) {
    expect(() =>
      validateWorkspaceCreated(record(changed), scope, "Private preparation"),
    ).toThrow();
  }
});

it("passes independent specification permissions without requiring workspace writes", async () => {
  const t = await setup({
    permissions: [
      "project.view",
      "project.workspaces.read",
      "project.specifications.read",
    ],
  });
  await screen.findByRole("button", { name: "Private preparation" });
  fireEvent.click(screen.getByRole("button", { name: "Private preparation" }));
  await screen.findByRole("region", { name: "Specification drafts" });
  expect(
    screen.getByRole("button", { name: "Refresh specification drafts" }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "New specification draft" }),
  ).toBeNull();
  await waitFor(() =>
    expect(t.calls.some((path) => path.includes("/specifications?"))).toBe(
      true,
    ),
  );
});

it("does not discover workspaces from specification permission alone", async () => {
  const t = await setup({
    permissions: ["project.view", "project.specifications.write"],
  });
  expect(
    screen.queryByRole("region", { name: "Private workspaces" }),
  ).toBeNull();
  expect(t.calls.filter((path) => path.startsWith(base))).toEqual([]);
});

it("keeps workspace-specific controls distinct and resets suspension review on selection", async () => {
  const errors = vi.spyOn(console, "error");
  const second = record({
    cloud_workspace_id: "workspace-two",
    name: "Second preparation",
  });
  const { writes } = await setup({
    records: [record(), second],
    permissions: [
      "project.view",
      "project.workspaces.read",
      "project.workspaces.manage",
    ],
    detail: async (url) =>
      url.pathname.endsWith("/files")
        ? json({ items: [], next_cursor: null })
        : json(url.pathname.endsWith("workspace-two") ? second : record()),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Private preparation" }),
  );
  await screen.findByRole("region", { name: "Workspace files" });
  fireEvent.click(
    await screen.findByRole("button", { name: "Review workspace suspension" }),
  );
  await screen.findByRole("button", { name: "Confirm workspace suspension" });
  fireEvent.click(screen.getByRole("button", { name: "Second preparation" }));
  const detail = await screen.findByRole("region", {
    name: "Workspace details",
  });
  await within(detail).findByText("Second preparation");
  expect(
    screen.queryByRole("button", { name: "Confirm workspace suspension" }),
  ).toBeNull();
  expect(
    screen.getByRole("button", { name: "Review workspace suspension" }),
  ).toBeVisible();
  expect(screen.getByRole("region", { name: "Workspace files" })).toBeVisible();
  expect(writes).toEqual([]);
  expect(
    errors.mock.calls.some(([message]) => String(message).includes("same key")),
  ).toBe(false);
});
