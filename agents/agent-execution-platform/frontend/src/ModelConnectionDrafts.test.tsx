import { authoringDigest } from "./lib/authoring-digest";
import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ModelConnectionDrafts } from "./ModelConnectionDrafts";
import { ModelConnectionDisable } from "./ModelConnectionDisable";
import { FirstCommitAction } from "./test/first-commit-action";
import { ProductLanding } from "./ProductLanding";
import type { SessionView } from "./lib/contracts";
import type { ModelConnectionContracts } from "./lib/model-connections";
import { createSessionClient } from "./lib/session";

type Connection = ModelConnectionContracts["ModelConnection"];
type Settings = ModelConnectionContracts["ModelConnectionSettings"];
type Write = {
  key: string | null;
  path: string;
  headers: Headers;
  body:
    | ModelConnectionContracts["ModelConnectionCreate"]
    | ModelConnectionContracts["ModelConnectionRevision"];
};
const expiry = "2099-01-01T00:00:00Z";
const tenantBase = "/v1/tenants/tenant-one/model-connections";
const projectBase =
  "/v1/tenants/tenant-one/projects/project-one/model-connections";
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
const json = (
  value: unknown,
  status = 200,
  expires?: string,
  location?: string,
) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
      ...(location ? { Location: location } : {}),
    },
  });
function settings(kind: "managed" | "self_hosted" = "managed"): Settings {
  return {
    name: "Saved model",
    environment_id: "environment-explicit",
    provider_profile_id: "profile-explicit",
    provider_metadata:
      kind === "managed"
        ? {
            kind,
            provider_project_ref: "provider-project-explicit",
            region: "region-explicit",
            billing_owner_ref: "billing-explicit",
          }
        : {
            kind,
            locality: "locality-explicit",
            budget_owner_ref: "budget-explicit",
          },
  };
}
function candidate(value: Settings) {
  return { settings: value, candidate_digest: authoringDigest(value) };
}
function record(
  owner: "tenant" | "project" = "project",
  revision = 1,
): Connection {
  return {
    connection_id: "connection-one",
    tenant_id: "tenant-one",
    application_project_id: owner === "project" ? "project-one" : null,
    owner_scope: owner,
    revision,
    ...candidate(settings()),
    credential_connection_id: "credential-reference",
    credential_generation: null,
    active_revision: null,
    state: "draft",
    blocking_codes: ["provider_not_qualified"],
  };
}
function view(
  project: string | null,
  permissions: string[] = [
    "project.view",
    "project.models.read",
    "project.models.manage",
    "project.credentials.manage",
  ],
  governance: string[] = ["tenant.models.manage", "tenant.credentials.manage"],
) {
  return {
    principal_display_name: "Model author",
    tenant_display_name: "Draft tenant",
    tenant_slug: "example-tenant",
    csrf_token: "fixture-csrf",
    expires_at: expiry,
    principal_id: "person-one",
    tenant_id: "tenant-one",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2098-01-01T00:00:00Z",
    reauthentication_due_at: expiry,
    access_state: "active",
    identity_provider_id: "issuer-one",
    governance_permissions: governance,
    project_permissions: project
      ? {
          application_project_id: project,
          authorization_revision: 1,
          permissions,
        }
      : null,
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
    project?: string | null;
    permissions?: string[];
    governance?: string[];
    records?: Connection[];
    page?: (url: URL) => Promise<Response>;
    get?: (url: URL) => Promise<Response>;
    operation?: () => Promise<Response>;
    mutate?: (write: Write, call: number) => Promise<Response>;
    landing?: "execution" | "support" | "overview";
  } = {},
) {
  const projectId =
    options.project === undefined ? "project-one" : options.project;
  let records = options.records ?? [record(), record("tenant")];
  const writes: Write[] = [],
    calls: string[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    calls.push(url.pathname + url.search);
    if (url.pathname === "/v1/session")
      return json(
        view(
          url.searchParams.get("application_project_id"),
          options.permissions,
          options.governance,
        ),
      );
    if (
      !/^\/v1\/tenants\/tenant-one\/(?:projects\/project-(?:one|two)\/)?model-connections(?:\/connection-one(?:\/(?:revisions|disable))?|\/operations\/disable-one)?$/.test(
        url.pathname,
      )
    )
      throw new Error(`Unexpected endpoint ${url.pathname}`);
    const owner = url.pathname.includes("/projects/") ? "project" : "tenant";
    if (url.pathname.includes("/operations/")) return options.operation!();
    if (init?.method === "POST") {
      const headers = new Headers(init.headers);
      const write: Write = {
        key: headers.get("Idempotency-Key"),
        path: url.pathname,
        headers,
        body: JSON.parse(String(init.body)) as Write["body"],
      };
      writes.push(write);
      if (options.mutate) return options.mutate(write, writes.length);
      const previous = records.find((item) => item.owner_scope === owner);
      const saved = {
        ...(previous ?? record(owner)),
        revision:
          "expected_revision" in write.body
            ? write.body.expected_revision + 1
            : 1,
        ...candidate(write.body.settings),
      };
      records = [
        ...records.filter((item) => item.owner_scope !== owner),
        saved,
      ];
      return json(saved, previous ? 200 : 201, expiry);
    }
    if (url.pathname.endsWith("/connection-one"))
      return options.get
        ? options.get(url)
        : json(records.find((item) => item.owner_scope === owner));
    return options.page
      ? options.page(url)
      : json({
          items: records.filter((item) => item.owner_scope === owner),
          next_cursor: null,
        });
  };
  const queries = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(queries);
  const client = createSessionClient(queries, fetcher);
  clients.push(client);
  const session = await client.bootstrap(projectId);
  const refreshAccess = vi.fn(async () => undefined);
  const component = (
    current: SessionView = session,
    selected: string | null = projectId,
  ) => (
    <ModelConnectionDrafts
      client={client}
      session={current}
      projectId={selected}
      refreshAccess={refreshAccess}
    />
  );
  const rendered = options.landing
    ? render(
        <MemoryRouter
          initialEntries={[
            projectId
              ? `/t/tenant-one/p/${projectId}/${options.landing === "overview" ? "execution" : options.landing}`
              : "/",
          ]}
        >
          <Routes>
            <Route
              element={
                <Outlet
                  context={{
                    session,
                    selected: projectId ?? "",
                    projects: projectId
                      ? [
                          {
                            application_project_id: projectId,
                            tenant_id: "tenant-one",
                            display_name: "Draft project",
                            status: "active",
                          },
                        ]
                      : [],
                    client,
                    refreshAccess,
                  }}
                />
              }
            >
              <Route path="/" element={<ProductLanding />} />
              <Route
                path="/t/:tenantId/p/:projectId/execution"
                element={<ProductLanding area="execution" />}
              />
              <Route
                path="/t/:tenantId/p/:projectId/support"
                element={<ProductLanding area="support" />}
              />
            </Route>
          </Routes>
        </MemoryRouter>,
      )
    : render(component());
  return {
    ...rendered,
    component,
    client,
    session,
    writes,
    calls,
    refreshAccess,
  };
}
function choose(owner: "tenant" | "project" = "project") {
  fireEvent.change(screen.getByRole("combobox", { name: "Connection owner" }), {
    target: { value: owner },
  });
}
async function open(owner: "tenant" | "project" = "project") {
  choose(owner);
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved model · revision 1" }),
  );
  await screen.findByRole("textbox", { name: "Connection name" });
}
function edit(label: string, value: string) {
  fireEvent.change(screen.getByRole("textbox", { name: label }), {
    target: { value },
  });
}
function fill(kind: "managed" | "self_hosted" = "managed") {
  fireEvent.change(screen.getByRole("combobox", { name: "Provider type" }), {
    target: { value: kind },
  });
  edit("Connection name", "New model");
  edit("Environment reference", "environment-explicit");
  edit("Provider profile reference", "profile-explicit");
  if (kind === "managed") {
    edit("Provider project reference", "provider-project-explicit");
    edit("Region", "region-explicit");
    edit("Billing owner reference", "billing-explicit");
  } else {
    edit("Locality", "locality-explicit");
    edit("Budget owner reference", "budget-explicit");
  }
}
function save(create = false) {
  fireEvent.click(screen.getByRole("button", { name: "Review model draft" }));
  fireEvent.click(
    screen.getByRole("button", {
      name: create ? "Save model draft" : "Save model revision",
    }),
  );
}
it("keeps the first model connection disablement review open", async () => {
  const fixture = view("project-one");
  const cache = new QueryClient();
  caches.push(cache);
  const client = createSessionClient(cache, async () => json(fixture));
  clients.push(client);
  const current = await client.bootstrap("project-one");
  render(
    <FirstCommitAction button="Review model connection disable">
      <ModelConnectionDisable
        session={current}
        client={client}
        candidate={record()}
        blocked={false}
        onConfirmed={vi.fn(async () => undefined)}
      />
    </FirstCommitAction>,
  );
  expect(
    screen.getByRole("button", { name: "Confirm model connection disable" }),
  ).toBeEnabled();
});

afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

it("offers model credential staging for a visible project draft without model-management permission", async () => {
  await setup({
    permissions: ["project.models.read", "project.credentials.manage"],
  });
  await open();
  expect(screen.getByLabelText("Model API key")).toHaveAttribute(
    "type",
    "password",
  );
  expect(
    screen.queryByRole("button", { name: "Review model draft" }),
  ).not.toBeInTheDocument();
});

it("keeps model credential input out of read-only draft views", async () => {
  await setup({ permissions: ["project.models.read"] });
  await open();
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
});

it("requires an explicit owner and keeps tenant model management independent of project membership", async () => {
  const app = await setup({
    project: null,
    governance: ["tenant.models.manage"],
    landing: "overview",
  });
  expect(
    screen.getByRole("combobox", { name: "Connection owner" }),
  ).toHaveValue("");
  expect(
    screen.queryByRole("option", { name: "Current project" }),
  ).not.toBeInTheDocument();
  expect(app.calls).toHaveLength(1);
  await open("tenant");
  expect(app.calls.some((path) => path.startsWith(tenantBase))).toBe(true);
  expect(app.calls.some((path) => path.includes("/projects/"))).toBe(false);
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeEnabled();
});

it.each(["execution", "support"] as const)(
  "exposes model access in %s without agent permissions",
  async (landing) => {
    const app = await setup({ landing, governance: [] });
    await open();
    expect(app.calls.filter((path) => path.includes("/agents"))).toEqual([]);
    expect(
      screen.getByRole("textbox", { name: "Connection name" }),
    ).toBeEnabled();
  },
);

