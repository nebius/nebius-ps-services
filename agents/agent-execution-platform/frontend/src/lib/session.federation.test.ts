import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it } from "vitest";
import { createSessionClient } from "./session";
import {
  federationDetail as detail,
  federationJson as json,
  federationSession as view,
} from "../test/federation-fixtures";
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
async function setup(
  result: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>,
) {
  const queries = new QueryClient();
  caches.push(queries);
  const client = createSessionClient(queries, (input, init) =>
    String(input).startsWith("/v1/session")
      ? Promise.resolve(json(view()))
      : result(input, init),
  );
  clients.push(client);
  await client.bootstrap();
  return { client, queries };
}
afterEach(() => {
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
});
it("uses the same response envelope for queries and mutations", async () => {
  const location = `${detail}/credentials/3/reconcile`;
  const { client } = await setup(async () =>
    json({ saved: true }, 200, location),
  );
  const expected = {
    status: 200,
    value: { saved: true },
    retryWindow: null,
    actions: { location },
  };
  expect(await client.query(["fixture"], detail)).toEqual(expected);
  expect(await client.mutate(detail, {}, "synthetic-key-0001")).toEqual(
    expected,
  );
});
it("retains only bounded action metadata on denial or unreadable bodies", async () => {
  const location = `${detail}/credentials/3/reconcile`;
  for (const response of [
    json({}, 409, location),
    new Response("{", {
      status: 200,
      headers: { "Content-Type": "application/json", Location: location },
    }),
  ]) {
    const { client } = await setup(async () => response);
    await expect(
      client.mutate(detail, {}, "synthetic-key-0001"),
    ).rejects.toMatchObject({ actions: { location } });
  }
  const { client } = await setup(async () => json({}, 409, "a".repeat(8193)));
  await expect(
    client.mutate(detail, {}, "synthetic-key-0001"),
  ).rejects.toMatchObject({ actions: { location: null } });
});
it("rejects redirects for JSON mutation but preserves separate logout redirect behavior", async () => {
  const inits: RequestInit[] = [];
  const { client } = await setup(async (_input, init) => {
    inits.push(init ?? {});
    return json({});
  });
  await client.mutate(detail, {}, "synthetic-key-0001");
  await client.logout();
  expect(inits[0]?.redirect).toBe("error");
  expect(inits[1]?.redirect).toBeUndefined();
});
it.each(["query", "mutation"])(
  "does not expose %s action metadata after an access epoch changes",
  async (kind) => {
    let release: (response: Response) => void = () => undefined;
    const { client } = await setup(
      () =>
        new Promise((resolve) => {
          release = resolve;
        }),
    );
    const request =
      kind === "query"
        ? client.query(["fixture"], detail)
        : client.mutate(detail, {}, "synthetic-key-0001");
    const pending = request.catch((error) => error as unknown);
    await client.bootstrap();
    release(json({}, 409, `${detail}/credentials/3/reconcile`));
    const error = await pending;
    expect(error).toBeInstanceOf(Error);
    expect(JSON.stringify(error)).not.toContain("/reconcile");
    if (kind === "mutation")
      expect(error).toMatchObject({ actions: { location: null } });
  },
);
it("preserves opaque uncertainty through access refresh and fences late operation completions", async () => {
  const { client } = await setup(async () => json({}));
  const first = client.beginFederationUpload(
    "provider-one",
    "original-upload-key-0001",
  );
  expect(() =>
    client.beginFederationUpload("provider-one", "original-upload-key-0001"),
  ).toThrow();
  client.recordFederationGeneration("provider-one", first.operation, 3);
  await client.bootstrap();
  expect(client.federationUpload("provider-one")?.generation).toBe(3);
  client.recordFederationGeneration("provider-one", first.operation, 4);
  expect(client.federationUpload("provider-one")?.generation).toBe(3);
  client.resolveFederationUpload("provider-one", first.operation);
  const second = client.beginFederationUpload(
    "provider-one",
    "original-upload-key-0001",
  );
  client.resolveFederationUpload("provider-one", first.operation);
  client.recordFederationGeneration("provider-one", first.operation, 9);
  expect(client.federationUpload("provider-one")).toEqual(second);
  await client.logout();
  await client.bootstrap();
  expect(client.federationUpload("provider-one")).toBeNull();
});
it("keys uncertainty by exact principal, tenant and provider", async () => {
  let session = view();
  const queries = new QueryClient();
  caches.push(queries);
  const client = createSessionClient(queries, async () => json(session));
  clients.push(client);
  await client.bootstrap();
  client.beginFederationUpload("provider-one", "original-upload-key-0001");
  expect(client.federationUpload("another-provider")).toBeNull();
  session = { ...view(), tenant_id: "another-tenant" };
  await client.bootstrap();
  expect(client.federationUpload("provider-one")).toBeNull();
  session = { ...view(), principal_id: "another-person" };
  await client.bootstrap();
  expect(client.federationUpload("provider-one")).toBeNull();
  session = view([]);
  await client.bootstrap();
  expect(client.federationUpload("provider-one")).toBeNull();
  expect(() =>
    client.beginFederationUpload("provider-one", "original-upload-key-0001"),
  ).toThrow();
  session = view();
  await client.bootstrap();
  expect(client.federationUpload("provider-one")).not.toBeNull();
});
