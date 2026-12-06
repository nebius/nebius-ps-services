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
import { IntegrationIdentityIntents } from "./IntegrationIdentityIntents";
import { createSessionClient } from "./lib/session";
import { integrationIdentityDigest } from "./lib/integration-identities";
import type {
  IntegrationIdentity,
  IntegrationIdentityRequest,
} from "./lib/integration-identities";
import { modelSession } from "./test/model-configuration-fixtures";
import type { SessionView } from "./lib/contracts";

type Permissions = NonNullable<
  SessionView["project_permissions"]
>["permissions"];
const full: Permissions = [
  "project.integrations.read",
  "project.integrations.manage",
  "project.credentials.manage",
];
const base =
  "/v1/tenants/tenant-one/agent-administration/integration-identities";
const expiry = "2099-01-01T00:00:00Z";
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
function body(): IntegrationIdentityRequest {
  return {
    application_project_id: "project-one",
    environment_id: "environment-one",
    service: "search",
    display_name: "Declared account",
    principal_kind: "provider_account",
    owner_ref: "owner-reference",
    entra_identity_ref: null,
    provider_subject: "provider-subject",
    provider_tenant: "provider-realm",
    approved_resources: ["resource-reference"],
    approved_permissions: ["permission-reference"],
    approval_evidence_ref: "review-reference",
    review_due_at: "2027-02-28T10:20:30Z",
  };
}
function record(request = body()): IntegrationIdentity {
  return {
    ...request,
    identity_id: "identity-one",
    tenant_id: "tenant-one",
    owner_scope: "project",
    generation: 1,
    verification_state: "unverified",
    intent_digest: integrationIdentityDigest(request),
  };
}
function json(value: unknown, status = 200, expires?: string) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
    },
  });
}
type Write = {
  path: string;
  body: IntegrationIdentityRequest;
  key: string | null;
  headers: Headers;
};
async function setup(
  options: {
    permissions?: Permissions;
    displayedProject?: string;
    page?: (url: URL) => Promise<Response>;
    get?: () => Promise<Response>;
    mutate?: (write: Write, call: number) => Promise<Response>;
  } = {},
) {
  let session = modelSession(options.permissions ?? full, "project-one");
  const writes: Write[] = [],
    calls: string[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return json(session);
    if (url.pathname === "/auth/logout")
      return new Response(null, { status: 204 });
    calls.push(url.pathname + url.search);
    if (!url.pathname.startsWith(base))
      throw new Error("Unexpected fixture route");
    if (init?.method === "POST") {
      const headers = new Headers(init.headers);
      const write = {
        path: url.pathname,
        body: JSON.parse(String(init.body)) as IntegrationIdentityRequest,
        key: headers.get("Idempotency-Key"),
        headers,
      };
      writes.push(write);
      return options.mutate
        ? options.mutate(write, writes.length)
        : json(record(write.body), 201, expiry);
    }
    if (url.pathname !== base)
      return options.get ? options.get() : json(record());
    return options.page
      ? options.page(url)
      : json({
          items:
            url.searchParams.get("environment_id") === "environment-one"
              ? [record()]
              : [],
          next_cursor: null,
          snapshot_id: "snapshot-one",
        });
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap("project-one");
  const refreshAccess = vi.fn(async () => undefined);
  const ui = (
    view = session,
    project = options.displayedProject ??
      view.project_permissions!.application_project_id,
  ) => (
    <IntegrationIdentityIntents
      client={client}
      session={view}
      projectId={project}
      refreshAccess={refreshAccess}
    />
  );
  const rendered = render(ui());
  return {
    ...rendered,
    client,
    calls,
    writes,
    ui,
    refreshAccess,
    async refresh(permissions = full, project = "project-one") {
      session = modelSession(permissions, project);
      const current = await client.bootstrap(project);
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
async function selectEnvironment(environment = "environment-one") {
  fireEvent.change(screen.getByLabelText("Identity environment"), {
    target: { value: environment },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Use identity environment" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Use identity environment" }),
    ).toBeEnabled(),
  );
}
function fill() {
  for (const [label, value] of Object.entries({
    "Identity display name": "Declared account",
    Service: "search",
    "Owner reference": "owner-reference",
    "Provider subject": "provider-subject",
    "Provider ownership realm": "provider-realm",
    "Approval evidence reference": "review-reference",
    "Review due at (RFC 3339)": "2027-02-28T10:20:30Z",
    "Principal kind": "provider_account",
  }))
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  for (const [label, value] of [
    ["Approved resource references", "resource-reference"],
    ["Approved permission references", "permission-reference"],
  ]) {
    fireEvent.click(
      screen.getByRole("button", { name: `Add ${label.toLowerCase()}` }),
    );
    fireEvent.change(screen.getByLabelText(`${label} 1`), {
      target: { value },
    });
  }
}
function reviewAndSave() {
  fireEvent.click(
    screen.getByRole("button", { name: "Review identity intent" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Save identity intent" }));
}
it.each(
  (
    [
      [],
      ["project.integrations.manage"],
      ["project.credentials.manage"],
      ["project.view"],
    ] satisfies Permissions[]
  ).map((permissions) => ({ permissions })),
)(
  "makes no content requests without read or complete creation rights %j",
  async ({ permissions }) => {
    const app = await setup({ permissions });
    expect(
      screen.queryByRole("region", { name: "Integration identity intents" }),
    ).not.toBeInTheDocument();
    expect(app.calls).toEqual([]);
  },
);
it("rejects a displayed project different from the current permission scope", async () => {
  const app = await setup({ displayedProject: "other-project" });
  expect(app.calls).toEqual([]);
  expect(
    screen.queryByLabelText("Identity environment"),
  ).not.toBeInTheDocument();
});
it("reads independently without either management permission and requires explicit environment", async () => {
  const app = await setup({ permissions: ["project.integrations.read"] });
  expect(app.calls).toEqual([]);
  await selectEnvironment();
  expect(app.calls[0]).toBe(
    `${base}?application_project_id=project-one&environment_id=environment-one&limit=50`,
  );
  expect(
    screen.queryByRole("button", { name: "Review identity intent" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Declared account · identity-one" }),
  );
  expect(
    await screen.findByRole("article", { name: "Identity intent details" }),
  ).toHaveTextContent("recorded state: unverified");
  expect(app.writes).toEqual([]);
});
it.each(
  (
    [
      ["project.integrations.read", "project.integrations.manage"],
      ["project.integrations.read", "project.credentials.manage"],
    ] satisfies Permissions[]
  ).map((permissions) => ({ permissions })),
)(
  "never exposes creation when either management permission is absent %j",
  async ({ permissions }) => {
    await setup({ permissions });
    await selectEnvironment();
    expect(
      screen.queryByRole("button", { name: "Review identity intent" }),
    ).not.toBeInTheDocument();
  },
);
it("creates with both management permissions without borrowing read authority or requiring Location", async () => {
  const app = await setup({
    permissions: ["project.integrations.manage", "project.credentials.manage"],
  });
  await selectEnvironment();
  expect(app.calls).toEqual([]);
  fill();
  reviewAndSave();
  expect(
    await screen.findByRole("article", { name: "Saved identity receipt" }),
  ).toHaveTextContent("generation 1 · recorded state: unverified");
  expect(app.writes).toHaveLength(1);
  expect(app.writes[0].body).toEqual(body());
  expect(app.writes[0].headers.get("X-CSRF-Token")).toBeTruthy();
  expect(app.writes[0].headers.get("X-AEP-Contract-Identity")).toMatch(
    /^[a-f0-9]{64}$/,
  );
  expect(app.writes[0].key).toMatch(/^[A-Za-z0-9_-]{16,128}$/);
  expect(app.calls).toEqual([base]);
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});
it("validates conditional Entra references and never silently retains one for a provider account", async () => {
  const app = await setup();
  await selectEnvironment();
  fill();
  fireEvent.change(screen.getByLabelText("Principal kind"), {
    target: { value: "entra_application" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review identity intent" }),
  );
  expect(
    screen.queryByRole("button", { name: "Save identity intent" }),
  ).not.toBeInTheDocument();
  fireEvent.change(
    screen.getByLabelText("Entra identity reference (required)"),
    { target: { value: "entra-reference" } },
  );
  fireEvent.change(screen.getByLabelText("Principal kind"), {
    target: { value: "provider_account" },
  });
  reviewAndSave();
  await screen.findByRole("article", { name: "Saved identity receipt" });
  expect(app.writes[0].body.entra_identity_ref).toBeNull();
});
it("keeps invalid calendar input editable without admission", async () => {
  const app = await setup();
  await selectEnvironment();
  fill();
  fireEvent.change(screen.getByLabelText("Review due at (RFC 3339)"), {
    target: { value: "2027-02-29T10:20:30Z" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review identity intent" }),
  );
  expect(app.writes).toEqual([]);
  expect(screen.getByLabelText("Review due at (RFC 3339)")).toHaveValue(
    "2027-02-29T10:20:30Z",
  );
});
it.each([
  "foreign-project",
  "foreign-environment",
  "tenant-owner",
  "digest",
  "verified",
  "generation",
  "changed-intent",
  "extra-field",
])(
  "keeps malformed or mismatched successful %s responses uncertain",
  async (kind) => {
    const app = await setup({
      mutate: async (write) => {
        const value = record(write.body);
        if (kind === "foreign-project") value.application_project_id = "other";
        if (kind === "foreign-environment") value.environment_id = "other";
        if (kind === "tenant-owner") {
          value.owner_scope = "tenant";
          value.application_project_id = null;
        }
        if (kind === "digest") value.intent_digest = "0".repeat(64);
        if (kind === "verified") value.verification_state = "verified";
        if (kind === "generation") value.generation = 2;
        if (kind === "changed-intent")
          return json(
            record({ ...write.body, approved_permissions: [] }),
            201,
            expiry,
          );
        return json(
          kind === "extra-field" ? { ...value, secret: "forged" } : value,
          201,
          expiry,
        );
      },
    });
    await selectEnvironment();
    fill();
    reviewAndSave();
    await screen.findByText(/Creation could not be confirmed/);
    expect(app.client.hasUnconfirmedCreate("integration-identity")).toBe(true);
    expect(
      screen.queryByRole("article", { name: "Saved identity receipt" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Save identity intent" }),
    ).toBeDisabled();
  },
);
it("retries one exact body and key while a server-backed window remains open", async () => {
  const app = await setup({
    mutate: async (write, count) =>
      count === 1
        ? json({ invalid: true }, 201, expiry)
        : json(record(write.body), 201, expiry),
  });
  await selectEnvironment();
  fill();
  reviewAndSave();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry identity creation" }),
  );
  await screen.findByRole("article", { name: "Saved identity receipt" });
  expect(app.writes).toHaveLength(2);
  expect(app.writes[1].key).toBe(app.writes[0].key);
  expect(app.writes[1].body).toEqual(app.writes[0].body);
  expect(app.client.hasUnconfirmedCreate("integration-identity")).toBe(false);
});
it.each(["missing", "expired", "malformed"])(
  "offers no retry with a %s server window",
  async (kind) => {
    const app = await setup({
      mutate: async () =>
        json(
          {},
          503,
          kind === "missing"
            ? undefined
            : kind === "expired"
              ? "2000-01-01T00:00:00Z"
              : "not-a-date",
        ),
    });
    await selectEnvironment();
    fill();
    reviewAndSave();
    await screen.findByText(/Creation could not be confirmed/);
    expect(
      screen.queryByRole("button", { name: "Retry identity creation" }),
    ).not.toBeInTheDocument();
    expect(app.writes).toHaveLength(1);
  },
);
it.each(["pagehide", "pageshow", "visibilitychange"])(
  "invalidates retry after %s",
  async (event) => {
    const app = await setup({ mutate: async () => json({}, 503, expiry) });
    await selectEnvironment();
    fill();
    reviewAndSave();
    await screen.findByRole("button", { name: "Retry identity creation" });
    fireEvent(
      event === "visibilitychange" ? document : window,
      new Event(event),
    );
    expect(
      screen.queryByRole("button", { name: "Retry identity creation" }),
    ).not.toBeInTheDocument();
    expect(app.client.hasUnconfirmedCreate("integration-identity")).toBe(true);
  },
);
it("does not post when the retry window expires before the click", async () => {
  const app = await setup({ mutate: async () => json({}, 503, expiry) });
  await selectEnvironment();
  fill();
  reviewAndSave();
  const retry = await screen.findByRole("button", {
    name: "Retry identity creation",
  });
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2100-01-01T00:00:00Z"));
  fireEvent.click(retry);
  expect(app.writes).toHaveLength(1);
  expect(
    screen.queryByRole("button", { name: "Retry identity creation" }),
  ).not.toBeInTheDocument();
  expect(screen.getByText(/The retry window has closed/)).toBeVisible();
});
it("treats a noncontract success status as unconfirmed", async () => {
  const app = await setup({
    mutate: async (write) => json(record(write.body), 200, expiry),
  });
  await selectEnvironment();
  fill();
  reviewAndSave();
  await screen.findByText(/Creation could not be confirmed/);
  expect(app.client.hasUnconfirmedCreate("integration-identity")).toBe(true);
});
it("keeps unknown creation blocked across remount, current access refresh and matching list reads", async () => {
  const app = await setup({ mutate: async () => json({}, 503, expiry) });
  await selectEnvironment();
  fill();
  reviewAndSave();
  await screen.findByText(/Creation could not be confirmed/);
  app.rerender(<></>);
  app.rerender(app.ui());
  expect(
    screen.getByText(/An earlier identity create remains unconfirmed/),
  ).toBeVisible();
  await selectEnvironment();
  fireEvent.click(
    screen.getByRole("button", { name: "Declared account · identity-one" }),
  );
  await screen.findByRole("article", { name: "Identity intent details" });
  expect(
    screen.getByRole("button", { name: "Review identity intent" }),
  ).toBeDisabled();
  await act(() => app.refresh());
  await selectEnvironment();
  expect(
    screen.getByRole("button", { name: "Review identity intent" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});
it.each([413, 422])(
  "allows corrected fields after a definitive initial %s rejection",
  async (status) => {
    const app = await setup({ mutate: async () => json({}, status) });
    await selectEnvironment();
    fill();
    reviewAndSave();
    await screen.findByText(/The intent was not saved/);
    expect(app.client.hasUnconfirmedCreate("integration-identity")).toBe(false);
    expect(
      screen.getByRole("button", { name: "Review identity intent" }),
    ).toBeEnabled();
  },
);
it.each([401, 403])(
  "clears protected contents on current access denial %s",
  async (status) => {
    const app = await setup({ mutate: async () => json({}, status) });
    await selectEnvironment();
    fill();
    reviewAndSave();
    await screen.findByText(/Your access or the service changed/);
    expect(
      screen.queryByLabelText("Identity display name"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("article", { name: "Identity intent details" }),
    ).not.toBeInTheDocument();
    expect(app.refreshAccess).not.toHaveBeenCalled();
  },
);
it("never clears unknown creation when a retry is later denied", async () => {
  const app = await setup({
    mutate: async (_write, count) =>
      json({}, count === 1 ? 503 : 403, count === 1 ? expiry : undefined),
  });
  await selectEnvironment();
  fill();
  reviewAndSave();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry identity creation" }),
  );
  await screen.findByText(/Your access or the service changed/);
  await act(() => app.refresh());
  await selectEnvironment();
  expect(
    screen.getByRole("button", { name: "Review identity intent" }),
  ).toBeDisabled();
});
it("binds environment pagination and clears detail when switching environment", async () => {
  const app = await setup({
    page: async (url) =>
      json({
        items:
          url.searchParams.get("environment_id") === "environment-one"
            ? [record()]
            : [],
        next_cursor:
          url.searchParams.has("cursor") ||
          url.searchParams.get("environment_id") !== "environment-one"
            ? null
            : "next-page",
        snapshot_id: "snapshot-one",
      }),
  });
  await selectEnvironment();
  fireEvent.click(
    screen.getByRole("button", { name: "Next identity intents" }),
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "Next identity intents" }),
    ).not.toBeInTheDocument(),
  );
  expect(app.calls[1]).toContain(
    "environment_id=environment-one&limit=50&cursor=next-page",
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Declared account · identity-one" }),
  );
  await screen.findByRole("article", { name: "Identity intent details" });
  await selectEnvironment("environment-two");
  expect(
    screen.queryByRole("article", { name: "Identity intent details" }),
  ).not.toBeInTheDocument();
  expect(app.calls.at(-1)).toBe(
    `${base}?application_project_id=project-one&environment_id=environment-two&limit=50`,
  );
});
it("rejects a foreign detail instead of rendering it", async () => {
  await setup({
    get: async () => json(record({ ...body(), environment_id: "other" })),
  });
  await selectEnvironment();
  fireEvent.click(
    screen.getByRole("button", { name: "Declared account · identity-one" }),
  );
  await screen.findByText(/Identity intents could not be loaded/);
  expect(
    screen.queryByRole("article", { name: "Identity intent details" }),
  ).not.toBeInTheDocument();
});
it("drops a late detail response after a project switch", async () => {
  let complete: (response: Response) => void = () => undefined;
  const app = await setup({
    get: () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  });
  await selectEnvironment();
  fireEvent.click(
    screen.getByRole("button", { name: "Declared account · identity-one" }),
  );
  await act(() => app.refresh(full, "project-two"));
  await act(async () => {
    complete(json(record()));
  });
  expect(
    screen.queryByRole("article", { name: "Identity intent details" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("provider-subject")).not.toBeInTheDocument();
});
it("logout clears protected fields and the creation registry", async () => {
  const app = await setup({ mutate: async () => json({}, 503) });
  await selectEnvironment();
  fill();
  reviewAndSave();
  await screen.findByText(/Creation could not be confirmed/);
  await act(() => app.client.logout());
  expect(
    screen.queryByLabelText("Identity display name"),
  ).not.toBeInTheDocument();
  await act(() => app.refresh());
  await selectEnvironment();
  expect(
    screen.getByRole("button", { name: "Review identity intent" }),
  ).toBeEnabled();
});
