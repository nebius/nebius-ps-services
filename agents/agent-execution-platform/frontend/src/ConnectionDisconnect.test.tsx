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
import { ConnectionReservations } from "./ConnectionReservations";
import { ConnectionDisconnect } from "./ConnectionDisconnect";
import { FirstCommitAction } from "./test/first-commit-action";
import { createSessionClient } from "./lib/session";
import type { Reservation } from "./lib/credential-connections";
import {
  connectionSubmission,
  emptyReservationFields,
  disconnectedReservation,
} from "./lib/credential-connections";
import type { ConnectionCreate } from "./lib/credential-connections";
import { modelSession } from "./test/model-configuration-fixtures";
const scope = {
  tenant: "tenant-one",
  project: "project-one",
  environment: "environment-one",
};
const base = "/v1/tenants/tenant-one/agent-administration/connections";
const reservationSession = () =>
  modelSession([
    "project.view",
    "project.integrations.read",
    "project.integrations.manage",
    "project.credentials.manage",
  ]);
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

const caches: QueryClient[] = [];
const clients: ReturnType<typeof createSessionClient>[] = [];
type Write = { body: unknown; key: string | null; path: string };
const expiry = "2099-01-01T00:00:00Z";
const reply = (value: unknown, status = 200, location?: string) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      "Idempotency-Key-Expires-At": expiry,
      ...(location ? { Location: location } : {}),
    },
  });
async function setup(
  mutate?: (
    write: Write,
    index: number,
    success: () => Response,
  ) => Promise<Response>,
  candidate = record(),
  read?: (
    path: string,
    current: Reservation,
  ) => Promise<Response | undefined> | undefined,
) {
  const session = reservationSession();
  let current = structuredClone(candidate);
  const writes: Write[] = [];
  const reads: string[] = [];
  const operation = {
    operation_id: "disable-operation",
    tenant_id: candidate.tenant_id,
    application_project_id: candidate.application_project_id,
    resource_id: candidate.connection_id,
    environment_id: candidate.environment_id,
    kind: "disconnect",
    state: "succeeded",
    blocking_codes: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  const location = `/v1/tenants/${candidate.tenant_id}/agent-administration/administration-operations/disable-operation`;
  const success = () => {
    current = {
      ...current,
      state: "disconnected",
      authorization_generation: 2,
      blocking_codes: ["connection_disconnected"],
    };
    return reply(operation, 202, location);
  };
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return reply(session);
    if (init?.method === "POST") {
      const write = {
        path: url.pathname,
        body: JSON.parse(String(init.body)),
        key: new Headers(init.headers).get("Idempotency-Key"),
      };
      writes.push(write);
      return mutate ? mutate(write, writes.length, success) : success();
    }
    reads.push(url.pathname);
    if (url.pathname === location) return reply(operation);
    if (url.pathname === base)
      return reply({
        items: [current],
        next_cursor: null,
        snapshot_id: "reservations",
      });
    return (await read?.(url.pathname, current)) ?? reply(current);
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap(scope.project);
  const ui = () => (
    <ConnectionReservations
      client={client}
      session={session}
      projectId={scope.project}
      refreshAccess={vi.fn(async () => undefined)}
    />
  );
  let view = render(ui());
  const select = async () => {
    fireEvent.change(screen.getByLabelText("Reservation environment"), {
      target: { value: scope.environment },
    });
    fireEvent.click(screen.getByRole("button", { name: "Use environment" }));
    fireEvent.click(
      await screen.findByRole("button", { name: /reservation-one — git/ }),
    );
    await screen.findByRole("button", {
      name: "Review connection reservation disconnect",
    });
  };
  await select();
  return {
    client,
    writes,
    reads,
    operation,
    location,
    select,
    setCurrent: (record: Reservation) => {
      current = record;
    },
    remount: async () => {
      view.unmount();
      view = render(ui());
      await select();
    },
  };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.useRealTimers();
});
const review = () =>
  fireEvent.click(
    screen.getByRole("button", {
      name: "Review connection reservation disconnect",
    }),
  );
const confirm = () =>
  fireEvent.click(
    screen.getByRole("button", {
      name: "Confirm connection reservation disconnect",
    }),
  );

it("keeps a review opened on the first committed reservation control", async () => {
  const session = reservationSession();
  const cache = new QueryClient();
  caches.push(cache);
  const client = createSessionClient(cache, async () => reply(session));
  clients.push(client);
  await client.bootstrap(scope.project);
  const action = "Review connection reservation disconnect";
  render(
    <FirstCommitAction button={action}>
      <ConnectionDisconnect
        candidate={record()}
        session={session}
        client={client}
        blocked={false}
        onConfirmed={vi.fn(async () => undefined)}
      />
    </FirstCommitAction>,
  );
  expect(screen.getByRole("region", { name: action })).toHaveTextContent(
    "Authorization generation: 1",
  );
});

