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
import { ConnectionReservations } from "./ConnectionReservations";
import { createSessionClient } from "./lib/session";
import {
  connectionSubmission,
  emptyReservationFields,
} from "./lib/credential-connections";
import type {
  ConnectionCreate,
  Reservation,
} from "./lib/credential-connections";
import { modelSession } from "./test/model-configuration-fixtures";
import type { ModelPermissions } from "./test/model-configuration-fixtures";

const scope = {
  tenant: "tenant-one",
  project: "project-one",
  environment: "environment-one",
};
const base = "/v1/tenants/tenant-one/agent-administration/connections";
const identityBase =
  "/v1/tenants/tenant-one/agent-administration/integration-identities";
const expiry = "2099-01-01T00:00:00Z";
const permissions: ModelPermissions = [
  "project.view",
  "project.integrations.read",
  "project.integrations.manage",
  "project.credentials.manage",
];
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
const json = (value: unknown, status = 200, expires?: string) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
    },
  });
function body(): ConnectionCreate {
  return connectionSubmission(
    {
      ...emptyReservationFields(),
      target: "git",
      definition: "definition",
      integration: "integration",
      authentication: "authentication",
      destination: "destination",
    },
    scope,
  );
}
function record(value = body(), id = "reservation-one"): Reservation {
  return {
    ...value,
    connection_id: id,
    tenant_id: scope.tenant,
    owner_scope: "project",
    approved_configuration_digest: null,
    generation: 1,
    authorization_generation: 1,
    credential_generation: null,
    credential_ref: null,
    state: "reserved",
    granted_scopes: [],
    verified_subject: null,
    verified_provider_tenant: null,
    expires_at: null,
    last_verified_at: null,
    refresh_supported: false,
    upstream_revocation: "not_requested",
    blocking_codes: ["configuration_review_required"],
    workload_identity_binding_id: null,
  };
}
function identity(environment = scope.environment) {
  return {
    identity_id: "identity-one",
    tenant_id: scope.tenant,
    environment_id: environment,
    application_project_id: scope.project,
    owner_scope: "project",
    service: "service",
    display_name: "Identity intent",
    principal_kind: "provider_account",
    owner_ref: "owner",
    entra_identity_ref: null,
    provider_subject: "subject",
    provider_tenant: "realm",
    approved_resources: [],
    approved_permissions: [],
    approval_evidence_ref: "evidence",
    review_due_at: "2030-01-01T00:00:00Z",
    generation: 1,
    verification_state: "unverified",
    intent_digest: "a".repeat(64),
  };
}
type Write = {
  path: string;
  key: string | null;
  body: ConnectionCreate;
  headers: Headers;
};
type Options = {
  permissions?: ModelPermissions;
  project?: string;
  displayedProject?: string;
  suspended?: boolean;
  page?: (url: URL) => Promise<Response>;
  detail?: () => Promise<Response>;
  identities?: () => Promise<Response>;
  mutate?: (write: Write, count: number) => Promise<Response>;
};
async function setup(options: Options = {}) {
  let session = modelSession(
    options.permissions ?? permissions,
    options.project,
  );
  if (options.suspended) session.access_state = "suspended";
  const calls: string[] = [],
    writes: Write[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return json(session);
    calls.push(url.pathname + url.search);
    if (url.pathname === identityBase)
      return options.identities
        ? options.identities()
        : json({
            items: [identity()],
            next_cursor: null,
            snapshot_id: "identities",
          });
    if (url.pathname !== base && url.pathname !== `${base}/reservation-one`)
      throw new Error("Unexpected fixture route");
    if (init?.method === "POST") {
      const headers = new Headers(init.headers),
        write = {
          path: url.pathname,
          headers,
          key: headers.get("Idempotency-Key"),
          body: JSON.parse(String(init.body)) as ConnectionCreate,
        };
      writes.push(write);
      return options.mutate
        ? options.mutate(write, writes.length)
        : json(record(write.body, "reservation-created"), 201, expiry);
    }
    if (url.pathname !== base)
      return options.detail ? options.detail() : json(record());
    return options.page
      ? options.page(url)
      : json({
          items: [record()],
          next_cursor: null,
          snapshot_id: "reservations",
        });
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap(session.project_permissions!.application_project_id);
  const refreshAccess = vi.fn(async () => undefined);
  const ui = (
    project = options.displayedProject ??
      session.project_permissions!.application_project_id,
  ) => (
    <ConnectionReservations
      client={client}
      session={session}
      projectId={project}
      refreshAccess={refreshAccess}
    />
  );
  const view = render(ui());
  return {
    client,
    calls,
    writes,
    view,
    refreshAccess,
    refresh: async (
      nextPermissions = options.permissions ?? permissions,
      project = scope.project,
    ) => {
      session = modelSession(nextPermissions, project);
      await act(async () => {
        await client.bootstrap(project);
        view.rerender(ui(project));
      });
    },
  };
}
function enter(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}
async function environment(value = scope.environment) {
  enter("Reservation environment", value);
  fireEvent.click(screen.getByRole("button", { name: "Use environment" }));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh reservation access" }),
    ).toBeEnabled(),
  );
  const refresh = screen.queryByRole("button", {
    name: "Refresh reservations",
  });
  if (refresh) await waitFor(() => expect(refresh).toBeEnabled());
}
function draft(auth = "none") {
  fireEvent.click(screen.getByRole("button", { name: "New reservation" }));
  enter("Target kind", "git");
  enter("Target definition reference", "definition");
  enter("Integration profile reference", "integration");
  enter("Authentication profile reference", "authentication");
  enter("Destination binding reference", "destination");
  if (auth !== "none") {
    enter("Authentication mode", auth);
    enter("Identity reference", "identity-one");
  }
  fireEvent.click(screen.getByRole("button", { name: "Review reservation" }));
}
function confirm() {
  fireEvent.click(screen.getByRole("button", { name: "Confirm reservation" }));
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

it("requires explicit environment and independent read access", async () => {
  const state = await setup({
    permissions: ["project.view", "project.integrations.read"],
  });
  expect(state.calls).toEqual([]);
  await environment();
  const url = new URL(state.calls[0]!, "https://example.invalid");
  expect([...url.searchParams]).toEqual([
    ["application_project_id", scope.project],
    ["environment_id", scope.environment],
    ["limit", "50"],
  ]);
  expect(screen.queryByRole("button", { name: "New reservation" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /reservation-one —/ }));
  await screen.findByRole("region", { name: "Current reservation detail" });
  expect(state.writes).toHaveLength(0);
});
it.each(["no permissions", "wrong project", "suspended"])(
  "does not mount for %s",
  async (reason) => {
    const state = await setup(
      reason === "no permissions"
        ? { permissions: ["project.view"] }
        : reason === "wrong project"
          ? { displayedProject: "other" }
          : { suspended: true },
    );
    expect(
      screen.queryByRole("region", { name: "Connection reservations" }),
    ).toBeNull();
    expect(state.calls).toEqual([]);
  },
);
it("anonymous create needs no read or credential management", async () => {
  const state = await setup({
    permissions: ["project.view", "project.integrations.manage"],
  });
  await environment();
  expect(state.calls).toEqual([]);
  draft();
  confirm();
  await screen.findByRole("region", { name: "Original reservation receipt" });
  expect(state.writes).toHaveLength(1);
  expect(state.writes[0]!.body).toEqual(body());
  expect(state.calls).toEqual([base]);
  expect(state.writes[0]!.key).toMatch(/^[A-Za-z0-9_-]{16,128}$/);
  expect(state.writes[0]!.headers.get("X-CSRF-Token")).toBe("fixture-csrf");
  expect(state.client.hasUnconfirmedCreate("connection-reservation")).toBe(
    false,
  );
});
it("authenticated create without read sends only exact explicit reference", async () => {
  const state = await setup({
    permissions: ["project.integrations.manage", "project.credentials.manage"],
  });
  await environment();
  draft("service_api_key");
  expect(
    screen.queryByRole("button", {
      name: "Read identities in this environment",
    }),
  ).toBeNull();
  confirm();
  await screen.findByRole("region", { name: "Original reservation receipt" });
  expect(state.calls).toEqual([base]);
  expect(state.writes[0]!.body.identity_id).toBe("identity-one");
});
it("credential-management alone cannot create and anonymous-only author cannot select authenticated mode", async () => {
  const state = await setup({ permissions: ["project.integrations.manage"] });
  await environment();
  fireEvent.click(screen.getByRole("button", { name: "New reservation" }));
  expect(
    screen.getByRole("option", { name: "service_api_key" }),
  ).toBeDisabled();
  expect(screen.queryByRole("option", { name: "model_provider" })).toBeNull();
  await state.refresh(["project.credentials.manage"]);
  expect(
    screen.queryByRole("region", { name: "Connection reservations" }),
  ).toBeNull();
  expect(state.writes).toHaveLength(0);
});
it("selects unverified identity from the exact environment without treating it as verified", async () => {
  const state = await setup();
  await environment();
  draft("service_api_key");
  fireEvent.click(
    screen.getByRole("button", { name: "Read identities in this environment" }),
  );
  fireEvent.click(
    await screen.findByRole("button", {
      name: /Identity intent \(identity-one\) — unverified/,
    }),
  );
  expect(screen.getByLabelText("Identity reference")).toHaveValue(
    "identity-one",
  );
  expect(
    state.calls.some(
      (path) =>
        path.startsWith(identityBase) &&
        path.includes("environment_id=environment-one"),
    ),
  ).toBe(true);
  expect(state.writes).toHaveLength(0);
});
it("foreign identity page is refused and never presented as a candidate", async () => {
  await setup({
    identities: async () =>
      json({
        items: [identity("another-environment")],
        next_cursor: null,
        snapshot_id: "identities",
      }),
  });
  await environment();
  draft("service_api_key");
  fireEvent.click(
    screen.getByRole("button", { name: "Read identities in this environment" }),
  );
  await screen.findByText("Current scoped metadata could not be read.");
  expect(screen.queryByRole("button", { name: /Identity intent/ })).toBeNull();
});
it("double confirmation sends once and requires a matching201 receipt", async () => {
  let finish!: (value: Response) => void;
  const state = await setup({
    mutate: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await environment();
  draft();
  confirm();
  confirm();
  expect(state.writes).toHaveLength(1);
  await act(async () =>
    finish(
      json(record(state.writes[0]!.body, "reservation-created"), 201, expiry),
    ),
  );
  await screen.findByRole("region", { name: "Original reservation receipt" });
});
it.each([200, 202])(
  "matching%s remains uncertain until exact original retry201",
  async (status) => {
    const state = await setup({
      mutate: async (write, count) =>
        json(
          record(write.body, "reservation-created"),
          count === 1 ? status : 201,
          expiry,
        ),
    });
    await environment();
    draft();
    confirm();
    await screen.findByText(/Reservation outcome unconfirmed/);
    expect(
      screen.getByRole("button", { name: "New reservation" }),
    ).toBeDisabled();
    expect(
      screen.queryByRole("region", { name: "Original reservation receipt" }),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Retry exact reservation" }),
    );
    await screen.findByRole("region", { name: "Original reservation receipt" });
    expect(state.writes).toHaveLength(2);
    expect(state.writes[1]!.key).toBe(state.writes[0]!.key);
    expect(state.writes[1]!.body).toEqual(state.writes[0]!.body);
  },
);
it("wrong-scope201 remains uncertain and a list refresh cannot settle it", async () => {
  const state = await setup({
    mutate: async (write) =>
      json({ ...record(write.body), environment_id: "foreign" }, 201, expiry),
  });
  await environment();
  draft();
  confirm();
  await screen.findByText(/Reservation outcome unconfirmed/);
  fireEvent.click(screen.getByRole("button", { name: "Refresh reservations" }));
  await screen.findByText(/Current list or detail records cannot confirm/);
  expect(state.client.hasUnconfirmedCreate("connection-reservation")).toBe(
    true,
  );
  expect(state.writes).toHaveLength(1);
});
it("malformed successful body keeps the advertised exact retry", async () => {
  const state = await setup({
    mutate: async (write, count) =>
      count === 1
        ? new Response("{", {
            status: 201,
            headers: {
              Date: new Date().toUTCString(),
              "Idempotency-Key-Expires-At": expiry,
            },
          })
        : json(record(write.body), 201, expiry),
  });
  await environment();
  draft();
  confirm();
  await screen.findByText(/Reservation outcome unconfirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry exact reservation" }),
  );
  await screen.findByRole("region", { name: "Original reservation receipt" });
  expect(state.writes[1]!.key).toBe(state.writes[0]!.key);
});
it.each(["missing window", "expired window", "network failure"])(
  "does not retry on %s",
  async (mode) => {
    const state = await setup({
      mutate: async (write) => {
        if (mode === "network failure")
          throw new TypeError("fixture transport unavailable");
        return json(
          record(write.body),
          202,
          mode === "expired window" ? "2000-01-01T00:00:00Z" : undefined,
        );
      },
    });
    await environment();
    draft();
    confirm();
    await screen.findByText(/Reservation outcome unconfirmed/);
    expect(
      screen.getByRole("button", { name: "Retry exact reservation" }),
    ).toBeDisabled();
    expect(state.writes).toHaveLength(1);
  },
);
it.each(["visibilitychange", "pagehide", "pageshow"])(
  "%s invalidates a retained retry window",
  async (event) => {
    const state = await setup({
      mutate: async (write) => json(record(write.body), 202, expiry),
    });
    await environment();
    draft();
    confirm();
    await screen.findByText(/Reservation outcome unconfirmed/);
    fireEvent(
      event === "visibilitychange" ? document : window,
      new Event(event),
    );
    expect(
      screen.getByRole("button", { name: "Retry exact reservation" }),
    ).toBeDisabled();
    expect(state.writes).toHaveLength(1);
  },
);
it.each([413, 422])(
  "initial%s permits metadata review with a new key",
  async (status) => {
    const state = await setup({
      mutate: async (write, count) =>
        count === 1 ? json({}, status) : json(record(write.body), 201),
    });
    await environment();
    draft();
    confirm();
    await screen.findByText(/The request was refused/);
    expect(state.client.hasUnconfirmedCreate("connection-reservation")).toBe(
      false,
    );
    fireEvent.click(screen.getByRole("button", { name: "Review reservation" }));
    confirm();
    await screen.findByRole("region", { name: "Original reservation receipt" });
    expect(state.writes[1]!.key).not.toBe(state.writes[0]!.key);
  },
);
it.each([409, 410, 422])(
  "unknown then retry%s retains the barrier and original request",
  async (status) => {
    const state = await setup({
      mutate: async (write, count) =>
        count === 1 ? json(record(write.body), 202, expiry) : json({}, status),
    });
    await environment();
    draft();
    confirm();
    await screen.findByText(/Reservation outcome unconfirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry exact reservation" }),
    );
    await waitFor(() => expect(state.writes).toHaveLength(2));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry exact reservation" }),
      ).toBeDisabled(),
    );
    expect(state.client.hasUnconfirmedCreate("connection-reservation")).toBe(
      true,
    );
    expect(state.writes[1]!.key).toBe(state.writes[0]!.key);
  },
);
it.each([401, 403])(
  "%s tears down all displayed reservation metadata",
  async (status) => {
    const state = await setup({ mutate: async () => json({}, status) });
    await environment();
    draft();
    confirm();
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Confirm reservation" }),
      ).toBeNull(),
    );
    expect(screen.queryByText(/reservation-one —/)).toBeNull();
    expect(state.writes).toHaveLength(1);
  },
);
it("same-authority session refresh restores scoped reads while uncertainty remains", async () => {
  const state = await setup({
    mutate: async (write) => json(record(write.body), 202, expiry),
  });
  await environment();
  draft();
  confirm();
  await screen.findByText(/Reservation outcome unconfirmed/);
  await state.refresh();
  await environment();
  expect(
    screen.getByRole("button", { name: "Refresh reservations" }),
  ).toBeEnabled();
  expect(
    screen.getByRole("button", { name: "New reservation" }),
  ).toBeDisabled();
  expect(state.writes).toHaveLength(1);
});
it("environment navigation preserves project-wide uncertainty and excludes late result UI", async () => {
  let finish!: (response: Response) => void;
  const state = await setup({
    permissions: ["project.integrations.manage"],
    mutate: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await environment();
  draft();
  confirm();
  await environment("other-environment");
  expect(
    screen.getByRole("button", { name: "New reservation" }),
  ).toBeDisabled();
  await act(async () => finish(json(record(state.writes[0]!.body), 201)));
  expect(
    screen.queryByRole("region", { name: "Original reservation receipt" }),
  ).toBeNull();
  expect(state.client.hasUnconfirmedCreate("connection-reservation")).toBe(
    false,
  );
});
it("project navigation retains the original project's unknown marker", async () => {
  const state = await setup({
    mutate: async () => {
      throw new TypeError("fixture failure");
    },
  });
  await environment();
  draft();
  confirm();
  await screen.findByText(/Reservation outcome unconfirmed/);
  await state.refresh(permissions, "project-two");
  await state.refresh();
  await environment();
  expect(
    screen.getByRole("button", { name: "New reservation" }),
  ).toBeDisabled();
  expect(state.writes).toHaveLength(1);
});
it("an old detail response cannot survive access loss", async () => {
  let finish!: (response: Response) => void;
  const state = await setup({
    detail: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await environment();
  fireEvent.click(screen.getByRole("button", { name: /reservation-one —/ }));
  await state.refresh(["project.view"]);
  await act(async () => finish(json(record())));
  expect(
    screen.queryByRole("region", { name: "Current reservation detail" }),
  ).toBeNull();
});
it("pagination rejects looping cursors and changed snapshots", async () => {
  const state = await setup({
    page: async (url) =>
      json({
        items: [],
        next_cursor: url.searchParams.has("cursor")
          ? "cursor-one"
          : "cursor-one",
        snapshot_id: "snapshot",
      }),
  });
  await environment();
  fireEvent.click(screen.getByRole("button", { name: "Next reservations" }));
  await screen.findByText("Current scoped metadata could not be read.");
  expect(state.writes).toHaveLength(0);
});
it("saved receipt stays historical when current list refresh fails", async () => {
  let reads = 0;
  await setup({
    page: async () =>
      ++reads === 1
        ? json({ items: [], next_cursor: null, snapshot_id: "one" })
        : json({}, 500),
  });
  await environment();
  draft();
  confirm();
  await screen.findByText(
    "Original reservation confirmed; the current list could not be refreshed.",
  );
  expect(
    within(
      screen.getByRole("region", { name: "Original reservation receipt" }),
    ).getByText("reservation-created"),
  ).toBeInTheDocument();
});

it("a conflicting immutable ID in a201 does not clear create uncertainty", async () => {
  const state = await setup({
    mutate: async (write) => json(record(write.body), 201, expiry),
  });
  await environment();
  draft();
  enter("Destination binding reference", "another-destination");
  fireEvent.click(screen.getByRole("button", { name: "Review reservation" }));
  confirm();
  await screen.findByText(/Reservation outcome unconfirmed/);
  expect(state.client.hasUnconfirmedCreate("connection-reservation")).toBe(
    true,
  );
  expect(
    screen.getByRole("button", { name: "New reservation" }),
  ).toBeDisabled();
});

it.each(["smtp_password", "service_oauth"])(
  "the %s form submits typed SMTP metadata without material",
  async (auth) => {
    const state = await setup();
    await environment();
    draft(auth);
    enter("Target kind", "smtp");
    const inputs: Record<string, string> = {
      "SMTP profile reference": "smtp-profile",
      "SMTP profile revision": "1",
      "SMTP host": "smtp.example.invalid",
      "TLS trust profile reference": "trust",
      "SMTP destination policy reference": "smtp-destination",
      "SMTP username": "service",
      "Header sender address": "sender@example.invalid",
      "Sender display name": "Sender",
      "Envelope sender address": "sender@example.invalid",
      "Recipient policy reference": "recipients",
      "Maximum message bytes": "1000",
      "Maximum recipients": "2",
      "Maximum messages per minute": "5",
      "Connection timeout seconds": "5",
      "Phase timeout seconds": "10",
      "Attempt timeout seconds": "30",
      "SMTP TLS port": "465",
      "SMTP authentication mechanism":
        auth === "smtp_password" ? "PLAIN" : "XOAUTH2",
    };
    if (auth === "smtp_password")
      Object.assign(inputs, {
        "Secret namespace reference": "namespace",
        "Secret name reference": "example-secret",
        "Secret key reference": "password-key",
        "Secret consumer reference": "consumer",
      });
    else inputs["SMTP OAuth connection reference"] = "oauth-reference";
    for (const [label, value] of Object.entries(inputs)) enter(label, value);
    expect(document.querySelector('input[type="password"]')).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Review reservation" }));
    confirm();
    const receipt = await screen.findByRole("region", {
      name: "Original reservation receipt",
    });
    expect(state.writes).toHaveLength(1);
    const smtp = state.writes[0]!.body.smtp_profile!;
    expect(smtp.port).toBe(465);
    expect(smtp.tls_mode).toBe("implicit_tls");
    expect(smtp.minimum_tls).toBe("1.2");
    expect(smtp.max_message_bytes).toBe(1000);
    expect(smtp.authentication).toEqual(
      auth === "smtp_password"
        ? {
            kind: "password",
            username: "service",
            mechanism: "PLAIN",
            secret_ref: {
              namespace_ref: "namespace",
              secret_name: "example-secret",
              key: "password-key",
              consumer_id: "consumer",
            },
          }
        : {
            kind: "oauth",
            username: "service",
            mechanism: "XOAUTH2",
            oauth_connection_id: "oauth-reference",
          },
    );
    expect(
      within(receipt).getByText("smtp.example.invalid"),
    ).toBeInTheDocument();
    expect(state.calls.every((path) => path.startsWith(base))).toBe(true);
  },
);

it("refuses a changed pagination snapshot instead of mixing authority views", async () => {
  await setup({
    page: async (url) =>
      json({
        items: [],
        next_cursor: url.searchParams.has("cursor") ? null : "next",
        snapshot_id: url.searchParams.has("cursor") ? "changed" : "original",
      }),
  });
  await environment();
  fireEvent.click(screen.getByRole("button", { name: "Next reservations" }));
  await screen.findByText("Current scoped metadata could not be read.");
});

it("a changed immutable detail is refused", async () => {
  await setup({
    detail: async () =>
      json({ ...record(), destination_binding_id: "different" }),
  });
  await environment();
  fireEvent.click(screen.getByRole("button", { name: /reservation-one —/ }));
  await screen.findByText("Current scoped metadata could not be read.");
  expect(
    screen.queryByRole("region", { name: "Current reservation detail" }),
  ).toBeNull();
});
