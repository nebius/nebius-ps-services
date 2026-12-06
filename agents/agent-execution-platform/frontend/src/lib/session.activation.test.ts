import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { createSessionClient, RequestError } from "./session";
import {
  federationJson as json,
  federationSession,
} from "../test/federation-fixtures";

const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
function setup() {
  let view = federationSession([
    "tenant.federation.manage",
    "tenant.credentials.manage",
  ]);
  const queries = new QueryClient();
  caches.push(queries);
  const fetcher = vi.fn(
    async (_input: RequestInfo | URL, _init?: RequestInit) => json(view),
  );
  const client = createSessionClient(queries, fetcher);
  clients.push(client);
  return {
    client,
    queries,
    fetcher,
    replace: (value: typeof view) => {
      view = value;
    },
  };
}
afterEach(() => {
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
});

it("requires a current principal and tenant before creating an activation marker", () => {
  const { client, fetcher } = setup();
  expect(() => client.beginCreate("federation-activation")).toThrow();
  expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
  expect(fetcher).not.toHaveBeenCalled();
});

it("keeps activation uncertainty tenant-scoped across project selection and refresh", async () => {
  const { client, replace } = setup();
  await client.bootstrap();
  client.beginCreate("federation-activation");
  for (const project of ["project-one", "project-two", null]) {
    replace({
      ...federationSession(),
      project_permissions: project
        ? {
            application_project_id: project,
            authorization_revision: 1,
            permissions: ["project.view"],
          }
        : null,
    });
    await client.bootstrap(project);
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(true);
    expect(() => client.beginCreate("federation-activation")).toThrow();
  }
});

it.each(["principal", "tenant"])(
  "isolates an activation marker from another %s",
  async (scope) => {
    const { client, replace } = setup();
    await client.bootstrap();
    client.beginCreate("federation-activation");
    replace({
      ...federationSession(),
      [scope === "principal" ? "principal_id" : "tenant_id"]: "another-scope",
    });
    await client.bootstrap();
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
    const resolveOther = client.beginCreate("federation-activation");
    resolveOther();
    replace(federationSession());
    await client.bootstrap();
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(true);
  },
);

it("clears access synchronously without network requests or erasing other outcomes", async () => {
  const { client, queries, fetcher } = setup();
  await client.bootstrap();
  const resolve = client.beginCreate("federation-activation");
  client.beginCreate("federation-test");
  client.beginCreate("tenant-access");
  client.beginCreate("tenant-model");
  const upload = client.beginFederationUpload(
    "provider-one",
    "original-upload-key-0001",
  );
  const model = client.beginModelCredentialAttempt(
    { owner: "tenant", connectionId: "connection-one" },
    "original-model-key-0001",
    1,
  );
  queries.setQueryData(["protected"], { sensitive: "synthetic" });
  const teardown = vi.fn();
  client.registerTeardown(teardown);
  const requests = fetcher.mock.calls.length;
  client.clearAccess();
  expect(teardown).toHaveBeenCalledTimes(1);
  expect(queries.getQueryCache().getAll()).toHaveLength(0);
  await expect(client.query(["blocked"], "/v1/blocked")).rejects.toThrow(
    "Session required",
  );
  await expect(
    client.mutate("/v1/blocked", {}, "original-retry-key-0001"),
  ).rejects.toThrow("Session required");
  expect(fetcher).toHaveBeenCalledTimes(requests);
  client.clearAccess();
  expect(teardown).toHaveBeenCalledTimes(1);
  await client.bootstrap();
  for (const kind of [
    "federation-activation",
    "federation-test",
    "tenant-access",
    "tenant-model",
  ] as const)
    expect(client.hasUnconfirmedCreate(kind)).toBe(true);
  expect(client.federationUpload("provider-one")).toEqual(upload);
  expect(
    client.modelCredentialAttempt({
      owner: "tenant",
      connectionId: "connection-one",
    }),
  ).toEqual(model);
  resolve();
  expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
  expect(client.hasUnconfirmedCreate("federation-test")).toBe(true);
});

it("settles only the correlated activation before local access invalidation", async () => {
  const { client } = setup();
  await client.bootstrap();
  const oldResolve = client.beginCreate("federation-activation");
  oldResolve();
  client.clearAccess();
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
  client.beginCreate("federation-activation");
  oldResolve();
  expect(client.hasUnconfirmedCreate("federation-activation")).toBe(true);
});

