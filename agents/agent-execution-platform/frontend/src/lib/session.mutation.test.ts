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
  tenant_slug: "example-tenant",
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
    mandatory_duty_policy_sha256:
      "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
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

it("keeps case uncertainty scoped to principal, tenant and project across access refresh", async () => {
  let current = {
    ...session,
    project_permissions: {
      application_project_id: "project",
      authorization_revision: 1,
      permissions: ["chat.use"],
    },
  };
  const cache = new QueryClient();
  caches.push(cache);
  const client = createSessionClient(cache, async () =>
    response(JSON.stringify(current)),
  );
  clients.push(client);
  await client.bootstrap("project");
  const resolve = client.beginCreate("case");
  expect(client.hasUnconfirmedCreate("case")).toBe(true);
  expect(client.hasUnconfirmedCreate("workspace")).toBe(false);
  expect(() => client.beginCreate("case")).toThrow();
  client.clearAccess();
  await client.bootstrap("project");
  expect(client.hasUnconfirmedCreate("case")).toBe(true);
  for (const patch of [
    { principal_id: "other" },
    { tenant_id: "other" },
    {
      project_permissions: {
        ...current.project_permissions,
        application_project_id: "other",
      },
    },
  ]) {
    const original = current;
    current = { ...current, ...patch };
    await client.bootstrap(current.project_permissions.application_project_id);
    expect(client.hasUnconfirmedCreate("case")).toBe(false);
    current = original;
  }
  await client.bootstrap("project");
  expect(client.hasUnconfirmedCreate("case")).toBe(true);
  resolve();
  expect(client.hasUnconfirmedCreate("case")).toBe(false);
  client.beginCreate("case");
  resolve();
  expect(client.hasUnconfirmedCreate("case")).toBe(true);
  client.dispose();
  await client.bootstrap("project");
  expect(client.hasUnconfirmedCreate("case")).toBe(false);
});

it("does not admit a case marker without selected project access", async () => {
  const client = await setup(async () => response("{}"));
  expect(() => client.beginCreate("case")).toThrow();
});

it("exposes a validated UTC expiry alongside the mutation result", async () => {
  const client = await setup(async () => response('{"saved":true}', expiry));
  expect(await client.mutate("/v1/fixture", {}, "fixture-retry-key")).toEqual({
    status: 200,
    value: { saved: true },
    retryWindow: expectedWindow,
    actions: { location: null },
  });
});

it.each([200, 201, 202])(
  "preserves observed HTTP status %s for JSON query and mutation results",
  async (status) => {
    const client = await setup(async () =>
      response('{"saved":true}', expiry, status),
    );
    for (const result of [
      await client.query(["status", status], "/v1/fixture"),
      await client.mutate("/v1/fixture", {}, "fixture-retry-key"),
    ]) {
      expect(result).toEqual({
        status,
        value: { saved: true },
        retryWindow: expectedWindow,
        actions: { location: null },
      });
    }
  },
);

it.each([200, 201, 202])(
  "preserves observed HTTP status %s for validated download results",
  async (status) => {
    const queries = new QueryClient();
    caches.push(queries);
    const client = createSessionClient(queries, async (input) =>
      String(input).startsWith("/v1/session")
        ? response(
            JSON.stringify({
              ...session,
              project_permissions: {
                application_project_id: "project",
                authorization_revision: 1,
                permissions: ["project.workspaces.read"],
              },
            }),
          )
        : new Response("a", {
            status,
            headers: {
              "Content-Type": "application/octet-stream",
              "Content-Length": "1",
              "X-Content-Type-Options": "nosniff",
              "Content-Disposition": "attachment",
            },
          }),
    );
    clients.push(client);
    await client.bootstrap("project");
    const result = await client.downloadWorkspaceFile(
      "/v1/tenants/tenant/projects/project/workspaces/workspace/files/file/content",
      {
        bytes: 1,
        sha256:
          "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb",
      },
      new AbortController().signal,
    );
    expect(result.status).toBe(status);
    expect(result.value.size).toBe(1);
    expect(result.retryWindow).toBeNull();
    expect(result.actions).toEqual({ location: null });
  },
);

it("preserves failure status, retry and action metadata without converting it into a success", async () => {
  const client = await setup(
    async () =>
      new Response("{}", {
        status: 422,
        headers: {
          "Content-Type": "application/json",
          Date: serverDate,
          "Idempotency-Key-Expires-At": expiry,
          Location: "/v1/fixture/original",
        },
      }),
  );
  await expect(
    client.mutate("/v1/fixture", {}, "fixture-retry-key"),
  ).rejects.toEqual(
    new RequestError(422, expectedWindow, { location: "/v1/fixture/original" }),
  );
});

