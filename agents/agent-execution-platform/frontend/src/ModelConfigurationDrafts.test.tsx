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
import { ModelConfigurationDrafts } from "./ModelConfigurationDrafts";
import { ProductLanding } from "./ProductLanding";
import type { SessionView } from "./lib/contracts";
import type {
  ModelConfiguration,
  ModelConfigurationBody,
} from "./lib/model-configurations";
import { createSessionClient } from "./lib/session";
import {
  modelBase,
  modelRecord,
  modelScope,
  modelSession,
} from "./test/model-configuration-fixtures";
import type { ModelPermissions } from "./test/model-configuration-fixtures";

const expiry = "2099-01-01T00:00:00Z";
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
const json = (value: unknown, status = 200, expires?: string) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
    },
  });
const broken = (expires: string | null = expiry) =>
  new Response("{", {
    status: 200,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
    },
  });
type Write = {
  path: string;
  key: string | null;
  body: ModelConfigurationBody;
  headers: Headers;
};
type Options = {
  permissions?: ModelPermissions;
  project?: string;
  displayedProject?: string;
  records?: ModelConfiguration[];
  page?: (url: URL) => Promise<Response>;
  get?: (url: URL, count: number) => Promise<Response>;
  mutate?: (
    write: Write,
    call: number,
    save: () => ModelConfiguration,
  ) => Promise<Response>;
  landing?: "execution" | "support" | "overview";
};
async function setup(options: Options = {}) {
  let session = modelSession(options.permissions, options.project);
  let records = structuredClone(options.records ?? [modelRecord()]);
  const writes: Write[] = [],
    calls: string[] = [];
  let gets = 0;
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return json(session);
    calls.push(url.pathname + url.search);
    if (url.pathname === "/auth/logout")
      return new Response(null, { status: 204 });
    if (!url.pathname.startsWith(modelBase))
      throw new Error("Unexpected fixture route");
    if (init?.method === "POST") {
      const headers = new Headers(init.headers);
      const write = {
        path: url.pathname,
        key: headers.get("Idempotency-Key"),
        headers,
        body: JSON.parse(String(init.body)) as ModelConfigurationBody,
      };
      writes.push(write);
      const save = () => {
        const previous = records[0];
        const saved = {
          ...modelRecord(
            "expected_revision" in write.body
              ? write.body.expected_revision + 1
              : 1,
          ),
          environment_id:
            "environment_id" in write.body
              ? write.body.environment_id
              : (previous?.environment_id ?? "environment-explicit"),
          settings: structuredClone(write.body.settings),
          active_revision: previous?.active_revision ?? null,
        };
        records = [saved];
        return saved;
      };
      return options.mutate
        ? options.mutate(write, writes.length, save)
        : json(save(), 200, expiry);
    }
    if (url.pathname !== modelBase) {
      gets += 1;
      return options.get
        ? options.get(url, gets)
        : json(
            records.find((record) =>
              url.pathname.endsWith(`/${record.configuration_id}`),
            ),
          );
    }
    return options.page
      ? options.page(url)
      : json({ items: records, next_cursor: null });
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap(session.project_permissions?.application_project_id);
  const refreshAccess = vi.fn(async () => undefined);
  const ui = (
    view = session,
    project = options.displayedProject ??
      session.project_permissions!.application_project_id,
  ) => (
    <ModelConfigurationDrafts
      client={client}
      session={view}
      projectId={project}
      refreshAccess={refreshAccess}
    />
  );
  const rendered = options.landing
    ? render(
        <MemoryRouter
          initialEntries={[
            options.landing === "overview"
              ? "/execution"
              : `/t/${modelScope.tenant}/p/${modelScope.project}/${options.landing}`,
          ]}
        >
          <Routes>
            <Route
              element={
                <Outlet
                  context={{
                    session,
                    selected: modelScope.project,
                    projects: [
                      {
                        tenant_id: modelScope.tenant,
                        application_project_id: modelScope.project,
                        display_name: "Project",
                        status: "active",
                      },
                    ],
                    client,
                    refreshAccess,
                  }}
                />
              }
            >
              <Route
                path="/execution"
                element={<ProductLanding area="execution" />}
              />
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
    : render(ui());
  return {
    ...rendered,
    client,
    writes,
    calls,
    ui,
    refreshAccess,
    async refresh(view: SessionView) {
      session = view;
      const current = await client.bootstrap(
        view.project_permissions?.application_project_id,
      );
      rendered.rerender(ui(current));
    },
  };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});
