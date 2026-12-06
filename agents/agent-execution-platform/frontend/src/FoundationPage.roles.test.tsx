import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { FoundationPage } from "./FoundationPage";
import { TenantRoles } from "./TenantRoles";
import { federationSession } from "./test/federation-fixtures";

const owners: (() => void)[] = [];
afterEach(() => {
  cleanup();
  owners.splice(0).forEach((close) => close());
  vi.unstubAllGlobals();
});
const json = (value: unknown, status = 200, location?: string) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...(location ? { Location: location } : {}),
    },
  });

it.each([false, true])(
  "fences confirmed role changes despite concurrent shell work, including navigation (refresh fails: %s)",
  async (fails) => {
    let changed = false;
    let releaseRefresh: (() => void) | undefined;
    let createSignal: AbortSignal | null | undefined;
    let roleWrites = 0;
    let reads = 0;
    const rolePath = "/v1/tenants/tenant-one/access/roles";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input), "https://example.invalid").pathname;
        if (path === "/v1/session") {
          if (changed) {
            await new Promise<void>((resolve) => {
              releaseRefresh = resolve;
            });
            if (fails) return json({}, 503);
          }
          return json({
            ...federationSession([
              "tenant.access.manage",
              "tenant.projects.create",
            ]),
            authorization_revision: changed ? 2 : 1,
          });
        }
        if (path === rolePath) {
          if (init?.method === "POST") {
            changed = true;
            roleWrites++;
            return json(
              {
                ...JSON.parse(String(init.body)),
                tenant_id: "tenant-one",
                role_id: "role-created",
                kind: "custom",
                revision: 1,
              },
              200,
              rolePath + "/role-created",
            );
          }
          reads++;
          return json({ items: [], next_cursor: null });
        }
        if (path === "/v1/tenants/tenant-one/projects") {
          if (init?.method === "POST") {
            createSignal = init.signal;
            return new Promise<Response>((_resolve, reject) =>
              init.signal?.addEventListener(
                "abort",
                () => reject(new DOMException("Aborted", "AbortError")),
                { once: true },
              ),
            );
          }
          return json({ items: [], next_cursor: null });
        }
        throw new Error("Unexpected test route");
      }),
    );
    const cache = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const router = createMemoryRouter(
      [
        {
          path: "/",
          element: <FoundationPage />,
          children: [
            { path: "execution", element: <p>Home</p> },
            { path: "t/:tenantId/settings/roles", element: <TenantRoles /> },
          ],
        },
      ],
      { initialEntries: ["/t/tenant-one/settings/roles"] },
    );
    owners.push(() => {
      router.dispose();
      cache.clear();
    });
    render(
      <QueryClientProvider client={cache}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    await screen.findByLabelText("Role name");
    fireEvent.change(screen.getByLabelText("Project name"), {
      target: { value: "Concurrent project" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));
    await waitFor(() => expect(createSignal).toBeDefined());
    fireEvent.change(screen.getByLabelText("Role name"), {
      target: { value: "New role" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Review new role" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm role change" }),
    );
    await waitFor(() => expect(releaseRefresh).toBeDefined());
    expect(createSignal?.aborted).toBe(true);
    expect(roleWrites).toBe(1);
    expect(screen.queryByLabelText("Role name")).not.toBeInTheDocument();
    const initialReads = reads;
    await act(async () => {
      await router.navigate("/execution");
      await router.navigate("/t/tenant-one/settings/roles");
    });
    expect(screen.queryByLabelText("Role name")).not.toBeInTheDocument();
    expect(reads).toBe(initialReads);
    await act(async () => {
      releaseRefresh!();
    });
    if (fails) {
      await screen.findByText(
        "Current tenant access is unavailable. Refresh before continuing.",
      );
      await act(async () => {
        await router.navigate("/execution");
        await router.navigate("/t/tenant-one/settings/roles");
      });
      expect(screen.queryByLabelText("Role name")).not.toBeInTheDocument();
      expect(reads).toBe(initialReads);
    } else {
      await screen.findByLabelText("Role name");
      expect(reads).toBeGreaterThan(initialReads);
    }
    expect(roleWrites).toBe(1);
  },
);
