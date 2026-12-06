import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import catalog from "../../docs/contracts/agent-templates.json";
import { AgentDrafts } from "./AgentDrafts";
import { createSessionClient } from "./lib/session";
import type { SessionView } from "./lib/contracts";
import type { SpecialistContracts } from "./lib/specialist-contracts";

type Create = SpecialistContracts["AgentDefinitionCreate"];
type Agent = SpecialistContracts["AgentDefinition"];
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
const expiry = "2099-01-01T00:00:00Z";
const base = "/v1/tenants/tenant-one/projects/project-one/agents";
function json(value: unknown, status = 200, timing = true) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...(timing
        ? {
            Date: new Date().toUTCString(),
            "Idempotency-Key-Expires-At": expiry,
          }
        : {}),
    },
  });
}
function view(
  project = "project-one",
  manage = true,
  read = true,
): SessionView {
  return {
    principal_display_name: "Author",
    tenant_display_name: "Tenant",
    csrf_token: "fixture-csrf",
    expires_at: expiry,
    principal_id: "person-one",
    tenant_id: "tenant-one",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2026-01-01T00:00:00Z",
    reauthentication_due_at: expiry,
    access_state: "active",
    identity_provider_id: "issuer-one",
    governance_permissions: [],
    project_permissions: {
      application_project_id: project,
      authorization_revision: 1,
      permissions: [
        "project.view",
        ...(read ? ["project.agents.read"] : []),
        ...(manage ? ["project.agents.manage"] : []),
      ],
    },
    contract_identity: {
      release_id: "fixture",
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
    },
  } as SessionView;
}
function saved(body: Create): Agent {
  return {
    agent_definition_id: "new-agent",
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    revision: 1,
    active_revision: null,
    candidate_digest: "a".repeat(64),
    state: "draft",
    settings: body.settings,
    blocking_codes: ["configuration_not_checked"],
    created_at: "2026-01-01T00:00:00Z",
  };
}
async function setup(
  options: {
    manage?: boolean;
    read?: boolean;
    mutate?: (body: Create, call: number) => Promise<Response>;
  } = {},
) {
  const writes: {
    path: string;
    key: string | null;
    headers: Headers;
    body: Create;
  }[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session")
      return json(
        view(
          url.searchParams.get("application_project_id") ?? "project-one",
          options.manage,
          options.read,
        ),
      );
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body)) as Create;
      const headers = new Headers(init.headers);
      writes.push({
        path: url.pathname,
        key: headers.get("Idempotency-Key"),
        headers,
        body,
      });
      return options.mutate
        ? options.mutate(body, writes.length)
        : json(saved(body), 201);
    }
    if (url.pathname.endsWith("/agent-profiles"))
      return json({ items: catalog.profiles, next_cursor: null });
    if (url.pathname.endsWith("/agents"))
      return json({
        items: writes.length ? [saved(writes[0]!.body)] : [],
        next_cursor: null,
      });
    throw new Error("Unexpected fixture request");
  };
  const queries = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(queries);
  const client = createSessionClient(queries, fetcher);
  clients.push(client);
  let session = await client.bootstrap("project-one");
  const refreshAccess = vi.fn(async () => undefined);
  const mount = () =>
    render(
      <AgentDrafts
        client={client}
        session={session}
        refreshAccess={refreshAccess}
      />,
    );
  const rendered = mount();
  return {
    client,
    writes,
    rendered,
    mount,
    async scope(project: string) {
      session = await client.bootstrap(project);
      return session;
    },
  };
}
async function start(profile = "custom") {
  fireEvent.change(
    await screen.findByRole("combobox", { name: "Agent profile" }),
    { target: { value: profile } },
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Use this starting point" }),
  );
  await screen.findByRole("heading", { name: "New agent draft" });
}
function purpose() {
  fireEvent.change(screen.getByLabelText("Agent name"), {
    target: { value: "New helper" },
  });
  fireEvent.change(screen.getByLabelText("Instructions"), {
    target: { value: "Summarize the supplied text." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
}
function limits() {
  for (const [label, value] of [
    ["Resource profile reference", "explicit-resource"],
    ["Budget profile reference", "explicit-budget"],
    ["Maximum model calls", "5"],
    ["Maximum cost (microunits)", "100"],
    ["Maximum duration (seconds)", "60"],
  ])
    fireEvent.change(screen.getByLabelText(label!), { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
}
async function create() {
  await start();
  purpose();
  limits();
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

it("creates Custom only after explicit review with exact limits and no enabled capabilities", async () => {
  const { writes } = await setup();
  await start();
  expect(screen.getByLabelText("Agent name")).toHaveValue("");
  expect(writes).toHaveLength(0);
  purpose();
  expect(screen.getByLabelText("Resource profile reference")).toHaveValue("");
  expect(screen.getByLabelText("Maximum model calls")).toHaveValue(null);
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  expect(
    screen.queryByRole("button", { name: "Save draft" }),
  ).not.toBeInTheDocument();
  limits();
  expect(writes).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText("Draft revision 1 saved. No work started.");
  expect(writes).toHaveLength(1);
  const request = writes[0]!;
  expect(request.path).toBe(base);
  expect(request.key).toBeTruthy();
  expect(request.headers.get("X-CSRF-Token")).toBe("fixture-csrf");
  expect(request.body).toEqual({
    settings: {
      name: "New helper",
      description: null,
      instructions: "Summarize the supplied text.",
      examples: [],
      profile: null,
      template_id: "managed-agent",
      runtime_profile_id: "managed-sdk",
      output_contract_id: "task-result",
      resource_profile_id: "explicit-resource",
      budget_profile_id: "explicit-budget",
      model_selection: null,
      extension_installation_ids: [],
      reference_selections: [],
      helpers: [],
      tool_selections: [],
      scorer_selection: null,
      safeguards: {
        public_web: "off",
        private_connection_ids: [],
        workspace_files: "none",
        code_execution: "off",
        code_egress: "none",
        code_destination_ids: [],
        external_effects: "none",
        optional_helpers: false,
        max_helpers: 0,
        max_parallel_helpers: 0,
        max_depth: 0,
        max_model_calls: 5,
        max_cost_microunits: 100,
        max_duration_seconds: 60,
        memory: "off",
        background_eligible: false,
      },
    },
  });
  expect(
    screen.getByRole("button", { name: "New helper · revision 1" }),
  ).toBeVisible();
});

it("creates a draft with explicit Safeguards requests without claiming effective access", async () => {
  const { writes } = await setup();
  await start();
  purpose();
  fireEvent.change(screen.getByLabelText("Public-web research request"), {
    target: { value: "governed" },
  });
  fireEvent.change(screen.getByLabelText("Code execution request"), {
    target: { value: "isolated" },
  });
  fireEvent.click(screen.getByLabelText("Request background eligibility"));
  limits();
  expect(screen.getByText(/Effective access is not checked/)).toBeVisible();
  expect(
    screen.queryByText(/All optional access remains off/),
  ).not.toBeInTheDocument();
  expect(writes).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText("Draft revision 1 saved. No work started.");
  expect(writes).toHaveLength(1);
  expect(writes[0]?.path).toBe(base);
  expect(writes[0]?.body.settings.safeguards).toMatchObject({
    public_web: "governed",
    code_execution: "isolated",
    code_egress: "none",
    background_eligible: true,
  });
  expect(writes[0]?.body.settings.tool_selections).toEqual([]);
});

it.each(catalog.profiles)(
  "preserves $name profile provenance and starting content without granting suggestions",
  async (profile) => {
    const { writes } = await setup();
    await start(profile.profile_id);
    expect(screen.getByLabelText("Instructions")).toHaveValue(
      profile.instructions,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Review capabilities" }),
    );
    limits();
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await screen.findByText("Draft revision 1 saved. No work started.");
    expect(writes[0]!.body.settings).toMatchObject({
      profile: {
        profile_id: profile.profile_id,
        revision: profile.revision,
        digest: profile.digest,
      },
      name: profile.name,
      instructions: profile.instructions,
      description: profile.purpose,
      examples: profile.examples,
      template_id: profile.template_id,
      output_contract_id: profile.output_contract_id,
      model_selection: null,
      tool_selections: [],
      helpers: [],
    });
  },
);

it("keeps readers at preview and requires content access", async () => {
  const first = await setup({ manage: false });
  fireEvent.change(
    await screen.findByRole("combobox", { name: "Agent profile" }),
    { target: { value: "custom" } },
  );
  expect(
    screen.queryByRole("button", { name: "Use this starting point" }),
  ).not.toBeInTheDocument();
  first.rendered.unmount();
  const second = await setup({ read: false });
  expect(
    screen.queryByRole("combobox", { name: "Agent profile" }),
  ).not.toBeInTheDocument();
  expect(second.writes).toHaveLength(0);
});

it.each(["0", "-1", "1.5", "10001"])(
  "rejects invalid model call limit %s before mutation",
  async (value) => {
    const { writes } = await setup();
    await start();
    purpose();
    limits();
    fireEvent.click(screen.getByRole("button", { name: "Back to purpose" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Review capabilities" }),
    );
    fireEvent.change(screen.getByLabelText("Maximum model calls"), {
      target: { value },
    });
    fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
    expect(
      screen.queryByRole("button", { name: "Save draft" }),
    ).not.toBeInTheDocument();
    expect(writes).toHaveLength(0);
  },
);

it("retries an uncertain create with identical body and key and resolves only its validated result", async () => {
  const { client, writes } = await setup({
    mutate: async (body, count) =>
      count === 1 ? json({}, 503) : json(saved(body), 201),
  });
  await create();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry this save" }),
  );
  await screen.findByText("Draft revision 1 saved. No work started.");
  expect(writes).toHaveLength(2);
  expect(writes[1]!.body).toEqual(writes[0]!.body);
  expect(writes[1]!.key).toBe(writes[0]!.key);
  expect(client.hasUnconfirmedCreate("agent", "project")).toBe(false);
});

it.each([
  "tenant",
  "project",
  "revision",
  "settings",
  "identity",
  "active",
  "blockers",
])(
  "retains uncertainty for a successful HTTP response with wrong %s",
  async (field) => {
    const { client } = await setup({
      mutate: async (body) => {
        const record = saved(body);
        if (field === "tenant") record.tenant_id = "foreign";
        if (field === "project") record.application_project_id = "foreign";
        if (field === "revision") record.revision = 2;
        if (field === "settings")
          record.settings = { ...record.settings, name: "Different" };
        if (field === "identity") record.agent_definition_id = "..";
        if (field === "active") record.active_revision = 1;
        if (field === "blockers") record.blocking_codes = [];
        return json(record, 201);
      },
    });
    await create();
    await screen.findByText(/This create could not be confirmed/);
    expect(client.hasUnconfirmedCreate("agent", "project")).toBe(true);
    expect(
      screen.queryByText("Draft revision 1 saved. No work started."),
    ).not.toBeInTheDocument();
  },
);

it("keeps uncertainty across navigation and access refresh even with a matching list row", async () => {
  const run = await setup({ mutate: async () => json({}, 503, false) });
  await create();
  await screen.findByText(/This create could not be confirmed/);
  expect(
    screen.queryByRole("button", { name: "Retry this save" }),
  ).not.toBeInTheDocument();
  run.rendered.unmount();
  await run.scope("project-one");
  run.mount();
  await screen.findByText(/An earlier create is still unconfirmed/);
  await screen.findByRole("button", { name: "New helper · revision 1" });
  fireEvent.change(
    await screen.findByRole("combobox", { name: "Agent profile" }),
    { target: { value: "custom" } },
  );
  expect(
    screen.getByRole("button", { name: "Use this starting point" }),
  ).toBeDisabled();
  expect(run.writes).toHaveLength(1);
});

it.each([413, 422])(
  "permits correction after initial %s rejection, but not after an uncertain retry",
  async (status) => {
    const run = await setup({ mutate: async () => json({}, status) });
    await create();
    await screen.findByText(/The draft was rejected/);
    expect(run.client.hasUnconfirmedCreate("agent", "project")).toBe(false);
    expect(screen.getByLabelText("Agent name")).toBeEnabled();
    run.rendered.unmount();
    const retry = await setup({
      mutate: async (_body, count) => json({}, count === 1 ? 503 : status),
    });
    await create();
    fireEvent.click(
      await screen.findByRole("button", { name: "Retry this save" }),
    );
    await waitFor(() => expect(retry.writes).toHaveLength(2));
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Retry this save" }),
      ).not.toBeInTheDocument(),
    );
    expect(retry.client.hasUnconfirmedCreate("agent", "project")).toBe(true);
  },
);

it("revokes retry eligibility on page lifecycle changes", async () => {
  const { client } = await setup({ mutate: async () => json({}, 503) });
  await create();
  await screen.findByRole("button", { name: "Retry this save" });
  fireEvent(window, new Event("pagehide"));
  expect(
    screen.queryByRole("button", { name: "Retry this save" }),
  ).not.toBeInTheDocument();
  expect(client.hasUnconfirmedCreate("agent", "project")).toBe(true);
});

it("keeps an expired create unresolved without directing authors to a nonexistent revision", async () => {
  const { client, writes } = await setup({ mutate: async () => json({}, 503) });
  await create();
  const retry = await screen.findByRole("button", { name: "Retry this save" });
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2100-01-01T00:00:00Z"));
  fireEvent.click(retry);
  expect(
    screen.getByText(
      /The retry window has closed. This create remains unconfirmed/,
    ),
  ).toBeVisible();
  expect(writes).toHaveLength(1);
  expect(client.hasUnconfirmedCreate("agent", "project")).toBe(true);
});

it("resolves a validated late success after unmount without restoring the editor", async () => {
  let resolve!: (response: Response) => void;
  const run = await setup({
    mutate: () =>
      new Promise<Response>((done) => {
        resolve = done;
      }),
  });
  await create();
  await waitFor(() => expect(run.writes).toHaveLength(1));
  run.rendered.unmount();
  await act(async () => resolve(json(saved(run.writes[0]!.body), 201)));
  await waitFor(() =>
    expect(run.client.hasUnconfirmedCreate("agent", "project")).toBe(false),
  );
  expect(screen.queryByLabelText("Agent name")).not.toBeInTheDocument();
});

it("isolates agent uncertainty from model creates and other projects and fences late scope results", async () => {
  let resolve!: (response: Response) => void;
  const run = await setup({
    mutate: () =>
      new Promise<Response>((done) => {
        resolve = done;
      }),
  });
  await create();
  await waitFor(() => expect(run.writes).toHaveLength(1));
  expect(run.client.hasUnconfirmedCreate("model", "project")).toBe(false);
  run.rendered.unmount();
  await run.scope("project-two");
  const second = run.mount();
  expect(run.client.hasUnconfirmedCreate("agent", "project")).toBe(false);
  await act(async () => resolve(json(saved(run.writes[0]!.body), 201)));
  expect(
    screen.queryByText("Draft revision 1 saved. No work started."),
  ).not.toBeInTheDocument();
  second.unmount();
  await run.scope("project-one");
  run.mount();
  expect(run.client.hasUnconfirmedCreate("agent", "project")).toBe(true);
});