function fill(fields: Record<string, string> = {}) {
  const values = {
    "Configuration environment": "environment-explicit",
    "Connection reference": "connection-explicit",
    "Provider profile reference": "provider-explicit",
    "Model profile reference": "model-explicit",
    "Provider revision": "provider-revision-explicit",
    "Requested output token limit": "100",
    "Requested cost limit (microunits)": "20",
    "Requested deadline (seconds)": "30",
    "Model purpose": "general",
    ...fields,
  };
  for (const [label, value] of Object.entries(values))
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
}
async function openCurrent() {
  fireEvent.click(
    await screen.findByRole("button", {
      name: /model-explicit · configuration-one · revision/,
    }),
  );
  await screen.findByRole("article", { name: "Current model configuration" });
}
function reviewAndSave() {
  fireEvent.click(
    screen.getByRole("button", { name: "Review model configuration" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Save model configuration draft" }),
  );
}

it.each([
  { permissions: [] },
  { permissions: ["project.view"] },
  { permissions: ["project.agents.read"] },
  { permissions: ["project.credentials.manage"] },
] satisfies { permissions: ModelPermissions }[])(
  "issues no content request without model permission $permissions",
  async ({ permissions }) => {
    const app = await setup({ permissions });
    expect(app.calls).toEqual([]);
    expect(
      screen.queryByRole("region", { name: "Project model configurations" }),
    ).toBeNull();
  },
);
it.each(["foreign", "..", "a/b"])(
  "issues no content request for mismatched or unsafe displayed project %j",
  async (displayedProject) => {
    const app = await setup({ displayedProject });
    expect(app.calls).toEqual([]);
  },
);
it.each(["execution", "support"] as const)(
  "mounts the same project workflow on the %s page",
  async (landing) => {
    await setup({ landing });
    expect(
      await screen.findByRole("region", {
        name: "Project model configurations",
      }),
    ).toBeVisible();
    expect(
      await screen.findByRole("button", {
        name: /configuration-one · revision 1/,
      }),
    ).toBeVisible();
  },
);
it("does not expose project model configuration on the area overview", async () => {
  const app = await setup({ landing: "overview" });
  expect(
    screen.queryByRole("region", { name: "Project model configurations" }),
  ).toBeNull();
  expect(app.calls).toEqual([]);
});
it("keeps read and manage permissions independent, with unavailable capabilities rendered honestly", async () => {
  const app = await setup({
    permissions: ["project.view", "project.models.read"],
  });
  await openCurrent();
  expect(screen.getByText("Model settings: Not checked")).toBeVisible();
  expect(screen.getByText("Prompt caching: Not checked")).toBeVisible();
  expect(screen.getByLabelText("Requested output token limit")).toHaveValue(
    "100",
  );
  expect(screen.getByLabelText("Requested output token limit")).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "New model configuration" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: /activate|probe/i })).toBeNull();
  expect(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  ).toBeDisabled();
  expect(app.writes).toEqual([]);
});
it("allows explicit create with manage permission and no read or credential permission", async () => {
  const app = await setup({
    permissions: ["project.view", "project.models.manage"],
    records: [],
  });
  expect(app.calls).toEqual([]);
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  for (const label of [
    "Requested output token limit",
    "Requested cost limit (microunits)",
    "Requested deadline (seconds)",
  ])
    expect(screen.getByLabelText(label)).toHaveValue("");
  fill();
  reviewAndSave();
  await screen.findByText(/revision 1 saved/);
  expect(app.writes).toHaveLength(1);
  expect(app.writes[0]!.body).toEqual({
    environment_id: "environment-explicit",
    settings: modelRecord().settings,
  });
  expect(app.calls).toEqual([modelBase]);
  expect(app.writes[0]!.headers.get("X-CSRF-Token")).toBe("fixture-csrf");
  expect(app.writes[0]!.key).toBeTruthy();
});
it("creates once without requiring Location and refreshes authoritative detail", async () => {
  const app = await setup({ records: [] });
  await screen.findByText("No model configurations in this project.");
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill({ "Requested cost limit (microunits)": "0" });
  reviewAndSave();
  await screen.findByText(
    "Model configuration revision 1 saved. Current revision: 1.",
  );
  expect(app.writes).toHaveLength(1);
  expect(app.writes[0]!.body.settings.max_cost_microunits).toBe(0);
  expect(app.calls).toContain(`${modelBase}/configuration-one`);
  expect(screen.getByLabelText("Configuration environment")).toHaveAttribute(
    "readonly",
  );
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});
it("revises with exact CAS and preserves cache policy without blanket credential permission", async () => {
  const existing = modelRecord();
  existing.settings.cache_policy = {
    allowed_option_ids: ["off"],
    default_option_id: "off",
    provider_caching_allowed: false,
    allowed_cache_scopes: ["none"],
    max_retention_seconds: 0,
  };
  existing.active_revision = 1;
  const app = await setup({ records: [existing] });
  await openCurrent();
  expect(screen.getByLabelText("Configuration environment")).toHaveAttribute(
    "readonly",
  );
  fireEvent.change(screen.getByLabelText("Requested output token limit"), {
    target: { value: "99" },
  });
  reviewAndSave();
  await screen.findByText(
    "Model configuration revision 2 saved. Current revision: 2.",
  );
  expect(app.writes[0]!.path).toBe(`${modelBase}/configuration-one/revisions`);
  expect(app.writes[0]!.body).toEqual({
    expected_revision: 1,
    settings: { ...existing.settings, max_output_tokens: 99 },
  });
  expect(screen.getByText(/Active predecessor: revision 1/)).toBeVisible();
});
it.each(["1.5", "1e2", "9007199254740992", "0", ""])(
  "rejects requested output %j before any mutation",
  async (value) => {
    const app = await setup({ records: [] });
    fireEvent.click(
      screen.getByRole("button", { name: "New model configuration" }),
    );
    fill({ "Requested output token limit": value });
    fireEvent.click(
      screen.getByRole("button", { name: "Review model configuration" }),
    );
    expect(screen.getByText(/whole-number limits/)).toBeVisible();
    expect(app.writes).toEqual([]);
  },
);
it("rejects foreign or unsafe list identities without allowing detail IO", async () => {
  const app = await setup({
    page: async () =>
      json({
        items: [{ ...modelRecord(), configuration_id: ".." }],
        next_cursor: null,
      }),
  });
  await screen.findByText(/could not be loaded/);
  expect(screen.queryByRole("button", { name: /revision 1/ })).toBeNull();
  expect(app.calls).toEqual([`${modelBase}?limit=50`]);
});
it("validates bounded pagination and refuses a repeated cursor", async () => {
  const app = await setup({
    page: async () =>
      json({
        items: [modelRecord()],
        next_cursor: "next",
      }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Next model configurations" }),
  );
  await screen.findByText("Saved model configurations could not be refreshed.");
  expect(app.calls).toEqual([
    `${modelBase}?limit=50`,
    `${modelBase}?limit=50&cursor=next`,
  ]);
  expect(app.writes).toEqual([]);
});
it("refreshes a conflicting revision before editing again", async () => {
  const app = await setup({
    mutate: async () => json({}, 409),
    get: async (_url, count) => json(modelRecord(count === 1 ? 1 : 2)),
  });
  await openCurrent();
  reviewAndSave();
  await screen.findByText(/saved configuration changed/);
  expect(
    screen.getByRole("button", { name: "Save model configuration draft" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current configuration" }),
  );
  await screen.findByText("Current revision: 2 · draft");
  expect(
    screen.getByRole("button", { name: "Review model configuration" }),
  ).toBeEnabled();
  expect(app.writes).toHaveLength(1);
});
it("retains the exact retry and treats its old receipt separately from the newer current head", async () => {
  let held: ModelConfiguration | undefined;
  const latest = modelRecord(3);
  latest.settings.max_output_tokens = 75;
  const app = await setup({
    mutate: async (_write, call, save) => {
      held ??= save();
      return call === 1 ? broken() : json(held, 200, expiry);
    },
    get: async (_url, count) => json(count === 1 ? modelRecord() : latest),
  });
  await openCurrent();
  fireEvent.change(screen.getByLabelText("Requested output token limit"), {
    target: { value: "99" },
  });
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry exact configuration save" }),
  );
  await screen.findByText(
    "Model configuration revision 2 saved. Current revision: 3.",
  );
  expect(app.writes).toHaveLength(2);
  expect(app.writes[1]!.body).toEqual(app.writes[0]!.body);
  expect(app.writes[1]!.key).toBe(app.writes[0]!.key);
  expect(app.writes[1]!.path).toBe(app.writes[0]!.path);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  expect(screen.getByLabelText("Requested output token limit")).toHaveValue(
    "75",
  );
});
it("keeps editing paused when a confirmed save's current-head refresh fails", async () => {
  const app = await setup({ records: [], get: async () => json({}, 503) });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/revision 1 saved. Refresh its current detail/);
  expect(
    screen.queryByRole("button", { name: "Review model configuration" }),
  ).toBeNull();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  expect(app.writes).toHaveLength(1);
});
it.each([403, 422])(
  "does not erase an uncertain create on later retry denial %s",
  async (status) => {
    const app = await setup({
      records: [],
      mutate: async (_write, call) =>
        call === 1 ? broken() : json({}, status),
    });
    fireEvent.click(
      screen.getByRole("button", { name: "New model configuration" }),
    );
    fill();
    reviewAndSave();
    await screen.findByText(/save could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry exact configuration save" }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    // A 403 clears current session visibility, not the opaque scoped marker.
    // Re-establish the same current scope before observing its retained guard.
    if (status === 403) await act(async () => app.refresh(modelSession()));
    await waitFor(() =>
      expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true),
    );
    app.unmount();
    render(app.ui());
    expect(
      screen.getByRole("button", { name: "New model configuration" }),
    ).toBeDisabled();
  },
);
it("permits correction after a definitive initial validation denial", async () => {
  const app = await setup({ records: [], mutate: async () => json({}, 422) });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/configuration was rejected/);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  expect(
    screen.getByRole("button", { name: "Review model configuration" }),
  ).toBeEnabled();
});
it("retains uncertain create through matching list reads, navigation and access refresh", async () => {
  const app = await setup({
    records: [],
    mutate: async (_write, _call, save) => {
      save();
      return broken();
    },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh model configurations" }),
  );
  await screen.findByText(/Matching list rows cannot confirm/);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  const current = modelSession();
  current.authorization_revision = 2;
  await act(async () => app.refresh(current));
  expect(
    screen.getByRole("button", { name: "New model configuration" }),
  ).toBeDisabled();
  expect(screen.queryByLabelText("Connection reference")).toBeNull();
  expect(app.writes).toHaveLength(1);
});
it("withholds retry after page lifecycle invalidation without releasing create protection", async () => {
  const app = await setup({ records: [], mutate: async () => broken() });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  fireEvent(window, new Event("pagehide"));
  expect(
    screen.getByRole("button", { name: "Retry exact configuration save" }),
  ).toBeDisabled();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(app.writes).toHaveLength(1);
});
it("does not invent retry permission from a lost response with absent expiry", async () => {
  const app = await setup({ records: [], mutate: async () => broken(null) });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry exact configuration save" }),
  ).toBeDisabled();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
});
it("resolves an exact late success without exposing its old editor data after navigation", async () => {
  let finish: (() => void) | undefined;
  const app = await setup({
    records: [],
    mutate: async (_write, _call, save) =>
      new Promise<Response>((resolve) => {
        finish = () => resolve(json(save(), 200, expiry));
      }),
  });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  app.unmount();
  render(app.ui());
  expect(
    screen.getByRole("button", { name: "New model configuration" }),
  ).toBeDisabled();
  await act(async () => finish!());
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "New model configuration" }),
    ).toBeEnabled(),
  );
  expect(
    screen.queryByRole("article", { name: "Current model configuration" }),
  ).toBeNull();
  expect(screen.queryByLabelText("Connection reference")).toBeNull();
});

