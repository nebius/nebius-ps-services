import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter, useOutletContext } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { FoundationPage } from "./FoundationPage";
import { ProjectLifecycle } from "./ProjectLifecycle";
import type { WorkspaceContext } from "./ProductLanding";
import type { Project, Receipt } from "./lib/contracts";
import {
  lifecycleBinding,
  lifecycleReceiptPath,
} from "./lib/project-lifecycle";
import type { LifecycleCommand } from "./lib/project-lifecycle";
import { federationSession } from "./test/federation-fixtures";

const scope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const api = "/v1/tenants/tenant-one/projects";
const ui = "/t/tenant-one/p/project-one";
const owners: (() => void)[] = [];
afterEach(() => {
  cleanup();
  owners.splice(0).forEach((close) => close());
  vi.unstubAllGlobals();
});
function json(value: unknown, status = 200, location?: string) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...(location ? { Location: location } : {}),
    },
  });
}
function ProtectedContent() {
  const { session, client } = useOutletContext<WorkspaceContext>();
  return session ? (
    <>
      <p>Protected project content</p>
      <button
        onClick={() =>
          void client
            .query(["delayed-content"], "/v1/delayed-content")
            .catch(() => undefined)
        }
      >
        Load delayed content
      </button>
    </>
  ) : null;
}
async function setup() {
  let project: Project = {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    display_name: "Selected project",
    status: "provisioning",
    revision: 2,
    authorization_revision: 3,
    creation_receipt_id: "created",
    execution_binding_id: null,
    blocking_codes: [],
  };
  let blockedBootstrap: (() => void) | undefined;
  let delayedResponse: ((value: Response) => void) | undefined;
  let delayedSignal: AbortSignal | null | undefined;
  let createSignal: AbortSignal | null | undefined;
  const writes: LifecycleCommand[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "https://example.invalid");
      if (url.pathname === "/v1/session") {
        if (project.status === "suspended")
          await new Promise<void>((resolve) => {
            blockedBootstrap = resolve;
          });
        const session = federationSession([
          "tenant.access.manage",
          "tenant.projects.create",
        ]);
        session.authorization_revision = project.status === "suspended" ? 2 : 1;
        if (url.searchParams.get("application_project_id") === scope.project)
          session.project_permissions = {
            application_project_id: scope.project,
            authorization_revision: project.authorization_revision,
            permissions: [
              "project.view",
              "project.lifecycle.manage",
              "project.access.manage",
            ],
          };
        return json(session);
      }
      if (url.pathname === api && init?.method === "POST") {
        createSignal = init.signal;
        return new Promise<Response>(() => {});
      }
      if (url.pathname === api)
        return json({ items: [project], next_cursor: null });
      if (url.pathname === api + "/project-one") return json(project);
      if (url.pathname === "/v1/delayed-content") {
        delayedSignal = init?.signal;
        return new Promise<Response>((resolve) => {
          delayedResponse = resolve;
        });
      }
      if (url.pathname === api + "/project-one/lifecycle") {
        const body = JSON.parse(String(init?.body)) as LifecycleCommand;
        writes.push(body);
        project = {
          ...project,
          status: "suspended",
          revision: 3,
          authorization_revision: 4,
        };
        const receipt: Receipt = {
          tenant_id: scope.tenant,
          application_project_id: scope.project,
          requester_id: scope.principal,
          receipt_id: "result",
          operation: "suspend",
          state: "suspended",
          expected_project_revision: 3,
          expected_authorization_revision: 4,
          request_digest: lifecycleBinding(scope, body).requestDigest,
          blocking_codes: [],
          bootstrap_assignment_ids: [],
        };
        return json(receipt, 202, lifecycleReceiptPath(scope, "result"));
      }
      throw new Error("Unexpected shell fixture route");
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
          { path: "execution", element: <ProtectedContent /> },
          {
            path: "t/:tenantId/p/:projectId/execution",
            element: <ProtectedContent />,
          },
          {
            path: "t/:tenantId/p/:projectId/support/*",
            element: <ProtectedContent />,
          },
          {
            path: "t/:tenantId/p/:projectId/settings/lifecycle",
            element: <ProjectLifecycle />,
          },
          {
            path: "t/:tenantId/p/:projectId/settings/access",
            element: <p>Authorized membership settings</p>,
          },
        ],
      },
    ],
    { initialEntries: ["/execution"] },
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
  await screen.findByRole("option", { name: "Selected project" });
  fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
    target: { value: scope.project },
  });
  await screen.findByRole("link", { name: "Settings · Project lifecycle" });
  return {
    cache,
    router,
    writes,
    signal: () => delayedSignal,
    createSignal: () => createSignal,
    releaseAccess: () => blockedBootstrap?.(),
    releaseContent: () =>
      delayedResponse?.(json({ confidential: "late project content" })),
    accessPending: () => Boolean(blockedBootstrap),
  };
}

it.each([false, true])(
  "clears cached content and aborts old reads before refreshing suspended access (concurrent create: %s)",
  async (concurrentCreate) => {
    const t = await setup();
    t.cache.setQueryData(["old-content"], {
      confidential: "previous project content",
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Load delayed content" }),
    );
    await waitFor(() => expect(t.signal()).toBeDefined());
    fireEvent.click(
      screen.getByRole("link", { name: "Settings · Project lifecycle" }),
    );
    await screen.findByLabelText("Reason for suspension");
    fireEvent.change(screen.getByLabelText("Reason for suspension"), {
      target: { value: "Maintenance review" },
    });
    if (concurrentCreate) {
      fireEvent.change(screen.getByRole("textbox", { name: "Project name" }), {
        target: { value: "Independent new project" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Create project" }));
      await waitFor(() => expect(t.createSignal()).toBeDefined());
    }
    fireEvent.click(screen.getByRole("button", { name: "Review suspension" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm suspension" }));
    await waitFor(() => expect(t.accessPending()).toBe(true));
    expect(t.signal()?.aborted).toBe(true);
    if (concurrentCreate) expect(t.createSignal()?.aborted).toBe(true);
    expect(t.cache.getQueryData(["old-content"])).toBeUndefined();
    expect(
      screen.queryByLabelText("Reason for suspension"),
    ).not.toBeInTheDocument();
    await act(async () => {
      t.releaseContent();
      t.releaseAccess();
    });
    await screen.findByText("Current status: suspended");
    expect(t.writes).toHaveLength(1);
    expect(
      JSON.stringify(
        t.cache
          .getQueryCache()
          .getAll()
          .map((query) => query.state.data),
      ),
    ).not.toContain("late project content");
    for (const path of [
      "execution",
      "support",
      "support/cases/case-one",
      "SUPPORT",
      "SuPpOrT/CASES/case-one",
      "EXECUTION",
    ]) {
      await act(async () => {
        await t.router.navigate(`${ui}/${path}`);
      });
      expect(
        screen.getByRole("heading", { name: "Project suspended" }),
      ).toBeVisible();
      expect(
        screen.queryByText("Protected project content"),
      ).not.toBeInTheDocument();
    }
    await act(async () => {
      await t.router.navigate(`${ui}/settings/access`);
    });
    expect(screen.getByText("Authorized membership settings")).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Settings · Project lifecycle" }),
    ).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Settings · Tenant members" }),
    ).toBeVisible();
  },
);
