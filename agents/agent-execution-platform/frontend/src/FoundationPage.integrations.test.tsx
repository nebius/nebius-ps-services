import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { routes } from "./router";
import { nativeSession } from "./test/native-profile-fixtures";

const resources: {
  router: ReturnType<typeof createMemoryRouter>;
  cache: QueryClient;
}[] = [];
const json = (value: unknown) =>
  new Response(JSON.stringify(value), {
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
function setup(path: string) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "https://app.example");
    calls.push(url.pathname + url.search);
    if (url.pathname === "/v1/session") {
      const project = url.searchParams.get("application_project_id");
      return json({
        ...nativeSession(
          [
            "project.view",
            "chat.use",
            "case.read",
            "project.integrations.manage",
            "project.credentials.manage",
          ],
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
        ],
        next_cursor: null,
      });
    throw new Error("Unexpected integration shell request");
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
  return calls;
}
it("mounts administration forms only after explicit AEP project selection", async () => {
  const calls = setup("/execution");
  await screen.findByRole("option", { name: "First project" });
  expect(
    screen.queryByRole("region", { name: "Integration identity intents" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("region", { name: "Connection reservations" }),
  ).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Project"), {
    target: { value: "project-one" },
  });
  await screen.findByRole("region", { name: "Integration identity intents" });
  await screen.findByRole("region", { name: "Connection reservations" });
  expect(calls.some((path) => path.includes("agent-administration"))).toBe(
    false,
  );
});
it("keeps AEP administration forms out of Support even for their authors", async () => {
  const calls = setup("/support");
  await screen.findByRole("option", { name: "First project" });
  fireEvent.change(screen.getByLabelText("Project"), {
    target: { value: "project-one" },
  });
  await screen.findByLabelText("Ticket message");
  expect(
    screen.queryByRole("region", { name: "Integration identity intents" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("region", { name: "Connection reservations" }),
  ).not.toBeInTheDocument();
  expect(calls.some((path) => path.includes("agent-administration"))).toBe(
    false,
  );
});