it.each(["newer", "disabled", "revoked", "rotated"] as const)(
  "pauses review and new commands on a %s list observation until current detail is read",
  async (state) => {
    let initial = true;
    const existing = modelRecord();
    const changed = modelRecord(state === "newer" ? 2 : 1);
    if (state === "disabled" || state === "revoked") changed.state = state;
    if (state === "rotated") {
      existing.active_revision = 1;
      existing.credential_generation = 2;
      changed.active_revision = 1;
      changed.credential_generation = 3;
    }
    const app = await setup({
      page: async () =>
        json({ items: [initial ? existing : changed], next_cursor: null }),
      get: async (_url, index) =>
        json(
          initial || (index === 2 && state === "revoked") ? existing : changed,
        ),
    });
    await openCurrent();
    fireEvent.click(
      screen.getByRole("button", { name: "Review model configuration" }),
    );
    initial = false;
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: "Refresh model configurations" }),
      );
    });
    expect(
      screen.getByRole("button", { name: "Save model configuration draft" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", {
        name: "Validate saved model configuration",
      }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review draft disablement" }),
    ).toBeDisabled();
    expect(
      screen.getByText(/configuration changed. Refresh its current detail/),
    ).toBeVisible();
    const refresh = () =>
      fireEvent.click(
        screen.getByRole("button", { name: "Refresh current configuration" }),
      );
    if (state === "revoked") {
      refresh();
      await screen.findByText(/could not be refreshed. Editing/);
    }
    await act(async () => {
      refresh();
    });
    expect(
      screen.getByText(
        "Current revision: " + changed.revision + " · " + changed.state,
      ),
    ).toBeVisible();
    expect(
      screen
        .getByRole("button", { name: "Review model configuration" })
        .matches(":disabled"),
    ).toBe(state === "disabled" || state === "revoked");
    expect(app.writes).toHaveLength(0);
  },
);

