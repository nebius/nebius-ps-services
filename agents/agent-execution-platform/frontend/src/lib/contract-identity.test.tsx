import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";
import { FoundationPage } from "../FoundationPage";
import { ContractMismatchError, createSessionClient } from "./session";

function view(release = "before") {
  return {
    principal_display_name: "Fixture person",
    tenant_display_name: "Fixture tenant",
    tenant_slug: "example-tenant",
    csrf_token: "in-memory-fixture",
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
    project_permissions: null,
    contract_identity: {
      release_id: release,
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
      mandatory_duty_policy_sha256:
        "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
    },
  };
}
const json = (value: unknown, status = 200, type = "application/json") =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": type },
  });
const mismatch = () =>
  json(
    {
      type: "urn:agent-execution-platform:problem:contract_mismatch",
      title: "Contract mismatch",
      status: 409,
      code: "contract_mismatch",
      correlation_id: "fixture",
    },
    409,
    "application/problem+json",
  );
const caches: QueryClient[] = [];
function cache() {
  const result = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(result);
  return result;
}
afterEach(() => {
  cleanup();
  for (const value of caches.splice(0)) value.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("sends the current identity on logout without an idempotency key", async () => {
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, _init?: RequestInit) =>
      String(input).startsWith("/v1/session")
        ? json(view())
        : new Response(null, { status: 204 }),
  );
  const client = createSessionClient(cache(), fetcher);
  await client.bootstrap();
  await client.logout();
  const headers = new Headers(fetcher.mock.calls[1]?.[1]?.headers);
  const canonical = Object.fromEntries(
    Object.entries(view().contract_identity).sort(([a], [b]) =>
      a < b ? -1 : a > b ? 1 : 0,
    ),
  );
  expect(headers.get("X-AEP-Contract-Identity")).toBe(
    bytesToHex(sha256(new TextEncoder().encode(JSON.stringify(canonical)))),
  );
  expect(headers.get("X-CSRF-Token")).toBe(view().csrf_token);
  expect(headers.has("Idempotency-Key")).toBe(false);
  client.dispose();
});

it.each(["logout", "mutation"] as const)(
  "requires bootstrap and explicit action after %s mismatch",
  async (kind) => {
    let release = "before";
    let reject = true;
    const fetcher = vi.fn(
      async (input: RequestInfo | URL, _init?: RequestInit) =>
        String(input).startsWith("/v1/session")
          ? json(view(release))
          : reject
            ? mismatch()
            : String(input) === "/auth/logout"
              ? new Response(null, { status: 204 })
              : json({ state: "accepted" }),
    );
    const client = createSessionClient(cache(), fetcher);
    await client.bootstrap();
    const action = () =>
      kind === "logout"
        ? client.logout()
        : client.mutate(
            "/v1/tenants/tenant/projects",
            { display_name: "Retained" },
            "explicit-retry-identity",
          );
    await expect(action()).rejects.toBeInstanceOf(ContractMismatchError);
    expect(fetcher).toHaveBeenCalledTimes(2);
    release = "after";
    reject = false;
    await client.bootstrap();
    expect(fetcher).toHaveBeenCalledTimes(3);
    await action();
    expect(fetcher).toHaveBeenCalledTimes(4);
    const first = new Headers(fetcher.mock.calls[1]?.[1]?.headers);
    const second = new Headers(fetcher.mock.calls[3]?.[1]?.headers);
    expect(first.get("X-AEP-Contract-Identity")).not.toBe(
      second.get("X-AEP-Contract-Identity"),
    );
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    client.dispose();
  },
);

it("does not treat ordinary conflict as a release mismatch", async () => {
  const client = createSessionClient(cache(), async (input) =>
    String(input).startsWith("/v1/session")
      ? json(view())
      : json(
          { status: 409, code: "conflict" },
          409,
          "application/problem+json",
        ),
  );
  await client.bootstrap();
  await expect(
    client.mutate("/v1/tenants/tenant/projects", {}, "explicit-retry-identity"),
  ).rejects.not.toBeInstanceOf(ContractMismatchError);
  client.dispose();
});

it.each(["logout", "mutation"] as const)(
  "offers visible reload without replaying rejected %s",
  async (kind) => {
    let bootstraps = 0;
    let mutations = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.startsWith("/v1/session")) {
          bootstraps += 1;
          return json(view(bootstraps > 1 ? "after" : "before"));
        }
        if (init?.method === "POST") {
          mutations += 1;
          return mismatch();
        }
        return json({ items: [], next_cursor: null });
      }),
    );
    render(
      <QueryClientProvider client={cache()}>
        <MemoryRouter>
          <FoundationPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByText("Fixture person");
    if (kind === "mutation") {
      fireEvent.change(screen.getByRole("textbox", { name: /project name/i }), {
        target: { value: "Preserved context" },
      });
      fireEvent.click(screen.getByRole("button", { name: /create project/i }));
    } else fireEvent.click(screen.getByRole("button", { name: /sign out/i }));
    const reload = await screen.findByRole("button", { name: /reload/i });
    expect(mutations).toBe(1);
    expect(bootstraps).toBe(1);
    fireEvent.click(reload);
    await vi.waitFor(() => expect(bootstraps).toBe(2));
    await vi.waitFor(() =>
      expect(
        screen.queryByRole("button", { name: /reload/i }),
      ).not.toBeInTheDocument(),
    );
    expect(mutations).toBe(1);
    if (kind === "mutation")
      expect(
        screen.getByRole("textbox", { name: /project name/i }),
      ).toHaveValue("Preserved context");
  },
);