it.each(["managed", "self_hosted"] as const)(
  "creates a %s tenant draft using only explicit references without credential authority",
  async (kind) => {
    const app = await setup({
      project: null,
      records: [],
      governance: ["tenant.models.manage"],
    });
    choose("tenant");
    await screen.findByText("No model connections in this scope.");
    fireEvent.click(
      screen.getByRole("button", { name: "New model connection" }),
    );
    expect(screen.getByRole("combobox", { name: "Provider type" })).toHaveValue(
      "",
    );
    expect(
      screen.getByRole("textbox", { name: "Environment reference" }),
    ).toHaveValue("");
    fill(kind);
    save(true);
    await screen.findByText(
      "Model draft revision 1 saved. No provider contacted.",
    );
    expect(app.writes).toHaveLength(1);
    expect(app.writes[0]?.path).toBe(tenantBase);
    expect(app.writes[0]?.body).toEqual({
      settings: { ...settings(kind), name: "New model" },
    });
    expect(app.writes[0]?.headers.get("X-CSRF-Token")).toBe("fixture-csrf");
    expect(app.writes[0]?.headers.get("X-AEP-Contract-Identity")).toHaveLength(
      64,
    );
    expect(app.writes[0]?.key).toBeTruthy();
    expect(
      screen.queryByText("No model connections in this scope."),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: "Connection name" }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh saved connections" }),
    );
    await screen.findByRole("button", { name: "New model · revision 1" });
    expect(
      app.calls.some((path) => /credentials|probe|activate/.test(path)),
    ).toBe(false);
  },
);

it("keeps project readers read-only and hides models from unauthorized users", async () => {
  const app = await setup({
    governance: [],
    permissions: ["project.view", "project.models.read"],
  });
  await open();
  expect(
    screen.queryByRole("button", { name: "New model connection" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  app.rerender(
    app.component({
      ...app.session,
      project_permissions: {
        ...app.session.project_permissions!,
        permissions: ["project.view"],
      },
    }),
  );
  expect(
    screen.queryByRole("region", { name: "Model connections" }),
  ).not.toBeInTheDocument();
  expect(app.writes).toEqual([]);
});

it("allows a project create grant without issuing unauthorized list requests", async () => {
  const app = await setup({
    governance: [],
    permissions: ["project.models.manage"],
    records: [],
  });
  choose();
  expect(
    screen.getByText(
      "Your current access does not include viewing saved connections.",
    ),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "New model connection" }));
  fill();
  save(true);
  await screen.findByText(
    "Model draft revision 1 saved. No provider contacted.",
  );
  expect(
    app.calls.filter(
      (path) => path !== "/v1/session?application_project_id=project-one",
    ),
  ).toEqual([projectBase]);
});

it.each([
  ["project.models.read", "project.models.manage"],
  ["project.models.read", "project.credentials.manage"],
])(
  "requires both management grants for revision (%s)",
  async (...permissions) => {
    const app = await setup({ governance: [], permissions });
    await open();
    expect(
      screen.getByRole("textbox", { name: "Connection name" }),
    ).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Review model draft" }),
    ).not.toBeInTheDocument();
    expect(app.writes).toEqual([]);
  },
);

it("revises with CAS, changes metadata branch exactly, and preserves the active predecessor", async () => {
  const initial = {
    ...record(),
    active_revision: 1,
    revision: 2,
    credential_generation: 7,
  };
  const app = await setup({ records: [initial] });
  choose();
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved model · revision 2" }),
  );
  await screen.findByRole("textbox", { name: "Connection name" });
  fill("self_hosted");
  save();
  await screen.findByText(
    "Model draft revision 3 saved. No provider contacted.",
  );
  expect(app.writes[0]?.path).toBe(`${projectBase}/connection-one/revisions`);
  expect(app.writes[0]?.body).toEqual({
    expected_revision: 2,
    settings: { ...settings("self_hosted"), name: "New model" },
  });
  expect(
    screen.getByText("Active revision: 1. Saving a draft leaves it unchanged."),
  ).toBeVisible();
  fireEvent.click(
    screen.getByRole("button", { name: "Load latest model revision" }),
  );
  await screen.findByRole("textbox", { name: "Locality" });
  expect(
    screen.queryByRole("textbox", { name: "Provider project reference" }),
  ).not.toBeInTheDocument();
  expect(app.writes).toHaveLength(1);
});

it("uses the same frozen create payload and key after an invalid response with a valid retry window", async () => {
  const app = await setup({
    records: [],
    mutate: async (write, call) =>
      call === 1
        ? json({ invalid: true }, 201, expiry)
        : json({ ...record(), ...candidate(write.body.settings) }, 201, expiry),
  });
  choose();
  fireEvent.click(screen.getByRole("button", { name: "New model connection" }));
  fill();
  save(true);
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry this model save" }),
  );
  await screen.findByText(
    "Model draft revision 1 saved. No provider contacted.",
  );
  expect(app.writes).toHaveLength(2);
  expect(app.writes[1]?.key).toBe(app.writes[0]?.key);
  expect(app.writes[1]?.body).toEqual(app.writes[0]?.body);
});

