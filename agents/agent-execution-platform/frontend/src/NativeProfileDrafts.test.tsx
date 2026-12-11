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
import { NativeProfileDrafts } from "./NativeProfileDrafts";
import { ProductLanding } from "./ProductLanding";
import type { SessionView } from "./lib/contracts";
import type { NativeProfile, NativeProfileBody } from "./lib/native-profiles";
import { createSessionClient } from "./lib/session";
import {
  nativeBase,
  nativeConfiguration,
  nativeRecord,
  nativeScope,
  nativeSession,
} from "./test/native-profile-fixtures";
import type { NativePermissions } from "./test/native-profile-fixtures";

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
  body: NativeProfileBody;
  headers: Headers;
};
type Options = {
  permissions?: NativePermissions;
  project?: string;
  displayedProject?: string;
  records?: NativeProfile[];
  page?: (url: URL) => Promise<Response>;
  get?: (url: URL, count: number) => Promise<Response>;
  mutate?: (
    write: Write,
    call: number,
    save: () => NativeProfile,
  ) => Promise<Response>;
  suspended?: boolean;
  landing?: "execution" | "support" | "overview";
};
async function setup(options: Options = {}) {
  let session = nativeSession(options.permissions, options.project);
  let records = structuredClone(options.records ?? [nativeRecord()]);
  const writes: Write[] = [],
    calls: string[] = [];
  let gets = 0;
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return json(session);
    calls.push(url.pathname + url.search);
    if (url.pathname === "/auth/logout")
      return new Response(null, { status: 204 });
    if (!url.pathname.startsWith(nativeBase))
      throw new Error("Unexpected fixture route");
    if (init?.method === "POST") {
      const headers = new Headers(init.headers);
      const write = {
        path: url.pathname,
        key: headers.get("Idempotency-Key"),
        headers,
        body: JSON.parse(String(init.body)) as NativeProfileBody,
      };
      writes.push(write);
      const save = () => {
        const saved = nativeRecord(
          "expected_revision" in write.body
            ? write.body.expected_revision + 1
            : 1,
          "configuration" in write.body ? write.body.configuration : write.body,
        );
        if (!("expected_revision" in write.body))
          saved.profile_id = "profile-created";
        records = [
          ...records.filter((record) => record.profile_id !== saved.profile_id),
          saved,
        ];
        return saved;
      };
      return options.mutate
        ? options.mutate(write, writes.length, save)
        : json(save(), "expected_revision" in write.body ? 200 : 201, expiry);
    }
    if (url.pathname !== nativeBase) {
      gets += 1;
      return options.get
        ? options.get(url, gets)
        : json(
            records.find((record) =>
              url.pathname.endsWith(`/${record.profile_id}`),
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
    <NativeProfileDrafts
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
              : `/t/${nativeScope.tenant}/p/${nativeScope.project}/${options.landing}`,
          ]}
        >
          <Routes>
            <Route
              element={
                <Outlet
                  context={{
                    session,
                    selected: nativeScope.project,
                    projects: [
                      {
                        tenant_id: nativeScope.tenant,
                        application_project_id: nativeScope.project,
                        display_name: "Project",
                        status: options.suspended ? "suspended" : "active",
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

function fill(overrides: Record<string, string> = {}) {
  for (const [label, value] of Object.entries({
    "Profile environment": "environment-explicit",
    "Target definition reference": "definition-explicit",
    "Authentication profile reference": "authentication-explicit",
    "Destination binding reference": "destination-explicit",
    "Trust bundle reference": "trust-explicit",
    "Requested maximum concurrency": "2",
    "Requested deadline (seconds)": "30",
    "Target kind": "git",
    Transport: "https",
    ...overrides,
  }))
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  for (const [label, value] of [
    ["Approved origin references", "origin-explicit"],
    ["Resource allowlist", "resource-explicit"],
  ]) {
    if (!screen.queryByLabelText(`${label} 1`))
      fireEvent.click(
        screen.getByRole("button", { name: `Add ${label.toLowerCase()}` }),
      );
    fireEvent.change(screen.getByLabelText(`${label} 1`), {
      target: { value },
    });
  }
  if (
    !(
      screen.getByRole("checkbox", {
        name: "fetch",
      }) as HTMLInputElement
    ).checked
  )
    fireEvent.click(screen.getByRole("checkbox", { name: "fetch" }));
}
async function openCurrent() {
  fireEvent.click(
    await screen.findByRole("button", {
      name: /definition-explicit · profile-one · revision/,
    }),
  );
  await screen.findByRole("article", {
    name: "Current native integration profile",
  });
}
async function createDraft() {
  fireEvent.click(
    await screen.findByRole("button", {
      name: "New native integration profile",
    }),
  );
  fill();
}
function reviewAndSave() {
  fireEvent.click(
    screen.getByRole("button", { name: "Review native integration profile" }),
  );
  fireEvent.click(
    screen.getByRole("button", {
      name: "Save native integration profile draft",
    }),
  );
}
async function saved() {
  await screen.findByRole("article", { name: "Saved native profile receipt" });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Review native integration profile" }),
    ).toBeEnabled(),
  );
}

it.each(
  (
    [
      [],
      ["project.view"],
      ["project.credentials.manage"],
      ["project.models.manage"],
    ] satisfies NativePermissions[]
  ).map((permissions) => ({ permissions })),
)(
  "makes zero content IO without integration management %j",
  async ({ permissions }) => {
    const app = await setup({ permissions });
    expect(app.calls).toEqual([]);
    expect(
      screen.queryByRole("region", { name: "Native integration drafts" }),
    ).toBeNull();
  },
);
it.each(["foreign", "..", "a/b"])(
  "rejects displayed project %j before IO",
  async (displayedProject) => {
    expect((await setup({ displayedProject })).calls).toEqual([]);
  },
);
it.each(["execution", "support"] as const)(
  "mounts the same panel on %s",
  async (landing) => {
    await setup({ landing });
    expect(
      await screen.findByRole("region", { name: "Native integration drafts" }),
    ).toBeVisible();
  },
);
it.each([
  { landing: "overview" as const },
  { landing: "execution" as const, suspended: true },
])(
  "hides project authoring outside active project context %j",
  async (options) => {
    const app = await setup(options);
    expect(
      screen.queryByRole("region", { name: "Native integration drafts" }),
    ).toBeNull();
    expect(app.calls.filter((path) => path.startsWith(nativeBase))).toEqual([]);
  },
);
it("allows inspection but requires credential management for writes", async () => {
  const app = await setup({ permissions: ["project.integrations.manage"] });
  await openCurrent();
  expect(
    screen.queryByRole("button", { name: "New native integration profile" }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Review native integration profile" }),
  ).toBeNull();
  expect(screen.getByLabelText("Target definition reference")).toBeDisabled();
  expect(app.writes).toEqual([]);
  expect(
    screen.getByText("Qualification and configuration review: Not checked."),
  ).toBeVisible();
});
it("creates all ten fields once with null connection and exact 201, without Location", async () => {
  const app = await setup();
  await createDraft();
  expect(
    screen.getByLabelText("Reserved connection reference (optional)"),
  ).toHaveAttribute("readonly");
  reviewAndSave();
  await saved();
  expect(app.writes).toHaveLength(1);
  expect(app.writes[0].path).toBe(nativeBase);
  expect(Object.keys(app.writes[0].body)).toHaveLength(10);
  expect(app.writes[0].body).toMatchObject({
    connection_id: null,
    environment_id: "environment-explicit",
    endpoint_policy: {
      credentials_in_urls: false,
      metadata_access: false,
      unapproved_redirects: false,
    },
  });
  expect(
    screen.getByRole("article", { name: "Saved native profile receipt" }),
  ).toHaveTextContent("profile-created · revision 1");
  expect(
    screen.getByRole("article", { name: "Current native integration profile" }),
  ).toHaveTextContent("Current revision: 1");
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false);
});
it("revises the complete configuration with CAS and explicit reserved connection", async () => {
  const app = await setup({ records: [nativeRecord(3)] });
  await openCurrent();
  expect(screen.getByLabelText("Profile environment")).toHaveAttribute(
    "readonly",
  );
  fireEvent.change(
    screen.getByLabelText("Reserved connection reference (optional)"),
    { target: { value: "reserved-existing" } },
  );
  fireEvent.change(screen.getByLabelText("Requested maximum concurrency"), {
    target: { value: "7" },
  });
  reviewAndSave();
  await saved();
  expect(app.writes).toHaveLength(1);
  expect(app.writes[0].path).toBe(`${nativeBase}/profile-one/revisions`);
  expect(app.writes[0].body).toMatchObject({
    expected_revision: 3,
    configuration: {
      connection_id: "reserved-existing",
      max_concurrency: 7,
      environment_id: "environment-explicit",
    },
  });
  expect(
    screen.getByRole("article", { name: "Current native integration profile" }),
  ).toHaveTextContent("Current revision: 4");
});
it.each(["1.5", "1e2", "0", "1001", ""])(
  "keeps invalid concurrency %j off transport",
  async (value) => {
    const app = await setup();
    await createDraft();
    fireEvent.change(screen.getByLabelText("Requested maximum concurrency"), {
      target: { value },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Review native integration profile" }),
    );
    expect(
      screen.queryByRole("button", {
        name: "Save native integration profile draft",
      }),
    ).toBeNull();
    expect(app.writes).toEqual([]);
  },
);
it("authors optional endpoint lists and preserves exact reference whitespace", async () => {
  const app = await setup();
  await createDraft();
  fireEvent.change(screen.getByLabelText("Transport"), {
    target: { value: "ssh" },
  });
  for (const [label, value] of [
    ["SSH host-key fingerprints", "fingerprint-explicit"],
    ["Authentication origin references", " origin-auth "],
  ]) {
    fireEvent.click(
      screen.getByRole("button", { name: `Add ${label.toLowerCase()}` }),
    );
    fireEvent.change(screen.getByLabelText(`${label} 1`), {
      target: { value },
    });
  }
  fireEvent.change(
    screen.getByLabelText("Private route reference (optional)"),
    { target: { value: " private-route " } },
  );
  reviewAndSave();
  await saved();
  expect(app.writes[0].body).toMatchObject({
    transport: "ssh",
    endpoint_policy: {
      ssh_host_key_fingerprints: ["fingerprint-explicit"],
      authentication_origin_ids: [" origin-auth "],
      private_route_binding_id: " private-route ",
    },
  });
});
it.each([200, 202])(
  "retains an unconfirmed create on wrong success status %s",
  async (status) => {
    const app = await setup({
      mutate: async (_write, _call, save) => json(save(), status, expiry),
    });
    await createDraft();
    reviewAndSave();
    await screen.findByText(/This save could not be confirmed/);
    expect(
      screen.queryByRole("article", { name: "Saved native profile receipt" }),
    ).toBeNull();
    expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
  },
);
it.each(["digest", "scope", "configuration", "state"])(
  "retains unknown state for corrupt %s receipt",
  async (kind) => {
    const app = await setup({
      mutate: async (_write, _call, save) => {
        const record = save();
        if (kind === "digest") record.configuration_digest = "0".repeat(64);
        if (kind === "scope") record.tenant_id = "foreign";
        if (kind === "configuration") record.deadline_seconds += 1;
        if (kind === "state") record.qualification_evidence_ref = "invented";
        return json(record, 201, expiry);
      },
    });
    await createDraft();
    reviewAndSave();
    await screen.findByText(/This save could not be confirmed/);
    expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
  },
);
it("rejects foreign list entries before detail IO", async () => {
  const app = await setup({
    records: [{ ...nativeRecord(), tenant_id: "foreign" }],
  });
  await screen.findByText(/could not be loaded/);
  expect(app.calls).toEqual([`${nativeBase}?limit=50`]);
  expect(
    screen.queryByRole("button", { name: /definition-explicit ·/ }),
  ).toBeNull();
});
it("uses bounded pagination and rejects repeated cursors", async () => {
  const app = await setup({
    page: async () => json({ items: [nativeRecord()], next_cursor: "repeat" }),
  });
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Next native integration drafts",
    }),
  );
  await screen.findByText(/could not be refreshed/);
  expect(app.calls).toContain(`${nativeBase}?limit=50&cursor=repeat`);
});
it("requires explicit current-head refresh and review after a stale CAS", async () => {
  const app = await setup({
    mutate: async (_write, call, save) =>
      call === 1 ? json({}, 409) : json(save(), 200, expiry),
    get: async (_url, call) =>
      json(nativeRecord(call === 1 ? 1 : call === 2 ? 2 : 3)),
  });
  await openCurrent();
  reviewAndSave();
  await screen.findByText(
    /saved configuration changed|This revision was rejected/,
  );
  expect(app.writes).toHaveLength(1);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current configuration" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Review native integration profile" }),
    ).toBeEnabled(),
  );
  reviewAndSave();
  await saved();
  expect(app.writes[1].body).toMatchObject({ expected_revision: 2 });
  expect(app.writes[1].key).not.toBe(app.writes[0].key);
});
it.each([404, 409])(
  "allows explicit correction at the unchanged head after initial revision rejection %s",
  async (status) => {
    const app = await setup({
      mutate: async (_write, call, save) =>
        call === 1 ? json({}, status) : json(save(), 200, expiry),
    });
    await openCurrent();
    fireEvent.change(
      screen.getByLabelText("Reserved connection reference (optional)"),
      { target: { value: "wrong-reservation" } },
    );
    reviewAndSave();
    await waitFor(() => expect(app.writes).toHaveLength(1));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Refresh current configuration" }),
      ).toBeEnabled(),
    );
    expect(app.writes).toHaveLength(1);
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh current configuration" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Review native integration profile",
        }),
      ).toBeEnabled(),
    );
    expect(
      screen.getByLabelText("Reserved connection reference (optional)"),
    ).toHaveValue("");
    fireEvent.change(
      screen.getByLabelText("Reserved connection reference (optional)"),
      { target: { value: "correct-reservation" } },
    );
    reviewAndSave();
    await saved();
    expect(app.writes).toHaveLength(2);
    expect(app.writes[1].body).toMatchObject({
      expected_revision: 1,
      configuration: { connection_id: "correct-reservation" },
    });
    expect(app.writes[1].key).not.toBe(app.writes[0].key);
  },
);
it.each([404, 409])(
  "does not settle an unknown revision using later retry denial %s and unchanged head",
  async (status) => {
    const app = await setup({
      mutate: async (_write, call) =>
        call === 1 ? broken() : json({}, status),
    });
    await openCurrent();
    reviewAndSave();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Retry exact native profile save",
      }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Refresh current configuration" }),
      ).toBeEnabled(),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh current configuration" }),
    );
    await screen.findByText(/current head does not yet resolve/);
    expect(
      screen.queryByRole("button", {
        name: "Review native integration profile",
      }),
    ).toBeNull();
    expect(app.writes).toHaveLength(2);
  },
);
it("retries only the exact command and keeps its historical receipt separate from head", async () => {
  let receipt: NativeProfile;
  const app = await setup({
    mutate: async (_write, call, save) => {
      if (call === 1) {
        receipt = save();
        return broken();
      }
      return json(receipt, 200, expiry);
    },
    get: async (_url, call) => json(nativeRecord(call === 1 ? 1 : 3)),
  });
  await openCurrent();
  reviewAndSave();
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Retry exact native profile save",
    }),
  );
  await saved();
  expect(app.writes).toHaveLength(2);
  expect(app.writes[1]).toEqual(app.writes[0]);
  expect(
    screen.getByRole("article", { name: "Saved native profile receipt" }),
  ).toHaveTextContent("revision 2");
  expect(
    screen.getByRole("article", { name: "Current native integration profile" }),
  ).toHaveTextContent("Current revision: 3");
});
it("keeps confirmed saved result when current-head refresh fails", async () => {
  await setup({ get: async () => json({}, 404) });
  await createDraft();
  reviewAndSave();
  await screen.findByText(/saved. Refresh its current detail/);
  expect(
    screen.getByRole("article", { name: "Saved native profile receipt" }),
  ).toBeVisible();
  expect(
    screen.queryByRole("article", {
      name: "Current native integration profile",
    }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Review native integration profile" }),
  ).toBeNull();
});
it.each([403, 422])(
  "does not resolve a lost create using retry denial %s",
  async (status) => {
    const app = await setup({
      mutate: async (_write, call) =>
        call === 1 ? broken() : json({}, status),
    });
    await createDraft();
    reviewAndSave();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Retry exact native profile save",
      }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    await app.refresh(nativeSession());
    expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
    expect(
      screen.getByRole("button", { name: "New native integration profile" }),
    ).toBeDisabled();
  },
);
it("allows correction after a definitive first validation denial", async () => {
  const app = await setup({ mutate: async () => json({}, 422) });
  await createDraft();
  reviewAndSave();
  await screen.findByText(/was rejected/);
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false);
  expect(
    screen.getByRole("button", { name: "Review native integration profile" }),
  ).toBeEnabled();
});
it("preserves unknown create across list matching, navigation and access refresh", async () => {
  const app = await setup({
    mutate: async (_write, _call, save) => {
      save();
      return broken();
    },
  });
  await createDraft();
  reviewAndSave();
  await screen.findByText(/This save could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh native integration drafts" }),
  );
  await screen.findByText(/Matching list rows cannot confirm/);
  app.rerender(<div>Elsewhere</div>);
  app.rerender(app.ui());
  await app.refresh(nativeSession());
  await screen.findByRole("button", {
    name: /definition-explicit · profile-created/,
  });
  expect(screen.queryByText(/Current access changed/)).toBeNull();
  expect(
    screen.getByRole("button", { name: "Refresh native integration drafts" }),
  ).toBeEnabled();
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
  expect(
    screen.getByRole("button", { name: "New native integration profile" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});
it("restores current access after a successful same-authority refresh", async () => {
  const app = await setup();
  await openCurrent();
  await app.refresh(nativeSession());
  await screen.findByRole("button", {
    name: /definition-explicit · profile-one/,
  });
  expect(screen.queryByText(/Current access changed/)).toBeNull();
  expect(
    screen.queryByRole("article", {
      name: "Current native integration profile",
    }),
  ).toBeNull();
  expect(
    screen.getByRole("button", { name: "New native integration profile" }),
  ).toBeEnabled();
  await openCurrent();
  expect(
    screen.getByRole("button", { name: "Review native integration profile" }),
  ).toBeEnabled();
  expect(app.writes).toEqual([]);
});
it("rejects a late old detail after the same-authority session refresh", async () => {
  let finish!: (response: Response) => void;
  const app = await setup({
    get: async (_url, count) =>
      count === 1
        ? new Promise<Response>((resolve) => {
            finish = resolve;
          })
        : json(nativeRecord(1)),
  });
  fireEvent.click(
    await screen.findByRole("button", {
      name: /definition-explicit · profile-one/,
    }),
  );
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  await app.refresh(nativeSession());
  await screen.findByRole("button", {
    name: /definition-explicit · profile-one/,
  });
  await act(async () => finish(json(nativeRecord(99))));
  expect(
    screen.queryByRole("article", {
      name: "Current native integration profile",
    }),
  ).toBeNull();
  expect(screen.queryByText(/Current access changed/)).toBeNull();
  await openCurrent();
  expect(
    screen.getByRole("article", { name: "Current native integration profile" }),
  ).toHaveTextContent("Current revision: 1");
  expect(app.writes).toEqual([]);
});
it.each(["pagehide", "pageshow", "visibilitychange"])(
  "invalidates retry permission after %s",
  async (event) => {
    const app = await setup({ mutate: async () => broken() });
    await createDraft();
    reviewAndSave();
    const retry = await screen.findByRole("button", {
      name: "Retry exact native profile save",
    });
    act(() =>
      (event === "visibilitychange" ? document : window).dispatchEvent(
        new Event(event),
      ),
    );
    expect(retry).toBeDisabled();
    expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
    expect(app.writes).toHaveLength(1);
  },
);
it.each([null, "2000-01-01T00:00:00Z"])(
  "does not invent a retry window %s",
  async (advertised) => {
    const app = await setup({ mutate: async () => broken(advertised) });
    await createDraft();
    reviewAndSave();
    expect(
      await screen.findByRole("button", {
        name: "Retry exact native profile save",
      }),
    ).toBeDisabled();
    expect(app.writes).toHaveLength(1);
  },
);
it("rechecks expiry at click without resending or clearing uncertainty", async () => {
  const app = await setup({
    mutate: async () => broken(new Date(Date.now() + 10000).toISOString()),
  });
  await createDraft();
  reviewAndSave();
  const retry = await screen.findByRole("button", {
    name: "Retry exact native profile save",
  });
  vi.spyOn(Date, "now").mockReturnValue(Date.now() + 20000);
  fireEvent.click(retry);
  await screen.findByText(/retry window has closed/);
  expect(app.writes).toHaveLength(1);
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
});
it("resolves only the exact late acknowledgement without reopening a removed editor", async () => {
  let finish!: () => void;
  const app = await setup({
    mutate: async (_write, _call, save) => {
      const record = save();
      await new Promise<void>((resolve) => {
        finish = resolve;
      });
      return json(record, 201, expiry);
    },
  });
  await createDraft();
  reviewAndSave();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  app.rerender(<div>Elsewhere</div>);
  await act(async () => {
    finish();
  });
  await waitFor(() =>
    expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false),
  );
  expect(
    screen.queryByRole("article", { name: "Saved native profile receipt" }),
  ).toBeNull();
});
it.each([401, 403])(
  "clears protected current content on actual GET %s",
  async (status) => {
    const app = await setup({ get: async () => json({}, status) });
    fireEvent.click(
      await screen.findByRole("button", {
        name: /definition-explicit · profile-one/,
      }),
    );
    await screen.findByRole("alert");
    expect(
      screen.queryByRole("article", {
        name: "Current native integration profile",
      }),
    ).toBeNull();
    expect(app.calls).toContain(`${nativeBase}/profile-one`);
  },
);
it("uses the existing project-scoped create guard and clears it only at logout", async () => {
  const app = await setup({ mutate: async () => broken() });
  await createDraft();
  reviewAndSave();
  await screen.findByText(/This save could not be confirmed/);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  await act(async () => {
    await app.client.logout();
  });
  await app.refresh(nativeSession());
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false);
});
it("rejects old current heads", async () => {
  const app = await setup({
    records: [nativeRecord(3)],
    get: async () => json(nativeRecord(2)),
  });
  fireEvent.click(
    await screen.findByRole("button", {
      name: /definition-explicit · profile-one/,
    }),
  );
  await screen.findByText(/could not be refreshed/);
  expect(
    screen.queryByRole("article", {
      name: "Current native integration profile",
    }),
  ).toBeNull();
  expect(app.writes).toEqual([]);
});
it("rejects a valid but conflicting configuration at the same revision", async () => {
  const changed = nativeRecord(1, {
    ...nativeConfiguration(),
    deadline_seconds: 31,
  });
  await setup({ get: async () => json(changed) });
  fireEvent.click(
    await screen.findByRole("button", {
      name: /definition-explicit · profile-one/,
    }),
  );
  await screen.findByText(/could not be refreshed/);
  expect(
    screen.queryByRole("article", {
      name: "Current native integration profile",
    }),
  ).toBeNull();
});
it("does not interpret a missing detail as proof an uncertain revision failed", async () => {
  const app = await setup({
    mutate: async () => broken(),
    get: async (_url, count) =>
      count === 1 ? json(nativeRecord()) : json({}, 404),
  });
  await openCurrent();
  reviewAndSave();
  await screen.findByText(/This save could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current configuration" }),
  );
  await screen.findByText(/could not be refreshed/);
  expect(app.writes).toHaveLength(1);
  expect(
    screen.getByRole("button", { name: "New native integration profile" }),
  ).toBeDisabled();
});
it("ignores a delayed detail after authorization refresh", async () => {
  let resolve!: (response: Response) => void;
  const app = await setup({
    get: async () =>
      new Promise<Response>((done) => {
        resolve = done;
      }),
  });
  fireEvent.click(
    await screen.findByRole("button", {
      name: /definition-explicit · profile-one/,
    }),
  );
  await waitFor(() => expect(resolve).toBeTypeOf("function"));
  await app.refresh(nativeSession(["project.view"]));
  await act(async () => resolve(json(nativeRecord())));
  expect(
    screen.queryByRole("region", { name: "Native integration drafts" }),
  ).toBeNull();
});
it("isolates the opaque native create marker by project and principal", async () => {
  const app = await setup();
  const resolve = app.client.beginCreate("native-profile");
  expect(() => app.client.beginCreate("native-profile")).toThrow();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  await app.refresh(nativeSession(undefined, "other-project"));
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false);
  const other = app.client.beginCreate("native-profile");
  await app.refresh(nativeSession());
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
  other();
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
  resolve();
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false);
  await app.refresh({ ...nativeSession(), principal_id: "other-person" });
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false);
});

