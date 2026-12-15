import { createHash } from "node:crypto";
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
import { AgentDraftCreate } from "./AgentDraftCreate";
import { ProfileCatalog } from "./ProfileCatalog";
import type { SessionView } from "./lib/contracts";
import { createSessionClient } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import {
  draftSubmission,
  initialDraftInputs,
  validateAuthoringOptions,
} from "./lib/agent-authoring";
import type {
  AgentDraft,
  AuthoringOptions,
  DraftCreate,
  StartingProfile,
} from "./lib/agent-authoring";

const base = "/v1/tenants/tenant-one/projects/project-one";
const scope = {
  tenant: "tenant-one",
  project: "project-one",
  release: "fixture",
};
const expiry = "2099-01-01T00:00:00Z";
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
type Permissions = NonNullable<
  SessionView["project_permissions"]
>["permissions"];
type Write = { key: string | null; headers: Headers; body: DraftCreate };
function digest(value: unknown): string {
  function ordered(value: unknown): unknown {
    if (Array.isArray(value)) return value.map(ordered);
    if (value && typeof value === "object")
      return Object.fromEntries(
        Object.keys(value)
          .sort()
          .map((key) => [
            key,
            ordered((value as Record<string, unknown>)[key]),
          ]),
      );
    return value;
  }
  return createHash("sha256")
    .update(JSON.stringify(ordered(value)))
    .digest("hex");
}
function choices(): AuthoringOptions {
  const quantities = {
    runtime_pods: 1,
    workspace_pods: 0,
    cpu_millicores: 100,
    memory_bytes: 4096,
    ephemeral_bytes: 1,
    persistent_bytes: 0,
    pids: 1,
    output_bytes: 1,
    storage_inodes: 1,
  };
  const value = {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    release_id: scope.release,
    source: "startup_configuration" as const,
    declared_configuration_digest: "a".repeat(64),
    deployment_profile_sha256: "b".repeat(64),
    qualified_for_runtime: false as const,
    resource_profiles: [
      {
        profile_id: "runtime-declared",
        requests: quantities,
        limits: { ...quantities },
      },
    ],
    budget_profiles: [
      {
        profile_id: "budget-declared",
        max_tokens: 100,
        max_tool_calls: 1,
        max_cost_microunits: 0,
        currency: "USD" as const,
        max_children: 0,
        max_parallel_children: 0,
        max_model_steps: 1,
        max_model_calls: 1,
        max_duration_ms: 1,
      },
    ],
  };
  return { ...value, projection_sha256: digest(value) };
}
function signed(value: AuthoringOptions) {
  const { projection_sha256: _digest, ...content } = value;
  return { ...content, projection_sha256: digest(content) };
}
function profile(id = "general") {
  return validateSpecialistContract(
    "AgentProfile",
    catalog.profiles.find((item) => item.profile_id === id),
  );
}
function view(
  permissions: Permissions = ["project.agents.read", "project.agents.manage"],
): SessionView {
  return {
    principal_display_name: "Draft author",
    tenant_display_name: "Tenant",
    tenant_slug: "example-tenant",
    principal_id: "person-one",
    tenant_id: scope.tenant,
    csrf_token: "fixture-csrf",
    expires_at: expiry,
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2026-12-03T12:00:00Z",
    reauthentication_due_at: expiry,
    access_state: "active",
    identity_provider_id: "issuer",
    governance_permissions: [],
    project_permissions: {
      application_project_id: scope.project,
      authorization_revision: 1,
      permissions,
    },
    contract_identity: {
      release_id: scope.release,
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
      mandatory_duty_policy_sha256:
        "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
    },
  };
}
function json(
  value: unknown,
  status = 200,
  expires?: string,
  headers: Record<string, string> = {},
) {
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
function created(body: DraftCreate): AgentDraft {
  return {
    agent_definition_id: "agent-new",
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    revision: 1,
    active_revision: null,
    candidate_digest: digest(body.settings),
    state: "draft",
    blocking_codes: ["configuration_not_checked"],
    settings: body.settings,
    created_at: "2026-12-03T12:00:00Z",
  };
}
function receipt(body: DraftCreate) {
  return json(created(body), 201, expiry, {
    Location: `${base}/agents/agent-new`,
  });
}
async function setup(
  options: {
    permissions?: Permissions;
    profile?: StartingProfile | null;
    catalog?: boolean;
    profilePage?: (url: URL) => Response;
    choices?: (call: number) => Promise<Response>;
    mutate?: (write: Write, call: number) => Promise<Response>;
  } = {},
) {
  const calls: string[] = [],
    writes: Write[] = [];
  let optionsCalls = 0;
  const queries = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(queries);
  const client = createSessionClient(queries, async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    calls.push(url.pathname + url.search);
    if (url.pathname === "/v1/session") {
      const current = view(options.permissions);
      current.project_permissions!.application_project_id =
        url.searchParams.get("application_project_id") ?? scope.project;
      return json(current);
    }
    if (url.pathname === "/auth/logout")
      return new Response(null, { status: 204 });
    if (url.pathname === `${base}/agent-profiles`)
      return (
        options.profilePage?.(url) ??
        json({ items: catalog.profiles, next_cursor: null })
      );
    if (url.pathname === `${base}/agent-authoring-options`) {
      optionsCalls += 1;
      return options.choices ? options.choices(optionsCalls) : json(choices());
    }
    if (url.pathname === `${base}/agents` && init?.method === "POST") {
      const headers = new Headers(init.headers),
        write = {
          headers,
          key: headers.get("Idempotency-Key"),
          body: JSON.parse(String(init.body)) as DraftCreate,
        };
      writes.push(write);
      return options.mutate
        ? options.mutate(write, writes.length)
        : receipt(write.body);
    }
    if (url.pathname === `${base}/agents`)
      return json({
        items: writes.length ? [created(writes[0]!.body)] : [],
        next_cursor: null,
      });
    throw new Error(`Unexpected API call ${url.pathname}`);
  });
  clients.push(client);
  const session = await client.bootstrap(scope.project),
    refreshAccess = vi.fn(async () => undefined);
  const component = (
    current = session,
    selected = options.profile === undefined ? profile() : options.profile,
  ) => (
    <AgentDraftCreate
      client={client}
      session={current}
      profile={selected}
      refreshAccess={refreshAccess}
    />
  );
  const rendered = render(
    options.catalog ? (
      <ProfileCatalog
        client={client}
        session={session}
        refreshAccess={refreshAccess}
      />
    ) : (
      component()
    ),
  );
  return { client, calls, writes, session, refreshAccess, component, rendered };
}
it("does not steal initial focus on choices arrival or advance an invalid purpose", async () => {
  let resolveOptions!: (response: Response) => void;
  const result = await setup({
    profile: null,
    choices: () =>
      new Promise<Response>((resolve) => {
        resolveOptions = resolve;
      }),
  });
  const name = screen.getByLabelText("New agent name");
  name.focus();
  await act(async () => {
    resolveOptions(json(choices()));
  });
  expect(name).toHaveFocus();
  const next = screen.getByRole("button", {
    name: "Choose draft capabilities",
  });
  next.focus();
  fireEvent.click(next);
  expect(next).toHaveFocus();
  expect(
    screen.getByRole("heading", { name: "Purpose (step 1 of 3)" }),
  ).toBeVisible();
  expect(screen.getByRole("status")).toHaveTextContent(
    "Enter a name and instructions",
  );
  expect(result.writes).toHaveLength(0);
});

