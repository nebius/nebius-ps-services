import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { routes } from "./router";
import { nativeSession } from "./test/native-profile-fixtures";
import { supportSelectionPath } from "./lib/support-tickets";

const resources: {
  router: ReturnType<typeof createMemoryRouter>;
  cache: QueryClient;
}[] = [];
const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
afterEach(() => {
  cleanup();
  resources.splice(0).forEach(({ router, cache }) => {
    router.dispose();
    cache.clear();
  });
  vi.unstubAllGlobals();
});
function setup(path: string, failure = false) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "https://app.example");
    calls.push(url.pathname + url.search);
    if (url.pathname === "/v1/session") {
      const project = url.searchParams.get("application_project_id");
      if (project && failure) return json({}, 503);
      return json({
        ...nativeSession(
          ["project.view", "chat.use", "case.read"],
          project ?? "project-one",
        ),
        ...(project === null ? { project_permissions: null } : {}),
      });
    }
    if (url.pathname.endsWith("/projects"))
      return json({
        items: [
          {
            application_project_id: "project-one",
            display_name: "First project",
            status: "provisioning",
            tenant_id: "tenant-one",
            revision: 1,
            authorization_revision: 1,
            creation_receipt_id: "receipt",
            execution_binding_id: null,
            blocking_codes: [],
          },
          {
            application_project_id: "project-two",
            display_name: "Second project",
            status: "provisioning",
            tenant_id: "tenant-one",
            revision: 1,
            authorization_revision: 1,
            creation_receipt_id: "receipt",
            execution_binding_id: null,
            blocking_codes: [],
          },
        ],
        next_cursor: null,
      });
    if (url.pathname.startsWith("/v1/cases/")) return json({}, 503);
    throw new Error("Unexpected Support foundation request");
  });
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  resources.push({ router, cache });
  render(
    <QueryClientProvider client={cache}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, calls };
}
it("preserves the deep ticket locator only after explicit matching project bootstrap", async () => {
  const path = "/t/tenant-one/p/project-one/support/cases/case-1";
  const h = setup(path);
  await screen.findByRole("option", { name: "First project" });
  expect(h.calls.filter((p) => p.startsWith("/v1/cases"))).toEqual([]);
  fireEvent.change(screen.getByLabelText("Project"), {
    target: { value: "project-one" },
  });
  await screen.findByText(/Ticket metadata is unavailable/);
  expect(h.router.state.location.pathname).toBe(path);
  expect(h.calls).toContain("/v1/session?application_project_id=project-one");
  expect(h.calls.filter((p) => p.startsWith("/v1/cases"))).toEqual([
    "/v1/cases/case-1",
  ]);
});
it("drops a ticket locator on an explicit project change and keeps Support selected", async () => {
  const h = setup("/t/tenant-one/p/project-one/support/cases/case-1");
  await screen.findByRole("option", { name: "Second project" });
  fireEvent.change(screen.getByLabelText("Project"), {
    target: { value: "project-two" },
  });
  await screen.findByLabelText("Ticket message");
  expect(h.router.state.location.pathname).toBe(
    "/t/tenant-one/p/project-two/support",
  );
  expect(h.calls.some((p) => p.startsWith("/v1/cases"))).toBe(false);
  expect(
    screen.queryByRole("region", { name: "Native integration drafts" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("region", { name: "Project model configurations" }),
  ).not.toBeInTheDocument();
});
it("does not expose ticket data after failed matching bootstrap", async () => {
  const h = setup("/t/tenant-one/p/project-one/support/cases/case-1", true);
  await screen.findByRole("option", { name: "First project" });
  fireEvent.change(screen.getByLabelText("Project"), {
    target: { value: "project-one" },
  });
  await screen.findByText("Project access is unavailable.");
  expect(h.calls.some((p) => p.startsWith("/v1/cases"))).toBe(false);
});
it("keeps the unscoped Support overview free of AEP editors", async () => {
  setup("/support");
  await screen.findByRole("option", { name: "First project" });
  expect(
    screen.getByText(/Choose the matching authorized project/),
  ).toBeInTheDocument();
  expect(screen.queryByLabelText("Ticket message")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("region", { name: "Project model configurations" }),
  ).not.toBeInTheDocument();
});
it("keeps execution routing unchanged after project selection", async () => {
  const h = setup("/execution");
  await screen.findByRole("option", { name: "First project" });
  fireEvent.change(screen.getByLabelText("Project"), {
    target: { value: "project-one" },
  });
  await waitFor(() =>
    expect(h.router.state.location.pathname).toBe(
      "/t/tenant-one/p/project-one/execution",
    ),
  );
  expect(
    screen.queryByRole("region", { name: "Support tickets" }),
  ).not.toBeInTheDocument();
});
it("preserves an encoded scope only after exact authoritative comparison", () => {
  const session = {
    ...nativeSession(["case.read"], "项目"),
    tenant_id: "tenant é",
  };
  const path = "/t/tenant%20%C3%A9/p/%E9%A1%B9%E7%9B%AE/support/cases/case-1";
  expect(supportSelectionPath(path, session, "项目")).toBe(path);
  expect(
    supportSelectionPath(path, { ...session, tenant_id: "other" }, "项目"),
  ).toBe("/t/other/p/%E9%A1%B9%E7%9B%AE/support");
});