it("retains an unknown revision across editor navigation and blocks fresh disablement", async () => {
  const app = await setup({ mutate: async () => broken() });
  await openCurrent();
  reviewAndSave();
  await screen.findByText(/This save could not be confirmed/);
  app.rerender(<div>Elsewhere</div>);
  app.rerender(app.ui());
  await openCurrent();
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
  expect(
    screen.getByRole("button", { name: "New native integration profile" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review native draft disablement" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Retry exact native profile save" }),
  ).toBeNull();
  expect(app.writes).toHaveLength(1);
});
it("does not extend the original revision retry deadline with a later response", async () => {
  const deadline = new Date(Date.now() + 10000).toISOString();
  const app = await setup({
    mutate: async (_write, call) => broken(call === 1 ? deadline : expiry),
  });
  await openCurrent();
  reviewAndSave();
  const retry = await screen.findByRole("button", {
    name: "Retry exact native profile save",
  });
  fireEvent.click(retry);
  await waitFor(() => expect(app.writes).toHaveLength(2));
  await waitFor(() => expect(retry).toBeEnabled());
  vi.spyOn(Date, "now").mockReturnValue(Date.now() + 20000);
  fireEvent.click(retry);
  await screen.findByText(/retry window has closed/);
  expect(app.writes).toHaveLength(2);
});