it.each(["list", "detail", "create", "revision"] as const)(
  "requires HTTP 200 for a configuration %s even with an otherwise valid response",
  async (action) => {
    const app = await setup({
      page: async () =>
        json(
          { items: [modelRecord()], next_cursor: null },
          action === "list" ? 206 : 200,
        ),
      get: async () => json(modelRecord(), action === "detail" ? 202 : 200),
      mutate: async (_write, _call, save) => json(save(), 202, expiry),
    });
    if (action === "list") {
      await screen.findByText(/Model configurations could not be loaded/);
      expect(screen.queryByText(/configuration-one · revision/)).toBeNull();
    } else if (action === "detail") {
      fireEvent.click(
        await screen.findByRole("button", {
          name: /configuration-one · revision/,
        }),
      );
      await screen.findByText(/could not be refreshed. Editing/);
      expect(screen.queryByLabelText("Configuration environment")).toBeNull();
    } else {
      if (action === "create") {
        fireEvent.click(
          screen.getByRole("button", { name: "New model configuration" }),
        );
        fill();
      } else await openCurrent();
      reviewAndSave();
      await screen.findByText(/save could not be confirmed/);
      expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
      expect(app.writes).toHaveLength(1);
    }
  },
);
it.each(["environment", "settings", "new-environment"] as const)(
  "rejects %s drift between a list entry and current detail",
  async (change) => {
    const detail = modelRecord(change === "new-environment" ? 2 : 1);
    if (change === "settings")
      detail.settings.connection_id = "other-connection";
    else detail.environment_id = "other-environment";
    const app = await setup({ get: async () => json(detail) });
    fireEvent.click(
      await screen.findByRole("button", {
        name: /configuration-one · revision/,
      }),
    );
    await screen.findByText(/could not be refreshed. Editing/);
    expect(screen.queryByLabelText("Configuration environment")).toBeNull();
    expect(app.writes).toEqual([]);
  },
);

