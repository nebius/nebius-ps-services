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
import { SupportTickets } from "./SupportTickets";
import { createSessionClient } from "./lib/session";
import { nativeSession } from "./test/native-profile-fixtures";
import type { WorkspaceContext } from "./ProductLanding";

const scope = "/t/tenant-one/p/project-one/support";
const received = {
  schema_version: 1,
  command_id: "command-1",
  case_id: "case-1",
  generation: 1,
  sequence: 1,
  status: "received",
  projection_version: 0,
  workflow_binding_id: "binding",
  run_id: null,
};
const detail = {
  case_id: "case-1",
  generation: 1,
  objective_revision: 1,
  phase: "received",
  execution_health: "healthy",
  projection_version: 0,
  updated_at: "2026-12-04T00:00:00Z",
  delivery_status: "not_requested",
  cleanup_pending: false,
  events_cursor: "cursor_0123456789",
  steering: null,
  authorization: null,
  application_project_id: "project-one",
  run_id: null,
  investigation_command_id: null,
};
const json = (
  value: unknown,
  status = 200,
  headers: Record<string, string> = {},
) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...headers,
    },
  });
const admission = (
  status = 202,
  value: unknown = received,
  location: string | null = "/v1/commands/command-1",
  expiry = "2099-01-01T00:00:00Z",
) =>
  json(value, status, {
    "Idempotency-Key-Expires-At": expiry,
    ...(location === null ? {} : { Location: location }),
  });
type Write = {
  path: string;
  body: unknown;
  key: string | null;
  headers: Headers;
  signal?: AbortSignal | null;
};
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
async function setup(
  options: {
    path?: string;
    permissions?: string[];
    selected?: string;
    post?: (write: Write, count: number) => Promise<Response>;
    get?: (path: string) => Promise<Response>;
  } = {},
) {
  let session = nativeSession(
    (options.permissions ?? ["chat.use", "case.read"]) as Parameters<
      typeof nativeSession
    >[0],
  );
  const calls: string[] = [],
    writes: Write[] = [];
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, async (input, init) => {
    const path = String(input);
    if (path.startsWith("/v1/session")) return json(session);
    calls.push(path);
    if (init?.method === "POST") {
      const headers = new Headers(init.headers);
      const write = {
        path,
        body: JSON.parse(String(init.body)) as unknown,
        key: headers.get("Idempotency-Key"),
        headers,
        signal: init.signal,
      };
      writes.push(write);
      return options.post ? options.post(write, writes.length) : admission();
    }
    return options.get
      ? options.get(path)
      : json(
          path.startsWith("/v1/commands/")
            ? { ...received, status: "applied", projection_version: 1 }
            : detail,
        );
  });
  clients.push(client);
  await client.bootstrap("project-one");
  let context: WorkspaceContext = {
    client,
    session,
    selected: options.selected ?? "project-one",
    projects: [],
    refreshAccess: async () => {
      session = await client.bootstrap("project-one");
      context = { ...context, session };
      view.rerender(tree());
    },
    refreshTenantAccess: async () => {},
    captureFederationHandoff: () => () => {},
  };
  function tree() {
    return (
      <MemoryRouter initialEntries={[options.path ?? scope]}>
        <Routes>
          <Route element={<Outlet context={context} />}>
            <Route path="/support" element={<SupportTickets />} />
            <Route
              path="/t/:tenantId/p/:projectId/support"
              element={<SupportTickets />}
            />
            <Route
              path="/t/:tenantId/p/:projectId/support/cases/:caseId"
              element={<SupportTickets />}
            />
          </Route>
        </Routes>
      </MemoryRouter>
    );
  }
  const view = render(tree());
  return {
    client,
    calls,
    writes,
    view,
    remount: () => {
      view.unmount();
      return render(tree());
    },
    refresh: context.refreshAccess,
    change: async (permissions: string[]) => {
      session = nativeSession(
        permissions as Parameters<typeof nativeSession>[0],
      );
      await act(context.refreshAccess);
    },
  };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.restoreAllMocks();
});
async function submit(message = "  Investigate this error\n😀  ") {
  fireEvent.change(screen.getByLabelText("Ticket message"), {
    target: { value: message },
  });
  fireEvent.click(screen.getByRole("button", { name: "Submit ticket" }));
}