it("preserves the body-free logout boundary for an observed 204 response", async () => {
  const fetcher = vi.fn(async () => new Response(null, { status: 204 }));
  const client = await setup(fetcher);
  await expect(client.logout()).resolves.toBeUndefined();
  expect(fetcher).toHaveBeenCalledOnce();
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
  const first = client.beginCreate("tenant-model");
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(true);
  expect(() => client.beginCreate("tenant-model")).toThrow();
  first();
  const second = client.beginCreate("tenant-model");
  first();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(true);
  second();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(false);
});

it("isolates unresolved creates by principal and tenant without exposing another identity's pause", async () => {
  let identity = session;
  const client = await setup(
    async () => response("{}"),
    () => identity,
  );
  const first = client.beginCreate("tenant-model");
  identity = { ...session, principal_id: "other-person" };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(false);
  const otherPerson = client.beginCreate("tenant-model");
  identity = { ...session, tenant_id: "other-tenant" };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(false);
  identity = { ...session, authorization_revision: 2 };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(true);
  first();
  identity = { ...session, principal_id: "other-person" };
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(true);
  otherPerson();
});

it("ends in-memory create protection at explicit signout", async () => {
  const client = await setup(async () => new Response(null, { status: 204 }));
  client.beginCreate("tenant-model");
  await client.logout();
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("tenant-model")).toBe(false);
});

it("keeps federation test uncertainty tenant-scoped with and without a selected project", async () => {
  let project: string | null = null;
  let tenant = session.tenant_id;
  const queries = new QueryClient();
  caches.push(queries);
  const client = createSessionClient(queries, async () =>
    response(
      JSON.stringify({
        ...session,
        tenant_id: tenant,
        project_permissions:
          project === null
            ? null
            : {
                application_project_id: project,
                authorization_revision: 1,
                permissions: [],
              },
      }),
    ),
  );
  clients.push(client);
  await client.bootstrap();
  const original = client.beginCreate("federation-test");
  for (const selection of ["project-one", "project-two", null]) {
    project = selection;
    await client.bootstrap(project);
    expect(client.hasUnconfirmedCreate("federation-test")).toBe(true);
    expect(() => client.beginCreate("federation-test")).toThrow();
  }
  tenant = "other-tenant";
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("federation-test")).toBe(false);
  tenant = session.tenant_id;
  await client.bootstrap();
  expect(client.hasUnconfirmedCreate("federation-test")).toBe(true);
  original();
  const next = client.beginCreate("federation-test");
  original();
  expect(client.hasUnconfirmedCreate("federation-test")).toBe(true);
  next();
  expect(client.hasUnconfirmedCreate("federation-test")).toBe(false);
});

