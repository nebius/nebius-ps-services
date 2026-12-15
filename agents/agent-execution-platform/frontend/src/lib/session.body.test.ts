import { QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createSessionClient } from "./session";

const caches: QueryClient[] = [];
function view(project: string) {
  return {
    principal_display_name: "Synthetic person",
    tenant_display_name: "Synthetic tenant",
    tenant_slug: "example-tenant",
    csrf_token: "synthetic-in-memory-value",
    expires_at: "2099-01-01T01:00:00Z",
    principal_id: "person",
    tenant_id: "tenant",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2099-01-01T00:00:00Z",
    reauthentication_due_at: "2099-01-01T01:00:00Z",
    access_state: "active",
    identity_provider_id: "provider",
    governance_permissions: ["tenant.projects.create"],
    project_permissions: {
      application_project_id: project,
      authorization_revision: 1,
      permissions: ["project.view"],
    },
    contract_identity: {
      release_id: "synthetic",
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
      mandatory_duty_policy_sha256:
        "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
    },
  };
}
function response(value: unknown) {
  return new Response(JSON.stringify(value), {
    headers: { "Content-Type": "application/json" },
  });
}
function pendingBody(status = 200) {
  const cancelled = vi.fn();
  const read = vi.fn();
  const body = new ReadableStream<Uint8Array>({
    pull() {
      read();
    },
    cancel() {
      cancelled();
    },
  });
  return {
    response: new Response(body, {
      status,
      headers: { "Content-Type": "application/json" },
    }),
    cancelled,
    read,
  };
}
function cache() {
  const value = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(value);
  return value;
}
afterEach(() => {
  for (const value of caches.splice(0)) value.clear();
  vi.restoreAllMocks();
});

describe("body ownership after headers", () => {
  it.each(["query", "mutation"] as const)(
    "aborts %s body on each explicit invalidation",
    async (kind) => {
      // Each invalidation is observed on a separate client/candidate request.
      for (const change of ["project", "logout", "dispose"] as const) {
        const body = pendingBody();
        let signal: AbortSignal | null | undefined;
        const fetcher: typeof fetch = async (input, init) => {
          if (String(input).startsWith("/v1/session"))
            return response(
              view(String(input).includes("two") ? "two" : "one"),
            );
          if (String(input) === "/auth/logout")
            return new Response(null, { status: 204 });
          signal = init?.signal;
          return body.response;
        };
        const client = createSessionClient(cache(), fetcher);
        await client.bootstrap("one");
        const operation =
          kind === "query"
            ? client.query(["body"], "/v1/body")
            : client.mutate("/v1/body", {}, "synthetic-retry-0001");
        const observed = operation.then(
          () => "accepted",
          () => "rejected",
        );
        await vi.waitFor(() => expect(body.response.body?.locked).toBe(true));
        if (change === "project") await client.bootstrap("two");
        else if (change === "logout") await client.logout();
        else client.dispose();
        expect(signal?.aborted).toBe(true);
        expect(await observed).toBe("rejected");
        expect(body.cancelled).toHaveBeenCalledOnce();
        client.dispose();
      }
    },
  );

  it("fences a bootstrap whose body is still pending", async () => {
    const body = pendingBody();
    const client = createSessionClient(cache(), async (input) =>
      String(input).includes("one") ? body.response : response(view("two")),
    );
    const old = client.bootstrap("one").then(
      () => "accepted",
      () => "rejected",
    );
    await vi.waitFor(() => expect(body.response.body?.locked).toBe(true));
    expect(
      (await client.bootstrap("two")).project_permissions
        ?.application_project_id,
    ).toBe("two");
    expect(await old).toBe("rejected");
    expect(body.cancelled).toHaveBeenCalledOnce();
    client.dispose();
  });

  it("cancels unread error bodies", async () => {
    const body = pendingBody(403);
    const client = createSessionClient(cache(), async (input) =>
      String(input).startsWith("/v1/session")
        ? response(view("one"))
        : body.response,
    );
    await client.bootstrap("one");
    await expect(client.query(["denied"], "/v1/denied")).rejects.toThrow();
    expect(body.cancelled).toHaveBeenCalledOnce();
    client.dispose();
  });

  it("cancels unread logout bodies", async () => {
    const body = pendingBody();
    const client = createSessionClient(cache(), async (input) =>
      String(input).startsWith("/v1/session")
        ? response(view("one"))
        : body.response,
    );
    await client.bootstrap("one");
    await client.logout();
    expect(body.cancelled).toHaveBeenCalledOnce();
    client.dispose();
  });
});
