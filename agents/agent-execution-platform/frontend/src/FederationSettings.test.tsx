import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useState } from "react";
import { Link, MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { FederationSettings } from "./FederationSettings";
import { FederationDisable } from "./FederationDisable";
import { FirstCommitAction } from "./test/first-commit-action";
import type { SessionView } from "./lib/contracts";
import type { FederationConnection } from "./lib/federation";
import { federationTestPath } from "./lib/federation";
import { createSessionClient } from "./lib/session";
import {
  federationBase as base,
  federationDetail as detail,
  federationJson as json,
  federationMetadata as metadata,
  federationRecord as record,
  federationSession as session,
} from "./test/federation-fixtures";

const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
type Write = { path: string; body: Record<string, unknown>; init: RequestInit };
async function setup(
  options: {
    session?: () => SessionView;
    tenant?: string;
    records?: FederationConnection[];
    get?: () => Promise<Response>;
    page?: (url: URL) => Promise<Response>;
    post?: (write: Write) => Promise<Response>;
    operation?: (url: URL, init?: RequestInit) => Promise<Response>;
  } = {},
) {
  const writes: Write[] = [],
    reads: string[] = [],
    handoffs: {
      tenant: string;
      provider: string;
      outcome: "confirmed" | "unconfirmed" | "not-sent";
    }[] = [];
  const queries = new QueryClient();
  caches.push(queries);
  const client = createSessionClient(queries, async (input, init) => {
    const path = String(input);
    if (path.startsWith("/v1/session"))
      return json(options.session?.() ?? session());
    if (path === "/auth/logout") return new Response(null, { status: 204 });
    if (init?.method === "POST") {
      const write = {
        path,
        body: JSON.parse(String(init.body)) as Record<string, unknown>,
        init,
      };
      writes.push(write);
      if (options.post) return options.post(write);
      throw new Error("Unexpected mutation");
    }
    reads.push(path);
    if (path.startsWith(detail + "/credentials/operations/"))
      return (
        options.operation?.(new URL(path, "https://example.invalid"), init) ??
        json({}, 404)
      );
    if (path.startsWith(base + "?"))
      return (
        options.page?.(new URL(path, "https://example.invalid")) ??
        json({ items: options.records ?? [record()], next_cursor: null })
      );
    if (path === detail) return options.get?.() ?? json(record());
    throw new Error("Unexpected endpoint");
  });
  clients.push(client);
  const first = await client.bootstrap();
  let update: (value: SessionView | null) => void = () => undefined;
  function Harness() {
    const [current, setCurrent] = useState<SessionView | null>(first);
    update = setCurrent;
    async function refreshAccess() {
      setCurrent(null);
      setCurrent(await client.bootstrap());
    }
    return (
      <>
        <Link to="/other">Leave settings</Link>
        <Link
          to={`/t/${options.tenant ?? "tenant-one"}/settings/identity-providers`}
        >
          Return to settings
        </Link>
        <button
          type="button"
          onClick={() => {
            setCurrent(null);
            void client.logout();
          }}
        >
          Log out test session
        </button>
        <Outlet
          context={{
            session: current,
            selected: "",
            projects: [],
            client,
            refreshAccess,
            refreshTenantAccess: refreshAccess,
            captureFederationHandoff:
              (tenant: string, provider: string) =>
              (outcome: "confirmed" | "unconfirmed" | "not-sent") => {
                handoffs.push({ tenant, provider, outcome });
              },
          }}
        />
      </>
    );
  }
  render(
    <MemoryRouter
      initialEntries={[
        `/t/${options.tenant ?? "tenant-one"}/settings/identity-providers`,
      ]}
    >
      <Routes>
        <Route element={<Harness />}>
          <Route
            path="/t/:tenantId/settings/identity-providers"
            element={<FederationSettings />}
          />
          <Route path="/other" element={<p>Other page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  async function open() {
    fireEvent.click(
      await screen.findByRole("button", { name: "Example sign-in" }),
    );
    await screen.findByLabelText("Display name");
  }
  async function refresh() {
    await act(async () => {
      update(await client.bootstrap());
    });
  }
  return { client, queries, reads, writes, open, refresh, handoffs };
}
it("keeps the first provider disablement review open", async () => {
  const fixture = session();
  const cache = new QueryClient();
  caches.push(cache);
  const client = createSessionClient(cache, async () => json(fixture));
  clients.push(client);
  const current = await client.bootstrap();
  render(
    <FirstCommitAction button="Review disablement">
      <FederationDisable
        session={current}
        client={client}
        candidate={record()}
        blocked={false}
        refreshTenantAccess={vi.fn(async () => undefined)}
      />
    </FirstCommitAction>,
  );
  expect(
    screen.getByRole("button", { name: "Confirm disablement" }),
  ).toBeEnabled();
});

afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

function disableResult(candidate = record()) {
  return {
    ...candidate,
    revision: candidate.revision + 1,
    state: "disabled" as const,
    credential: metadata("absent"),
    test_receipt_id: null,
  };
}
function reviewDisable() {
  fireEvent.click(screen.getByRole("button", { name: "Review disablement" }));
}
function confirmDisable() {
  fireEvent.click(screen.getByRole("button", { name: "Confirm disablement" }));
}
it("reviews saved provider impact and confirms disablement through the shared authority refresh", async () => {
  let current = record();
  const t = await setup({
    get: async () => json(current),
    post: async () => {
      current = disableResult(current);
      return json(current, 200, detail);
    },
  });
  await t.open();
  fireEvent.change(screen.getByLabelText("Display name"), {
    target: { value: "Unsaved name" },
  });
  reviewDisable();
  expect(t.writes).toHaveLength(0);
  expect(
    screen.getByRole("region", { name: "Review provider disablement" }),
  ).toHaveTextContent("revokes existing sessions");
  confirmDisable();
  await waitFor(() => expect(t.writes).toHaveLength(1));
  await waitFor(() =>
    expect(screen.queryByLabelText("Display name")).not.toBeInTheDocument(),
  );
  await t.open();
  expect(
    screen.getByRole("button", { name: "Review disablement" }),
  ).toBeDisabled();
  expect(t.writes[0]).toMatchObject({
    path: detail + "/disable",
    body: { expected_revision: 2 },
  });
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(false);
});
it("refuses the current sign-in provider and respects an existing activation barrier", async () => {
  const t = await setup({
    session: () => ({ ...session(), identity_provider_id: "provider-one" }),
  });
  await t.open();
  expect(
    screen.getByRole("button", { name: "Review disablement" }),
  ).toBeDisabled();
  expect(t.writes).toHaveLength(0);
});
it("an unresolved activation blocks fresh disablement", async () => {
  const t = await setup();
  await t.open();
  await act(async () => {
    t.client.beginCreate("federation-write");
  });
  expect(
    screen.getByRole("button", { name: "Review disablement" }),
  ).toBeDisabled();
});
it.each([400, 409, 422])(
  "settles a fresh disablement rejection %s and requires another review",
  async (status) => {
    const t = await setup({ post: async () => json({}, status) });
    await t.open();
    reviewDisable();
    confirmDisable();
    await screen.findByText(/Disablement was refused/);
    expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(false);
    expect(
      screen.getByRole("button", { name: "Review disablement" }),
    ).toBeDisabled();
    expect(t.writes).toHaveLength(1);
  },
);
it("a malformed success remains unknown across navigation and blocks all new federation writes", async () => {
  const t = await setup({
    post: async () => json(disableResult(), 200, detail + "/foreign"),
  });
  await t.open();
  reviewDisable();
  confirmDisable();
  await screen.findByText(/Disablement remains unconfirmed/);
  for (const name of [
    "Review disablement",
    "Save draft",
    "Start sign-in test",
    "Activate tested settings",
  ])
    expect(screen.getByRole("button", { name })).toBeDisabled();
  expect(screen.getByLabelText("Client secret")).toBeDisabled();
  fireEvent.click(screen.getByRole("link", { name: "Leave settings" }));
  fireEvent.click(screen.getByRole("link", { name: "Return to settings" }));
  await t.open();
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
  expect(
    screen.queryByRole("button", { name: "Retry original disablement" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Review disablement" }),
  ).toBeDisabled();
});
it.each([false, true])(
  "retries only the original disablement and preserves uncertainty on retry denial (%s)",
  async (denied) => {
    let calls = 0;
    const t = await setup({
      post: async () =>
        ++calls === 1
          ? testResponse({}, 503)
          : json(disableResult(), denied ? 409 : 200, detail),
    });
    await t.open();
    reviewDisable();
    confirmDisable();
    await screen.findByText(/Disablement remains unconfirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original disablement" }),
    );
    await waitFor(() => expect(t.writes).toHaveLength(2));
    expect(t.writes[1]!.body).toEqual(t.writes[0]!.body);
    expect(t.writes[1]!.init.headers).toEqual(t.writes[0]!.init.headers);
    await waitFor(() =>
      expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(denied),
    );
    if (denied)
      expect(
        screen.getByRole("button", { name: "Retry original disablement" }),
      ).toBeDisabled();
  },
);
it("pagehide prevents a late reply from restoring disable retry permission", async () => {
  let release: ((value: Response) => void) | undefined;
  const t = await setup({
    post: () =>
      new Promise<Response>((resolve) => {
        release = resolve;
      }),
  });
  await t.open();
  reviewDisable();
  confirmDisable();
  await waitFor(() => expect(release).toBeDefined());
  fireEvent(window, new Event("pagehide"));
  await act(async () => {
    release!(testResponse({}, 503));
  });
  await screen.findByText(/Disablement remains unconfirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original disablement" }),
  ).toBeDisabled();
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
});

const testCandidate = () => record({ credential: metadata("staged", 1) });
function startReceipt(
  expires_at = new Date(Date.now() + 5 * 60_000).toISOString(),
) {
  const candidate = testCandidate();
  const params = new URLSearchParams({
    response_type: "code",
    client_id: candidate.client_id!,
    redirect_uri: candidate.redirect_uri,
    scope: candidate.scopes.join(" "),
    state: "opaque-state",
    nonce: "opaque-nonce",
    code_challenge: "x".repeat(43),
    code_challenge_method: "S256",
    max_age: "0",
  });
  return {
    test_id: "original-test",
    redirect_url: `https://approved.example.invalid/authorize?${params}`,
    expires_at,
  };
}
function testResponse(
  value: unknown = startReceipt(),
  status = 200,
  location = detail + "/test",
) {
  const response = json(value, status, location);
  response.headers.set("Date", new Date().toUTCString());
  response.headers.set(
    "Idempotency-Key-Expires-At",
    new Date(Date.now() + 24 * 60 * 60_000).toISOString(),
  );
  return response;
}
function startTest() {
  fireEvent.click(screen.getByRole("button", { name: "Start sign-in test" }));
}
function enterSecret(value = "synthetic-one-shot-secret") {
  fireEvent.change(
    screen.getByLabelText("Client secret", { selector: "input" }),
    { target: { value } },
  );
  fireEvent.change(
    screen.getByLabelText("Expiry date and time (your local time)"),
    { target: { value: "2099-01-01T12:00" } },
  );
}
function submit() {
  fireEvent.click(screen.getByRole("button", { name: "Submit client secret" }));
}

it("uses the session tenant slug and current provider for explicit sensitive reauthentication", async () => {
  const test = await setup({
    session: () => ({ ...session(), tenant_slug: "actual-tenant-slug" }),
  });
  await test.open();
  const link = screen.getByRole("link", { name: "Verify current sign-in" });
  const query = new URL(
    link.getAttribute("href")!,
    "https://app.example.invalid",
  ).searchParams;
  expect(Object.fromEntries(query)).toEqual({
    tenant: "actual-tenant-slug",
    connection_id: "issuer-one",
    purpose: "sensitive_reauthentication",
  });
  expect(test.writes).toEqual([]);
  expect(test.reads.every((path) => path.startsWith("/v1/"))).toBe(true);
});
it("acknowledges a200 test but offers navigation only through an explicit Continue link after fresh detail", async () => {
  const receipt = startReceipt();
  let detailReads = 0;
  const test = await setup({
    get: async () => {
      detailReads++;
      return json(testCandidate());
    },
    post: async () => testResponse(receipt),
  });
  await test.open();
  const initialURL = window.location.href;
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
  startTest();
  const link = await screen.findByRole("link", {
    name: "Continue sign-in test",
  });
  expect(link).toHaveAttribute("href", receipt.redirect_url);
  expect(link).toHaveAttribute("referrerpolicy", "no-referrer");
  expect(window.location.href).toBe(initialURL);
  expect(detailReads).toBe(2);
  expect(test.writes).toHaveLength(1);
  expect(test.writes[0]).toMatchObject({
    path: federationTestPath("tenant-one", "provider-one"),
    body: { expected_revision: 2 },
  });
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(false);
  expect(screen.getByText("No current passing test")).toBeInTheDocument();
  expect(
    JSON.stringify(
      test.queries
        .getQueryCache()
        .getAll()
        .map((query) => query.state.data),
    ),
  ).not.toContain(receipt.redirect_url);
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});
it("acknowledges an expired original receipt without exposing its URL or inventing a passing result", async () => {
  const test = await setup({
    get: async () => json(testCandidate()),
    post: async () => testResponse(startReceipt("2000-01-01T00:00:00Z")),
  });
  await test.open();
  startTest();
  await screen.findByText(/confirmed test link has expired/);
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(false);
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Start sign-in test" }),
  ).toBeEnabled();
  expect(test.writes).toHaveLength(1);
});
it.each([201, 202])(
  "keeps a matching HTTP%s uncertain and retries only the exact original request",
  async (status) => {
    let attempts = 0;
    const test = await setup({
      get: async () => json(testCandidate()),
      post: async () =>
        testResponse(startReceipt(), ++attempts === 1 ? status : 200),
    });
    await test.open();
    startTest();
    await screen.findByText(/test request could not be confirmed/);
    expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(true);
    expect(
      screen.queryByRole("link", { name: "Continue sign-in test" }),
    ).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original test request" }),
    );
    await screen.findByRole("link", { name: "Continue sign-in test" });
    expect(test.writes).toHaveLength(2);
    expect(test.writes[1]?.body).toEqual(test.writes[0]?.body);
    expect(
      new Headers(test.writes[1]?.init.headers).get("Idempotency-Key"),
    ).toBe(new Headers(test.writes[0]?.init.headers).get("Idempotency-Key"));
  },
);
it("preserves an unknown test across navigation without reconstructing a retry or using detail as proof", async () => {
  const test = await setup({
    get: async () => json(testCandidate()),
    post: async () => {
      throw new Error("lost response");
    },
  });
  await test.open();
  startTest();
  await screen.findByText(/test request could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original test request" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("link", { name: "Leave settings" }));
  fireEvent.click(screen.getByRole("link", { name: "Return to settings" }));
  await test.open();
  expect(
    screen.getByText(/original request is no longer available/),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Start sign-in test" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Retry original test request" }),
  ).not.toBeInTheDocument();
  expect(test.writes).toHaveLength(1);
});
it.each([403, 409])(
  "does not settle uncertain test admission or navigate after%s",
  async (status) => {
    const test = await setup({
      get: async () => json(testCandidate()),
      post: async () => testResponse({}, status),
    });
    await test.open();
    startTest();
    if (status === 403) {
      await screen.findByText(
        "Current access changed. Refresh access to continue.",
      );
      await test.refresh();
      await test.open();
      expect(
        screen.queryByRole("button", { name: "Retry original test request" }),
      ).not.toBeInTheDocument();
    } else {
      await screen.findByText(/test request could not be confirmed/);
      expect(
        screen.getByRole("button", { name: "Retry original test request" }),
      ).toBeDisabled();
    }
    expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(true);
    expect(
      screen.queryByRole("link", { name: "Continue sign-in test" }),
    ).not.toBeInTheDocument();
    expect(test.writes).toHaveLength(1);
  },
);
it("settles a valid historical receipt but requires the current candidate before offering Continue", async () => {
  let current = testCandidate();
  const test = await setup({
    get: async () => json(current),
    post: async () => {
      current = record({
        ...current,
        revision: 3,
        draft_digest: "f".repeat(64),
      });
      return testResponse();
    },
  });
  await test.open();
  startTest();
  await screen.findByText(/saved candidate changed/);
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(false);
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
});
it("keeps acknowledgement when fresh provider detail fails, while withholding Continue", async () => {
  let reads = 0;
  const test = await setup({
    get: async () => (++reads === 1 ? json(testCandidate()) : json({}, 503)),
    post: async () => testResponse(),
  });
  await test.open();
  startTest();
  await screen.findByText(/Current provider settings could not be checked/);
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(false);
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
});
it("shows only the authoritative current passing projection without equating test and receipt IDs", async () => {
  const test = await setup({
    get: async () =>
      json(
        record({
          ...testCandidate(),
          state: "tested",
          test_receipt_id: "different-command-receipt",
        }),
      ),
  });
  await test.open();
  expect(
    screen.getByText("Current candidate has a passing test"),
  ).toBeInTheDocument();
  expect(
    screen.queryByText("different-command-receipt"),
  ).not.toBeInTheDocument();
  expect(test.writes).toHaveLength(0);
});
it("discards a confirmed URL on page lifecycle changes without issuing another test", async () => {
  const test = await setup({
    get: async () => json(testCandidate()),
    post: async () => testResponse(),
  });
  await test.open();
  startTest();
  await screen.findByRole("link", { name: "Continue sign-in test" });
  fireEvent(window, new Event("pagehide"));
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
  expect(test.writes).toHaveLength(1);
});
it("refuses an expired Continue click and drops its original URL", async () => {
  const test = await setup({
    get: async () => json(testCandidate()),
    post: async () => testResponse(),
  });
  await test.open();
  startTest();
  const link = await screen.findByRole("link", {
    name: "Continue sign-in test",
  });
  vi.spyOn(Date, "now").mockReturnValue(Date.now() + 6 * 60_000);
  const click = new MouseEvent("click", { bubbles: true, cancelable: true });
  fireEvent(link, click);
  expect(click.defaultPrevented).toBe(true);
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
  expect(test.writes).toHaveLength(1);
});
it("fences late test replies after permission refresh and clears all navigation state", async () => {
  let allowed = true;
  let release: (response: Response) => void = () => undefined;
  const test = await setup({
    session: () => session(allowed ? undefined : []),
    get: async () => json(testCandidate()),
    post: () =>
      new Promise((resolve) => {
        release = resolve;
      }),
  });
  await test.open();
  startTest();
  await waitFor(() => expect(test.writes).toHaveLength(1));
  allowed = false;
  await test.refresh();
  await act(async () => {
    release(testResponse());
  });
  expect(screen.getByText(/settings are unavailable/)).toBeInTheDocument();
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(true);
});
it("preserves uncertainty but invalidates the original retry window on browser lifecycle changes", async () => {
  const test = await setup({
    get: async () => json(testCandidate()),
    post: async () => testResponse({}, 503),
  });
  await test.open();
  startTest();
  await screen.findByText(/test request could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original test request" }),
  ).toBeEnabled();
  fireEvent(window, new Event("pageshow"));
  expect(
    screen.getByRole("button", { name: "Retry original test request" }),
  ).toBeDisabled();
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(true);
  expect(test.writes).toHaveLength(1);
});
it("clears test controls and marker on explicit logout", async () => {
  const test = await setup({
    get: async () => json(testCandidate()),
    post: async () => testResponse({}, 503),
  });
  await test.open();
  startTest();
  await screen.findByText(/test request could not be confirmed/);
  fireEvent.click(screen.getByRole("button", { name: "Log out test session" }));
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "Start sign-in test" }),
    ).not.toBeInTheDocument(),
  );
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(false);
});
it("rechecks credential expiry at the explicit Start click before sending", async () => {
  const test = await setup({
    get: async () => json(testCandidate()),
    post: async () => testResponse(),
  });
  await test.open();
  expect(
    screen.getByRole("button", { name: "Start sign-in test" }),
  ).toBeEnabled();
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2100-01-01T00:00:00Z"));
  startTest();
  await act(async () => undefined);
  expect(test.writes).toEqual([]);
});
it("does not forget a wall-clock rollback while fresh test detail is pending", async () => {
  const wall = Date.now();
  let reads = 0;
  let release: (response: Response) => void = () => undefined;
  const test = await setup({
    get: async () =>
      ++reads === 1
        ? json(testCandidate())
        : new Promise((resolve) => {
            release = resolve;
          }),
    post: async () =>
      testResponse(startReceipt(new Date(wall + 5 * 60_000).toISOString())),
  });
  await test.open();
  startTest();
  await waitFor(() => expect(reads).toBe(2));
  vi.spyOn(Date, "now").mockReturnValue(wall - 60_000);
  await act(async () => {
    release(json(testCandidate()));
  });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Start sign-in test" }),
    ).toBeEnabled(),
  );
  expect(test.client.hasUnconfirmedCreate("federation-test")).toBe(false);
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
});