it("sends only exact manual message/project and observes admission without polling or creating execution", async () => {
  const h = await setup();
  await submit();
  await screen.findByRole("article", { name: "Ticket admission receipt" });
  expect(h.writes).toHaveLength(1);
  expect(h.writes[0]?.body).toEqual({
    message: "  Investigate this error\n😀  ",
    application_project_id: "project-one",
  });
  expect(h.writes[0]?.headers.get("X-CSRF-Token")).toBeTruthy();
  expect(h.writes[0]?.headers.get("X-AEP-Contract-Identity")).toMatch(
    /^[a-f0-9]{64}$/,
  );
  expect(h.writes[0]?.key).toMatch(/^[A-Za-z0-9_-]{16,128}$/);
  expect(h.calls).toEqual(["/v1/cases"]);
  expect(h.client.hasUnconfirmedCreate("case")).toBe(false);
  expect(
    screen.queryByText(
      /Model connection|Native integration drafts|Agent profile/,
    ),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh ticket receipt" }),
  );
  await screen.findByText("Receipt status: applied");
  expect(h.calls).toEqual(["/v1/cases", "/v1/commands/command-1"]);
  fireEvent.click(screen.getByRole("link", { name: "Open ticket metadata" }));
  await screen.findByRole("article", { name: "Ticket metadata" });
  expect(screen.getByText("No current Run is recorded.")).toBeInTheDocument();
  expect(screen.getByText("Case workflow health: healthy")).toBeInTheDocument();
  expect(
    screen.queryByText("  Investigate this error\n😀  "),
  ).not.toBeInTheDocument();
  expect(h.calls).toEqual([
    "/v1/cases",
    "/v1/commands/command-1",
    "/v1/cases/case-1",
  ]);
});
it.each([200, 201, 202, 503])(
  "keeps uncertain %i admission and retries only exact original intent",
  async (status) => {
    const h = await setup({
      post: async (_write, count) =>
        count === 1
          ? admission(
              status,
              status === 202 ? { ...received, command_id: "wrong" } : received,
            )
          : admission(),
    });
    await submit("Original message");
    await screen.findByText(/Ticket admission could not be confirmed/);
    expect(h.client.hasUnconfirmedCreate("case")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Submit ticket" }),
    ).toBeDisabled();
    expect(h.writes).toHaveLength(1);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original ticket request" }),
    );
    await screen.findByRole("article", { name: "Ticket admission receipt" });
    expect(h.writes).toHaveLength(2);
    expect(h.writes[1]?.body).toEqual(h.writes[0]?.body);
    expect(h.writes[1]?.key).toBe(h.writes[0]?.key);
    expect(h.client.hasUnconfirmedCreate("case")).toBe(false);
  },
);
it.each([401, 403])(
  "retains uncertain marker on real %i and clears protected editor",
  async (status) => {
    const h = await setup({ post: async () => admission(status) });
    await submit();
    await screen.findByText("Current ticket access is unavailable.");
    expect(screen.queryByLabelText("Ticket message")).not.toBeInTheDocument();
    await act(h.refresh);
    expect(h.client.hasUnconfirmedCreate("case")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Submit ticket" }),
    ).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Retry original ticket request" }),
    ).not.toBeInTheDocument();
    expect(h.writes).toHaveLength(1);
  },
);
it("preserves unknown on remount without reconstructing a body or retry key", async () => {
  const h = await setup({
    post: async () => {
      throw new Error("connection closed");
    },
  });
  await submit();
  await screen.findByText(/Ticket admission could not be confirmed/);
  h.remount();
  expect(screen.getByRole("button", { name: "Submit ticket" })).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Retry original ticket request" }),
  ).not.toBeInTheDocument();
  expect(h.writes).toHaveLength(1);
});
it("does not turn expired server retry window into a new admission", async () => {
  const h = await setup({
    post: async () => admission(503, {}, null, "2000-01-01T00:00:00Z"),
  });
  await submit();
  await screen.findByText(/Ticket admission could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original ticket request" }),
  ).toBeDisabled();
  expect(screen.getByRole("button", { name: "Submit ticket" })).toBeDisabled();
  expect(h.writes).toHaveLength(1);
});
it.each([
  "/support",
  "/t/foreign/p/project-one/support",
  "/t/tenant-one/p/foreign/support/cases/case-1",
])("does not read or write an unmatched route %s", async (path) => {
  const h = await setup({ path });
  expect(
    screen.getByText(/Choose the matching authorized project/),
  ).toBeInTheDocument();
  expect(h.calls).toEqual([]);
});
it("separates chat.use intake from case.read metadata", async () => {
  const h = await setup({ permissions: ["chat.use"] });
  await submit();
  await screen.findByRole("article", { name: "Ticket admission receipt" });
  expect(
    screen.queryByRole("link", { name: "Open ticket metadata" }),
  ).not.toBeInTheDocument();
  expect(h.calls).toEqual(["/v1/cases"]);
});
it("permits metadata-only access without intake authority", async () => {
  const h = await setup({
    path: scope + "/cases/case-1",
    permissions: ["case.read"],
  });
  await screen.findByRole("article", { name: "Ticket metadata" });
  expect(h.calls).toEqual(["/v1/cases/case-1"]);
  fireEvent.click(screen.getByRole("link", { name: "Manual ticket intake" }));
  expect(
    screen.getByText("Ticket intake requires chat.use."),
  ).toBeInTheDocument();
});
it("does not read a ticket without case.read", async () => {
  const h = await setup({
    path: scope + "/cases/case-1",
    permissions: ["chat.use"],
  });
  expect(
    screen.getByText("Ticket metadata requires case.read."),
  ).toBeInTheDocument();
  expect(h.calls).toEqual([]);
});
it.each([404, 503])(
  "keeps confirmed admission when detail returns %i",
  async (status) => {
    const h = await setup({ get: async () => json({}, status) });
    await submit();
    await screen.findByRole("article", { name: "Ticket admission receipt" });
    fireEvent.click(screen.getByRole("link", { name: "Open ticket metadata" }));
    await screen.findByText(/Ticket metadata is unavailable/);
    expect(h.client.hasUnconfirmedCreate("case")).toBe(false);
    expect(h.writes).toHaveLength(1);
  },
);
it("keeps confirmed admission on failed explicit receipt refresh", async () => {
  const h = await setup({ get: async () => json({}, 503) });
  await submit();
  await screen.findByRole("article", { name: "Ticket admission receipt" });
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh ticket receipt" }),
  );
  await screen.findByText(/observed ticket admission remains confirmed/);
  expect(h.client.hasUnconfirmedCreate("case")).toBe(false);
});
it.each([
  { application_project_id: "foreign" },
  { case_id: "other" },
  { message: "injected transcript" },
])("refuses uncorrelated detail %j", async (patch) => {
  await setup({
    path: scope + "/cases/case-1",
    get: async () => json({ ...detail, ...patch }),
  });
  await screen.findByText(/Ticket metadata is unavailable/);
  expect(
    screen.queryByRole("article", { name: "Ticket metadata" }),
  ).not.toBeInTheDocument();
});
it("does not install an older projection after explicit refresh", async () => {
  let count = 0;
  await setup({
    path: scope + "/cases/case-1",
    get: async () => {
      const current = ++count === 1;
      return json({
        ...detail,
        projection_version: current ? 2 : 1,
        updated_at: current ? "2026-12-04T00:02:00Z" : "2026-12-04T00:01:00Z",
      });
    },
  });
  await screen.findByText("Updated: 2026-12-04T00:02:00Z");
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh ticket metadata" }),
  );
  await screen.findByText(/Ticket metadata is unavailable/);
  expect(screen.getByText("Updated: 2026-12-04T00:02:00Z")).toBeInTheDocument();
});
it("suppresses late admission after access refresh and does not clear its marker", async () => {
  let finish: ((r: Response) => void) | undefined;
  const h = await setup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await submit();
  await waitFor(() => expect(h.writes).toHaveLength(1));
  await act(h.refresh);
  await act(async () => finish!(admission()));
  expect(h.writes[0]?.signal?.aborted).toBe(true);
  expect(h.client.hasUnconfirmedCreate("case")).toBe(true);
  expect(
    screen.queryByRole("article", { name: "Ticket admission receipt" }),
  ).not.toBeInTheDocument();
});
it("drops metadata on current permission loss", async () => {
  const h = await setup({ path: scope + "/cases/case-1" });
  await screen.findByRole("article", { name: "Ticket metadata" });
  await h.change([]);
  expect(
    screen.queryByRole("article", { name: "Ticket metadata" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByText("Ticket metadata requires case.read."),
  ).toBeInTheDocument();
});

const messageReceived = { ...received, command_id: "message-1", sequence: 2 };
const messageAdmission = (
  status = 202,
  value: unknown = messageReceived,
  expiry = "2099-01-01T00:00:00Z",
) => admission(status, value, "/v1/commands/message-1", expiry);
async function messageSetup(options: Parameters<typeof setup>[0] = {}) {
  const h = await setup({
    path: scope + "/cases/case-1",
    permissions: ["chat.use", "case.read", "case.contribute"],
    post: async () => messageAdmission(),
    get: async (path) =>
      json(
        path.startsWith("/v1/commands/")
          ? { ...messageReceived, status: "applied", projection_version: 1 }
          : detail,
      ),
    ...options,
  });
  await screen.findByRole("article", { name: "Ticket metadata" });
  return h;
}
async function sendMessage(message = "  More details\n😀  ") {
  fireEvent.change(screen.getByLabelText("New ticket message"), {
    target: { value: message },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send ticket message" }));
}
it("sends the literal message with loaded fences and explicitly refreshes its originating receipt", async () => {
  const h = await messageSetup();
  await sendMessage();
  await screen.findByRole("article", {
    name: "Ticket message admission receipt",
  });
  expect(h.writes).toHaveLength(1);
  expect(h.writes[0]?.path).toBe("/v1/cases/case-1/messages");
  expect(h.writes[0]?.body).toEqual({
    message: "  More details\n😀  ",
    generation: 1,
    expected_objective_revision: 1,
  });
  expect(h.writes[0]?.headers.get("X-CSRF-Token")).toBeTruthy();
  expect(h.writes[0]?.headers.get("X-AEP-Contract-Identity")).toMatch(
    /^[a-f0-9]{64}$/,
  );
  expect(h.writes[0]?.key).toMatch(/^[A-Za-z0-9_-]{16,128}$/);
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(false);
  expect(screen.getByLabelText("New ticket message")).toHaveValue("");
  expect(screen.queryByText(/More details/)).not.toBeInTheDocument();
  expect(h.calls).toEqual(["/v1/cases/case-1", "/v1/cases/case-1/messages"]);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh message receipt" }),
  );
  await screen.findByText("Message receipt status: applied");
  expect(h.calls).toEqual([
    "/v1/cases/case-1",
    "/v1/cases/case-1/messages",
    "/v1/commands/message-1",
  ]);
});
it.each([200, 201, 202, 503])(
  "retains exact uncertain message intent on %i without automatic retry",
  async (status) => {
    const h = await messageSetup({
      post: async (_write, count) =>
        count === 1
          ? messageAdmission(
              status,
              status === 202
                ? { ...messageReceived, generation: 2 }
                : messageReceived,
            )
          : messageAdmission(),
    });
    await sendMessage("Original contribution");
    await screen.findByText(/Message admission could not be confirmed/);
    expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
    expect(h.writes).toHaveLength(1);
    expect(
      screen.getByRole("button", { name: "Send ticket message" }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original message request" }),
    );
    await screen.findByRole("article", {
      name: "Ticket message admission receipt",
    });
    expect(h.writes).toHaveLength(2);
    expect(h.writes[1]?.path).toBe(h.writes[0]?.path);
    expect(h.writes[1]?.body).toEqual(h.writes[0]?.body);
    expect(h.writes[1]?.key).toBe(h.writes[0]?.key);
  },
);
it("does not let 409, changed metadata or a later retry window settle or replace uncertain message intent", async () => {
  let reads = 0;
  const h = await messageSetup({
    get: async () =>
      json(
        ++reads === 1
          ? detail
          : {
              ...detail,
              generation: 2,
              objective_revision: 3,
              projection_version: 1,
            },
      ),
    post: async (_write, count) =>
      count === 1
        ? messageAdmission(503)
        : count === 2
          ? messageAdmission(409, {}, "2000-01-01T00:00:00Z")
          : messageAdmission(),
  });
  await sendMessage();
  await screen.findByText(/Message admission could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh ticket metadata" }),
  );
  await waitFor(() => expect(reads).toBe(2));
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original message request" }),
  );
  await screen.findByText(/request conflicts with current ticket state/);
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
  expect(
    screen.getByRole("button", { name: "Send ticket message" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Retry original message request" }),
  ).toBeEnabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original message request" }),
  );
  await screen.findByRole("article", {
    name: "Ticket message admission receipt",
  });
  for (const write of h.writes) {
    expect(write.path).toBe("/v1/cases/case-1/messages");
    expect(write.body).toEqual(h.writes[0]?.body);
    expect(write.key).toBe(h.writes[0]?.key);
  }
  expect(h.calls.every((path) => !path.includes("reopen"))).toBe(true);
});
it.each(["", "x".repeat(16001), "\ud800", "\u0000"])(
  "rejects invalid contribution text before transport %s",
  async (message) => {
    const h = await messageSetup();
    await sendMessage(message);
    expect(h.writes).toHaveLength(0);
    expect(h.client.hasUnconfirmedCreate("case-message")).toBe(false);
  },
);
it("accepts the maximum Unicode message without truncation", async () => {
  const h = await messageSetup();
  const message = "😀".repeat(16000);
  await sendMessage(message);
  await screen.findByRole("article", {
    name: "Ticket message admission receipt",
  });
  expect(h.writes[0]?.body).toEqual({
    message,
    generation: 1,
    expected_objective_revision: 1,
  });
});
it.each([
  { permissions: ["case.read", "chat.use"] },
  { permissions: ["case.read", "case.contribute"] },
  { permissions: ["case.read"] },
])(
  "requires both originating contribution permissions %j",
  async ({ permissions }) => {
    const h = await messageSetup({ permissions });
    expect(
      screen.queryByLabelText("New ticket message"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Ticket messages require chat.use and case.contribute."),
    ).toBeInTheDocument();
    expect(h.writes).toHaveLength(0);
  },
);
it("keeps ticket intake and message uncertainty independent", async () => {
  const h = await messageSetup({
    post: async () => {
      throw new Error("connection closed");
    },
  });
  await act(async () => {
    h.client.beginCreate("case");
  });
  await sendMessage();
  await screen.findByText(/Message admission could not be confirmed/);
  expect(h.client.hasUnconfirmedCreate("case")).toBe(true);
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
  fireEvent.click(screen.getByRole("link", { name: "Manual ticket intake" }));
  expect(screen.getByRole("button", { name: "Submit ticket" })).toBeDisabled();
});
it("does not let an uncertain message block fresh ticket intake", async () => {
  const h = await messageSetup({
    post: async (_write, count) =>
      count === 1 ? messageAdmission(503) : admission(),
  });
  await sendMessage();
  await screen.findByText(/Message admission could not be confirmed/);
  fireEvent.click(screen.getByRole("link", { name: "Manual ticket intake" }));
  await submit("New separate ticket");
  await screen.findByRole("article", { name: "Ticket admission receipt" });
  expect(h.client.hasUnconfirmedCreate("case")).toBe(false);
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
  expect(h.writes[1]?.path).toBe("/v1/cases");
});
it("preserves only the message marker across remount", async () => {
  const h = await messageSetup({ post: async () => messageAdmission(503) });
  await sendMessage("Private unsent contribution");
  await screen.findByText(/Message admission could not be confirmed/);
  h.remount();
  await screen.findByRole("article", { name: "Ticket metadata" });
  expect(screen.getByLabelText("New ticket message")).toHaveValue("");
  expect(
    screen.getByRole("button", { name: "Send ticket message" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Retry original message request" }),
  ).not.toBeInTheDocument();
  expect(h.writes).toHaveLength(1);
});
it.each([401, 403])(
  "clears protected contribution state on %i but preserves the safe marker",
  async (status) => {
    const h = await messageSetup({
      post: async () => messageAdmission(status),
    });
    await sendMessage();
    await screen.findByText("Current ticket access is unavailable.");
    expect(
      screen.queryByLabelText("New ticket message"),
    ).not.toBeInTheDocument();
    await act(h.refresh);
    await screen.findByRole("article", { name: "Ticket metadata" });
    expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Send ticket message" }),
    ).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Retry original message request" }),
    ).not.toBeInTheDocument();
  },
);
it("suppresses a late message admission after current permission loss", async () => {
  let finish: ((r: Response) => void) | undefined;
  const h = await messageSetup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await sendMessage();
  await waitFor(() => expect(h.writes).toHaveLength(1));
  await h.change(["case.read"]);
  await act(async () => finish!(messageAdmission()));
  expect(h.writes[0]?.signal?.aborted).toBe(true);
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
  expect(
    screen.queryByRole("article", { name: "Ticket message admission receipt" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByLabelText("New ticket message")).not.toBeInTheDocument();
});
it.each([null, "2000-01-01T00:00:00Z"])(
  "does not retry without the original finite server window %s",
  async (expiry) => {
    const h = await messageSetup({
      post: async () =>
        expiry ? messageAdmission(503, {}, expiry) : json({}, 503),
    });
    await sendMessage();
    await screen.findByText(/Message admission could not be confirmed/);
    expect(
      screen.getByRole("button", { name: "Retry original message request" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Send ticket message" }),
    ).toBeDisabled();
    expect(h.writes).toHaveLength(1);
  },
);
it("keeps validated message admission when an explicit receipt refresh is uncorrelated", async () => {
  const h = await messageSetup({
    get: async (path) =>
      json(
        path.startsWith("/v1/commands/")
          ? { ...messageReceived, command_id: "other", status: "applied" }
          : detail,
      ),
  });
  await sendMessage();
  await screen.findByRole("article", {
    name: "Ticket message admission receipt",
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh message receipt" }),
  );
  await screen.findByText(/observed message admission remains confirmed/);
  expect(
    screen.getByText("Message receipt status: received"),
  ).toBeInTheDocument();
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(false);
});