it("keeps closed create kinds independent and workspace uncertainty scoped across project navigation", async () => {
  let project = "project-one";
  const queries = new QueryClient();
  caches.push(queries);
  const client = createSessionClient(queries, async () =>
    response(
      JSON.stringify({
        ...session,
        project_permissions: {
          application_project_id: project,
          authorization_revision: 1,
          permissions: [],
        },
      }),
    ),
  );
  clients.push(client);
  await client.bootstrap(project);
  const first = client.beginCreate("workspace");
  const specification = client.beginCreate("workspace-specification");
  const agent = client.beginCreate("agent");
  const configuration = client.beginCreate("model-configuration");
  const access = client.beginCreate("project-access");
  const identity = client.beginCreate("integration-identity");
  const connection = client.beginCreate("connection-reservation");
  const model = client.beginCreate("project-model");
  const tenant = client.beginCreate("tenant-model");
  const tenantAccess = client.beginCreate("tenant-access");
  model();
  tenant();
  tenantAccess();
  expect(client.hasUnconfirmedCreate("workspace")).toBe(true);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  expect(client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(client.hasUnconfirmedCreate("project-model")).toBe(false);
  expect(client.hasUnconfirmedCreate("project-access")).toBe(true);
  expect(client.hasUnconfirmedCreate("integration-identity")).toBe(true);
  expect(client.hasUnconfirmedCreate("connection-reservation")).toBe(true);
  project = "project-two";
  await client.bootstrap(project);
  expect(client.hasUnconfirmedCreate("workspace")).toBe(false);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  expect(client.hasUnconfirmedCreate("agent")).toBe(false);
  expect(client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  expect(client.hasUnconfirmedCreate("project-access")).toBe(false);
  expect(client.hasUnconfirmedCreate("integration-identity")).toBe(false);
  expect(client.hasUnconfirmedCreate("connection-reservation")).toBe(false);
  const second = client.beginCreate("workspace");
  project = "project-one";
  await client.bootstrap(project);
  expect(client.hasUnconfirmedCreate("workspace")).toBe(true);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  expect(client.hasUnconfirmedCreate("agent")).toBe(true);
  expect(client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(client.hasUnconfirmedCreate("project-access")).toBe(true);
  expect(client.hasUnconfirmedCreate("integration-identity")).toBe(true);
  expect(client.hasUnconfirmedCreate("connection-reservation")).toBe(true);
  agent();
  first();
  const newer = client.beginCreate("workspace");
  first();
  second();
  expect(client.hasUnconfirmedCreate("workspace")).toBe(true);
  newer();
  configuration();
  access();
  identity();
  connection();
  specification();
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  expect(client.hasUnconfirmedCreate("project-access")).toBe(false);
  expect(client.hasUnconfirmedCreate("integration-identity")).toBe(false);
  expect(client.hasUnconfirmedCreate("connection-reservation")).toBe(false);
  expect(client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  expect(client.hasUnconfirmedCreate("workspace")).toBe(false);
});

it("requires explicit project context for workspace and project-model create markers", async () => {
  const client = await setup(async () => response("{}"));
  expect(() => client.beginCreate("workspace")).toThrow();
  expect(() => client.beginCreate("workspace-specification")).toThrow();
  expect(() => client.beginCreate("agent")).toThrow();
  expect(() => client.beginCreate("project-model")).toThrow();
  expect(() => client.beginCreate("model-configuration")).toThrow();
  expect(() => client.beginCreate("project-access")).toThrow();
  expect(() => client.beginCreate("integration-identity")).toThrow();
  expect(() => client.beginCreate("connection-reservation")).toThrow();
  expect(client.hasUnconfirmedCreate("workspace")).toBe(false);
  const resolve = client.beginCreate("tenant-model");
  resolve();
});

it("keeps specification uncertainty project-wide across editor subscriptions and access refresh", async () => {
  let project = "project-one";
  let identity = session;
  const queries = new QueryClient();
  caches.push(queries);
  const client = createSessionClient(queries, async () =>
    response(
      JSON.stringify({
        ...identity,
        project_permissions: {
          application_project_id: project,
          authorization_revision: 1,
          permissions: [],
        },
      }),
    ),
  );
  clients.push(client);
  await client.bootstrap(project);
  const firstEditor = vi.fn();
  const unmount = client.subscribeCreates(firstEditor);
  const original = client.beginCreate("workspace-specification");
  expect(firstEditor).toHaveBeenCalledOnce();
  unmount();
  const anotherEditor = vi.fn();
  const unsubscribe = client.subscribeCreates(anotherEditor);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  expect(() => client.beginCreate("workspace-specification")).toThrow();
  identity = { ...session, authorization_revision: 2 };
  await client.bootstrap(project);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  expect(anotherEditor).toHaveBeenCalledOnce();
  expect(firstEditor).toHaveBeenCalledOnce();
  for (const next of [
    { ...session, principal_id: "other-person" },
    { ...session, tenant_id: "other-tenant" },
  ]) {
    identity = next;
    await client.bootstrap(project);
    expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  }
  identity = session;
  project = "project-two";
  await client.bootstrap(project);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  const otherProject = client.beginCreate("workspace-specification");
  project = "project-one";
  await client.bootstrap(project);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  original();
  const newer = client.beginCreate("workspace-specification");
  original();
  otherProject();
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  newer();
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  unsubscribe();
});

it.each(["logout", "dispose"] as const)(
  "ends specification uncertainty at explicit %s",
  async (action) => {
    const queries = new QueryClient();
    caches.push(queries);
    const client = createSessionClient(queries, async (input) =>
      String(input).startsWith("/v1/session")
        ? response(
            JSON.stringify({
              ...session,
              project_permissions: {
                application_project_id: "project",
                authorization_revision: 1,
                permissions: [],
              },
            }),
          )
        : new Response(null, { status: 204 }),
    );
    clients.push(client);
    await client.bootstrap("project");
    const original = client.beginCreate("workspace-specification");
    await client[action]();
    await client.bootstrap("project");
    expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
    const newer = client.beginCreate("workspace-specification");
    original();
    expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
    newer();
  },
);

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