function purpose() {
  fireEvent.change(screen.getByLabelText("New agent name"), {
    target: { value: "My draft" },
  });
  if (
    !(screen.getByLabelText("New agent instructions") as HTMLTextAreaElement)
      .value
  )
    fireEvent.change(screen.getByLabelText("New agent instructions"), {
      target: { value: "Use the supplied evidence." },
    });
  fireEvent.click(
    screen.getByRole("button", { name: "Choose draft capabilities" }),
  );
}
it("keeps keyboard focus and entered purpose when moving between draft steps", async () => {
  const result = await setup({ profile: null });
  const name = screen.getByLabelText("New agent name");
  name.focus();
  fireEvent.change(name, { target: { value: "Keyboard draft" } });
  fireEvent.change(screen.getByLabelText("New agent instructions"), {
    target: { value: "Keep these instructions through navigation." },
  });
  const next = screen.getByRole("button", {
    name: "Choose draft capabilities",
  });
  next.focus();
  fireEvent.click(next);
  expect(
    screen.getByRole("heading", { name: "Capabilities (step 2 of 3)" }),
  ).toHaveFocus();
  expect(
    screen
      .getByRole("list", { name: "New draft steps" })
      .querySelector('[aria-current="step"]'),
  ).toHaveTextContent("Capabilities");
  const back = screen.getByRole("button", {
    name: "Back to new draft purpose",
  });
  back.focus();
  fireEvent.click(back);
  expect(
    screen.getByRole("heading", { name: "Purpose (step 1 of 3)" }),
  ).toHaveFocus();
  expect(screen.getByLabelText("New agent name")).toHaveValue("Keyboard draft");
  expect(screen.getByLabelText("New agent instructions")).toHaveValue(
    "Keep these instructions through navigation.",
  );
  expect(result.writes).toHaveLength(0);
});
async function review() {
  purpose();
  await screen.findByRole("option", { name: "runtime-declared" });
  fireEvent.change(screen.getByLabelText("Resource profile"), {
    target: { value: "runtime-declared" },
  });
  fireEvent.change(screen.getByLabelText("Budget profile"), {
    target: { value: "budget-declared" },
  });
  fireEvent.change(screen.getByLabelText("Starting safeguards"), {
    target: { value: "conversation" },
  });
  for (const [label, value] of [
    ["Requested maximum model calls", "42"],
    ["Requested maximum cost (USD microunits)", "77"],
    ["Requested maximum duration (seconds)", "120"],
  ])
    fireEvent.change(screen.getByLabelText(label!), { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: "Review new draft" }));
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { resolve, promise };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