it("keeps an uncertain create locked when no timing metadata exists, even if a matching draft is listed", async () => {
  let created = false;
  const app = await setup({
    records: [],
    page: async () =>
      json({
        items: created
          ? [
              {
                ...record(),
                ...candidate({ ...settings(), name: "New model" }),
              },
            ]
          : [],
        next_cursor: null,
      }),
    mutate: async () => {
      created = true;
      throw new TypeError("Transport lost");
    },
  });
  choose();
  fireEvent.click(screen.getByRole("button", { name: "New model connection" }));
  fill();
  save(true);
  await screen.findByText(
    "This save could not be confirmed. Reconcile the saved connection before submitting again.",
  );
  expect(
    screen.queryByRole("button", { name: "Retry this model save" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh saved connections" }),
  );
  await screen.findByText(/Current list records cannot establish its outcome/);
  expect(
    screen.getByRole("button", { name: "New model · revision 1" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it("keeps an unconfirmed create paused after an owner round trip without retaining its form", async () => {
  let created: Connection | null = null;
  const app = await setup({
    records: [],
    page: async (url) =>
      json({
        items: created && url.pathname === projectBase ? [created] : [],
        next_cursor: null,
      }),
    mutate: async (write) => {
      created = { ...record(), ...candidate(write.body.settings) };
      return json({ unreadable: true }, 201, expiry);
    },
  });
  choose();
  fireEvent.click(screen.getByRole("button", { name: "New model connection" }));
  fill();
  save(true);
  await screen.findByRole("button", { name: "Retry this model save" });
  choose("tenant");
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeEnabled();
  choose();
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("textbox", { name: "Connection name" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Retry this model save" }),
  ).not.toBeInTheDocument();
  await screen.findByRole("button", { name: "New model · revision 1" });
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh saved connections" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh saved connections" }),
    ).toBeEnabled(),
  );
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it("isolates an unconfirmed create from another project and restores its pause on return", async () => {
  const app = await setup({
    records: [],
    mutate: async () => json({ unreadable: true }, 201),
  });
  choose();
  fireEvent.click(screen.getByRole("button", { name: "New model connection" }));
  fill();
  save(true);
  await screen.findByText(
    "This save could not be confirmed. Reconcile the saved connection before submitting again.",
  );
  let refreshed = app.session;
  await act(async () => {
    refreshed = await app.client.bootstrap("project-two");
  });
  app.rerender(app.component(refreshed, "project-two"));
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeEnabled();
  await act(async () => {
    refreshed = await app.client.bootstrap("project-one");
  });
  app.rerender(app.component(refreshed));
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it("keeps an unconfirmed create paused after unchanged-session access refresh and component remount", async () => {
  const app = await setup({
    records: [],
    mutate: async () => {
      throw new TypeError("Lost create response");
    },
  });
  choose();
  fireEvent.click(screen.getByRole("button", { name: "New model connection" }));
  fill();
  save(true);
  await screen.findByText(
    "This save could not be confirmed. Reconcile the saved connection before submitting again.",
  );
  let refreshed = app.session;
  await act(async () => {
    refreshed = await app.client.bootstrap("project-one");
  });
  app.rerender(app.component(refreshed));
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  app.unmount();
  render(app.component(refreshed));
  choose();
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it.each([true, false])(
  "resolves an in-flight create after owner reentry only for a validated late success (%s)",
  async (valid) => {
    let release!: (response: Response) => void;
    const app = await setup({
      records: [],
      mutate: async () =>
        new Promise<Response>((resolve) => {
          release = resolve;
        }),
    });
    choose();
    fireEvent.click(
      screen.getByRole("button", { name: "New model connection" }),
    );
    fill();
    save(true);
    await waitFor(() => expect(release).toBeTypeOf("function"));
    choose("tenant");
    choose();
    expect(
      screen.getByRole("button", { name: "New model connection" }),
    ).toBeDisabled();
    await act(async () =>
      release(
        json(
          valid
            ? { ...record(), ...candidate(app.writes[0]!.body.settings) }
            : { unreadable: true },
          201,
          expiry,
        ),
      ),
    );
    if (valid)
      expect(
        screen.getByRole("button", { name: "New model connection" }),
      ).toBeEnabled();
    else
      expect(
        screen.getByRole("button", { name: "New model connection" }),
      ).toBeDisabled();
    expect(
      screen.queryByRole("textbox", { name: "Connection name" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Model draft revision 1 saved/),
    ).not.toBeInTheDocument();
    expect(app.writes).toHaveLength(1);
  },
);

it("retains in-flight uncertainty when access refresh cancels delivery of the late response", async () => {
  let release!: (response: Response) => void;
  const app = await setup({
    records: [],
    mutate: async () =>
      new Promise<Response>((resolve) => {
        release = resolve;
      }),
  });
  choose();
  fireEvent.click(screen.getByRole("button", { name: "New model connection" }));
  fill();
  save(true);
  await waitFor(() => expect(release).toBeTypeOf("function"));
  let refreshed = app.session;
  await act(async () => {
    refreshed = await app.client.bootstrap("project-one");
  });
  app.rerender(app.component(refreshed));
  await act(async () =>
    release(
      json(
        { ...record(), ...candidate(app.writes[0]!.body.settings) },
        201,
        expiry,
      ),
    ),
  );
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it.each([403, 422])(
  "does not clear original create uncertainty after a later retry receives HTTP %s",
  async (status) => {
    const app = await setup({
      records: [],
      mutate: async (_write, call) =>
        call === 1 ? json({ unreadable: true }, 201, expiry) : json({}, status),
    });
    choose();
    fireEvent.click(
      screen.getByRole("button", { name: "New model connection" }),
    );
    fill();
    save(true);
    fireEvent.click(
      await screen.findByRole("button", { name: "Retry this model save" }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    if (status === 403) {
      await screen.findByRole("alert");
      let refreshed = app.session;
      await act(async () => {
        refreshed = await app.client.bootstrap("project-one");
      });
      app.rerender(app.component(refreshed));
    } else {
      await screen.findByText(
        "This save could not be confirmed. Reconcile the saved connection before submitting again.",
      );
      choose("tenant");
      choose();
    }
    expect(
      screen.getByRole("button", { name: "New model connection" }),
    ).toBeDisabled();
    expect(app.writes[1]?.key).toBe(app.writes[0]?.key);
    expect(app.writes[1]?.body).toEqual(app.writes[0]?.body);
  },
);

it.each([403, 422])(
  "clears the create pause for an initial pre-effect HTTP %s rejection",
  async (status) => {
    const app = await setup({
      records: [],
      mutate: async () => json({}, status),
    });
    choose();
    fireEvent.click(
      screen.getByRole("button", { name: "New model connection" }),
    );
    fill();
    save(true);
    if (status === 403) {
      await screen.findByRole("alert");
      let refreshed = app.session;
      await act(async () => {
        refreshed = await app.client.bootstrap("project-one");
      });
      app.rerender(app.component(refreshed));
    } else {
      await screen.findByText(
        "The model draft was rejected. Refresh current access and saved metadata before reviewing again.",
      );
      choose("tenant");
      choose();
    }
    expect(
      screen.getByRole("button", { name: "New model connection" }),
    ).toBeEnabled();
    expect(app.writes).toHaveLength(1);
  },
);

it("handles a revision conflict by loading a newer authoritative revision before another save", async () => {
  let gets = 0;
  const app = await setup({
    get: async () => json(record("project", ++gets === 1 ? 1 : 2)),
    mutate: async (write, call) =>
      call === 1
        ? json({}, 409, expiry)
        : json(
            { ...record("project", 3), ...candidate(write.body.settings) },
            200,
            expiry,
          ),
  });
  await open();
  edit("Connection name", "Conflicting edit");
  save();
  await screen.findByText(/The model draft was rejected/);
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Retry this model save" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Load latest model revision" }),
  );
  await screen.findByText("Revision 2 · draft");
  expect(screen.getByRole("textbox", { name: "Connection name" })).toHaveValue(
    "Saved model",
  );
  edit("Connection name", "Reviewed edit");
  save();
  await screen.findByText(
    "Model draft revision 3 saved. No provider contacted.",
  );
  expect(app.writes[1]?.body).toMatchObject({ expected_revision: 2 });
  expect(app.writes[1]?.key).not.toBe(app.writes[0]?.key);
});

it.each([413, 422])(
  "restores editable values after a definitive HTTP %s rejection",
  async (status) => {
    const app = await setup({ mutate: async () => json({}, status, expiry) });
    await open();
    edit("Connection name", "Keep this edit");
    save();
    await screen.findByText(
      "The model draft was rejected. Refresh current access and saved metadata before reviewing again.",
    );
    expect(
      screen.getByRole("textbox", { name: "Connection name" }),
    ).toHaveValue("Keep this edit");
    expect(
      screen.getByRole("textbox", { name: "Connection name" }),
    ).toBeEnabled();
    expect(
      screen.queryByText(/Save outcome unconfirmed/),
    ).not.toBeInTheDocument();
    expect(app.writes).toHaveLength(1);
  },
);

it("rejects an older projection after a successful save", async () => {
  const app = await setup({ get: async () => json(record()) });
  await open();
  edit("Connection name", "Newest name");
  save();
  await screen.findByText(
    "Model draft revision 2 saved. No provider contacted.",
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Load latest model revision" }),
  );
  await screen.findByText("The latest model connection could not be loaded.");
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeDisabled();
  expect(screen.getByRole("textbox", { name: "Connection name" })).toHaveValue(
    "Newest name",
  );
  expect(app.writes).toHaveLength(1);
});

it("clears protected draft details on teardown and reloads an unchanged session after refresh", async () => {
  const app = await setup();
  await open();
  let refreshed = app.session;
  await act(async () => {
    refreshed = await app.client.bootstrap("project-one");
  });
  expect(
    screen.queryByRole("textbox", { name: "Connection name" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current access" }),
  );
  expect(app.refreshAccess).toHaveBeenCalledOnce();
  app.rerender(app.component(refreshed));
  await screen.findByRole("button", { name: "Saved model · revision 1" });
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("suppresses late results from a previous owner", async () => {
  let release!: (response: Response) => void;
  const app = await setup({
    get: async (url) =>
      url.pathname.startsWith(projectBase)
        ? new Promise<Response>((resolve) => {
            release = resolve;
          })
        : json({
            ...record("tenant", 2),
            ...candidate({ ...settings(), name: "Tenant-only model" }),
          }),
  });
  choose();
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved model · revision 1" }),
  );
  await waitFor(() => expect(release).toBeTypeOf("function"));
  choose("tenant");
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved model · revision 1" }),
  );
  await screen.findByRole("textbox", { name: "Connection name" });
  await act(async () => release(json(record())));
  expect(screen.getByRole("textbox", { name: "Connection name" })).toHaveValue(
    "Tenant-only model",
  );
  expect(app.writes).toEqual([]);
});

it("suppresses late bodies after project scope changes", async () => {
  let release!: (response: Response) => void;
  const app = await setup({
    get: async () =>
      new Promise<Response>((resolve) => {
        release = resolve;
      }),
    page: async (url) =>
      json({
        items: url.pathname.includes("project-two") ? [] : [record()],
        next_cursor: null,
      }),
  });
  choose();
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved model · revision 1" }),
  );
  await waitFor(() => expect(release).toBeTypeOf("function"));
  let refreshed = app.session;
  await act(async () => {
    refreshed = await app.client.bootstrap("project-two");
  });
  app.rerender(app.component(refreshed, "project-two"));
  await screen.findByText("No model connections in this scope.");
  await act(async () => release(json(record())));
  expect(
    screen.queryByRole("textbox", { name: "Connection name" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("Saved model")).not.toBeInTheDocument();
});

it("clears the form on contract mismatch and never exposes a mutation replay", async () => {
  const app = await setup({
    mutate: async () =>
      new Response(JSON.stringify({ status: 409, code: "contract_mismatch" }), {
        status: 409,
        headers: {
          "Content-Type": "application/problem+json",
          Date: new Date().toUTCString(),
          "Idempotency-Key-Expires-At": expiry,
        },
      }),
  });
  await open();
  save();
  await screen.findByRole("alert");
  expect(
    screen.queryByRole("article", { name: "Model connection draft" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Retry this model save" }),
  ).not.toBeInTheDocument();
  expect(app.writes).toHaveLength(1);
});

it("revokes a pending retry when the page lifecycle is interrupted", async () => {
  const app = await setup({
    mutate: async () => json({ invalid: true }, 200, expiry),
  });
  await open();
  save();
  await screen.findByRole("button", { name: "Retry this model save" });
  act(() => window.dispatchEvent(new Event("pagehide")));
  expect(
    screen.queryByRole("button", { name: "Retry this model save" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "New model connection" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it.each(["foreign", "extra", "wrong-branch"])(
  "rejects %s runtime responses before displaying settings",
  async (mode) => {
    const bad =
      mode === "foreign"
        ? { ...record(), tenant_id: "tenant-other" }
        : mode === "extra"
          ? { ...record(), secret: "unexpected" }
          : {
              ...record(),
              settings: {
                ...settings(),
                provider_metadata: {
                  kind: "self_hosted",
                  region: "wrong-branch",
                },
              },
            };
    await setup({
      page: async () => json({ items: [bad], next_cursor: null }),
    });
    choose();
    await screen.findByText(
      "Model connections are unavailable. Refresh current access to try again.",
    );
    expect(
      screen.queryByRole("button", { name: "Saved model · revision 1" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Refresh current access" }),
    ).toBeVisible();
  },
);

it("paginates using server cursors and rejects a repeated cursor", async () => {
  const app = await setup({
    page: async (url) =>
      json({
        items: [record()],
        next_cursor: url.searchParams.get("cursor") ?? "opaque-cursor",
      }),
  });
  choose();
  fireEvent.click(
    await screen.findByRole("button", { name: "Next model connections" }),
  );
  await screen.findByText("Saved connections could not be refreshed.");
  expect(app.calls).toContain(`${projectBase}?limit=50&cursor=opaque-cursor`);
});

it.each([".", ".."])(
  "rejects the URL dot-segment identity %s before offering navigation",
  async (identity) => {
    const app = await setup({
      records: [{ ...record(), connection_id: identity }],
    });
    choose();
    await screen.findByText(
      "Model connections are unavailable. Refresh current access to try again.",
    );
    expect(
      screen.queryByRole("button", { name: "Saved model · revision 1" }),
    ).not.toBeInTheDocument();
    expect(app.calls.filter((path) => path.startsWith(projectBase))).toEqual([
      `${projectBase}?limit=50`,
    ]);
    expect(app.writes).toEqual([]);
  },
);

it.each([
  ["literal\\u0000", true],
  ["actual\u0000nul", false],
])(
  "checks actual NUL rather than its literal spelling (%s)",
  async (name, allowed) => {
    const app = await setup();
    await open();
    edit("Connection name", String(name));
    fireEvent.click(screen.getByRole("button", { name: "Review model draft" }));
    expect(
      Boolean(screen.queryByRole("button", { name: "Save model revision" })),
    ).toBe(allowed);
    expect(app.writes).toEqual([]);
  },
);

const disableLocation = projectBase + "/operations/disable-one";
const disabledRecord = () => ({
  ...record(),
  state: "disabled" as const,
  blocking_codes: ["connection_disabled"],
});
const disableOperation = () => ({
  operation_id: "disable-one",
  tenant_id: "tenant-one",
  application_project_id: "project-one",
  owner_scope: "project",
  connection_id: "connection-one",
  revision: 1,
  kind: "disable",
  state: "succeeded",
  blocking_codes: [],
  created_at: "2026-01-01T00:00:00Z",
});
const reviewDisable = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "Review model connection disable" }),
  );
const confirmDisable = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm model connection disable" }),
  );
it("reviews the saved connection, excludes unsaved settings, and reads immutable disable status", async () => {
  let current = record();
  const app = await setup({
    get: async () => json(current),
    mutate: async () => {
      current = disabledRecord();
      return json(disableOperation(), 202, expiry, disableLocation);
    },
    operation: async () =>
      json(disableOperation(), 200, undefined, disableLocation),
  });
  await open();
  edit("Connection name", "Unsaved name");
  reviewDisable();
  expect(
    screen.getByRole("region", { name: "Review model connection disable" }),
  ).toHaveTextContent("Candidate digest: " + record().candidate_digest);
  confirmDisable();
  await screen.findByText("Revision 1 · disabled");
  expect(app.writes[0].body).toEqual({
    expected_revision: 1,
    candidate_digest: record().candidate_digest,
  });
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  const status = screen.getByRole("button", {
    name: "Refresh connection disable operation",
  });
  await waitFor(() => expect(status).toBeEnabled());
  fireEvent.click(status);
  await screen.findByText(/Saved disable operation verified/);
  expect(app.writes).toHaveLength(1);
});
it("retains a lost revision outcome after a newer detail read and owner navigation", async () => {
  let reads = 0;
  const app = await setup({
    get: async () => json(record("project", ++reads === 1 ? 1 : 2)),
    mutate: async () => json({}, 503, expiry),
  });
  await open();
  edit("Connection name", "Unknown edit");
  save();
  await screen.findByText(/This save could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Load latest model revision" }),
  );
  await screen.findByText("Revision 2 · draft");
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
  expect(
    screen.getByRole("button", { name: "Review model connection disable" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  choose("tenant");
  choose();
  await open();
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
  expect(
    screen.getByRole("button", { name: "Review model connection disable" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});
it("clears an unsent credential while connection disable is uncertain", async () => {
  const app = await setup({ mutate: async () => json({}, 503, expiry) });
  await open();
  fireEvent.change(screen.getByLabelText("Model API key"), {
    target: { value: "synthetic unsent fixture" },
  });
  reviewDisable();
  confirmDisable();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  expect(screen.getByLabelText("Model API key")).toHaveValue("");
  expect(app.writes[0].path).toBe(projectBase + "/connection-one/disable");
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeDisabled();
});
it("settles an original revision receipt while retaining a newer current head", async () => {
  let reads = 0;
  const saved = {
    ...record("project", 2),
    ...candidate({ ...settings(), name: "Original edit" }),
  };
  const app = await setup({
    get: async () => json(record("project", ++reads === 1 ? 1 : 3)),
    mutate: async (_write, call) =>
      call === 1 ? json({}, 503, expiry) : json(saved, 200, expiry),
  });
  await open();
  edit("Connection name", "Original edit");
  save();
  await screen.findByText(/This save could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Load latest model revision" }),
  );
  await screen.findByText("Revision 3 · draft");
  fireEvent.click(
    screen.getByRole("button", { name: "Retry this model save" }),
  );
  await waitFor(() =>
    expect(app.client.hasUnconfirmedCreate("project-model")).toBe(false),
  );
  expect(screen.getByText("Revision 3 · draft")).toBeInTheDocument();
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeEnabled();
  expect(
    screen.queryByRole("button", { name: "Retry this model save" }),
  ).not.toBeInTheDocument();
  expect(app.writes).toHaveLength(2);
  expect(app.writes[1].body).toEqual(app.writes[0].body);
  expect(app.writes[1].key).toBe(app.writes[0].key);
});
it.each([
  { operation: { ...disableOperation(), revision: 2 } },
  { operation: { ...disableOperation(), connection_id: "foreign" } },
  { operation: { ...disableOperation(), application_project_id: "foreign" } },
  { operation: { ...disableOperation(), kind: "credentials" } },
  { operation: { ...disableOperation(), state: "accepted" } },
  { operation: { ...disableOperation(), blocking_codes: ["unexpected"] } },
  { operation: { ...disableOperation(), unexpected: true } },
  { location: "https://foreign.example.invalid/operation" },
  { location: disableLocation + "?alternate=1" },
  { status: 200 },
])("fences unbound disable acknowledgement %#", async (change) => {
  const app = await setup({
    mutate: async () =>
      json(
        change.operation ?? disableOperation(),
        change.status ?? 202,
        expiry,
        change.location ?? disableLocation,
      ),
  });
  await open();
  reviewDisable();
  confirmDisable();
  await screen.findByText(/Disablement remains unconfirmed/);
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
  expect(screen.getByText("Revision 1 · draft")).toBeInTheDocument();
  expect(app.writes).toHaveLength(1);
});
it.each([202, 409])(
  "retains exact disable request on retry %s",
  async (status) => {
    let current = record();
    const app = await setup({
      get: async () => json(current),
      mutate: async (_write, count) => {
        if (count === 1) return json({}, 503, expiry);
        if (status === 202) current = disabledRecord();
        return json(
          status === 202 ? disableOperation() : {},
          status,
          expiry,
          disableLocation,
        );
      },
    });
    await open();
    reviewDisable();
    confirmDisable();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Retry original model connection disable",
      }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    expect(app.writes[1].body).toEqual(app.writes[0].body);
    expect(app.writes[1].key).toBe(app.writes[0].key);
    await waitFor(() =>
      expect(app.client.hasUnconfirmedCreate("project-model")).toBe(
        status !== 202,
      ),
    );
  },
);
it("invalidates disable retry after lifecycle changes", async () => {
  const app = await setup({ mutate: async () => json({}, 503, expiry) });
  await open();
  reviewDisable();
  confirmDisable();
  const retry = await screen.findByRole("button", {
    name: "Retry original model connection disable",
  });
  act(() => window.dispatchEvent(new Event("pagehide")));
  expect(retry).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});
it("resolves its own late disable acknowledgement after owner navigation", async () => {
  let finish!: (value: Response) => void;
  const app = await setup({
    mutate: async () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await open();
  reviewDisable();
  confirmDisable();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  choose("tenant");
  choose();
  await open();
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
  await act(async () =>
    finish(json(disableOperation(), 202, expiry, disableLocation)),
  );
  await waitFor(() =>
    expect(app.client.hasUnconfirmedCreate("project-model")).toBe(false),
  );
  expect(
    screen.queryByText(/Local model connection disablement confirmed/),
  ).not.toBeInTheDocument();
});
it("fences an older same-revision read when disable confirmation overtakes it", async () => {
  let finish!: (value: Response) => void, stale!: (value: Response) => void;
  let reads = 0;
  const app = await setup({
    get: async () =>
      ++reads === 2
        ? new Promise((resolve) => {
            stale = resolve;
          })
        : json(reads === 1 ? record() : disabledRecord()),
    mutate: async () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await open();
  reviewDisable();
  confirmDisable();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  fireEvent.click(
    screen.getByRole("button", { name: "Load latest model revision" }),
  );
  await waitFor(() => expect(stale).toBeTypeOf("function"));
  await act(async () =>
    finish(json(disableOperation(), 202, expiry, disableLocation)),
  );
  await screen.findByText("Revision 1 · disabled");
  await act(async () => stale(json(record())));
  expect(screen.getByText("Revision 1 · disabled")).toBeInTheDocument();
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(false);
});
it("installs a disabled head learned from the list before settling a historical save receipt", async () => {
  let listed = record();
  const saved = {
    ...record("project", 2),
    ...candidate({ ...settings(), name: "Original edit" }),
  };
  const app = await setup({
    page: async () => json({ items: [listed], next_cursor: null }),
    mutate: async (_write, count) =>
      count === 1 ? json({}, 503, expiry) : json(saved, 200, expiry),
  });
  await open();
  edit("Connection name", "Original edit");
  save();
  await screen.findByText(/This save could not be confirmed/);
  listed = {
    ...saved,
    state: "disabled",
    blocking_codes: ["connection_disabled"],
  };
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh saved connections" }),
  );
  await screen.findByRole("button", { name: "Original edit · revision 2" });
  fireEvent.click(
    screen.getByRole("button", { name: "Retry this model save" }),
  );
  await waitFor(() =>
    expect(app.client.hasUnconfirmedCreate("project-model")).toBe(false),
  );
  expect(screen.getByText("Revision 2 · disabled")).toBeInTheDocument();
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeDisabled();
});

it.each([
  "list",
  "detail",
  "digest",
  "binding",
  "unsafe",
  "invalid-page",
] as const)(
  "rejects a conflicting connection %s before allowing credential input",
  async (stage) => {
    const app = await setup({
      page: async () =>
        json(
          {
            items: [
              stage === "unsafe"
                ? { ...record(), revision: Number.MAX_SAFE_INTEGER + 1 }
                : record(),
              ...(stage === "invalid-page" ? [record()] : []),
            ],
            next_cursor: null,
          },
          stage === "list" ? 206 : 200,
        ),
      get: async () =>
        json(
          stage === "digest"
            ? { ...record(), settings: { ...settings(), name: "Substitution" } }
            : stage === "binding"
              ? { ...record("project", 2), credential_connection_id: "other" }
              : record(),
          stage === "detail" ? 202 : 200,
        ),
    });
    choose();
    if (stage === "list" || stage === "unsafe" || stage === "invalid-page")
      await screen.findByText(/Model connections are unavailable/);
    else {
      fireEvent.click(
        await screen.findByRole("button", { name: "Saved model · revision 1" }),
      );
      await screen.findByText(/latest model connection could not be loaded/);
    }
    expect(screen.queryByLabelText("Model API key")).toBeNull();
    expect(app.writes).toHaveLength(0);
  },
);

it.each([
  { active_revision: 1 },
  { credential_generation: 7 },
  { credential_connection_id: "other" },
  { candidate_digest: "f".repeat(64) },
  { blocking_codes: [] },
])(
  "retains uncertainty when a model connection revision changes %j",
  async (patch) => {
    const app = await setup({
      mutate: async () =>
        json({ ...record("project", 2), ...patch }, 200, expiry),
    });
    await open();
    save();
    await screen.findByText(/This save could not be confirmed/);
    expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Stage model credential" }),
    ).toBeDisabled();
    expect(app.writes).toHaveLength(1);
  },
);

it.each(["save", "disable"] as const)(
  "stops exact connection %s retries on an earlier deadline",
  async (mode) => {
    const app = await setup({
      mutate: async (_w, n) =>
        json({}, 503, n === 1 ? expiry : "2020-01-01T00:00:00Z"),
    });
    await open();
    if (mode === "save") save();
    else {
      reviewDisable();
      confirmDisable();
    }
    const name =
      mode === "save"
        ? "Retry this model save"
        : "Retry original model connection disable";
    const btn = await screen.findByRole("button", { name });
    await act(async () => {
      fireEvent.click(btn);
    });
    const next = screen.queryByRole("button", { name });
    if (next) expect(next).toBeDisabled();
    expect(app.writes).toHaveLength(2);
    expect(app.writes[1].key).toBe(app.writes[0].key);
    expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
  },
);

it("applies a terminal disable receipt when a detail refresh finishes first", async () => {
  let finish!: () => void;
  let current = record();
  const app = await setup({
    mutate: async () => {
      await new Promise<void>((resolve) => {
        finish = resolve;
      });
      current = disabledRecord();
      return json(disableOperation(), 202, expiry, disableLocation);
    },
    get: async () => json(current),
  });
  await open();
  reviewDisable();
  confirmDisable();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  await act(async () => {
    fireEvent.click(
      screen.getByRole("button", { name: "Load latest model revision" }),
    );
  });
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
  await act(async () => finish());
  expect(screen.getByText("Revision 1 · disabled")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeDisabled();
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(false);
  expect(app.writes).toHaveLength(1);
});

it("ignores every member of a rejected duplicate connection page", async () => {
  let first = true;
  const app = await setup({
    page: async () =>
      json({
        items: first
          ? [record()]
          : [record("project", 4), record("project", 4)],
        next_cursor: null,
      }),
  });
  await open();
  first = false;
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh saved connections" }),
  );
  await screen.findByText(/Saved connections could not be refreshed/);
  edit("Connection name", "Uncommitted");
  await act(async () => {
    fireEvent.click(
      screen.getByRole("button", { name: "Load latest model revision" }),
    );
  });
  expect(screen.getByRole("textbox", { name: "Connection name" })).toHaveValue(
    "Saved model",
  );
  expect(app.writes).toHaveLength(0);
});

it("blocks writes and clears unsent input after the list advances the selected connection", async () => {
  let head = record();
  const app = await setup({
    page: async () => json({ items: [head], next_cursor: null }),
    get: async () => json(head),
  });
  await open();
  fireEvent.change(screen.getByLabelText("Model API key"), {
    target: { value: "fixture" },
  });
  head = record("project", 2);
  await act(async () => {
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh saved connections" }),
    );
  });
  expect(screen.getByLabelText("Model API key")).toHaveValue("");
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("textbox", { name: "Connection name" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Review model draft" }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Load latest model revision" }),
  );
  await screen.findByText("Revision 2 · draft");
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeEnabled();
  expect(app.writes).toHaveLength(0);
});