it("accepts a revision retaining both active predecessor and protected generation", async () => {
  const existing = {
    ...modelRecord(2),
    active_revision: 1,
    credential_generation: 7,
  };
  const app = await setup({
    records: [existing],
    mutate: async (_write, _index, save) => {
      const receipt = save();
      receipt.credential_generation = 7;
      return json(receipt);
    },
  });
  await openCurrent();
  reviewAndSave();
  await screen.findByText(
    "Model configuration revision 3 saved. Current revision: 3.",
  );
  expect(app.writes[0]!.body).toEqual({
    expected_revision: 2,
    settings: existing.settings,
  });
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
});

it.each([
  { active_revision: null },
  { active_revision: 2 },
  { credential_generation: null },
  { credential_generation: 8 },
  { blocking_codes: ["configuration_not_checked", "configuration_disabled"] },
])("keeps a changed revision receipt %j uncertain", async (change) => {
  const existing = {
    ...modelRecord(2),
    active_revision: 1,
    credential_generation: 7,
  };
  const app = await setup({
    records: [existing],
    mutate: async (_write, _index, save) =>
      json({ ...save(), credential_generation: 7, ...change }, 200, expiry),
  });
  await openCurrent();
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(app.writes).toHaveLength(1);
});

it.each(["digest", "settings", "environment", "repeated-stale"] as const)(
  "pins a confirmed revision through %s reads until a valid head is obtained",
  async (change) => {
    const wrong = modelRecord(change === "repeated-stale" ? 1 : 2);
    if (change === "digest") wrong.candidate_digest = "b".repeat(64);
    if (change === "settings") wrong.settings.provider_revision = "other";
    if (change === "environment") wrong.environment_id = "other";
    const app = await setup({
      get: async (_url, index) =>
        json(index === 1 ? modelRecord() : index < 5 ? wrong : modelRecord(2)),
    });
    await openCurrent();
    reviewAndSave();
    await screen.findByText(/revision 2 saved. Refresh its current detail/);
    const refresh = () =>
      fireEvent.click(
        screen.getByRole("button", { name: "Refresh current configuration" }),
      );
    for (let attempt = 0; attempt < 2; attempt++) {
      refresh();
      await screen.findByText(/could not be refreshed. Editing/);
      expect(screen.queryByLabelText("Configuration environment")).toBeNull();
    }
    refresh();
    await screen.findByText("Current revision: 2 · draft");
    expect(screen.getByLabelText("Connection reference")).toBeEnabled();
    expect(app.writes).toHaveLength(1);
  },
);

