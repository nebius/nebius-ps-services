import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, vi } from "vitest";
import { SupportTickets } from "../SupportTickets";
import { createSessionClient } from "../lib/session";
import { nativeSession } from "./native-profile-fixtures";
import type { WorkspaceContext } from "../ProductLanding";

export const scope = "/t/tenant-one/p/project-one/support";
export const received = {
  schema_version: 1,
  command_id: "command-1",
  case_id: "case-1",
  generation: 1,
  sequence: 1,
  status: "received",
  projection_version: 0,
  workflow_binding_id: "binding",
  run_id: null,
};
export const cancellation = {
  command: { ...received, command_id: "cancel-one", sequence: 2 },
  cancellation_generation: 1,
  fence_committed: true,
  cleanup_pending: true,
  admitted_effects_may_complete: true,
};
export const detail = {
  case_id: "case-1",
  generation: 1,
  objective_revision: 1,
  phase: "received",
  execution_health: "healthy",
  projection_version: 0,
  updated_at: "2026-12-04T00:00:00Z",
  delivery_status: "not_requested",
  cleanup_pending: false,
  events_cursor: "cursor_0123456789",
  steering: null,
  authorization: null,
  application_project_id: "project-one",
  run_id: null,
  investigation_command_id: null,
};
export const json = (
  value: unknown,
  status = 200,
  headers: Record<string, string> = {},
) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...headers,
    },
  });
export const admission = (
  status = 202,
  value: unknown = received,
  location: string | null = "/v1/commands/command-1",
  expiry = "2099-01-01T00:00:00Z",
) =>
  json(value, status, {
    "Idempotency-Key-Expires-At": expiry,
    ...(location === null ? {} : { Location: location }),
  });
type Write = {
  path: string;
  body: unknown;
  key: string | null;
  headers: Headers;
  signal?: AbortSignal | null;
};
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
export async function setup(
  options: {
    path?: string;
    permissions?: string[];
    selected?: string;
    post?: (write: Write, count: number) => Promise<Response>;
    get?: (path: string) => Promise<Response>;
  } = {},
) {
  let session = nativeSession(
    (options.permissions ?? ["chat.use", "case.read"]) as Parameters<
      typeof nativeSession
    >[0],
  );
  const calls: string[] = [],
    writes: Write[] = [];
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, async (input, init) => {
    const path = String(input);
    if (path.startsWith("/v1/session")) return json(session);
    calls.push(path);
    if (init?.method === "POST") {
      const headers = new Headers(init.headers);
      const write = {
        path,
        body: JSON.parse(String(init.body)) as unknown,
        key: headers.get("Idempotency-Key"),
        headers,
        signal: init.signal,
      };
      writes.push(write);
      return options.post ? options.post(write, writes.length) : admission();
    }
    return options.get
      ? options.get(path)
      : json(
          path.startsWith("/v1/commands/")
            ? { ...received, status: "applied", projection_version: 1 }
            : detail,
        );
  });
  clients.push(client);
  await client.bootstrap("project-one");
  let context: WorkspaceContext = {
    client,
    session,
    selected: options.selected ?? "project-one",
    projects: [],
    refreshAccess: async () => {
      session = await client.bootstrap("project-one");
      context = { ...context, session };
      view.rerender(tree());
    },
    refreshTenantAccess: async () => {},
    captureFederationHandoff: () => () => {},
  };
  function tree() {
    return (
      <MemoryRouter initialEntries={[options.path ?? scope]}>
        <Routes>
          <Route element={<Outlet context={context} />}>
            <Route path="/support" element={<SupportTickets />} />
            <Route
              path="/t/:tenantId/p/:projectId/support"
              element={<SupportTickets />}
            />
            <Route
              path="/t/:tenantId/p/:projectId/support/cases/:caseId"
              element={<SupportTickets />}
            />
          </Route>
        </Routes>
      </MemoryRouter>
    );
  }
  const view = render(tree());
  return {
    client,
    calls,
    writes,
    view,
    remount: () => {
      view.unmount();
      return render(tree());
    },
    refresh: context.refreshAccess,
    change: async (permissions: string[]) => {
      session = nativeSession(
        permissions as Parameters<typeof nativeSession>[0],
      );
      await act(context.refreshAccess);
    },
  };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.restoreAllMocks();
});

export const messageReceived = {
  ...received,
  command_id: "message-1",
  sequence: 2,
};
export const messageAdmission = (
  status = 202,
  value: unknown = messageReceived,
  expiry = "2099-01-01T00:00:00Z",
) => admission(status, value, "/v1/commands/message-1", expiry);
export async function sendMessage(message = "  More details\n😀  ") {
  fireEvent.change(screen.getByLabelText("New ticket message"), {
    target: { value: message },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send ticket message" }));
}