it.each([401, 403])(
  "retains uncertainty when %s synchronously tears the editor down",
  async (status) => {
    const { client, fetcher } = setup();
    await client.bootstrap();
    client.beginCreate("federation-activation");
    const order: string[] = [];
    client.registerTeardown(() => order.push("teardown"));
    fetcher.mockResolvedValueOnce(json({}, status));
    const error = await client
      .mutate("/v1/activation", {}, "original-retry-key-0001")
      .catch((error: unknown) => {
        order.push("catch");
        return error;
      });
    expect(error).toBeInstanceOf(RequestError);
    expect(error).toMatchObject({ status, retryWindow: null });
    expect(order).toEqual(["teardown", "catch"]);
    await client.bootstrap();
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(true);
  },
);

it.each([401, 403])(
  "signals real query access loss %s before query cancellation hides the response",
  async (status) => {
    const { client, fetcher } = setup();
    await client.bootstrap();
    client.beginCreate("federation-activation");
    const observed: (number | string | undefined)[] = [];
    client.registerTeardown((reason) => observed.push(reason));
    fetcher.mockResolvedValueOnce(json({}, status));
    const error = await client
      .query(["current-provider"], "/v1/current-provider")
      .catch((error: unknown) => {
        observed.push("catch");
        return error;
      });
    expect(error).toBeInstanceOf(Error);
    expect(observed).toEqual([status, "catch"]);
    await client.bootstrap();
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(true);
  },
);

it.each(["clearAccess", "bootstrap", "logout", "dispose"] as const)(
  "%s never fabricates an authentication-denial reason",
  async (action) => {
    const { client } = setup();
    await client.bootstrap();
    const teardown = vi.fn();
    client.registerTeardown(teardown);
    await client[action]();
    expect(teardown).toHaveBeenCalledExactlyOnceWith(undefined);
  },
);

it.each([401, 403])(
  "does not signal a late %s after access changes",
  async (status) => {
    const { client, fetcher } = setup();
    await client.bootstrap();
    let release!: (response: Response) => void;
    fetcher.mockImplementationOnce(
      async () =>
        new Promise<Response>((resolve) => {
          release = resolve;
        }),
    );
    const teardown = vi.fn();
    client.registerTeardown(teardown);
    const pending = client
      .query(["pending-denial"], "/v1/pending-denial")
      .catch((error: unknown) => error);
    client.clearAccess();
    release(json({}, status));
    expect(await pending).toBeInstanceOf(Error);
    expect(teardown).toHaveBeenCalledExactlyOnceWith(undefined);
  },
);

it.each([409, 503])(
  "does not signal auth loss for an ordinary %s response",
  async (status) => {
    const { client, fetcher } = setup();
    await client.bootstrap();
    const teardown = vi.fn();
    client.registerTeardown(teardown);
    fetcher.mockResolvedValueOnce(json({}, status));
    await expect(
      client.query(["ordinary-denial"], "/v1/ordinary-denial"),
    ).rejects.toMatchObject({ status });
    expect(teardown).not.toHaveBeenCalled();
  },
);

it.each(["query", "mutation"])(
  "aborts a pending %s and refuses a late success after clearAccess",
  async (kind) => {
    const { client, fetcher, queries } = setup();
    await client.bootstrap();
    let release!: (response: Response) => void;
    let signal: AbortSignal | null | undefined;
    fetcher.mockImplementationOnce(async (_input, init) => {
      signal = init?.signal;
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    });
    const pending = (
      kind === "query"
        ? client.query(["pending"], "/v1/pending")
        : client.mutate("/v1/pending", {}, "original-retry-key-0001")
    ).catch((error: unknown) => error);
    client.clearAccess();
    expect(signal?.aborted).toBe(true);
    release(json({ stale: true }));
    const error = await pending;
    expect(error).toBeInstanceOf(Error);
    if (kind === "mutation") expect(error).toBeInstanceOf(RequestError);
    expect(queries.getQueryCache().getAll()).toHaveLength(0);
  },
);

it.each(["logout", "dispose"])(
  "preserves explicit %s marker erasure",
  async (kind) => {
    const { client } = setup();
    await client.bootstrap();
    client.beginCreate("federation-activation");
    if (kind === "logout") await client.logout();
    else client.dispose();
    await client.bootstrap();
    expect(client.hasUnconfirmedCreate("federation-activation")).toBe(false);
  },
);
