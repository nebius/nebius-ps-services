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
import platform from "../../docs/contracts/fixtures/platform.json";
import { modelBase, modelRecord } from "./test/model-configuration-fixtures";
import { AgentDrafts } from "./AgentDrafts";
import { createSessionClient } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import type { SpecialistContracts } from "./lib/specialist-contracts";
import {
  savedDraftCapabilities,
  savedDraftSettings,
} from "./lib/agent-authoring";
import { authoringContent } from "./lib/authoring-digest";
import type { AuthoringOptions } from "./lib/agent-authoring";
import { agentCheckBlockers } from "./lib/agent-validation";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

type Agent = SpecialistContracts["AgentDefinition"];
const caches: QueryClient[] = [];
const clients: ReturnType<typeof createSessionClient>[] = [];
const expiry = "2099-01-01T00:00:00+00:00";
const serverDate = new Date().toUTCString();
const base = "/v1/tenants/tenant-one/projects/project-one/agents";
const json = (value: unknown, status = 200, expires?: string) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: serverDate,
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
    },
  });
function draft(): Agent {
  const settings = validateSpecialistContract(
    "AgentSettings",
    structuredClone(
      platform.schemas.find((item) => item.name === "general-agent-settings")
        ?.value,
    ),
  );
  settings.name = "Saved helper";
  settings.examples = ["Summarize the first document.\nKeep its references."];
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
function view(
  read = true,
  manage = true,
  project = "project-one",
  models = false,
) {
  return {
    principal_display_name: "Draft author",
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
    governance_permissions: [],
    project_permissions: {
      application_project_id: project,
      authorization_revision: 1,
      permissions: [
        "project.view",
        ...(read ? ["project.agents.read"] : []),
        ...(manage ? ["project.agents.manage"] : []),
        ...(models ? ["project.models.read"] : []),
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
const optionsPath =
  "/v1/tenants/tenant-one/projects/project-one/agent-authoring-options";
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
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    release_id: "fixture",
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
  return {
    ...value,
    projection_sha256: bytesToHex(
      sha256(new TextEncoder().encode(authoringContent(value))),
    ),
  };
}
function revisionReceipt(
  body: SpecialistContracts["AgentDefinitionRevision"],
  initial = draft(),
): Agent {
  return {
    ...initial,
    revision: body.expected_revision + 1,
    settings: body.settings,
    state: "draft",
    blocking_codes: ["configuration_not_checked"],
    candidate_digest: bytesToHex(
      sha256(new TextEncoder().encode(authoringContent(body.settings))),
    ),
  };
}
async function setup(
  options: {
    agent?: Agent;
    read?: boolean;
    manage?: boolean;
    model?: () => Promise<Response>;
    page?: (url: URL) => Promise<Response>;
    get?: () => Promise<Response>;
    authoring?: () => Promise<Response>;
    mutate?: (
      body: SpecialistContracts["AgentDefinitionRevision"],
      call: number,
    ) => Promise<Response>;
    disable?: (
      body: SpecialistContracts["AgentDefinitionCommand"],
      call: number,
    ) => Promise<Response>;
    check?: (
      body: SpecialistContracts["AgentDefinitionCommand"],
      call: number,
    ) => Promise<Response>;
  } = {},
) {
  const initial = options.agent ?? draft();
  const disableWrites: {
    key: string | null;
    body: SpecialistContracts["AgentDefinitionCommand"];
  }[] = [];
  const checks: {
    path: string;
    key: string | null;
    body: SpecialistContracts["AgentDefinitionCommand"];
  }[] = [];
  const writes: {
    key: string | null;
    body: SpecialistContracts["AgentDefinitionRevision"];
  }[] = [];
  const calls: string[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    calls.push(url.pathname + url.search);
    if (url.pathname === "/auth/logout" && init?.method === "POST")
      return new Response(null, { status: 204 });
    if (url.pathname === "/v1/session")
      return json(
        view(
          options.read,
          options.manage,
          url.searchParams.get("application_project_id") ?? "project-one",
          Boolean(options.model),
        ),
      );
    if (init?.method === "POST") {
      if (url.pathname.endsWith("/disable")) {
        const body = JSON.parse(
          String(init.body),
        ) as SpecialistContracts["AgentDefinitionCommand"];
        disableWrites.push({
          key: new Headers(init.headers).get("Idempotency-Key"),
          body,
        });
        return options.disable
          ? options.disable(body, disableWrites.length)
          : json(disabled(initial), 200, expiry);
      }
      if (url.pathname.endsWith("/validate")) {
        const body = JSON.parse(
          String(init.body),
        ) as SpecialistContracts["AgentDefinitionCommand"];
        checks.push({
          path: url.pathname,
          key: new Headers(init.headers).get("Idempotency-Key"),
          body,
        });
        return options.check
          ? options.check(body, checks.length)
          : json(
              {
                ...initial,
                state: "draft",
                blocking_codes: [
                  "configuration_unavailable",
                  "model_authority_unavailable",
                ],
              },
              200,
              expiry,
            );
      }
      const body = JSON.parse(
        String(init.body),
      ) as SpecialistContracts["AgentDefinitionRevision"];
      writes.push({
        key: new Headers(init.headers).get("Idempotency-Key"),
        body,
      });
      return options.mutate
        ? options.mutate(body, writes.length)
        : json(revisionReceipt(body, initial), 200, expiry);
    }
    if (url.pathname === modelBase + "/configuration-one" && options.model)
      return options.model();
    if (url.pathname === optionsPath)
      return options.authoring ? options.authoring() : json(choices());
    if (url.pathname === base)
      return options.page
        ? options.page(url)
        : json({ items: [initial], next_cursor: null });
    if (url.pathname === `${base}/agent-one`)
      return options.get ? options.get() : json(initial);
    throw new Error("Unexpected fixture request");
  };
  const queries = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(queries);
  const client = createSessionClient(queries, fetcher);
  clients.push(client);
  const session = await client.bootstrap("project-one");
  const refreshAccess = vi.fn(async () => undefined);
  const rendered = render(
    <AgentDrafts
      client={client}
      session={session}
      refreshAccess={refreshAccess}
    />,
  );
  return {
    disableWrites,
    initial,
    client,
    session,
    writes,
    checks,
    calls,
    refreshAccess,
    ...rendered,
  };
}
async function open() {
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved helper · revision 1" }),
  );
  await screen.findByRole("textbox", { name: "Agent name" });
}
function review() {
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  expect(
    screen.getByRole("region", { name: "Saved capability requests" }),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
}
function save() {
  fireEvent.click(screen.getByRole("button", { name: "Save draft revision" }));
}
function checkConfiguration() {
  fireEvent.click(screen.getByRole("button", { name: "Check configuration" }));
}

it("leaves focus on saved draft controls while background choices arrive and on invalid navigation", async () => {
  let resolveOptions!: (response: Response) => void;
  const result = await setup({
    authoring: () =>
      new Promise<Response>((resolve) => {
        resolveOptions = resolve;
      }),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  const back = screen.getByRole("button", { name: "Back to purpose" });
  back.focus();
  await act(async () => {
    resolveOptions(json(choices()));
  });
  expect(back).toHaveFocus();
  fireEvent.click(back);
  const name = screen.getByRole("textbox", { name: "Agent name" });
  fireEvent.change(name, { target: { value: "   " } });
  const next = screen.getByRole("button", { name: "Review capabilities" });
  next.focus();
  fireEvent.click(next);
  expect(next).toHaveFocus();
  expect(
    screen.getByRole("heading", { name: "Purpose (step 1 of 3)" }),
  ).toBeVisible();
  expect(result.writes).toHaveLength(0);
  expect(result.checks).toHaveLength(0);
});

it.each(["mounted", "reopened"])(
  "rejects newer content that does not match its digest in a %s editor",
  async (kind) => {
    let latest = draft();
    latest.candidate_digest = bytesToHex(
      sha256(new TextEncoder().encode(authoringContent(latest.settings))),
    );
    const initial = latest;
    const f = await setup({
      agent: initial,
      get: async () => json(latest),
      mutate: async () => json({}, 503, expiry),
    });
    await open();
    review();
    save();
    await screen.findByText(/This save could not be confirmed/);
    if (kind === "reopened") {
      f.unmount();
      render(
        <AgentDrafts
          client={f.client}
          session={f.session}
          refreshAccess={f.refreshAccess}
        />,
      );
      await open();
    }
    const next = revisionReceipt(f.writes[0].body, initial);
    latest = { ...next, settings: { ...next.settings, name: "Substituted" } };
    fireEvent.click(
      screen.getByRole("button", { name: "Check latest revision" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Check latest revision" }),
      ).toBeEnabled(),
    );
    expect(screen.queryByDisplayValue("Substituted")).toBeNull();
    expect(
      screen.getByRole("button", { name: "Disable agent" }),
    ).toBeDisabled();
    latest = next;
    fireEvent.click(
      screen.getByRole("button", { name: "Check latest revision" }),
    );
    await screen.findByText(/A newer revision is available/);
    expect(screen.getByRole("textbox", { name: "Agent name" })).toBeEnabled();
    expect(f.writes).toHaveLength(1);
  },
);

it("reserves only revision metadata for one agent and refuses stale capabilities", async () => {
  const f = await setup();
  f.unmount();
  const command = {
    kind: "save" as const,
    revision: 1,
    candidateDigest: f.initial.candidate_digest,
    createdAt: f.initial.created_at,
    body: f.initial.settings,
  };
  const first = f.client.beginAgentEdit(f.session, "agent-one", command);
  expect(Object.isFrozen(first)).toBe(true);
  expect(Object.keys(first).sort()).toEqual([
    "candidateDigest",
    "createdAt",
    "kind",
    "operation",
    "revision",
  ]);
  expect(f.client.agentEdit(f.session, "agent-two")).toBeNull();
  expect(() =>
    f.client.beginAgentEdit(f.session, "agent-one", command),
  ).toThrow();
  const other = await f.client.bootstrap("project-two");
  expect(f.client.agentEdit(other, "agent-one")).toBeNull();
  expect(() =>
    f.client.beginAgentEdit(f.session, "agent-two", command),
  ).toThrow();
  const restored = await f.client.bootstrap("project-one");
  expect(f.client.agentEdit(restored, "agent-one")).toBe(first);
  expect(f.client.resolveAgentEdit(first.operation)).toBe(true);
  const second = f.client.beginAgentEdit(restored, "agent-one", {
    ...command,
    kind: "disable",
  });
  expect(f.client.resolveAgentEdit(first.operation)).toBe(false);
  expect(f.client.agentEdit(restored, "agent-one")).toBe(second);
});

it.each(["save", "disable"])(
  "keeps uncertain %s through remount and access refresh until a definitive read",
  async (kind) => {
    let latest = draft();
    latest.candidate_digest = bytesToHex(
      sha256(new TextEncoder().encode(authoringContent(latest.settings))),
    );
    const original = latest;
    const f = await setup({
      agent: original,
      get: async () => json(latest),
      mutate: async () => json({}, 503, expiry),
      disable: async () => json({}, 503, expiry),
    });
    await open();
    if (kind === "disable")
      fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
    else {
      review();
      save();
    }
    await screen.findByText(
      new RegExp("This " + kind + " could not be confirmed"),
    );
    f.unmount();
    const session = await f.client.bootstrap("project-one");
    render(
      <AgentDrafts
        client={f.client}
        session={session}
        refreshAccess={f.refreshAccess}
      />,
    );
    await open();
    expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Check configuration" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Disable agent" }),
    ).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Retry this " + kind }),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Check latest revision" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Check latest revision" }),
      ).toBeEnabled(),
    );
    expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
    latest =
      kind === "disable"
        ? disabled(original)
        : revisionReceipt(f.writes[0].body, original);
    fireEvent.click(
      screen.getByRole("button", { name: "Check latest revision" }),
    );
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: "Agent name" })).toBeEnabled(),
    );
    expect(f.writes.length + f.disableWrites.length).toBe(1);
    expect(f.checks).toHaveLength(0);
  },
);