it.each(["permission", "tenant", "inactive"])(
  "sends no provider requests for mismatched %s access",
  async (kind) => {
    const test = await setup({
      tenant: kind === "tenant" ? "another" : undefined,
      session: () => ({
        ...session(kind === "permission" ? [] : undefined),
        access_state: kind === "inactive" ? "suspended" : "active",
      }),
    });
    expect(
      await screen.findByText(/settings are unavailable/),
    ).toBeInTheDocument();
    expect(test.reads).toEqual([]);
    expect(test.writes).toEqual([]);
  },
);
it("lists and edits existing drafts without a project, preserving approved profile and identity", async () => {
  const test = await setup({
    post: async (write) =>
      json(
        record({ display_name: String(write.body.display_name), revision: 3 }),
      ),
  });
  await test.open();
  fireEvent.change(screen.getByLabelText("Display name"), {
    target: { value: "Renamed provider" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText(/Draft saved/);
  expect(test.writes[0]?.body).toEqual({
    display_name: "Renamed provider",
    client_id: "existing-client",
    expected_revision: 2,
    provider_profile_id: "approved-profile",
  });
  expect(new Headers(test.writes[0]?.init.headers).get("X-CSRF-Token")).toBe(
    "fixture-csrf",
  );
  expect(
    new Headers(test.writes[0]?.init.headers).get("X-AEP-Contract-Identity"),
  ).toMatch(/^[a-f0-9]{64}$/);
  expect(test.writes[0]?.init.redirect).toBe("error");
  expect(
    screen.queryByRole("button", { name: /Create|Test provider/ }),
  ).toBeNull();
});
it("locks the client identity after its first activation", async () => {
  const value = record({
    first_activated_at: "2026-01-01T00:00:00Z",
    active_revision: 1,
    state: "active",
  });
  const test = await setup({
    get: async () => json(value),
    post: async () => json({ ...value, revision: 3 }),
  });
  await test.open();
  expect(screen.getByLabelText("Client ID")).toHaveAttribute("readonly");
  fireEvent.change(screen.getByLabelText("Client ID"), {
    target: { value: "tampered-client" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText(/Draft saved/);
  expect(test.writes[0]?.body.client_id).toBe("existing-client");
});
it.each(["tenant", "provider"])(
  "rejects a foreign %s detail before displaying protected fields",
  async (kind) => {
    const test = await setup({
      get: async () =>
        json(
          record(
            kind === "tenant"
              ? { tenant_id: "other" }
              : { identity_provider_id: "other" },
          ),
        ),
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Example sign-in" }),
    );
    await screen.findByText(/provider could not be refreshed/);
    expect(screen.queryByLabelText("Client ID")).toBeNull();
    expect(test.writes).toEqual([]);
  },
);
it("rejects a foreign tenant list", async () => {
  const test = await setup({ records: [record({ tenant_id: "other" })] });
  await screen.findByText(/Identity providers are unavailable/);
  expect(screen.queryByRole("button", { name: "Example sign-in" })).toBeNull();
  expect(test.writes).toEqual([]);
});
it("loads bounded pages and rejects a repeated cursor", async () => {
  const test = await setup({
    page: async (url) =>
      json({
        items: [record()],
        next_cursor: url.searchParams.has("cursor")
          ? "same-cursor"
          : "same-cursor",
      }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Next providers" }),
  );
  await screen.findByText(/provider list could not be refreshed/);
  expect(test.reads).toEqual([
    `${base}?limit=50`,
    `${base}?limit=50&cursor=same-cursor`,
  ]);
});
it("clears the input before dispatch, sends once and never caches the secret", async () => {
  let deliver: (response: Response) => void = () => undefined;
  const pending = new Promise<Response>((resolve) => {
    deliver = resolve;
  });
  const test = await setup({ post: () => pending });
  await test.open();
  enterSecret();
  submit();
  expect(
    screen.getByLabelText("Client secret", { selector: "input" }),
  ).toHaveValue("");
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeDisabled();
  expect(test.writes).toHaveLength(1);
  expect(test.writes[0]?.body).toMatchObject({
    method: "client_secret",
    expected_revision: 2,
    client_secret: "synthetic-one-shot-secret",
  });
  expect(
    JSON.stringify(
      test.queries
        .getQueryCache()
        .getAll()
        .map((query) => query.state.data),
    ),
  ).not.toContain("synthetic-one-shot-secret");
  await act(async () => {
    deliver(json(metadata("staged", 3)));
  });
  await screen.findByText(/Client secret saved/);
  expect(test.client.federationUpload("provider-one")).toBeNull();
});
it("discovers a lost submission and reconciles its old generation against the current revision", async () => {
  let current = record(),
    location: string | undefined;
  const test = await setup({
    get: async () => json(current, 200, location),
    operation: async () =>
      json(metadata("uncertain", 4), 200, `${detail}/credentials/4/reconcile`),
    post: async (write) => {
      if (write.path.endsWith("/credentials")) throw new Error("Lost response");
      expect(write.path).toBe(`${detail}/credentials/4/reconcile`);
      expect(write.body).toEqual({ expected_revision: 9 });
      location = undefined;
      current = record({ revision: 9, credential: metadata() });
      return json(metadata("absent", 4));
    },
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  current = record({ revision: 9 });
  location = `${detail}/credentials/4/reconcile`;
  fireEvent.click(screen.getByRole("button", { name: "Refresh provider" }));
  await screen.findByLabelText("Display name");
  expect(
    screen.queryByRole("button", { name: "Check submission status" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Find submission" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Check submission status" }),
  );
  await screen.findByText(/did not save a usable credential/);
  expect(test.writes).toHaveLength(2);
  expect(test.writes[1]?.body).not.toHaveProperty("client_secret");
  expect(test.client.federationUpload("provider-one")).toBeNull();
});
it("keeps uncertainty across navigation and absent refreshes without resending", async () => {
  const test = await setup({
    post: async () => {
      throw new Error("Lost response");
    },
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  fireEvent.click(screen.getByRole("link", { name: "Leave settings" }));
  await screen.findByText("Other page");
  fireEvent.click(screen.getByRole("link", { name: "Return to settings" }));
  await test.open();
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeDisabled();
  expect(
    screen.getByLabelText("Client secret", { selector: "input" }),
  ).toHaveValue("");
  fireEvent.click(screen.getByRole("button", { name: "Refresh provider" }));
  await screen.findByLabelText("Display name");
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeDisabled();
  expect(test.writes).toHaveLength(1);
});
it("accepts a valid conflict hint only after refreshing current detail", async () => {
  const test = await setup({
    post: async (write) =>
      write.path.endsWith("/credentials")
        ? json({}, 409, `${detail}/credentials/8/reconcile`)
        : json(metadata("absent", 8)),
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Check submission status" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Refresh provider" }));
  await screen.findByLabelText("Display name");
  fireEvent.click(
    screen.getByRole("button", { name: "Check submission status" }),
  );
  await screen.findByText(/did not save a usable credential/);
  expect(test.writes).toHaveLength(2);
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeEnabled();
});
it("ignores a foreign conflict hint and does not turn absent metadata into permission to resubmit", async () => {
  const test = await setup({
    post: async () =>
      json(
        {},
        409,
        `${detail.replace("tenant-one", "other")}/credentials/8/reconcile`,
      ),
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  fireEvent.click(screen.getByRole("button", { name: "Refresh provider" }));
  await screen.findByLabelText("Display name");
  expect(
    screen.queryByRole("button", { name: "Check submission status" }),
  ).toBeNull();
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeDisabled();
  expect(test.writes).toHaveLength(1);
});
it("clears forms on permission refresh while preserving safe uncertainty when access returns", async () => {
  let permissions: SessionView["governance_permissions"] = [
    "tenant.federation.manage",
  ];
  const test = await setup({
    session: () => session(permissions),
    post: async () => {
      throw new Error("Lost response");
    },
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  permissions = [];
  await test.refresh();
  expect(screen.queryByLabelText("Client ID")).toBeNull();
  expect(screen.queryByText(/submission needs confirmation/)).toBeNull();
  permissions = ["tenant.federation.manage"];
  await test.refresh();
  await test.open();
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeDisabled();
  expect(test.writes).toHaveLength(1);
});
it("discards a late detail after logout and removes protected state", async () => {
  let deliver: (response: Response) => void = () => undefined;
  const test = await setup({
    get: () =>
      new Promise((resolve) => {
        deliver = resolve;
      }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Example sign-in" }),
  );
  await waitFor(() => expect(test.reads).toContain(detail));
  fireEvent.click(screen.getByRole("button", { name: "Log out test session" }));
  await act(async () => {
    deliver(json(record()));
  });
  expect(screen.queryByLabelText("Client ID")).toBeNull();
  expect(test.queries.getQueryCache().getAll()).toHaveLength(0);
});
it("refuses an older provider revision after saving a newer draft", async () => {
  const test = await setup({ post: async () => json(record({ revision: 5 })) });
  await test.open();
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText(/Draft saved/);
  fireEvent.click(screen.getByRole("button", { name: "Refresh provider" }));
  await screen.findByText(/provider could not be refreshed/);
  expect(screen.queryByLabelText("Client ID")).toBeNull();
});

it("keeps an old generation reconciliation separate from the current candidate credential", async () => {
  let reconciled = false;
  const test = await setup({
    get: async () =>
      json(
        record({ revision: 9, credential: metadata() }),
        200,
        reconciled ? undefined : `${detail}/credentials/4/reconcile`,
      ),
    post: async (write) => {
      expect(write.path).toBe(`${detail}/credentials/4/reconcile`);
      expect(write.body).toEqual({ expected_revision: 9 });
      reconciled = true;
      return json(metadata("absent", 4));
    },
  });
  await test.open();
  fireEvent.click(
    screen.getByRole("button", { name: "Check submission status" }),
  );
  await screen.findByText(/did not save a usable credential/);
  expect(screen.getByText("Not available")).toBeInTheDocument();
  expect(screen.queryByText(/2099-01-01T00:00:00Z/)).toBeNull();
});

it("recovers a lost successful response by its exact original key without replaying the secret", async () => {
  let saved = false;
  let originalKey: string | null = null;
  const test = await setup({
    get: async () =>
      json(record({ credential: saved ? metadata("staged", 3) : metadata() })),
    post: async (write) => {
      originalKey = new Headers(write.init.headers).get("Idempotency-Key");
      saved = true;
      throw new Error("Lost successful response");
    },
    operation: async (url, init) => {
      expect(init?.body).toBeUndefined();
      expect(init?.method).toBeUndefined();
      expect(init?.cache).toBe("no-store");
      expect(url.pathname).toBe(
        `${detail}/credentials/operations/${originalKey}`,
      );
      return json(
        metadata("staged", 3),
        200,
        `${detail}/credentials/3/reconcile`,
      );
    },
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  fireEvent.click(screen.getByRole("link", { name: "Leave settings" }));
  fireEvent.click(screen.getByRole("link", { name: "Return to settings" }));
  await test.open();
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Find submission" }));
  await screen.findByText(/Your client secret submission was saved/);
  expect(test.writes).toHaveLength(1);
  expect(test.client.federationUpload("provider-one")).toBeNull();
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeEnabled();
  expect(
    screen.getByLabelText("Client secret", { selector: "input" }),
  ).toHaveValue("");
});

it("does not bind a competing administrator hint to a lost original upload", async () => {
  let found = false,
    competing = false;
  const test = await setup({
    get: async () =>
      json(
        record(),
        200,
        competing ? `${detail}/credentials/7/reconcile` : undefined,
      ),
    post: async () => {
      competing = true;
      throw new Error("Lost response before original admission");
    },
    operation: async () =>
      found
        ? json(
            metadata("uncertain", 8),
            200,
            `${detail}/credentials/8/reconcile`,
          )
        : json({}, 404),
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  fireEvent.click(screen.getByRole("button", { name: "Refresh provider" }));
  await screen.findByLabelText("Display name");
  expect(test.client.federationUpload("provider-one")?.generation).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Check submission status" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Find submission" }));
  await screen.findByText(/original submission could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Submit client secret" }),
  ).toBeDisabled();
  expect(test.client.federationUpload("provider-one")?.generation).toBeNull();
  found = true;
  fireEvent.click(screen.getByRole("button", { name: "Find submission" }));
  await screen.findByText(/was found but is still unconfirmed/);
  expect(test.client.federationUpload("provider-one")?.generation).toBe(8);
  expect(test.writes).toHaveLength(1);
  expect(
    test.reads.filter((path) => path.includes("/credentials/operations/")),
  ).toHaveLength(2);
});

it.each(["foreign", "mismatch", "missing"])(
  "keeps uncertainty for a %s original-operation Location",
  async (kind) => {
    const location =
      kind === "missing"
        ? undefined
        : kind === "foreign"
          ? `${detail.replace("tenant-one", "other")}/credentials/3/reconcile`
          : `${detail}/credentials/4/reconcile`;
    const test = await setup({
      post: async () => {
        throw new Error("Lost response");
      },
      operation: async () => json(metadata("staged", 3), 200, location),
    });
    await test.open();
    enterSecret();
    submit();
    await screen.findByText(/submission could not be confirmed/);
    fireEvent.click(screen.getByRole("button", { name: "Find submission" }));
    await screen.findByText(/original submission could not be confirmed/);
    expect(test.client.federationUpload("provider-one")?.generation).toBeNull();
    expect(
      screen.getByRole("button", { name: "Submit client secret" }),
    ).toBeDisabled();
    expect(test.writes).toHaveLength(1);
  },
);

it("does not start a stale follow-up read when leaving during original-operation lookup", async () => {
  let deliver: (response: Response) => void = () => undefined;
  const test = await setup({
    post: async () => {
      throw new Error("Lost response");
    },
    operation: () =>
      new Promise((resolve) => {
        deliver = resolve;
      }),
  });
  await test.open();
  enterSecret();
  submit();
  await screen.findByText(/submission could not be confirmed/);
  fireEvent.click(screen.getByRole("button", { name: "Find submission" }));
  await waitFor(() =>
    expect(
      test.reads.some((path) => path.includes("/credentials/operations/")),
    ).toBe(true),
  );
  const details = test.reads.filter((path) => path === detail).length;
  fireEvent.click(screen.getByRole("link", { name: "Leave settings" }));
  await screen.findByText("Other page");
  await act(async () => {
    deliver(
      json(metadata("staged", 3), 200, `${detail}/credentials/3/reconcile`),
    );
  });
  expect(test.reads.filter((path) => path === detail)).toHaveLength(details);
  expect(test.client.federationUpload("provider-one")?.generation).toBeNull();
  expect(test.writes).toHaveLength(1);
});

const testedActivation = () =>
  record({
    state: "tested",
    active_revision: 2,
    test_receipt_id: "public-passed-receipt",
    first_activated_at: "2020-01-01T00:00:00Z",
    credential: metadata("staged", 4),
  });
const publishedActivation = () => ({
  ...testedActivation(),
  state: "active" as const,
  credential: metadata("verified", 4),
});
function activationResponse(
  value: unknown = publishedActivation(),
  status = 200,
) {
  return testResponse(value, status, detail);
}
async function activateSelected() {
  fireEvent.click(
    await screen.findByRole("button", { name: "Activate tested settings" }),
  );
}
it("activates the saved candidate despite unsaved fields and displays a fresh newer head separately", async () => {
  let gets = 0;
  const newer = record({
    revision: 3,
    active_revision: 2,
    display_name: "New saved draft",
    first_activated_at: "2020-01-01T00:00:00Z",
  });
  const t = await setup({
    records: [testedActivation()],
    get: async () => json(++gets < 3 ? testedActivation() : newer),
    post: async () => activationResponse(),
  });
  await t.open();
  fireEvent.change(screen.getByLabelText("Display name"), {
    target: { value: "Unsaved name" },
  });
  await activateSelected();
  await screen.findByText(
    "Activation confirmed. Current provider settings are shown separately below.",
  );
  expect(t.writes).toHaveLength(1);
  expect(t.writes[0]).toMatchObject({
    path: detail + "/activate",
    body: {
      expected_revision: 2,
      expected_active_revision: 2,
      test_receipt_id: "public-passed-receipt",
    },
  });
  expect(
    screen.getByRole("heading", { name: "New saved draft" }),
  ).toBeInTheDocument();
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(false);
  expect(t.handoffs).toEqual([]);
});
it("requires another explicit review when complete saved settings change before activation", async () => {
  let gets = 0;
  const t = await setup({
    records: [testedActivation()],
    get: async () =>
      json(
        ++gets === 1
          ? testedActivation()
          : { ...testedActivation(), credential: metadata("staged", 5) },
      ),
  });
  await t.open();
  await activateSelected();
  await screen.findByText(
    "Saved settings changed. Review the current candidate before explicitly activating it.",
  );
  expect(t.writes).toEqual([]);
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(false);
});
it.each(["no-receipt", "draft", "credential-unknown", "test-unknown"])(
  "does not dispatch activation for %s",
  async (cause) => {
    const candidate = testedActivation();
    if (cause === "no-receipt") candidate.test_receipt_id = null;
    if (cause === "draft") candidate.state = "draft";
    const t = await setup({
      records: [candidate],
      get: async () => json(candidate),
    });
    if (cause === "credential-unknown")
      act(() => {
        t.client.beginFederationUpload("provider-one", "unknown-secret-key");
      });
    if (cause === "test-unknown")
      act(() => {
        t.client.beginCreate("federation-test");
      });
    await t.open();
    expect(
      screen.getByRole("button", { name: "Activate tested settings" }),
    ).toBeDisabled();
    await activateSelected();
    expect(t.writes).toEqual([]);
  },
);
it("retries only the mounted original activation with the same key/body/path and blocks tenant writes", async () => {
  let calls = 0;
  const t = await setup({
    records: [testedActivation()],
    get: async () => json(testedActivation()),
    post: async () =>
      ++calls === 1 ? activationResponse({}, 503) : activationResponse(),
  });
  await t.open();
  await activateSelected();
  const retry = await screen.findByRole("button", {
    name: "Retry original activation request",
  });
  await waitFor(() => expect(retry).toBeEnabled());
  expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Start sign-in test" }),
  ).toBeDisabled();
  expect(screen.getByLabelText("Client secret")).toBeDisabled();
  fireEvent.click(retry);
  await screen.findByText(
    "Activation confirmed. Current provider settings are shown separately below.",
  );
  expect(t.writes).toHaveLength(2);
  expect(t.writes[1]!.path).toBe(t.writes[0]!.path);
  expect(t.writes[1]!.body).toEqual(t.writes[0]!.body);
  expect(t.writes[1]!.init.headers).toEqual(t.writes[0]!.init.headers);
});
it("a refresh/remount retains uncertainty but cannot reconstruct the original activation", async () => {
  const t = await setup({
    records: [testedActivation()],
    get: async () => json(testedActivation()),
    post: async () => {
      throw new Error("Lost response");
    },
  });
  await t.open();
  await activateSelected();
  await screen.findByText(
    /Activation could not be confirmed. New federation writes/,
  );
  fireEvent.click(screen.getByRole("link", { name: "Leave settings" }));
  fireEvent.click(screen.getByRole("link", { name: "Return to settings" }));
  await t.open();
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
  expect(
    screen.queryByRole("button", { name: "Retry original activation request" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  await t.refresh();
  await t.open();
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
  expect(t.writes).toHaveLength(1);
});
it.each([401, 403])(
  "hands off unconfirmed %s before synchronous editor teardown and retains its marker",
  async (status) => {
    const t = await setup({
      records: [testedActivation()],
      get: async () => json(testedActivation()),
      post: async () => json({}, status),
    });
    await t.open();
    await activateSelected();
    await waitFor(() =>
      expect(t.handoffs).toEqual([
        {
          tenant: "tenant-one",
          provider: "provider-one",
          outcome: "unconfirmed",
        },
      ]),
    );
    await t.refresh();
    expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
  },
);
it.each([401, 403])(
  "preserves a confirmed acknowledgement when fresh current GET returns %s",
  async (status) => {
    let gets = 0;
    const t = await setup({
      records: [testedActivation()],
      get: async () =>
        ++gets < 3 ? json(testedActivation()) : json({}, status),
      post: async () => activationResponse(),
    });
    await t.open();
    await activateSelected();
    await waitFor(() =>
      expect(t.handoffs).toEqual([
        {
          tenant: "tenant-one",
          provider: "provider-one",
          outcome: "confirmed",
        },
      ]),
    );
    await t.refresh();
    expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(false);
  },
);
it("self-activation resolves before handoff and makes no post-revocation status or logout request", async () => {
  let gets = 0;
  const t = await setup({
    session: () => ({ ...session(), identity_provider_id: "provider-one" }),
    records: [testedActivation()],
    get: async () => {
      ++gets;
      return json(testedActivation());
    },
    post: async () => activationResponse(),
  });
  await t.open();
  await activateSelected();
  await waitFor(() => expect(t.handoffs[0]?.outcome).toBe("confirmed"));
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(false);
  expect(gets).toBe(2);
  expect(t.writes).toHaveLength(1);
});
it("a malformed activation acknowledgement cannot settle the marker", async () => {
  const t = await setup({
    records: [testedActivation()],
    get: async () => json(testedActivation()),
    post: async () =>
      activationResponse({
        ...publishedActivation(),
        test_receipt_id: "different",
      }),
  });
  await t.open();
  await activateSelected();
  await screen.findByText(
    /Activation could not be confirmed. New federation writes/,
  );
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
  expect(t.handoffs).toEqual([]);
});

it("disablement retry never extends the original response window", async () => {
  const wall = Date.now();
  const wallClock = vi.spyOn(Date, "now").mockReturnValue(wall);
  const monoClock = vi.spyOn(performance, "now").mockReturnValue(1000);
  let calls = 0;
  const t = await setup({
    post: async () => {
      const response = testResponse({}, 503);
      response.headers.set("Date", new Date(wall).toUTCString());
      response.headers.set(
        "Idempotency-Key-Expires-At",
        new Date(wall + (++calls === 1 ? 10_000 : 100_000)).toISOString(),
      );
      return response;
    },
  });
  await t.open();
  reviewDisable();
  confirmDisable();
  const retry = await screen.findByRole("button", {
    name: "Retry original disablement",
  });
  await waitFor(() => expect(retry).toBeEnabled());
  wallClock.mockReturnValue(wall + 8000);
  monoClock.mockReturnValue(9000);
  fireEvent.click(retry);
  await waitFor(() => expect(t.writes).toHaveLength(2));
  await waitFor(() => expect(retry).toBeEnabled());
  wallClock.mockReturnValue(wall + 11000);
  monoClock.mockReturnValue(12000);
  fireEvent.click(retry);
  expect(t.writes).toHaveLength(2);
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
});
it("disablement removes an already-issued sign-in-test continuation", async () => {
  const t = await setup({
    get: async () => json(testCandidate()),
    post: async ({ path }) =>
      path.endsWith("/test") ? testResponse() : testResponse({}, 503),
  });
  await t.open();
  startTest();
  await screen.findByRole("link", { name: "Continue sign-in test" });
  reviewDisable();
  confirmDisable();
  await screen.findByText(/Disablement remains unconfirmed/);
  expect(
    screen.queryByRole("link", { name: "Continue sign-in test" }),
  ).not.toBeInTheDocument();
  expect(t.writes).toHaveLength(2);
});
it("activation retry never extends the original response window", async () => {
  const wall = Date.now();
  const wallClock = vi.spyOn(Date, "now").mockReturnValue(wall);
  const monoClock = vi.spyOn(performance, "now").mockReturnValue(1000);
  let calls = 0;
  const t = await setup({
    records: [testedActivation()],
    get: async () => json(testedActivation()),
    post: async () => {
      calls++;
      const response = activationResponse({}, 503);
      response.headers.set("Date", new Date(wall).toUTCString());
      response.headers.set(
        "Idempotency-Key-Expires-At",
        new Date(wall + (calls === 1 ? 10_000 : 100_000)).toISOString(),
      );
      return response;
    },
  });
  await t.open();
  await activateSelected();
  const retry = await screen.findByRole("button", {
    name: "Retry original activation request",
  });
  await waitFor(() => expect(retry).toBeEnabled());
  wallClock.mockReturnValue(wall + 8000);
  monoClock.mockReturnValue(9000);
  fireEvent.click(retry);
  await waitFor(() => expect(t.writes).toHaveLength(2));
  await waitFor(() => expect(retry).toBeEnabled());
  wallClock.mockReturnValue(wall + 11000);
  monoClock.mockReturnValue(12000);
  fireEvent.click(retry);
  expect(t.writes).toHaveLength(2);
  expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
});
it.each(["pagehide", "pageshow", "visibilitychange"])(
  "activation retry is invalidated by %s without settling uncertainty",
  async (event) => {
    const t = await setup({
      records: [testedActivation()],
      get: async () => json(testedActivation()),
      post: async () => activationResponse({}, 503),
    });
    await t.open();
    await activateSelected();
    const retry = await screen.findByRole("button", {
      name: "Retry original activation request",
    });
    await waitFor(() => expect(retry).toBeEnabled());
    act(() =>
      (event === "visibilitychange" ? document : window).dispatchEvent(
        new Event(event),
      ),
    );
    expect(retry).toBeDisabled();
    expect(t.client.hasUnconfirmedCreate("federation-write")).toBe(true);
    fireEvent.click(retry);
    expect(t.writes).toHaveLength(1);
  },
);
it("activation uncertainty blocks credential reconciliation without blocking authorized reads", async () => {
  const t = await setup({ get: async () => json(record()) });
  act(() => {
    t.client.beginCreate("federation-write");
    const key = t.client.beginFederationUpload(
      "provider-one",
      "unknown-key-0001",
    );
    t.client.recordFederationGeneration("provider-one", key.operation, 1);
  });
  await t.open();
  expect(
    screen.getByRole("button", { name: "Check submission status" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Refresh provider" }),
  ).toBeEnabled();
  expect(t.writes).toEqual([]);
});