it("reviews saved generations, confirms disconnection, and reads bound status without resend", async () => {
  const app = await setup();
  review();
  expect(
    screen.getByRole("region", {
      name: "Review connection reservation disconnect",
    }),
  ).toHaveTextContent("Authorization generation: 1");
  expect(app.writes).toHaveLength(0);
  confirm();
  await screen.findByText(/Local reservation disconnection confirmed/);
  await screen.findByText("Disconnected — local reservation closed");
  expect(app.writes[0].body).toEqual({
    expected_generation: 1,
    expected_authorization_generation: 1,
  });
  expect(app.writes[0].path).toBe(base + "/reservation-one/disconnect");
  expect(
    screen.getByRole("button", {
      name: "Review connection reservation disconnect",
    }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", {
      name: "Refresh connection disconnect operation",
    }),
  );
  await screen.findByText(/Saved disconnect operation verified/);
  expect(app.writes).toHaveLength(1);
  expect(app.reads).toContain(app.location);
});
it("refuses a new disconnect of a disconnected reservation", async () => {
  const app = await setup(undefined, disconnectedReservation(record()));
  expect(
    screen.getByRole("button", {
      name: "Review connection reservation disconnect",
    }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(0);
});
it("keeps unknown outcomes across environment navigation even when detail is disconnected", async () => {
  const app = await setup(async () => reply({}, 503));
  review();
  confirm();
  await screen.findByText(/Disconnection remains unconfirmed/);
  app.setCurrent(disconnectedReservation(record()));
  await app.remount();
  expect(app.client.hasUnconfirmedCreate("connection-reservation")).toBe(true);
  expect(
    screen.queryByRole("button", {
      name: "Retry original connection reservation disconnect",
    }),
  ).toBeNull();
  expect(
    screen.getByRole("button", {
      name: "Review connection reservation disconnect",
    }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});
it.each([202, 409])(
  "retains the exact request on retry outcome %s",
  async (status) => {
    const app = await setup(async (_write, count, success) =>
      count === 1
        ? reply({}, 503)
        : status === 202
          ? success()
          : reply({}, status),
    );
    review();
    confirm();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Retry original connection reservation disconnect",
      }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    expect(app.writes[1]).toEqual(app.writes[0]);
    await waitFor(() =>
      expect(app.client.hasUnconfirmedCreate("connection-reservation")).toBe(
        status !== 202,
      ),
    );
  },
);
it.each([400, 403, 409, 422])(
  "clears its own barrier on an initial definitive denial %s",
  async (status) => {
    const app = await setup(async () => reply({}, status));
    review();
    confirm();
    if (status !== 403) await screen.findByText(/Disconnection was refused/);
    else
      await waitFor(() =>
        expect(app.client.hasUnconfirmedCreate("connection-reservation")).toBe(
          false,
        ),
      );
    expect(app.client.hasUnconfirmedCreate("connection-reservation")).toBe(
      false,
    );
  },
);
it("invalidates exact retry after page lifecycle changes", async () => {
  const app = await setup(async () => reply({}, 503));
  review();
  confirm();
  const retry = await screen.findByRole("button", {
    name: "Retry original connection reservation disconnect",
  });
  act(() => window.dispatchEvent(new Event("pagehide")));
  expect(retry).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});
it("resolves only its own barrier on an exact late acknowledgement after remount", async () => {
  let finish!: () => void;
  const app = await setup(async (_write, _count, success) => {
    await new Promise<void>((resolve) => {
      finish = resolve;
    });
    return success();
  });
  review();
  confirm();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  await app.remount();
  expect(app.client.hasUnconfirmedCreate("connection-reservation")).toBe(true);
  await act(async () => finish());
  await waitFor(() =>
    expect(app.client.hasUnconfirmedCreate("connection-reservation")).toBe(
      false,
    ),
  );
  expect(
    screen.queryByText(/Local reservation disconnection confirmed/),
  ).toBeNull();
  expect(app.writes).toHaveLength(1);
});
it("fences a stale detail read while refreshing the confirmed disconnected head", async () => {
  let finish!: () => void;
  let stale!: () => void;
  let hold = false;
  const app = await setup(
    async (_write, _count, success) => {
      await new Promise<void>((resolve) => {
        finish = resolve;
      });
      return success();
    },
    record(),
    async (_path, current) => {
      if (!hold) return undefined;
      hold = false;
      const saved = structuredClone(current);
      await new Promise<void>((resolve) => {
        stale = resolve;
      });
      return reply(saved);
    },
  );
  review();
  confirm();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  hold = true;
  fireEvent.click(
    screen.getByRole("button", { name: /reservation-one — git/ }),
  );
  await waitFor(() => expect(stale).toBeTypeOf("function"));
  await act(async () => finish());
  await screen.findByText("Disconnected — local reservation closed");
  await act(async () => stale());
  expect(
    screen.getByText("Disconnected — local reservation closed"),
  ).toBeVisible();
  expect(
    screen.getByRole("button", {
      name: "Review connection reservation disconnect",
    }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it.each([202, 409])(
  "starts a separate review when selecting another reservation after outcome %s",
  async (status) => {
    const app = await setup(async (_write, _count, success) =>
      status === 202 ? success() : reply({}, status),
    );
    review();
    confirm();
    await screen.findByText(
      status === 202
        ? /Local reservation disconnection confirmed/
        : /Disconnection was refused/,
    );
    app.setCurrent(record(body(), "reservation-two"));
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh reservations" }),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: /reservation-two — git/ }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Review connection reservation disconnect",
        }),
      ).toBeEnabled(),
    );
    expect(
      screen.queryByRole("button", {
        name: "Refresh connection disconnect operation",
      }),
    ).toBeNull();
    review();
    expect(
      screen.getByRole("region", {
        name: "Review connection reservation disconnect",
      }),
    ).toHaveTextContent("reservation-two");
  },
);