it.each(catalog.profiles.map((item) => item.profile_id))(
  "saves exact %s starting content as an unchecked project-shared draft",
  async (id) => {
    const selected = profile(id),
      result = await setup({ profile: selected });
    expect(screen.getByLabelText("New agent instructions")).toHaveValue(
      selected.instructions,
    );
    await review();
    expect(
      screen.getByText(/definition is visible to authorized agent readers/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Requested safeguards and declared budget ceilings are separate/,
      ),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    await screen.findByRole("region", { name: "Saved new draft" });
    expect(result.writes).toHaveLength(1);
    const write = result.writes[0]!;
    expect(write.body.settings).toMatchObject({
      name: "My draft",
      instructions: selected.instructions,
      examples: selected.examples,
      profile: {
        profile_id: selected.profile_id,
        revision: selected.revision,
        digest: selected.digest,
      },
      template_id: selected.template_id,
      output_contract_id: selected.output_contract_id,
      runtime_profile_id: "managed-sdk",
      model_selection: null,
      scorer_selection: null,
      helpers: [],
      tool_selections: [],
      extension_installation_ids: [],
      reference_selections: [],
      description: null,
      resource_profile_id: "runtime-declared",
      budget_profile_id: "budget-declared",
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
        max_model_calls: 42,
        max_cost_microunits: 77,
        max_duration_seconds: 120,
        memory: "off",
        background_eligible: false,
      },
    });
    expect(write.headers.get("X-CSRF-Token")).toBe("fixture-csrf");
    expect(write.key).toMatch(/^[a-f0-9-]{36}$/);
    expect(result.client.hasUnconfirmedCreate("agent")).toBe(false);
    expect(result.calls).toEqual([
      "/v1/session?application_project_id=project-one",
      `${base}/agent-authoring-options`,
      `${base}/agents`,
    ]);
  },
);

it("uses explicit Custom selection with blank instructions and no profile reference", async () => {
  const result = await setup({ catalog: true });
  expect(screen.queryByRole("region", { name: "New agent draft" })).toBeNull();
  fireEvent.change(await screen.findByLabelText("Agent profile"), {
    target: { value: "custom" },
  });
  expect(screen.getByLabelText("New agent instructions")).toHaveValue("");
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  await screen.findByRole("region", { name: "Saved new draft" });
  expect(result.writes[0]?.body.settings).toMatchObject({
    profile: null,
    template_id: "managed-agent",
    output_contract_id: "task-result",
    examples: [],
  });
});

it.each([
  { permissions: [] },
  { permissions: ["project.agents.read"] },
  { permissions: ["project.agents.manage"] },
] satisfies { permissions: Permissions }[])(
  "does not fetch choices or offer create without both current permissions %j",
  async ({ permissions }) => {
    const result = await setup({ permissions });
    expect(
      screen.queryByRole("region", { name: "New agent draft" }),
    ).toBeNull();
    expect(result.calls).toHaveLength(1);
  },
);

it.each([401, 403])(
  "clears protected authoring content on options HTTP %s",
  async (status) => {
    const result = await setup({ choices: async () => json({}, status) });
    await screen.findByText(
      "Your access or the service changed. Refresh current access before continuing.",
    );
    expect(screen.queryByLabelText("New agent instructions")).toBeNull();
    expect(result.writes).toHaveLength(0);
  },
);

it("leaves missing startup options unavailable instead of inventing profile IDs", async () => {
  const result = await setup({ choices: async () => json({}, 503) });
  purpose();
  await screen.findByText(
    "Authoring choices are unavailable. Saving a new draft requires available choices.",
  );
  expect(
    screen.getByRole("button", { name: "Review new draft" }),
  ).toBeDisabled();
  expect(result.writes).toHaveLength(0);
});

it.each([
  "tenant",
  "project",
  "release",
  "digest",
  "duplicate-resource",
  "duplicate-budget",
  "unsafe-integer",
  "extra",
  "qualified",
])("rejects %s authoring options", async (kind) => {
  const value = choices();
  if (kind === "tenant") value.tenant_id = "foreign";
  if (kind === "project") value.application_project_id = "foreign";
  if (kind === "release") value.release_id = "old-release";
  if (kind === "digest")
    value.resource_profiles[0]!.requests.cpu_millicores += 1;
  if (kind === "duplicate-resource")
    value.resource_profiles.push(structuredClone(value.resource_profiles[0]!));
  if (kind === "duplicate-budget")
    value.budget_profiles.push(structuredClone(value.budget_profiles[0]!));
  if (kind === "unsafe-integer")
    value.budget_profiles[0]!.max_tokens = 9007199254740992;
  const candidate: unknown =
    kind === "extra"
      ? { ...value, secret_ref: "not-allowed" }
      : kind === "qualified"
        ? { ...value, qualified_for_runtime: true }
        : kind === "digest"
          ? value
          : signed(value);
  await setup({ choices: async () => json(candidate) });
  purpose();
  await screen.findByText(
    "Authoring choices are unavailable. Saving a new draft requires available choices.",
  );
  expect(screen.queryByRole("option", { name: "runtime-declared" })).toBeNull();
});