it("keeps the original disable unresolved when newer-looking reads are nonfinal or substitute settings", async () => {
  const initial = draft();
  initial.candidate_digest = bytesToHex(
    sha256(new TextEncoder().encode(authoringContent(initial.settings))),
  );
  let latest = initial,
    status = 200;
  const f = await setup({
    agent: initial,
    get: async () => json(latest, status),
    disable: async () => json({}, 503, expiry),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
  await screen.findByText(/This disable could not be confirmed/);
  f.unmount();
  render(
    <AgentDrafts
      client={f.client}
      session={f.session}
      refreshAccess={f.refreshAccess}
    />,
  );
  await open();
  const read = async () => {
    fireEvent.click(
      screen.getByRole("button", { name: "Check latest revision" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Check latest revision" }),
      ).toBeEnabled(),
    );
  };
  latest = disabled(initial);
  status = 202;
  await read();
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
  status = 200;
  latest = {
    ...disabled(initial),
    settings: { ...initial.settings, instructions: "Substituted" },
  };
  await read();
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
  expect(screen.queryByDisplayValue("Substituted")).toBeNull();
  latest = disabled(initial);
  await read();
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeEnabled();
  expect(f.disableWrites).toHaveLength(1);
});

it.each(["status", "digest", "blockers", "active", "dropped predecessor"])(
  "rejects a revision receipt with changed %s",
  async (kind) => {
    const original = {
      ...draft(),
      active_revision: kind === "dropped predecessor" ? 1 : null,
    };
    const f = await setup({
      agent: original,
      mutate: async (body) => {
        const next = revisionReceipt(body, original);
        if (kind === "digest") next.candidate_digest = "b".repeat(64);
        if (kind === "blockers") next.blocking_codes = [];
        if (kind === "active") next.active_revision = next.revision;
        if (kind === "dropped predecessor") next.active_revision = null;
        return json(next, kind === "status" ? 202 : 200, expiry);
      },
    });
    await open();
    review();
    save();
    await waitFor(() => expect(f.writes).toHaveLength(1));
    await waitFor(() => expect(screen.queryByText("Saving…")).toBeNull());
    expect(screen.queryByText(/Draft revision 2 saved/)).toBeNull();
    expect(screen.getByText(/This save could not be confirmed/)).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Save draft revision" }),
    ).toBeDisabled();
  },
);

it("does not settle a disable on a 202 with a plausible response", async () => {
  const f = await setup({
    disable: async () => json(disabled(draft()), 202, expiry),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
  await waitFor(() => expect(f.disableWrites).toHaveLength(1));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Check latest revision" }),
    ).toBeEnabled(),
  );
  expect(screen.queryByText(/Agent disabled. Saved revisions/)).toBeNull();
  expect(screen.getByText(/disable could not be confirmed/)).toBeVisible();
});

it.each(["page", "detail", "choices"])(
  "rejects nonfinal %s reads before rendering their content",
  async (kind) => {
    const f = await setup({
      page: async () =>
        json(
          { items: [draft()], next_cursor: null },
          kind === "page" ? 202 : 200,
        ),
      get: async () => json(draft(), kind === "detail" ? 202 : 200),
      authoring: async () => json(choices(), 202),
    });
    if (kind === "page") {
      await screen.findByText(/Saved drafts are unavailable/);
      expect(screen.queryByText(/Saved helper/)).toBeNull();
    } else if (kind === "detail") {
      fireEvent.click(
        await screen.findByRole("button", {
          name: "Saved helper · revision 1",
        }),
      );
      await screen.findByText(/latest draft could not be loaded/);
      expect(screen.queryByRole("textbox", { name: "Agent name" })).toBeNull();
    } else {
      await open();
      fireEvent.click(
        screen.getByRole("button", { name: "Review capabilities" }),
      );
      await screen.findByText(/Authoring choices are unavailable/);
      expect(
        screen.queryByRole("option", { name: "runtime-declared" }),
      ).toBeNull();
    }
    expect(f.writes).toHaveLength(0);
  },
);

it.each(["save", "disable"])(
  "keeps a previous %s unresolved when a retry is rejected",
  async (kind) => {
    const attempt = async (_: unknown, call: number) =>
      json({}, call === 1 ? 503 : 422, expiry);
    const f = await setup({ mutate: attempt, disable: attempt });
    await open();
    if (kind === "save") {
      review();
      save();
    } else
      fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Retry this " + kind }),
    );
    const writes = kind === "save" ? f.writes : f.disableWrites;
    await waitFor(() => expect(writes).toHaveLength(2));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Check latest revision" }),
      ).toBeEnabled(),
    );
    expect(
      screen.getByRole("button", { name: "Disable agent" }),
    ).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Retry this " + kind }),
    ).toBeNull();
    expect(writes[1]).toEqual(writes[0]);
    fireEvent.click(
      screen.getByRole("button", { name: "Check latest revision" }),
    );
    expect(
      await screen.findByText(new RegExp("does not yet confirm this " + kind)),
    ).toBeVisible();
    expect(writes).toHaveLength(2);
  },
);

