import { QueryClient } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import platform from "../../docs/contracts/fixtures/platform.json";
import { AgentDrafts } from "./AgentDrafts";
import { createSessionClient } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import type { SpecialistContracts } from "./lib/specialist-contracts";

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
function view(read = true, manage = true, project = "project-one") {
  return {
    principal_display_name: "Draft author",
    tenant_display_name: "Draft tenant",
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
      ],
    },
    contract_identity: {
      release_id: "fixture",
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
    },
  };
}
async function setup(
  options: {
    read?: boolean;
    manage?: boolean;
    page?: (url: URL) => Promise<Response>;
    get?: () => Promise<Response>;
    mutate?: (
      body: SpecialistContracts["AgentDefinitionRevision"],
      call: number,
    ) => Promise<Response>;
  } = {},
) {
  const initial = draft();
  const writes: {
    key: string | null;
    body: SpecialistContracts["AgentDefinitionRevision"];
  }[] = [];
  const calls: string[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    calls.push(url.pathname + url.search);
    if (url.pathname === "/v1/session")
      return json(
        view(
          options.read,
          options.manage,
          url.searchParams.get("application_project_id") ?? "project-one",
        ),
      );
    if (init?.method === "POST") {
      const body = JSON.parse(
        String(init.body),
      ) as SpecialistContracts["AgentDefinitionRevision"];
      writes.push({
        key: new Headers(init.headers).get("Idempotency-Key"),
        body,
      });
      return options.mutate
        ? options.mutate(body, writes.length)
        : json(
            {
              ...initial,
              revision: body.expected_revision + 1,
              settings: body.settings,
            },
            200,
            expiry,
          );
    }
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
    initial,
    client,
    session,
    writes,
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
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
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
  expect(screen.getByText("configuration not checked")).toBeVisible();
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
        : json(
            { ...draft(), revision: 2, settings: body.settings },
            200,
            expiry,
          ),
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
  latest = {
    ...draft(),
    revision: 2,
    settings: { ...draft().settings, name: "Another author's revision" },
  };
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