it("preserves valid zero-cost and subsecond budgets but rejects an empty resource list for this UI", async () => {
  expect(
    validateAuthoringOptions(choices(), scope).budget_profiles[0],
  ).toMatchObject({ max_cost_microunits: 0, max_duration_ms: 1 });
  const value = choices();
  value.resource_profiles = [];
  const result = await setup({ choices: async () => json(signed(value)) });
  purpose();
  await screen.findByText(
    "No runtime resource choices are available. Saving a new draft is unavailable.",
  );
  expect(
    screen.getByRole("button", { name: "Review new draft" }),
  ).toBeDisabled();
  expect(result.writes).toHaveLength(0);
});

it("requires explicit choices and safeguards with no numeric defaults", async () => {
  const result = await setup();
  purpose();
  await screen.findByRole("option", { name: "runtime-declared" });
  for (const label of [
    "Resource profile",
    "Budget profile",
    "Starting safeguards",
  ])
    expect(screen.getByLabelText(label)).toHaveValue("");
  for (const label of [
    "Requested maximum model calls",
    "Requested maximum cost (USD microunits)",
    "Requested maximum duration (seconds)",
  ])
    expect(screen.getByLabelText(label)).toHaveValue(null);
  fireEvent.click(screen.getByRole("button", { name: "Review new draft" }));
  await screen.findByText(
    "Choose available resource and budget profiles, Conversation only, and three bounded positive usage requests.",
  );
  expect(result.writes).toHaveLength(0);
});

it.each([
  ["calls", "0"],
  ["calls", "10001"],
  ["cost", "1000000001"],
  ["seconds", "604801"],
  ["seconds", "1.5"],
  ["cost", ""],
  ["calls", "Infinity"],
] as const)(
  "rejects safeguards %s=%s against only its canonical bound",
  (field, value) => {
    const input = {
      ...initialDraftInputs(null),
      name: "Draft",
      instructions: "Instructions",
      resource: "runtime-declared",
      budget: "budget-declared",
      conversationOnly: true,
      calls: "1",
      cost: "1",
      seconds: "1",
      [field]: value,
    };
    expect(() => draftSubmission(input, null, choices())).toThrow();
  },
);

it("rechecks explicit profile choices after manually refreshing options", async () => {
  const result = await setup();
  await review();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh authoring choices" }),
  );
  await screen.findByRole("option", { name: "runtime-declared" });
  expect(screen.getByLabelText("Resource profile")).toHaveValue("");
  expect(screen.getByLabelText("Budget profile")).toHaveValue("");
  expect(screen.getByLabelText("Requested maximum model calls")).toHaveValue(
    42,
  );
  expect(
    result.calls.filter((path) => path.endsWith("agent-authoring-options")),
  ).toHaveLength(2);
});

it("discards late options and protected fields after access refresh", async () => {
  const response = deferred<Response>(),
    result = await setup({ choices: () => response.promise });
  purpose();
  await act(async () => {
    await result.client.bootstrap(scope.project);
  });
  await act(async () => {
    response.resolve(json(choices()));
  });
  expect(screen.queryByLabelText("Resource profile")).toBeNull();
  expect(screen.queryByRole("option", { name: "runtime-declared" })).toBeNull();
  expect(
    screen.getByRole("button", { name: "Refresh draft access" }),
  ).toBeInTheDocument();
  expect(result.writes).toHaveLength(0);
});

it.each([
  "settings",
  "tenant",
  "project",
  "revision",
  "active",
  "state",
  "digest",
  "location",
  "missing-location",
  "blocking-codes",
])("retains uncertainty for a mismatched create %s response", async (kind) => {
  const result = await setup({
    mutate: async ({ body }) => {
      const record = created(body);
      if (kind === "settings")
        record.settings = { ...body.settings, name: "Different" };
      if (kind === "tenant") record.tenant_id = "foreign";
      if (kind === "project") record.application_project_id = "foreign";
      if (kind === "revision") record.revision = 2;
      if (kind === "active") record.active_revision = 1;
      if (kind === "state") record.state = "active";
      if (kind === "digest") record.candidate_digest = "f".repeat(64);
      if (kind === "blocking-codes") record.blocking_codes = [];
      return json(
        record,
        201,
        undefined,
        kind === "missing-location"
          ? {}
          : {
              Location:
                kind === "location"
                  ? "/v1/foreign"
                  : `${base}/agents/agent-new`,
            },
      );
    },
  });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  expect(
    await screen.findByRole("button", { name: "Retry same agent create" }),
  ).toBeDisabled();
  expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(result.writes).toHaveLength(1);
  expect(screen.queryByRole("region", { name: "Saved new draft" })).toBeNull();
});

