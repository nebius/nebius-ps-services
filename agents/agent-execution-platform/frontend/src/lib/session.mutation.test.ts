import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import {
  createSessionClient,
  isRetryWindowOpen,
  RequestError,
} from "./session";

const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
const expiry = "2099-01-01T00:00:00.123456+00:00";
const serverDate = new Date(Date.parse(expiry) - 60_000).toUTCString();
const duration = Date.parse(expiry) - Date.parse(serverDate) - 1000;
const expectedWindow = {
  monotonicStart: 100,
  wallStart: expect.any(Number),
  duration,
};
const session = {
  principal_display_name: "Author",
  tenant_display_name: "Tenant",
  csrf_token: "fixture",
  expires_at: "2099-01-01T00:00:00Z",
  principal_id: "person",
  tenant_id: "tenant",
  principal_type: "tenant_user",
  authentication_method: "oidc",
  authorization_revision: 1,
  identity_validated_at: "2098-01-01T00:00:00Z",
  reauthentication_due_at: "2099-01-01T00:00:00Z",
  access_state: "active",
  identity_provider_id: "issuer",
  governance_permissions: [],
  project_permissions: null,
  contract_identity: {
    release_id: "fixture",
    api_schema_digest: "a".repeat(64),
    runtime_event_schema_digest: "b".repeat(64),
    ui_contract_digest: "c".repeat(64),
  },
};
function response(
  value: string,
  expires?: string,
  status = 200,
  date: string | null = serverDate,
) {
  return new Response(value, {
    status,
    headers: {
      "Content-Type": "application/json",
      ...(date ? { Date: date } : {}),
      ...(expires ? { "Idempotency-Key-Expires-At": expires } : {}),
    },
  });
}
async function setup(
  result: () => Promise<Response>,
  currentSession = () => session,
) {
  vi.spyOn(performance, "now").mockReturnValue(100);
  const queries = new QueryClient();
  caches.push(queries);
  const client = createSessionClient(queries, async (input) =>
    String(input).startsWith("/v1/session")
      ? response(JSON.stringify(currentSession()))
      : result(),
  );
  clients.push(client);
  await client.bootstrap();
  return client;
}
afterEach(() => {
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

it("exposes a validated UTC expiry alongside the mutation result", async () => {
  const client = await setup(async () => response('{"saved":true}', expiry));
  expect(await client.mutate("/v1/fixture", {}, "fixture-retry-key")).toEqual({
    value: { saved: true },
    retryWindow: expectedWindow,
  });
});

it.each([
  undefined,
  "not-a-date",
  "2099-02-30T00:00:00Z",
  "2099-01-01",
  "2099-01-01T24:00:00Z",
])("rejects missing or malformed expiry %s", async (expires) => {
  const client = await setup(async () => response("{}", expires));
  expect(
    (await client.mutate("/v1/fixture", {}, "fixture-retry-key")).retryWindow,
  ).toBeNull();
});

it("retains an expired advertised instant without treating it as permission to retry", async () => {
  const value = "2000-01-01T00:00:00Z";
  const client = await setup(async () => response("{}", value));
  const result = await client.mutate("/v1/fixture", {}, "fixture-retry-key");
  expect(isRetryWindowOpen(result.retryWindow)).toBe(false);
});

it.each([409, 422, 503])(
  "preserves HTTP %s without replaying the mutation",
  async (status) => {
    const result = vi.fn(async () => response("{}", expiry, status));
    const client = await setup(result);
    await expect(
      client.mutate("/v1/fixture", {}, "fixture-retry-key"),
    ).rejects.toMatchObject({ status, retryWindow: expectedWindow });
    expect(result).toHaveBeenCalledOnce();
  },
);

it("retains expiry when successful headers are followed by an unreadable body", async () => {
  const client = await setup(async () => response("{", expiry));
  await expect(
    client.mutate("/v1/fixture", {}, "fixture-retry-key"),
  ).rejects.toMatchObject({ status: 200, retryWindow: expectedWindow });
});

it("does not invent retry metadata for transport failure", async () => {
  const client = await setup(async () => {
    throw new Error("network unavailable");
  });
  await expect(
    client.mutate("/v1/fixture", {}, "fixture-retry-key"),
  ).rejects.toEqual(new RequestError(null, null));
});

it("preserves create uncertainty across access refresh and prevents an old completion from clearing a newer operation", async () => {
  const client = await setup(async () => response("{}"));
  const first = client.beginCreate("model", "tenant");
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(true);
  expect(() => client.beginCreate("model", "tenant")).toThrow();
  first();
  const second = client.beginCreate("model", "tenant");
  first();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(true);
  second();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(false);
});

it("isolates unresolved creates by principal and tenant without exposing another identity's pause", async () => {
  let identity = session;
  const client = await setup(
    async () => response("{}"),
    () => identity,
  );
  const first = client.beginCreate("model", "tenant");
  identity = { ...session, principal_id: "other-person" };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(false);
  const otherPerson = client.beginCreate("model", "tenant");
  identity = { ...session, tenant_id: "other-tenant" };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(false);
  identity = { ...session, authorization_revision: 2 };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(true);
  first();
  identity = { ...session, principal_id: "other-person" };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(true);
  otherPerson();
});

it("ends in-memory create protection at explicit signout", async () => {
  const client = await setup(async () => new Response(null, { status: 204 }));
  client.beginCreate("model", "tenant");
  await client.logout();
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("model", "tenant")).toBe(false);
});

it("discards retry metadata and late data when session scope changes after headers", async () => {
  const cancel = vi.fn();
  const body = new ReadableStream<Uint8Array>({ cancel });
  const client = await setup(
    async () =>
      new Response(body, {
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key-Expires-At": expiry,
          Date: serverDate,
        },
      }),
  );
  const observed = client.mutate("/v1/fixture", {}, "fixture-retry-key").then(
    () => null,
    (error: unknown) => error,
  );
  await vi.waitFor(() => expect(body.locked).toBe(true));
  await client.bootstrap();
  expect(await observed).toMatchObject({ status: 200, retryWindow: null });
  expect(cancel).toHaveBeenCalledOnce();
});