it.each(["malformed", "failed", "missing"] as const)(
  "honors a shorter or lost save window after a %s retry",
  async (kind) => {
    const earlier = "2020-01-01T00:00:00Z";
    const app = await setup({
      mutate: async (_write, index) =>
        index === 1
          ? broken()
          : kind === "malformed"
            ? json({}, 200, earlier)
            : json({}, 503, kind === "missing" ? undefined : earlier),
    });
    await openCurrent();
    reviewAndSave();
    await screen.findByText(/save could not be confirmed/);
    const button = screen.getByRole("button", {
      name: "Retry exact configuration save",
    });
    fireEvent.click(button);
    await screen.findByText(/save could not be confirmed/);
    expect(button).toBeDisabled();
    expect(app.writes).toHaveLength(2);
    expect(app.writes[1]!.key).toBe(app.writes[0]!.key);
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  },
);

it("shows the model default and permitted lifetimes without serializing raw server labels", async () => {
  const record = modelRecord();
  record.cache_options = {
    state: "ready",
    capability_digest: "c".repeat(64),
    policy_digest: "b".repeat(64),
    default_option_id: "private-option",
    blocking_code: null,
    options: [
      {
        option_id: "private-option",
        label: "private label",
        mode: "automatic",
        wire_mode: "openai_implicit",
        ttl: "12h",
        billing_basis: "token",
      },
      {
        option_id: "bypass-id",
        label: "other",
        mode: "disabled",
        wire_mode: "openai_bypass",
        ttl: "none",
        billing_basis: "token",
      },
    ],
  };
  const app = await setup({ records: [record] });
  await openCurrent();
  expect(
    screen.getByText("Prompt caching: Automatic (12 hours)"),
  ).toBeVisible();
  expect(
    screen.getByRole("list", { name: "Permitted cache options" }),
  ).toHaveTextContent("Off");
  expect(screen.queryByRole("combobox", { name: "Prompt caching" })).toBeNull();
  expect(document.body.innerHTML).not.toMatch(
    /private-option|private label|openai_implicit|cccccccccccccccc/,
  );
  expect(app.writes).toEqual([]);
});
it("tears down protected content and ends the session create guard at logout", async () => {
  const app = await setup({ records: [], mutate: async () => broken() });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  await act(async () => app.client.logout());
  expect(screen.queryByLabelText("Connection reference")).toBeNull();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
});