it.each([413, 422])(
  "permits correction after a definitive initial create HTTP %s",
  async (status) => {
    const result = await setup({ mutate: async () => json({}, status) });
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    await screen.findByText(
      "The draft was not saved. Review its contents before submitting again.",
    );
    expect(screen.getByLabelText("New agent name")).toBeEnabled();
    expect(result.client.hasUnconfirmedCreate("agent")).toBe(false);
  },
);

it("uses only explicit same-key and same-payload retries after unreadable success", async () => {
  const result = await setup({
    mutate: async ({ body }, call) =>
      call === 1
        ? new Response("{", {
            headers: {
              Date: new Date().toUTCString(),
              "Idempotency-Key-Expires-At": expiry,
            },
          })
        : receipt(body),
  });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  const retry = await screen.findByRole("button", {
    name: "Retry same agent create",
  });
  expect(retry).toBeEnabled();
  expect(result.writes).toHaveLength(1);
  fireEvent.click(retry);
  await screen.findByRole("region", { name: "Saved new draft" });
  expect(result.writes).toHaveLength(2);
  expect(result.writes[1]?.key).toBe(result.writes[0]?.key);
  expect(result.writes[1]?.body).toEqual(result.writes[0]?.body);
});

it("preserves transport uncertainty across profile navigation and current access refresh", async () => {
  const result = await setup({
    mutate: async () => {
      throw new Error("lost response");
    },
  });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  expect(
    await screen.findByRole("button", { name: "Retry same agent create" }),
  ).toBeDisabled();
  result.rendered.rerender(
    result.component(result.session, profile("research")),
  );
  expect(screen.getByLabelText("New agent instructions")).toBeDisabled();
  expect(screen.getByLabelText("New agent instructions")).toHaveValue(
    profile("research").instructions,
  );
  expect(
    screen.queryByRole("button", { name: "Retry same agent create" }),
  ).toBeNull();
  let next!: SessionView;
  await act(async () => {
    next = await result.client.bootstrap(scope.project);
  });
  result.rendered.unmount();
  render(result.component(next));
  await screen.findByText(
    "An earlier agent create is still unconfirmed. New agent creates remain paused in this project for this session.",
  );
  expect(screen.getByLabelText("New agent name")).toBeDisabled();
  expect(result.writes).toHaveLength(1);
});

it.each([413, 422])(
  "does not erase earlier uncertainty after an explicit retry is denied with %s",
  async (status) => {
    const result = await setup({
      mutate: async (_write, call) =>
        json({}, call === 1 ? 503 : status, expiry),
    });
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Retry same agent create" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry same agent create" }),
      ).toBeDisabled(),
    );
    expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
    expect(result.writes).toHaveLength(2);
  },
);

it.each(["pagehide", "pageshow", "visibilitychange"])(
  "invalidates retry permission on %s without resending",
  async (event) => {
    const result = await setup({ mutate: async () => json({}, 503, expiry) });
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    const retry = await screen.findByRole("button", {
      name: "Retry same agent create",
    });
    expect(retry).toBeEnabled();
    fireEvent(
      event === "visibilitychange" ? document : window,
      new Event(event),
    );
    expect(retry).toBeDisabled();
    expect(result.writes).toHaveLength(1);
  },
);

it("lets validated late success clear its own marker without showing an old profile receipt", async () => {
  const response = deferred<Response>();
  const result = await setup({ mutate: () => response.promise });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  result.rendered.rerender(
    result.component(result.session, profile("research")),
  );
  expect(screen.getByLabelText("New agent name")).toBeDisabled();
  await act(async () => {
    response.resolve(receipt(result.writes[0]!.body));
  });
  await waitFor(() =>
    expect(screen.getByLabelText("New agent name")).toBeEnabled(),
  );
  expect(screen.queryByRole("region", { name: "Saved new draft" })).toBeNull();
  expect(result.writes).toHaveLength(1);
});

it("does not resend an expired retry or resolve its uncertain create", async () => {
  const result = await setup({ mutate: async () => json({}, 503, expiry) });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  const retry = await screen.findByRole("button", {
    name: "Retry same agent create",
  });
  vi.spyOn(performance, "now").mockReturnValue(performance.now() + 1e15);
  fireEvent.click(retry);
  expect(result.writes).toHaveLength(1);
  expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(screen.queryByText(/Check the latest revision/)).toBeNull();
});

it("does not treat a matching saved list row as a creation receipt", async () => {
  const result = await setup({ mutate: async () => json({}, 503, expiry) });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  await screen.findByRole("button", { name: "Retry same agent create" });
  await act(async () => {
    await result.client.query(["saved-agent-list"], `${base}/agents`);
  });
  expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(screen.queryByRole("region", { name: "Saved new draft" })).toBeNull();
  expect(result.writes).toHaveLength(1);
});