it.each(["save", "disable", "configuration check"])(
  "keeps the original %s retry deadline",
  async (kind) => {
    const attempt = async (_: unknown, call: number) =>
      json(
        {},
        503,
        call === 1
          ? new Date(Date.parse(serverDate) + 30000).toISOString()
          : expiry,
      );
    const f = await setup({
      mutate: attempt,
      disable: attempt,
      check: attempt,
    });
    await open();
    if (kind === "save") {
      review();
      save();
    } else if (kind === "disable")
      fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
    else checkConfiguration();
    const writes =
      kind === "save"
        ? f.writes
        : kind === "disable"
          ? f.disableWrites
          : f.checks;
    fireEvent.click(
      await screen.findByRole("button", { name: "Retry this " + kind }),
    );
    await waitFor(() => expect(writes).toHaveLength(2));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Check latest revision" }),
      ).toBeEnabled(),
    );
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 60000);
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: "Retry this " + kind }),
      );
    });
    expect(writes).toHaveLength(2);
    expect(writes[0]).toEqual(writes[1]);
  },
);

it("finishes the pending budget comparison when review opens before choices arrive", async () => {
  const agent = draft();
  agent.settings.resource_profile_id = "runtime-declared";
  agent.settings.budget_profile_id = "budget-declared";
  let finish!: (value: Response) => void;
  const pending = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const result = await setup({ agent, authoring: () => pending });
  await open();
  review();
  const panel = screen.getByRole("region", { name: "Access and readiness" });
  expect(panel).toHaveTextContent("Loading the declared budget");
  expect(panel).not.toHaveTextContent("No matching budget");
  expect(
    screen.getByRole("heading", { name: "Review (step 3 of 3)" }),
  ).toHaveFocus();
  await act(async () => {
    finish(json(choices()));
    await pending;
  });
  expect(
    await within(panel).findByRole("list", {
      name: "Requests above declared limits",
    }),
  ).toHaveTextContent("20 requested, 1 declared");
  expect(
    screen.getByRole("heading", { name: "Review (step 3 of 3)" }),
  ).toHaveFocus();
  expect(result.calls.filter((path) => path === optionsPath)).toHaveLength(1);
  expect(result.writes).toEqual([]);
});

it("reports both helper ceilings without changing the saved request", async () => {
  const agent = draft();
  Object.assign(agent.settings.safeguards, {
    optional_helpers: true,
    max_helpers: 3,
    max_parallel_helpers: 2,
    max_depth: 1,
  });
  const result = await setup({ agent });
  await capabilityEditor();
  changeCapabilities();
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  const differences = screen.getByRole("list", {
    name: "Requests above declared limits",
  });
  expect(differences).toHaveTextContent("Helpers · 3 requested, 0 declared");
  expect(differences).toHaveTextContent(
    "Parallel helpers · 2 requested, 0 declared",
  );
  expect(result.writes).toHaveLength(0);
});

it("moves keyboard focus through saved draft steps without saving or losing edits", async () => {
  const result = await setup();
  await open();
  fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
    target: { value: "Keyboard revision" },
  });
  const next = screen.getByRole("button", { name: "Review capabilities" });
  next.focus();
  fireEvent.click(next);
  expect(
    screen.getByRole("heading", { name: "Capabilities (step 2 of 3)" }),
  ).toHaveFocus();
  const reviewButton = screen.getByRole("button", { name: "Review draft" });
  reviewButton.focus();
  fireEvent.click(reviewButton);
  expect(
    screen.getByRole("heading", { name: "Review (step 3 of 3)" }),
  ).toHaveFocus();
  expect(
    screen
      .getByRole("list", { name: "Draft authoring steps" })
      .querySelector('[aria-current="step"]'),
  ).toHaveTextContent("Review");
  fireEvent.click(screen.getByRole("button", { name: "Back to purpose" }));
  expect(
    screen.getByRole("heading", { name: "Purpose (step 1 of 3)" }),
  ).toHaveFocus();
  expect(screen.getByRole("textbox", { name: "Agent name" })).toHaveValue(
    "Keyboard revision",
  );
  expect(result.writes).toHaveLength(0);
  expect(result.checks).toHaveLength(0);
});

it("checks only the exact saved candidate and preserves settings and active predecessor", async () => {
  const initial = { ...draft(), revision: 3, active_revision: 2 };
  const result = await setup({ agent: initial });
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved helper · revision 3" }),
  );
  await screen.findByRole("textbox", { name: "Agent name" });
  expect(result.checks).toHaveLength(0);
  checkConfiguration();
  await screen.findByText(/Configuration checked for saved revision 3/);
  expect(result.checks).toEqual([
    {
      path: `${base}/agent-one/validate`,
      key: expect.stringMatching(/^[A-Za-z0-9_-]{16,128}$/),
      body: {
        expected_revision: 3,
        candidate_digest: initial.candidate_digest,
      },
    },
  ]);
  expect(result.writes).toHaveLength(0);
  expect(screen.getByRole("textbox", { name: "Instructions" })).toHaveValue(
    initial.settings.instructions,
  );
  expect(screen.getByText(/Active revision: 2/)).toBeVisible();
  expect(
    screen.getByText(agentCheckBlockers.configuration_unavailable),
  ).toBeVisible();
  expect(
    screen.getByText(agentCheckBlockers.model_authority_unavailable),
  ).toBeVisible();
  expect(result.client.hasUnconfirmedCreate("agent-validation")).toBe(false);
});

it("does not autosave unsaved purpose or capability edits to check configuration", async () => {
  const { checks, writes } = await setup();
  await open();
  fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
    target: { value: "Unsaved name" },
  });
  expect(
    screen.getByRole("button", { name: "Check configuration" }),
  ).toBeDisabled();
  checkConfiguration();
  fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
    target: { value: "Saved helper" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  await screen.findByRole("region", { name: "Saved capability requests" });
  const input = screen.getByRole("spinbutton", {
    name: "Draft maximum model calls",
  });
  fireEvent.change(input, { target: { value: "17" } });
  expect(
    screen.getByRole("button", { name: "Check configuration" }),
  ).toBeDisabled();
  expect(checks).toHaveLength(0);
  expect(writes).toHaveLength(0);
});

it.each(["active", "disabled", "blocked", "active-head"])(
  "does not check incompatible saved state %s",
  async (state) => {
    const initial = draft();
    if (state === "active-head") initial.active_revision = initial.revision;
    else initial.state = state as Agent["state"];
    const { checks } = await setup({ agent: initial });
    await open();
    expect(
      screen.getByRole("button", { name: "Check configuration" }),
    ).toBeDisabled();
    checkConfiguration();
    expect(checks).toHaveLength(0);
  },
);

it("read-only access offers no configuration-check action", async () => {
  const { checks } = await setup({ manage: false });
  await open();
  expect(
    screen.queryByRole("button", { name: "Check configuration" }),
  ).not.toBeInTheDocument();
  expect(checks).toHaveLength(0);
});