it("renders verified non-applicable caching without implying availability", async () => {
  const record = modelRecord();
  record.cache_options = {
    ...record.cache_options,
    state: "not_applicable",
    capability_digest: "b".repeat(64),
    blocking_code: null,
  };
  await setup({ records: [record] });
  await openCurrent();
  expect(screen.getByText("Prompt caching: Not applicable")).toBeVisible();
  expect(screen.queryByText("Prompt caching: Available")).toBeNull();
});
it("rechecks actual clock expiry at retry click without a resend", async () => {
  const app = await setup({ records: [], mutate: async () => broken() });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  const button = screen.getByRole("button", {
    name: "Retry exact configuration save",
  });
  expect(button).toBeEnabled();
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2100-01-01T00:00:00Z"));
  fireEvent.click(button);
  expect(await screen.findByText(/retry window has closed/)).toBeVisible();
  expect(app.writes).toHaveLength(1);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
});
it("withholds an already expired advertised retry window", async () => {
  const app = await setup({
    records: [],
    mutate: async () => broken("2020-01-01T00:00:00Z"),
  });
  fireEvent.click(
    screen.getByRole("button", { name: "New model configuration" }),
  );
  fill();
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry exact configuration save" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
});
it("does not reopen an editor on a current head older than the saved receipt", async () => {
  const app = await setup({ get: async () => json(modelRecord()) });
  await openCurrent();
  fireEvent.change(screen.getByLabelText("Requested output token limit"), {
    target: { value: "99" },
  });
  reviewAndSave();
  await screen.findByText(/revision 2 saved. Refresh its current detail/);
  expect(screen.queryByLabelText("Requested output token limit")).toBeNull();
  expect(app.writes).toHaveLength(1);
});
it("rejects a conflicting digest at the same current revision", async () => {
  const conflict = modelRecord();
  conflict.candidate_digest = "b".repeat(64);
  await setup({
    get: async (_url, count) => json(count === 1 ? modelRecord() : conflict),
  });
  await openCurrent();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current configuration" }),
  );
  await screen.findByText(
    /could not be refreshed. Editing this saved revision remains paused/,
  );
  expect(screen.queryByLabelText("Requested output token limit")).toBeNull();
});
it("does not treat a missing detail as proof that an uncertain revision failed", async () => {
  const app = await setup({
    mutate: async () => broken(),
    get: async (_url, count) =>
      count === 1 ? json(modelRecord()) : json({}, 404),
  });
  await openCurrent();
  fireEvent.change(screen.getByLabelText("Requested output token limit"), {
    target: { value: "99" },
  });
  reviewAndSave();
  await screen.findByText(/save could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current configuration" }),
  );
  await screen.findByText(
    /could not be refreshed. Editing this saved revision remains paused/,
  );
  expect(screen.getByText(/Save outcome unconfirmed/)).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Review model configuration" }),
  ).toBeNull();
  expect(app.writes).toHaveLength(1);
});
it("ignores a late detail after authorization refresh", async () => {
  let finish: (() => void) | undefined;
  const app = await setup({
    get: async () =>
      new Promise<Response>((resolve) => {
        finish = () => resolve(json(modelRecord()));
      }),
  });
  fireEvent.click(
    await screen.findByRole("button", {
      name: /model-explicit · configuration-one · revision/,
    }),
  );
  await waitFor(() => expect(finish).toBeDefined());
  const current = modelSession();
  current.authorization_revision = 2;
  await act(async () => app.refresh(current));
  await act(async () => finish!());
  expect(
    screen.queryByRole("article", { name: "Current model configuration" }),
  ).toBeNull();
  expect(screen.queryByLabelText("Connection reference")).toBeNull();
});