it("does not settle the old project from a late response after switching projects", async () => {
  const response = deferred<Response>();
  const result = await setup({ mutate: () => response.promise });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  let next!: SessionView;
  await act(async () => {
    next = await result.client.bootstrap("project-two");
  });
  result.rendered.rerender(result.component(next));
  await act(async () => {
    response.resolve(receipt(result.writes[0]!.body));
  });
  expect(screen.queryByRole("region", { name: "Saved new draft" })).toBeNull();
  await act(async () => {
    await result.client.bootstrap(scope.project);
  });
  expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(result.writes).toHaveLength(1);
});

it("clears editor data and session uncertainty at explicit signout", async () => {
  const result = await setup({
    mutate: async () => {
      throw new Error("lost response");
    },
  });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  await screen.findByRole("button", { name: "Retry same agent create" });
  await act(async () => {
    await result.client.logout();
  });
  expect(screen.queryByText("My draft")).toBeNull();
  const next = await result.client.bootstrap(scope.project);
  result.rendered.unmount();
  render(result.component(next));
  expect(screen.getByLabelText("New agent name")).toBeEnabled();
  expect(result.client.hasUnconfirmedCreate("agent")).toBe(false);
});

it.each([401, 403])(
  "clears current editor content after an initial create HTTP %s denial",
  async (status) => {
    const result = await setup({ mutate: async () => json({}, status) });
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    await screen.findByRole("button", { name: "Refresh draft access" });
    expect(screen.queryByText("My draft")).toBeNull();
    const next = await result.client.bootstrap(scope.project);
    result.rendered.unmount();
    render(result.component(next));
    expect(screen.getByLabelText("New agent name")).toBeEnabled();
    expect(result.writes).toHaveLength(1);
  },
);

it("retains an earlier unknown outcome when retry authority is revoked", async () => {
  const result = await setup({
    mutate: async (_write, call) => json({}, call === 1 ? 503 : 403, expiry),
  });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry same agent create" }),
  );
  await screen.findByRole("button", { name: "Refresh draft access" });
  const next = await result.client.bootstrap(scope.project);
  result.rendered.unmount();
  render(result.component(next));
  expect(screen.getByLabelText("New agent name")).toBeDisabled();
  expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(result.writes).toHaveLength(2);
});

it("does not restore retry permission from headers received after page interruption", async () => {
  const response = deferred<Response>();
  const result = await setup({ mutate: () => response.promise });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  fireEvent(window, new Event("pagehide"));
  await act(async () => {
    response.resolve(json({}, 503, expiry));
  });
  expect(
    await screen.findByRole("button", { name: "Retry same agent create" }),
  ).toBeDisabled();
  expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(result.writes).toHaveLength(1);
});