it("keeps check uncertainty independent from a new-agent creation marker", async () => {
  const { client, checks } = await setup({
    check: async () => json({}, 200, expiry),
  });
  const resolveCreate = client.beginCreate("agent");
  await open();
  checkConfiguration();
  await screen.findByText(/This configuration check could not be confirmed/);
  expect(client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(client.hasUnconfirmedCreate("agent-validation")).toBe(true);
  resolveCreate();
  expect(client.hasUnconfirmedCreate("agent")).toBe(false);
  expect(client.hasUnconfirmedCreate("agent-validation")).toBe(true);
  expect(checks).toHaveLength(1);
});

it("does not offer check retry after a transport failure without an advertised window", async () => {
  const { checks } = await setup({
    check: async () => {
      throw new Error("private failure");
    },
  });
  await open();
  checkConfiguration();
  await screen.findByText(/This configuration check could not be confirmed/);
  expect(
    screen.queryByRole("button", { name: "Retry this configuration check" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText(/private failure/)).not.toBeInTheDocument();
  checkConfiguration();
  expect(checks).toHaveLength(1);
});

it("rechecks check retry expiry at click time and retains uncertainty", async () => {
  const { client, checks } = await setup({
    check: async () => json({}, 200, expiry),
  });
  await open();
  checkConfiguration();
  const retry = await screen.findByRole("button", {
    name: "Retry this configuration check",
  });
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2100-01-01T00:00:00Z"));
  fireEvent.click(retry);
  await screen.findByText(/configuration-check retry window has closed/);
  expect(client.hasUnconfirmedCreate("agent-validation")).toBe(true);
  expect(checks).toHaveLength(1);
});

it("keeps one check in flight and blocks edits until its exact receipt", async () => {
  let finish: (response: Response) => void = () => undefined;
  const { checks, initial } = await setup({
    check: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await open();
  checkConfiguration();
  checkConfiguration();
  expect(checks).toHaveLength(1);
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
  finish(
    json(
      { ...initial, blocking_codes: ["model_authority_unavailable"] },
      200,
      expiry,
    ),
  );
  await screen.findByText(/Configuration checked for saved revision/);
});

it.each([
  201,
  202,
  "malformed",
  "changed-active",
  "changed-settings",
  "unknown-code",
] as const)(
  "retains exact unknown check on %s and retries the original payload and key",
  async (variant) => {
    const result = await setup({
      check: async (_body, call) => {
        const value = {
          ...draft(),
          blocking_codes: ["model_authority_unavailable"],
        };
        if (call === 1) {
          if (variant === "malformed") return json({}, 200, expiry);
          if (variant === "changed-active") value.active_revision = 1;
          if (variant === "changed-settings")
            value.settings = {
              ...value.settings,
              name: "Server rewrote saved settings",
            };
          if (variant === "unknown-code")
            value.blocking_codes = [
              "model_authority_unavailable",
              "secret-arbitrary-text",
            ];
          return json(
            value,
            typeof variant === "number" ? variant : 200,
            expiry,
          );
        }
        return json(value, 200, expiry);
      },
    });
    await open();
    checkConfiguration();
    await screen.findByText(/This configuration check could not be confirmed/);
    expect(screen.queryByText(/secret-arbitrary-text/)).not.toBeInTheDocument();
    expect(result.client.hasUnconfirmedCreate("agent-validation")).toBe(true);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry this configuration check" }),
    );
    await screen.findByText(/Configuration checked for saved revision/);
    expect(result.checks).toHaveLength(2);
    expect(result.checks[1]).toEqual(result.checks[0]);
    expect(result.writes).toHaveLength(0);
  },
);

it("requires a fresh saved detail after a definitive first check conflict", async () => {
  const { checks } = await setup({
    check: async (_body, call) =>
      call === 1
        ? json({}, 409)
        : json(
            { ...draft(), blocking_codes: ["model_authority_unavailable"] },
            200,
            expiry,
          ),
  });
  await open();
  checkConfiguration();
  await screen.findByText(/The check was not admitted/);
  expect(
    screen.getByRole("button", { name: "Check configuration" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Check latest revision" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Check configuration" }),
    ).toBeEnabled(),
  );
  checkConfiguration();
  await screen.findByText(/Configuration checked for saved revision/);
  expect(checks[1].key).not.toBe(checks[0].key);
});

it.each([409, 413, 422])(
  "a later %s does not settle an earlier unknown configuration check",
  async (status) => {
    const { client, checks } = await setup({
      check: async (_body, call) =>
        call === 1 ? json({}, 200, expiry) : json({}, status),
    });
    await open();
    checkConfiguration();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Retry this configuration check",
      }),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("button", {
          name: "Retry this configuration check",
        }),
      ).not.toBeInTheDocument(),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Check latest revision" }),
    );
    await screen.findByText(/latest saved revision does not confirm/);
    expect(client.hasUnconfirmedCreate("agent-validation")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Check configuration" }),
    ).toBeDisabled();
    expect(checks).toHaveLength(2);
  },
);

it.each(["visibilitychange", "pagehide", "pageshow"])(
  "%s invalidates check retry permission",
  async (event) => {
    const { checks } = await setup({
      check: async () => json({}, 200, expiry),
    });
    await open();
    checkConfiguration();
    await screen.findByRole("button", {
      name: "Retry this configuration check",
    });
    fireEvent(
      event === "visibilitychange" ? document : window,
      new Event(event),
    );
    expect(
      screen.queryByRole("button", { name: "Retry this configuration check" }),
    ).not.toBeInTheDocument();
    expect(checks).toHaveLength(1);
  },
);

it.each([401, 403])(
  "current %s clears protected check state but preserves unknown marker",
  async (status) => {
    const result = await setup({ check: async () => json({}, status) });
    await open();
    checkConfiguration();
    await screen.findByRole("button", { name: "Refresh current access" });
    expect(
      screen.queryByRole("textbox", { name: "Instructions" }),
    ).not.toBeInTheDocument();
    const next = await result.client.bootstrap("project-one");
    result.rerender(
      <AgentDrafts
        client={result.client}
        session={next}
        refreshAccess={result.refreshAccess}
      />,
    );
    await open();
    expect(
      screen.getByText(
        /earlier configuration check in this project remains unconfirmed/,
      ),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Check configuration" }),
    ).toBeDisabled();
    expect(result.client.hasUnconfirmedCreate("agent")).toBe(false);
  },
);