it.each([null, "invalid", "2099-01-01T00:00:00Z"])(
  "withholds a retry window for invalid server Date %s",
  async (date) => {
    const client = await setup(async () => response("{}", expiry, 200, date));
    expect(
      (await client.mutate("/v1/fixture", {}, "fixture-retry-key")).retryWindow,
    ).toBeNull();
  },
);

it("uses server timing and a monotonic clock when the browser wall clock lags", async () => {
  vi.spyOn(Date, "now").mockReturnValue(0);
  const client = await setup(async () => response("{}", expiry));
  const result = await client.mutate("/v1/fixture", {}, "fixture-retry-key");
  expect(result.retryWindow).toEqual({
    monotonicStart: 100,
    wallStart: 0,
    duration,
  });
  expect(isRetryWindowOpen(result.retryWindow)).toBe(true);
  expect(result.retryWindow?.duration).toBeLessThan(61_000);
});

it("counts time spent receiving the body against the same retry window", async () => {
  let release: () => void = () => undefined;
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      release = () => {
        controller.enqueue(new TextEncoder().encode("{}"));
        controller.close();
      };
    },
  });
  const client = await setup(
    async () =>
      new Response(stream, {
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key-Expires-At": expiry,
          Date: serverDate,
        },
      }),
  );
  const pending = client.mutate("/v1/fixture", {}, "fixture-retry-key");
  await vi.waitFor(() => expect(stream.locked).toBe(true));
  vi.mocked(performance.now).mockReturnValue(100 + duration + 1);
  release();
  const result = await pending;
  expect(result.retryWindow).toEqual(expectedWindow);
  expect(isRetryWindowOpen(result.retryWindow)).toBe(false);
});

it("expires after sleep even when the monotonic clock pauses", async () => {
  const wall = vi.spyOn(Date, "now").mockReturnValue(1000);
  const client = await setup(async () => response("{}", expiry));
  const result = await client.mutate("/v1/fixture", {}, "fixture-retry-key");
  expect(isRetryWindowOpen(result.retryWindow)).toBe(true);
  wall.mockReturnValue(1000 + duration + 1);
  expect(performance.now()).toBe(100);
  expect(isRetryWindowOpen(result.retryWindow)).toBe(false);
});

it.each(["missing", "backward"])(
  "rejects %s clock observations",
  async (kind) => {
    const wall = vi.spyOn(Date, "now").mockReturnValue(1000);
    const client = await setup(async () => response("{}", expiry));
    const result = await client.mutate("/v1/fixture", {}, "fixture-retry-key");
    wall.mockReturnValue(kind === "missing" ? NaN : 999);
    expect(isRetryWindowOpen(result.retryWindow)).toBe(false);
  },
);