it("rejects malformed purpose before options or mutation can become a default", async () => {
  const result = await setup({ profile: null });
  fireEvent.change(screen.getByLabelText("New agent name"), {
    target: { value: "  " },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Choose draft capabilities" }),
  );
  await screen.findByText(
    "Enter a name and instructions, with up to ten distinct, nonempty examples.",
  );
  expect(screen.queryByLabelText("Resource profile")).toBeNull();
  expect(result.writes).toHaveLength(0);
});

it.each([
  ".",
  "..",
  "agent/other",
  "agent\\other",
  "agent\0other",
  "agent\u001fother",
  "agent\u007fother",
])(
  "rejects unsafe returned draft identity %j without resolving the create",
  async (identity) => {
    const result = await setup({
      mutate: async ({ body }) =>
        json(
          { ...created(body), agent_definition_id: identity },
          201,
          undefined,
          { Location: `${base}/agents/${encodeURIComponent(identity)}` },
        ),
    });
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    expect(
      await screen.findByRole("button", { name: "Retry same agent create" }),
    ).toBeDisabled();
    expect(result.client.hasUnconfirmedCreate("agent")).toBe(true);
    expect(
      screen.queryByRole("region", { name: "Saved new draft" }),
    ).toBeNull();
  },
);

it("shows requested limits separately from effective authority on new draft review", async () => {
  const result = await setup();
  await review();
  const panel = screen.getByRole("region", { name: "Access and readiness" });
  expect(panel).toHaveTextContent("42 model calls");
  expect(panel).toHaveTextContent("77 USD microunits");
  expect(panel).toHaveTextContent("120 seconds");
  expect(panel).toHaveTextContent("No code network access");
  expect(panel).toHaveTextContent("Effective access is unconfirmed");
  expect(panel).toHaveTextContent("New draft is untested");
  expect(panel).toHaveTextContent("Test agent");
  expect(panel).toHaveTextContent("Start work");
  expect(result.writes).toHaveLength(0);
});

it("keeps declared steps independent of calls at exact budget equality", async () => {
  const options = choices();
  Object.assign(options.budget_profiles[0]!, {
    max_model_calls: 42,
    max_model_steps: 1,
    max_cost_microunits: 77,
    max_duration_ms: 120000,
  });
  const result = await setup({ choices: async () => json(signed(options)) });
  await review();
  const panel = screen.getByRole("region", { name: "Access and readiness" });
  expect(panel).toHaveTextContent(
    "No requested limit exceeds the declared budget.",
  );
  expect(panel).toHaveTextContent("Effective access is unconfirmed");
  expect(result.writes).toHaveLength(0);
});

it("checks the release content again before preparing a draft request", () => {
  const start = structuredClone(profile("decision-advisor"));
  const input = {
    ...initialDraftInputs(start),
    name: "Choice",
    resource: "runtime-declared",
    budget: "budget-declared",
    conversationOnly: true,
    calls: "1",
    cost: "1",
    seconds: "30",
  };
  const original = structuredClone(start);
  start.instructions += " Changed.";
  expect(() => initialDraftInputs(start)).toThrow();
  expect(() => draftSubmission(input, start, choices())).toThrow();
  expect(
    draftSubmission(input, original, choices()).settings.profile?.digest,
  ).toBe(original.digest);
});

it.each([
  ["decision-advisor", "Decision analysis", "No typed scorer"],
  [
    "troubleshooter",
    "Troubleshooting",
    "Repair requires separate authorization",
  ],
  ["judge", "Judging", "A verdict does not verify completion"],
])(
  "shows %s setup limits and exact release pins at Review",
  async (id, purpose, boundary) => {
    const selected = profile(id);
    const result = await setup({ profile: selected });
    await review();
    const setupPanel = screen.getByRole("region", { name: "Specialist setup" });
    expect(setupPanel).toHaveTextContent(purpose!);
    expect(setupPanel).toHaveTextContent(boundary!);
    expect(setupPanel).toHaveTextContent("No provider or model selected");
    expect(setupPanel).toHaveTextContent("Recommendation unavailable");
    expect(setupPanel).toHaveTextContent(selected.digest);
    expect(setupPanel).toHaveTextContent(selected.output_contract_id);
    expect(setupPanel).toHaveTextContent("Qualified interactive model");
    expect(setupPanel).toHaveTextContent("Structured output");
    expect(result.writes).toHaveLength(0);
  },
);

it("keeps unsaved work until a profile change is explicitly confirmed", async () => {
  const f = await setup({ catalog: true });
  const picker = await screen.findByLabelText("Agent profile");
  fireEvent.change(picker, { target: { value: "troubleshooter" } });
  fireEvent.change(screen.getByLabelText("New agent name"), {
    target: { value: "Important draft" },
  });
  fireEvent.change(picker, { target: { value: "judge" } });
  expect(picker).toHaveValue("troubleshooter");
  expect(screen.getByLabelText("New agent name")).toHaveValue(
    "Important draft",
  );
  expect(screen.getByRole("button", { name: "Keep editing" })).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(picker).toHaveFocus();
  expect(screen.getByLabelText("New agent name")).toHaveValue(
    "Important draft",
  );
  fireEvent.change(picker, { target: { value: "judge" } });
  fireEvent.click(
    screen.getByRole("button", { name: "Discard edits and continue" }),
  );
  expect(picker).toHaveFocus();
  expect(picker).toHaveValue("judge");
  expect(screen.getByLabelText("New agent name")).toHaveValue("");
  expect(screen.getByLabelText("New agent instructions")).toHaveValue(
    profile("judge").instructions,
  );
  expect(f.writes).toHaveLength(0);
});

it("does not lose retry material on profile selection during an unconfirmed save", async () => {
  const f = await setup({
    catalog: true,
    mutate: async ({ body }, call) =>
      call === 1 ? json({}, 503, expiry) : receipt(body),
  });
  const picker = await screen.findByLabelText("Agent profile");
  fireEvent.change(picker, { target: { value: "judge" } });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  const retry = await screen.findByRole("button", {
    name: "Retry same agent create",
  });
  expect(picker).toBeDisabled();
  fireEvent.click(retry);
  await screen.findByRole("region", { name: "Saved new draft" });
  expect(picker).toBeEnabled();
  fireEvent.change(picker, { target: { value: "custom" } });
  expect(picker).toHaveValue("custom");
  expect(
    screen.queryByRole("button", { name: "Discard edits and continue" }),
  ).toBeNull();
  expect(f.writes).toHaveLength(2);
  expect(f.writes[1].key).toEqual(f.writes[0].key);
});

it.each([200, 202])(
  "does not release draft uncertainty for HTTP %i with a plausible receipt",
  async (status) => {
    const f = await setup({
      mutate: async ({ body }) =>
        json(created(body), status, undefined, {
          Location: base + "/agents/agent-new",
        }),
    });
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    await waitFor(() => expect(f.writes).toHaveLength(1));
    await waitFor(() => expect(screen.queryByText(/Saving draft/)).toBeNull());
    expect(
      screen.queryByRole("region", { name: "Saved new draft" }),
    ).toBeNull();
    expect(f.client.hasUnconfirmedCreate("agent")).toBe(true);
    expect(
      await screen.findByRole("button", { name: "Retry same agent create" }),
    ).toBeDisabled();
  },
);

it("retains the entered purpose when choices arrive under a nonfinal status", async () => {
  const f = await setup({ choices: async () => json(choices(), 202) });
  purpose();
  await waitFor(() =>
    expect(screen.queryByText(/Loading authoring choices/)).toBeNull(),
  );
  expect(screen.queryByRole("option", { name: "runtime-declared" })).toBeNull();
  await screen.findByText(/Authoring choices are unavailable/);
  fireEvent.click(
    screen.getByRole("button", { name: "Back to new draft purpose" }),
  );
  expect(screen.getByLabelText("New agent name")).toHaveValue("My draft");
  expect(f.writes).toHaveLength(0);
});

it("guards page changes, keeps the original editor on cancel and focuses the new choices after discard", async () => {
  const f = await setup({
    catalog: true,
    profilePage: (url) =>
      json(
        url.searchParams.has("cursor")
          ? { items: [profile("judge")], next_cursor: null }
          : { items: [profile("troubleshooter")], next_cursor: "second" },
      ),
  });
  const picker = await screen.findByLabelText("Agent profile");
  fireEvent.change(picker, { target: { value: "troubleshooter" } });
  fireEvent.change(screen.getByLabelText("New agent name"), {
    target: { value: "Investigate" },
  });
  const next = screen.getByRole("button", { name: "Next profiles" });
  fireEvent.click(next);
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(screen.getByLabelText("New agent name")).toHaveValue("Investigate");
  expect(f.calls.filter((v) => v.includes("agent-profiles"))).toHaveLength(1);
  fireEvent.click(next);
  fireEvent.click(
    screen.getByRole("button", { name: "Discard edits and continue" }),
  );
  await screen.findByRole("option", { name: "Judge" });
  expect(screen.getByLabelText("Agent profile")).toHaveFocus();
  expect(screen.queryByLabelText("New agent name")).toBeNull();
  expect(f.calls.filter((v) => v.includes("agent-profiles"))).toHaveLength(2);
  expect(f.writes).toHaveLength(0);
});

it("clears draft edits and confirmation before access can be refreshed", async () => {
  const f = await setup({ catalog: true });
  const picker = await screen.findByLabelText("Agent profile");
  fireEvent.change(picker, { target: { value: "troubleshooter" } });
  fireEvent.change(screen.getByLabelText("New agent name"), {
    target: { value: "Important draft" },
  });
  fireEvent.change(picker, { target: { value: "custom" } });
  expect(screen.getByRole("button", { name: "Keep editing" })).toHaveFocus();
  act(() => f.client.clearAccess());
  expect(screen.queryByDisplayValue("Important draft")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Discard edits and continue" }),
  ).toBeNull();
  expect(screen.queryByLabelText("Agent profile")).toBeNull();
  expect(f.writes).toHaveLength(0);
});

it("rejects rehashed Custom collisions or invalid Unicode but preserves valid non-BMP text", () => {
  const start = profile("judge");
  const { digest: _digest, ...content } = start;
  const revised = {
    ...content,
    instructions: "📋 Verify the supporting evidence.",
  };
  expect(
    initialDraftInputs({ ...revised, digest: digest(revised) }).instructions,
  ).toBe(revised.instructions);
  for (const item of [
    { ...revised, profile_id: "custom" },
    { ...revised, instructions: "\ud800" },
  ]) {
    expect(() =>
      initialDraftInputs({ ...item, digest: digest(item) }),
    ).toThrow();
  }
});

it("shows saving status and withholds retry until the first create result", async () => {
  const response = deferred<Response>();
  const f = await setup({ mutate: () => response.promise });
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
  await waitFor(() => expect(f.writes).toHaveLength(1));
  expect(
    screen.queryByRole("button", { name: "Retry same agent create" }),
  ).toBeNull();
  expect(screen.getByText("Saving draft…")).toBeVisible();
  await act(async () => {
    response.resolve(json({}, 503, expiry));
  });
  expect(
    await screen.findByRole("button", { name: "Retry same agent create" }),
  ).toBeEnabled();
  expect(f.writes).toHaveLength(1);
});

it.each([202, 503])(
  "refuses to lengthen the first retry deadline on a later HTTP %i",
  async (status) => {
    const f = await setup({
      mutate: async ({ body }, call) =>
        call === 1
          ? json({}, 503, new Date(Date.now() + 30000).toISOString())
          : json(created(body), status, expiry, {
              Location: base + "/agents/agent-new",
            }),
    });
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Save new draft" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Retry same agent create" }),
    );
    await waitFor(() => expect(f.writes).toHaveLength(2));
    await screen.findByText(/Draft creation could not be confirmed/);
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 60000);
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: "Retry same agent create" }),
      );
    });
    expect(f.writes).toHaveLength(2);
    expect(f.client.hasUnconfirmedCreate("agent")).toBe(true);
  },
);