it("preserves the project check marker across navigation and does not apply a late receipt", async () => {
  let finish: (response: Response) => void = () => undefined;
  const result = await setup({
    check: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await open();
  checkConfiguration();
  const next = await result.client.bootstrap("project-two");
  result.rerender(
    <AgentDrafts
      client={result.client}
      session={next}
      refreshAccess={result.refreshAccess}
    />,
  );
  expect(result.client.hasUnconfirmedCreate("agent-validation")).toBe(false);
  finish(
    json(
      { ...draft(), blocking_codes: ["model_authority_unavailable"] },
      200,
      expiry,
    ),
  );
  await waitFor(() =>
    expect(
      screen.queryByText(/Configuration checked for saved revision/),
    ).not.toBeInTheDocument(),
  );
  const original = await result.client.bootstrap("project-one");
  result.rerender(
    <AgentDrafts
      client={result.client}
      session={original}
      refreshAccess={result.refreshAccess}
    />,
  );
  await open();
  expect(result.client.hasUnconfirmedCreate("agent-validation")).toBe(true);
  expect(
    screen.getByRole("button", { name: "Check configuration" }),
  ).toBeDisabled();
  expect(result.checks).toHaveLength(1);
});
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

it("refreshes saved drafts after a separate new-draft save without a mutation", async () => {
  let items: Agent[] = [];
  const result = await setup({
    page: async () => json({ items, next_cursor: null }),
  });
  await screen.findByText("No saved agent drafts in this project.");
  items = [draft()];
  fireEvent.click(screen.getByRole("button", { name: "Refresh saved drafts" }));
  await screen.findByRole("button", { name: "Saved helper · revision 1" });
  expect(
    result.calls.filter((path) => path.startsWith(`${base}?`)),
  ).toHaveLength(2);
  expect(result.writes).toHaveLength(0);
});

it("saves purpose edits with exact capability settings and revision authority", async () => {
  const { initial, writes } = await setup();
  await open();
  fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
    target: { value: "Revised helper" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Instructions" }), {
    target: { value: "Review authorized files." },
  });
  review();
  expect(writes).toHaveLength(0);
  save();
  expect(
    await screen.findByText("Draft revision 2 saved. No work started."),
  ).toBeVisible();
  expect(writes).toHaveLength(1);
  expect(writes[0].body).toEqual({
    expected_revision: 1,
    settings: {
      ...initial.settings,
      name: "Revised helper",
      instructions: "Review authorized files.",
    },
  });
  expect(writes[0].key).toMatch(/^[a-f0-9-]{36}$/);
  expect(
    screen.getByText("This saved configuration has not been checked."),
  ).toBeVisible();
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});

it.each([false, true])(
  "enforces read and manage authority (read=%s)",
  async (read) => {
    const { calls, writes } = await setup({ read, manage: false });
    if (!read) {
      expect(
        screen.queryByRole("region", { name: "Saved agent drafts" }),
      ).not.toBeInTheDocument();
      expect(calls).toHaveLength(1);
    } else {
      await open();
      expect(
        screen.getByRole("textbox", { name: "Agent name" }),
      ).toBeDisabled();
      expect(
        screen.queryByRole("button", { name: "Review capabilities" }),
      ).not.toBeInTheDocument();
    }
    expect(writes).toHaveLength(0);
  },
);

it("rejects foreign and malformed pages before rendering protected contents", async () => {
  await setup({
    page: async () =>
      json({
        items: [
          {
            ...draft(),
            tenant_id: "foreign",
            settings: { ...draft().settings, name: "Foreign draft" },
          },
        ],
        next_cursor: null,
      }),
  });
  expect(await screen.findByText(/Saved drafts are unavailable/)).toBeVisible();
  expect(screen.queryByText(/Foreign draft/)).not.toBeInTheDocument();
});

it.each([".", ".."])(
  "rejects the URL dot-segment identity %s before offering navigation",
  async (identity) => {
    const { calls, writes } = await setup({
      page: async () =>
        json({
          items: [{ ...draft(), agent_definition_id: identity }],
          next_cursor: null,
        }),
    });
    await screen.findByText(/Saved drafts are unavailable/);
    expect(
      screen.queryByRole("button", { name: "Saved helper · revision 1" }),
    ).not.toBeInTheDocument();
    expect(calls.filter((path) => path.startsWith(base))).toEqual([
      `${base}?limit=50`,
    ]);
    expect(writes).toEqual([]);
  },
);

it("pages through bounded results and clears the previous editor", async () => {
  const { calls } = await setup({
    page: async (url) =>
      json(
        url.searchParams.has("cursor")
          ? { items: [], next_cursor: null }
          : { items: [draft()], next_cursor: "opaque-cursor" },
      ),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Next drafts" }));
  expect(
    await screen.findByText("No saved agent drafts in this project."),
  ).toBeVisible();
  expect(
    screen.queryByRole("textbox", { name: "Instructions" }),
  ).not.toBeInTheDocument();
  expect(calls.some((path) => path.includes("cursor=opaque-cursor"))).toBe(
    true,
  );
});

it("preserves one payload and key for an explicit retry after malformed success", async () => {
  const { writes } = await setup({
    mutate: async (body, call) =>
      call === 1
        ? json({ invalid: true }, 200, expiry)
        : json(revisionReceipt(body), 200, expiry),
  });
  await open();
  review();
  save();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry this save" }),
  );
  await screen.findByText("Draft revision 2 saved. No work started.");
  expect(writes).toHaveLength(2);
  expect(writes[1]).toEqual(writes[0]);
});

it.each([undefined, "bad", "2000-01-01T00:00:00Z"])(
  "does not offer blind retry with expiry %s",
  async (expires) => {
    const { writes } = await setup({
      mutate: async () => json({ invalid: true }, 200, expires),
    });
    await open();
    review();
    save();
    await screen.findByText(/This save could not be confirmed/);
    expect(
      screen.queryByRole("button", { name: "Retry this save" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Save draft revision" }),
    ).toBeDisabled();
    expect(writes).toHaveLength(1);
  },
);

it("rechecks expiry when a previously available retry is clicked", async () => {
  const { writes } = await setup({
    mutate: async () => json({ invalid: true }, 200, expiry),
  });
  await open();
  review();
  save();
  const retry = await screen.findByRole("button", { name: "Retry this save" });
  vi.spyOn(performance, "now").mockReturnValue(1e20);
  fireEvent.click(retry);
  expect(screen.getByText(/retry window has closed/)).toBeVisible();
  expect(writes).toHaveLength(1);
});

it("requires a newer authoritative revision after conflict before another edit", async () => {
  let latest = draft();
  const { writes } = await setup({
    get: async () => json(latest),
    mutate: async () => json({}, 409, expiry),
  });
  await open();
  review();
  save();
  await screen.findByText(/This revision conflicts/);
  expect(
    screen.queryByRole("button", { name: "Retry this save" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Check latest revision" }),
  );
  await screen.findByText(/does not yet confirm this save/);
  expect(
    screen.getByRole("button", { name: "Save draft revision" }),
  ).toBeDisabled();
  latest = revisionReceipt({
    expected_revision: 1,
    settings: { ...draft().settings, name: "Another author's revision" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Check latest revision" }),
  );
  await screen.findByText(/A newer revision is available/);
  expect(screen.getByRole("textbox", { name: "Agent name" })).toHaveValue(
    "Another author's revision",
  );
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeEnabled();
  expect(writes).toHaveLength(1);
});

it("clears draft contents on contract mismatch and refreshes only explicitly", async () => {
  const { writes, refreshAccess } = await setup({
    mutate: async () =>
      new Response(JSON.stringify({ status: 409, code: "contract_mismatch" }), {
        status: 409,
        headers: { "Content-Type": "application/problem+json" },
      }),
  });
  await open();
  review();
  save();
  expect(
    await screen.findByText(/Your access or the service changed/),
  ).toBeVisible();
  expect(screen.queryByText("Saved helper")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Retry this save" }),
  ).not.toBeInTheDocument();
  expect(refreshAccess).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current access" }),
  );
  expect(refreshAccess).toHaveBeenCalledOnce();
  expect(writes).toHaveLength(1);
});

it("discards late agent contents after a project change", async () => {
  let finish: (value: Response) => void = () => undefined;
  const { client, rerender, refreshAccess } = await setup({
    get: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved helper · revision 1" }),
  );
  const next = await client.bootstrap("project-two");
  rerender(
    <AgentDrafts
      client={client}
      session={next}
      refreshAccess={refreshAccess}
    />,
  );
  finish(json(draft()));
  await waitFor(() =>
    expect(
      screen.queryByRole("textbox", { name: "Instructions" }),
    ).not.toBeInTheDocument(),
  );
  expect(screen.queryByText(/Saved helper/)).not.toBeInTheDocument();
});

it.each(["literal", "nul"])(
  "handles %s NUL syntax without confusing text and control bytes",
  async (kind) => {
    const { writes } = await setup();
    await open();
    const instructions =
      kind === "literal"
        ? String.raw`Explain \u0000 notation.`
        : "before\x00after";
    fireEvent.change(screen.getByRole("textbox", { name: "Instructions" }), {
      target: { value: instructions },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Review capabilities" }),
    );
    if (kind === "literal") {
      fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
      save();
      await screen.findByText("Draft revision 2 saved. No work started.");
      expect(writes[0].body.settings.instructions).toBe(instructions);
    } else {
      expect(screen.getByText(/Enter a name and instructions/)).toBeVisible();
      expect(writes).toHaveLength(0);
    }
  },
);

it.each([413, 422])(
  "leaves rejected input editable after HTTP %s",
  async (status) => {
    const { writes } = await setup({ mutate: async () => json({}, status) });
    await open();
    fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
      target: { value: "Still editable" },
    });
    review();
    save();
    await screen.findByText(/The draft was rejected/);
    expect(screen.getByRole("textbox", { name: "Agent name" })).toBeEnabled();
    expect(screen.getByRole("textbox", { name: "Agent name" })).toHaveValue(
      "Still editable",
    );
    expect(writes).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: "Retry this save" }),
    ).not.toBeInTheDocument();
  },
);

it("reloads drafts after explicit access refresh with unchanged authority", async () => {
  let available = false;
  const { client, rerender, refreshAccess } = await setup({
    page: async () =>
      available ? json({ items: [draft()], next_cursor: null }) : json({}, 503),
  });
  await screen.findByText(/Saved drafts are unavailable/);
  refreshAccess.mockImplementation(async () => {
    available = true;
    const next = await client.bootstrap("project-one");
    rerender(
      <AgentDrafts
        client={client}
        session={next}
        refreshAccess={refreshAccess}
      />,
    );
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current access" }),
  );
  expect(
    await screen.findByRole("button", { name: "Saved helper · revision 1" }),
  ).toBeVisible();
  expect(
    screen.queryByText(/Your access or the service changed/),
  ).not.toBeInTheDocument();
  expect(refreshAccess).toHaveBeenCalledOnce();
});

it("keeps transport failures uncertain without inventing a retry window", async () => {
  const { writes } = await setup({
    mutate: async () => {
      throw new Error("network unavailable");
    },
  });
  await open();
  review();
  save();
  await screen.findByText(/This save could not be confirmed/);
  expect(
    screen.queryByRole("button", { name: "Retry this save" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Save draft revision" }),
  ).toBeDisabled();
  expect(writes).toHaveLength(1);
});

it("does not replace a saved revision with an older server projection", async () => {
  await setup();
  await open();
  fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
    target: { value: "Latest confirmed name" },
  });
  review();
  save();
  await screen.findByText("Draft revision 2 saved. No work started.");
  fireEvent.click(
    screen.getByRole("button", { name: "Check latest revision" }),
  );
  await screen.findByText(/The latest draft could not be loaded/);
  expect(screen.getByRole("textbox", { name: "Agent name" })).toHaveValue(
    "Latest confirmed name",
  );
  expect(screen.getByText("Revision 2 · draft")).toBeVisible();
});

it.each(["visibilitychange", "pagehide", "pageshow"])(
  "invalidates retry permission after %s",
  async (event) => {
    const { writes } = await setup({
      mutate: async () => json({ invalid: true }, 200, expiry),
    });
    await open();
    review();
    save();
    await screen.findByRole("button", { name: "Retry this save" });
    fireEvent(
      event === "visibilitychange" ? document : window,
      new Event(event),
    );
    expect(
      screen.queryByRole("button", { name: "Retry this save" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Save draft revision" }),
    ).toBeDisabled();
    expect(writes).toHaveLength(1);
  },
);

it("does not restore retry permission from a response arriving after page interruption", async () => {
  let release: (response: Response) => void = () => undefined;
  const { writes } = await setup({
    mutate: () =>
      new Promise((resolve) => {
        release = resolve;
      }),
  });
  await open();
  review();
  save();
  await waitFor(() => expect(writes).toHaveLength(1));
  fireEvent(window, new Event("pagehide"));
  release(json({ invalid: true }, 200, expiry));
  await screen.findByText(/This save could not be confirmed/);
  expect(
    screen.queryByRole("button", { name: "Retry this save" }),
  ).not.toBeInTheDocument();
});

async function capabilityEditor() {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  await waitFor(() =>
    expect(
      screen.getByRole("combobox", { name: "Draft resource profile" }),
    ).toBeEnabled(),
  );
}
function changeCapabilities() {
  fireEvent.change(
    screen.getByRole("combobox", { name: "Draft resource profile" }),
    { target: { value: "runtime-declared" } },
  );
  fireEvent.change(
    screen.getByRole("combobox", { name: "Draft budget profile" }),
    { target: { value: "budget-declared" } },
  );
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Draft maximum model calls" }),
    { target: { value: "29" } },
  );
  fireEvent.change(
    screen.getByRole("spinbutton", {
      name: "Draft maximum cost (USD microunits)",
    }),
    { target: { value: "41" } },
  );
  fireEvent.change(
    screen.getByRole("spinbutton", {
      name: "Draft maximum duration (seconds)",
    }),
    { target: { value: "83" } },
  );
}

it("revises exactly five requested capability fields without clamping to declared ceilings", async () => {
  const { initial, writes, calls } = await setup();
  await capabilityEditor();
  changeCapabilities();
  expect(screen.getByText("Declared budget ceilings")).toBeVisible();
  expect(screen.getByText("max duration ms")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  const differences = screen.getByRole("list", {
    name: "Requests above declared limits",
  });
  expect(differences).toHaveTextContent(
    "Model calls · 29 requested, 1 declared",
  );
  expect(differences).toHaveTextContent(
    "Cost in USD microunits · 41 requested, 0 declared",
  );
  expect(differences).toHaveTextContent(
    "Duration in milliseconds · 83000 requested, 1 declared",
  );
  expect(
    screen.getByText(
      /Requested limits: 29 model calls, 41 USD microunits, 83 seconds/,
    ),
  ).toBeVisible();
  save();
  await screen.findByText("Draft revision 2 saved. No work started.");
  expect(writes).toHaveLength(1);
  expect(writes[0].body).toEqual({
    expected_revision: 1,
    settings: {
      ...initial.settings,
      resource_profile_id: "runtime-declared",
      budget_profile_id: "budget-declared",
      safeguards: {
        ...initial.settings.safeguards,
        max_model_calls: 29,
        max_cost_microunits: 41,
        max_duration_seconds: 83,
      },
    },
  });
  expect(
    calls.every(
      (path) =>
        path.startsWith(base) ||
        path === optionsPath ||
        path.startsWith("/v1/session"),
    ),
  ).toBe(true);
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});

it.each(["unavailable", "malformed", "foreign", "stale-release", "digest"])(
  "preserves unresolved references and purpose-only saves when choices are %s",
  async (kind) => {
    const { initial, writes } = await setup({
      authoring: async () => {
        const value = choices();
        if (kind === "unavailable") return json({}, 503);
        if (kind === "malformed") return json({});
        if (kind === "foreign") value.application_project_id = "foreign";
        if (kind === "stale-release") value.release_id = "other-release";
        if (kind === "digest") value.projection_sha256 = "0".repeat(64);
        return json(value);
      },
    });
    await open();
    fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
      target: { value: "Edited purpose" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Review capabilities" }),
    );
    await screen.findByText(/Authoring choices are unavailable/);
    expect(
      screen.getByRole("combobox", { name: "Draft resource profile" }),
    ).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
    save();
    await screen.findByText("Draft revision 2 saved. No work started.");
    expect(writes[0].body.settings).toEqual({
      ...initial.settings,
      name: "Edited purpose",
    });
  },
);

it("does not convert disappeared replacement choices into saved references", async () => {
  let unavailable = false;
  const { initial, writes } = await setup({
    authoring: async () => (unavailable ? json({}, 503) : json(choices())),
  });
  await capabilityEditor();
  changeCapabilities();
  unavailable = true;
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh draft authoring choices" }),
  );
  await screen.findByText(/Authoring choices are unavailable/);
  expect(
    screen.getByRole("combobox", { name: "Draft resource profile" }),
  ).toHaveValue("runtime-declared");
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  expect(
    screen.getByText(
      /Review the requested usage limits and choose available replacement profiles/,
    ),
  ).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Save draft revision" }),
  ).not.toBeInTheDocument();
  expect(writes).toEqual([]);
  fireEvent.click(
    screen.getByRole("button", { name: "Keep saved profile references" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  save();
  await screen.findByText("Draft revision 2 saved. No work started.");
  expect(writes[0].body.settings.resource_profile_id).toBe(
    initial.settings.resource_profile_id,
  );
  expect(writes[0].body.settings.budget_profile_id).toBe(
    initial.settings.budget_profile_id,
  );
  expect(writes[0].body.settings.safeguards.max_model_calls).toBe(29);
});

it("retains edited capabilities and one CAS request for an uncertain exact retry", async () => {
  const { writes } = await setup({
    mutate: async (body, call) =>
      call === 1
        ? json({ invalid: true }, 200, expiry)
        : json(revisionReceipt(body), 200, expiry),
  });
  await capabilityEditor();
  changeCapabilities();
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  save();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry this save" }),
  );
  await screen.findByText("Draft revision 2 saved. No work started.");
  expect(writes).toHaveLength(2);
  expect(writes[1]).toEqual(writes[0]);
  expect(writes[0].body.settings.safeguards.max_cost_microunits).toBe(41);
});

it("drops late choices after project change and does not restore protected inputs", async () => {
  let complete: (response: Response) => void = () => undefined;
  const { client, rerender, refreshAccess } = await setup({
    authoring: () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  const next = await client.bootstrap("project-two");
  rerender(
    <AgentDrafts
      client={client}
      session={next}
      refreshAccess={refreshAccess}
    />,
  );
  complete(json(choices()));
  await waitFor(() =>
    expect(
      screen.queryByRole("spinbutton", { name: "Draft maximum model calls" }),
    ).not.toBeInTheDocument(),
  );
  expect(screen.queryByText("runtime-declared")).not.toBeInTheDocument();
  expect(screen.queryByText("Saved helper")).not.toBeInTheDocument();
});

it("clears capability editing on current access denial", async () => {
  const { writes, refreshAccess } = await setup({
    authoring: async () => json({}, 403),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  await screen.findByText(/Your access or the service changed/);
  expect(
    screen.queryByRole("spinbutton", { name: "Draft maximum model calls" }),
  ).not.toBeInTheDocument();
  expect(writes).toEqual([]);
  expect(refreshAccess).not.toHaveBeenCalled();
});

it.each(["calls", "cost", "seconds"] as const)(
  "rejects invalid %s without changing other saved settings",
  (field) => {
    const original = draft().settings;
    const snapshot = structuredClone(original);
    for (const value of [
      "",
      "0",
      "-1",
      "1.5",
      "Infinity",
      "NaN",
      "9007199254740992",
    ]) {
      const fields = { ...savedDraftCapabilities(original), [field]: value };
      expect(() =>
        savedDraftSettings(original, original, fields, null),
      ).toThrow();
      expect(original).toEqual(snapshot);
    }
  },
);

it("accepts exact usage bounds without changing inputs or requiring configured references", () => {
  const original = draft().settings;
  const snapshot = structuredClone(original);
  for (const values of [
    { calls: "1", cost: "1", seconds: "1" },
    { calls: "10000", cost: "1000000000", seconds: "604800" },
  ]) {
    const fields = { ...savedDraftCapabilities(original), ...values };
    const changed = savedDraftSettings(original, original, fields, null);
    expect(changed.safeguards.max_model_calls).toBe(Number(values.calls));
    expect(changed.safeguards.max_cost_microunits).toBe(Number(values.cost));
    expect(changed.safeguards.max_duration_seconds).toBe(
      Number(values.seconds),
    );
    changed.helpers.length = 0;
    expect(original).toEqual(snapshot);
  }
  for (const values of [
    { calls: "10001" },
    { cost: "1000000001" },
    { seconds: "604801" },
  ]) {
    expect(() =>
      savedDraftSettings(
        original,
        original,
        { ...savedDraftCapabilities(original), ...values },
        choices(),
      ),
    ).toThrow();
  }
});

it.each(["resource", "budget"] as const)(
  "requires available explicit replacement for %s",
  (field) => {
    const original = draft().settings;
    const fields = {
      ...savedDraftCapabilities(original),
      [field]: "unknown-replacement",
    };
    expect(() =>
      savedDraftSettings(original, original, fields, null),
    ).toThrow();
    expect(() =>
      savedDraftSettings(original, original, fields, choices()),
    ).toThrow();
  },
);

it("keeps invalid usage text editable and prevents admission", async () => {
  const { writes } = await setup();
  await capabilityEditor();
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Draft maximum model calls" }),
    { target: { value: "10001" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  expect(
    screen.getByRole("spinbutton", { name: "Draft maximum model calls" }),
  ).toHaveValue(10001);
  expect(
    screen.getByText(
      /Review the requested usage limits and choose available replacement profiles/,
    ),
  ).toBeVisible();
  expect(writes).toEqual([]);
});

function disabled(agent: Agent): Agent {
  return {
    ...agent,
    state: "disabled",
    active_revision: null,
    blocking_codes: ["agent_disabled"],
  };
}

it("disables the exact saved revision without rewriting settings", async () => {
  const { initial, disableWrites, writes, calls } = await setup();
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
  expect(
    await screen.findByText("Agent disabled. Saved revisions are retained."),
  ).toBeVisible();
  expect(disableWrites).toHaveLength(1);
  expect(disableWrites[0].body).toEqual({
    expected_revision: 1,
    candidate_digest: initial.candidate_digest,
  });
  expect(disableWrites[0].key).toBeTruthy();
  expect(writes).toHaveLength(0);
  expect(calls).toContain(`${base}/agent-one/disable`);
  expect(screen.getByRole("button", { name: "Disable agent" })).toBeDisabled();
  expect(screen.getByRole("textbox", { name: "Instructions" })).toHaveValue(
    initial.settings.instructions,
  );
});

it("requires unsaved purpose or capability edits to be resolved before disable", async () => {
  const { disableWrites } = await setup();
  await open();
  fireEvent.change(screen.getByRole("textbox", { name: "Agent name" }), {
    target: { value: "Unsaved" },
  });
  expect(screen.getByRole("button", { name: "Disable agent" })).toBeDisabled();
  expect(
    screen.getByText("Save or discard your edits before disabling this agent."),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Discard edits" }));
  expect(screen.getByRole("textbox", { name: "Agent name" })).toHaveValue(
    "Saved helper",
  );
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  fireEvent.change(screen.getByLabelText("Draft maximum model calls"), {
    target: { value: "25" },
  });
  expect(screen.getByRole("button", { name: "Disable agent" })).toBeDisabled();
  expect(disableWrites).toHaveLength(0);
});

it("retries an uncertain disable with only the original payload and key", async () => {
  const { disableWrites } = await setup({
    disable: async (_body, call) =>
      call === 1 ? json({}, 503, expiry) : json(disabled(draft()), 200, expiry),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
  expect(
    await screen.findByText(
      "This disable could not be confirmed. Check the latest revision before editing or submitting again.",
    ),
  ).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Retry this disable" }));
  expect(
    await screen.findByText("Agent disabled. Saved revisions are retained."),
  ).toBeVisible();
  expect(disableWrites).toHaveLength(2);
  expect(disableWrites[0]).toEqual(disableWrites[1]);
});

it.each([
  { revision: 2 },
  { state: "active", active_revision: 1 },
  { active_revision: 1 },
  { candidate_digest: "b".repeat(64) },
  { created_at: "2026-01-02T00:00:00Z" },
  { blocking_codes: ["configuration_not_checked"] },
  { settings: { ...draft().settings, name: "Changed without a revision" } },
  { agent_definition_id: "another-agent" },
  { application_project_id: "another-project" },
])(
  "rejects a disable response that changes the saved contract: %j",
  async (change) => {
    await setup({
      disable: async () =>
        json({ ...disabled(draft()), ...change }, 200, expiry),
    });
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
    expect(
      await screen.findByText(
        "This disable could not be confirmed. Check the latest revision before editing or submitting again.",
      ),
    ).toBeVisible();
    expect(
      screen.queryByText("Agent disabled. Saved revisions are retained."),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
  },
);

it("reconciles an uncertain disable from current saved state without attributing a receipt", async () => {
  let latest = draft();
  const { disableWrites } = await setup({
    get: async () => json(latest),
    disable: async () => {
      throw new Error("Connection lost");
    },
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
  await screen.findByText(
    "This disable could not be confirmed. Check the latest revision before editing or submitting again.",
  );
  expect(
    screen.queryByRole("button", { name: "Retry this disable" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Check latest revision" }),
  );
  await screen.findByText(
    "The latest revision does not yet confirm this disable. Keep this page open and check again before editing.",
  );
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeDisabled();
  latest = disabled(draft());
  fireEvent.click(
    screen.getByRole("button", { name: "Check latest revision" }),
  );
  await screen.findByText(
    "The current saved agent is disabled. Review it before making further changes.",
  );
  expect(screen.getByRole("textbox", { name: "Agent name" })).toBeEnabled();
  expect(disableWrites).toHaveLength(1);
});

it("does not offer disable to a reader without management authority", async () => {
  const { disableWrites } = await setup({ manage: false });
  await open();
  expect(
    screen.queryByRole("button", { name: "Disable agent" }),
  ).not.toBeInTheDocument();
  expect(disableWrites).toHaveLength(0);
});

it("discards a late disable response after changing projects", async () => {
  let finish: (value: Response) => void = () => undefined;
  const { client, rerender, refreshAccess, disableWrites } = await setup({
    disable: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Disable agent" }));
  await waitFor(() => expect(disableWrites).toHaveLength(1));
  const next = await client.bootstrap("project-two");
  rerender(
    <AgentDrafts
      client={client}
      session={next}
      refreshAccess={refreshAccess}
    />,
  );
  finish(json(disabled(draft()), 200, expiry));
  await waitFor(() =>
    expect(
      screen.queryByRole("textbox", { name: "Instructions" }),
    ).not.toBeInTheDocument(),
  );
  expect(
    screen.queryByText("Agent disabled. Saved revisions are retained."),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Retry this disable" }),
  ).not.toBeInTheDocument();
});

function withModel() {
  const agent = draft();
  agent.settings.model_selection = {
    configuration_id: "configuration-one",
    settings: {
      reasoning_effort: null,
      temperature: null,
      max_output_tokens: null,
    },
    settings_capability_digest: null,
    caching: null,
  };
  return agent;
}

function activeModel() {
  const record = modelRecord(3);
  record.state = "active";
  record.active_revision = 3;
  record.blocking_codes = [];
  record.cache_options = {
    state: "ready",
    capability_digest: "c".repeat(64),
    policy_digest: "d".repeat(64),
    default_option_id: "cache-auto-private",
    blocking_code: null,
    options: [
      {
        option_id: "cache-auto-private",
        label: "provider text is private",
        mode: "automatic",
        wire_mode: "openai_implicit",
        ttl: "30m",
        billing_basis: "token",
      },
      {
        option_id: "cache-off-private",
        label: "internal off label",
        mode: "disabled",
        wire_mode: "openai_bypass",
        ttl: "none",
        billing_basis: "token",
      },
    ],
  };
  return record;
}

async function editCaching() {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  return screen.findByRole("combobox", { name: "Prompt caching" });
}

it("reviews a scoped model default and submits an exact explicit choice only after a fresh read", async () => {
  const agent = withModel();
  const app = await setup({ agent, model: async () => json(activeModel()) });
  const control = await editCaching();
  expect(control).toHaveDisplayValue(
    "Use model default — Automatic (30 minutes)",
  );
  expect(control).toHaveAccessibleDescription(/reuse/i);
  expect(document.body.innerHTML).not.toMatch(
    /cache-auto-private|cache-off-private|openai_implicit|provider text is private|cccccccccccccccc/,
  );
  fireEvent.change(control, {
    target: {
      value: within(control).getByRole<HTMLOptionElement>("option", {
        name: "Off",
      }).value,
    },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  expect(screen.getByText("Prompt caching: Off")).toBeVisible();
  expect(screen.getByText(/configuration-one · revision 3/)).toBeVisible();
  expect(app.writes).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Save draft revision" }));
  await screen.findByText(/Draft revision 2 saved/);
  expect(
    app.calls.filter((x) => x === modelBase + "/configuration-one"),
  ).toHaveLength(2);
  expect(app.writes).toHaveLength(1);
  expect(app.writes[0]!.body.settings.model_selection).toEqual({
    ...agent.settings.model_selection,
    caching: {
      option_id: "cache-off-private",
      capability_digest: "c".repeat(64),
      policy_digest: "d".repeat(64),
    },
  });
  expect(localStorage.length + sessionStorage.length).toBe(0);
});

it("does not query or disclose a model without model read access", async () => {
  const app = await setup({ agent: withModel() });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  await screen.findByRole("region", { name: "Saved capability requests" });
  expect(app.calls.filter((x) => x.startsWith(modelBase))).toHaveLength(0);
  expect(screen.queryByRole("combobox", { name: "Prompt caching" })).toBeNull();
  expect(screen.queryByText(/configuration-one/)).toBeNull();
});

it.each(["foreign", "stale", "inactive", "malformed", "revoked", "failure"])(
  "keeps a changed choice out of the save after %s model detail",
  async (reason) => {
    let calls = 0;
    const app = await setup({
      agent: withModel(),
      model: async () => {
        const record = activeModel();
        if (++calls > 1) {
          if (reason === "foreign") record.application_project_id = "other";
          if (reason === "stale")
            record.cache_options.policy_digest = "e".repeat(64);
          if (reason === "inactive") record.active_revision = 2;
          if (reason === "malformed") record.cache_options.options.reverse();
          if (reason === "revoked") record.state = "revoked";
          if (reason === "failure") return json({}, 503);
        }
        return json(record);
      },
    });
    const control = await editCaching();
    fireEvent.change(control, {
      target: {
        value: within(control).getByRole<HTMLOptionElement>("option", {
          name: "Off",
        }).value,
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Save draft revision" }),
    );
    await screen.findByText(/Review prompt caching again/);
    expect(app.writes).toEqual([]);
    expect(calls).toBe(2);
    fireEvent.click(
      screen.getByRole("button", { name: "Discard caching change" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
    expect(
      screen.getByRole("button", { name: "Save draft revision" }),
    ).toBeEnabled();
    expect(app.writes).toEqual([]);
    expect(calls).toBe(2);
  },
);

it.each([
  "automatic",
  "unsupported",
  "denied",
  "unknown",
  "invalid-default",
  "duplicate",
  "ambiguous",
  "invalid-ttl",
  "foreign",
  "inactive",
])("presents %s without a misleading editable control", async (reason) => {
  const record = activeModel();
  const view = record.cache_options;
  let expected = /Prompt caching: Unavailable/;
  if (reason === "automatic") {
    view.options.length = 1;
    Object.assign(view.options[0], {
      ttl: "provider_managed",
      wire_mode: "provider_default",
    });
    expected = /Prompt caching: Automatic — managed by provider/;
  }
  if (reason === "unsupported") {
    Object.assign(view, {
      state: "not_applicable",
      policy_digest: null,
      default_option_id: null,
      options: [],
    });
    expected = /Prompt caching: Not applicable/;
  }
  if (reason === "denied" || reason === "unknown") {
    record.cache_options = modelRecord().cache_options;
    if (reason === "denied") {
      record.cache_options.blocking_code = "cache_policy_denied";
      expected = /Project policy does not permit/;
    } else expected = /Ask a model administrator/;
  }
  if (reason === "invalid-default") view.default_option_id = "not-offered";
  if (reason === "duplicate")
    view.options[1]!.option_id = view.options[0]!.option_id;
  if (reason === "ambiguous")
    view.options[1] = { ...view.options[0]!, option_id: "another" };
  if (reason === "invalid-ttl") view.options[1]!.ttl = "12h";
  if (reason === "foreign") record.tenant_id = "another";
  if (reason === "inactive") record.active_revision = null;
  const app = await setup({
    agent: withModel(),
    model: async () => json(record),
  });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  expect(await screen.findByText(expected)).toBeVisible();
  expect(screen.queryByRole("combobox", { name: "Prompt caching" })).toBeNull();
  expect(app.writes).toEqual([]);
});

it("requires an explicit decision to replace a stale pinned choice with inheritance", async () => {
  const agent = withModel();
  agent.settings.model_selection!.caching = {
    option_id: "cache-auto-private",
    capability_digest: "c".repeat(64),
    policy_digest: "f".repeat(64),
  };
  const app = await setup({ agent, model: async () => json(activeModel()) });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  expect(await screen.findByText(/choice is out of date/)).toBeVisible();
  expect(app.writes).toEqual([]);
  expect(screen.queryByRole("combobox", { name: "Prompt caching" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Use current default/ }));
  expect(
    screen.getByRole("combobox", { name: "Prompt caching" }),
  ).toHaveDisplayValue(/Use model default/);
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  expect(screen.getByText(/Prompt caching: Use model default/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Save draft revision" }));
  await screen.findByText(/Draft revision 2 saved/);
  expect(app.writes[0]!.body.settings.model_selection).toEqual({
    ...agent.settings.model_selection,
    caching: null,
  });
});

it("drops a late model confirmation when access is invalidated during save", async () => {
  let complete: (() => void) | undefined;
  let count = 0;
  const app = await setup({
    agent: withModel(),
    model: async () => {
      if (++count === 1) return json(activeModel());
      return new Promise<Response>((resolve) => {
        complete = () => resolve(json(activeModel()));
      });
    },
  });
  const control = await editCaching();
  fireEvent.change(control, {
    target: {
      value: within(control).getByRole<HTMLOptionElement>("option", {
        name: "Off",
      }).value,
    },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  const save = screen.getByRole("button", { name: "Save draft revision" });
  fireEvent.click(save);
  await waitFor(() => expect(complete).toBeDefined());
  expect(save).toBeDisabled();
  await act(async () => app.client.logout());
  await act(async () => complete!());
  expect(app.writes).toEqual([]);
  expect(screen.queryByText(/configuration-one/)).toBeNull();
});

it("reviews edited access, destination limits and test status without starting work", async () => {
  const initial = draft();
  initial.settings.safeguards.code_execution = "isolated";
  initial.settings.safeguards.code_egress = "allowlisted";
  initial.settings.safeguards.code_destination_ids = ["destination-one"];
  const result = await setup({ agent: initial });
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  fireEvent.change(screen.getByLabelText("Public-web research request"), {
    target: { value: "governed" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  const review = screen.getByRole("region", { name: "Access and readiness" });
  expect(review).toHaveTextContent("Governed web");
  expect(review).toHaveTextContent("1 allowlisted destination");
  expect(review).toHaveTextContent("Effective access is unconfirmed");
  expect(review).toHaveTextContent("Unsaved changes are untested");
  expect(review).toHaveTextContent("Test agent");
  expect(review).toHaveTextContent("Start work");
  expect(result.writes).toHaveLength(0);
  expect(result.checks).toHaveLength(0);
});
it("does not infer test results for an unchanged revision from an active predecessor", async () => {
  const result = await setup({
    agent: { ...draft(), revision: 3, active_revision: 2 },
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Saved helper · revision 3" }),
  );
  await screen.findByRole("textbox", { name: "Agent name" });
  fireEvent.click(screen.getByRole("button", { name: "Review capabilities" }));
  fireEvent.click(screen.getByRole("button", { name: "Review draft" }));
  const review = screen.getByRole("region", { name: "Access and readiness" });
  expect(review).toHaveTextContent("Test status for revision 3 is unavailable");
  expect(
    await within(review).findByText(
      "No matching budget is available for comparison.",
    ),
  ).toBeVisible();
  expect(review).toHaveTextContent("No code network access");
  expect(result.writes).toHaveLength(0);
  expect(result.checks).toHaveLength(0);
});
