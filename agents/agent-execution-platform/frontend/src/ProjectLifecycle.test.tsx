import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter, Outlet } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, expect, it, vi } from "vitest";
import { ProjectLifecycle } from "./ProjectLifecycle";
import type { Project, Receipt } from "./lib/contracts";
import { createSessionClient } from "./lib/session";
import { federationSession } from "./test/federation-fixtures";
import {
  lifecycleBinding,
  lifecycleReceiptPath,
} from "./lib/project-lifecycle";
import type { LifecycleCommand } from "./lib/project-lifecycle";

const scope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const path = "/v1/tenants/tenant-one/projects/project-one";
const route = "/t/tenant-one/p/project-one/settings/lifecycle";
const project: Project = {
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
type Write = { body: LifecycleCommand; key: string | null };
const owners: (() => void)[] = [];
afterEach(() => {
  cleanup();
  owners.splice(0).forEach((close) => close());
});
function json(value: unknown, status = 200, location?: string, retry = false) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(location ? { Location: location } : {}),
      ...(retry
        ? { "Idempotency-Key-Expires-At": "2099-01-01T00:00:00Z" }
        : {}),
    },
  });
}
function receipt(
  body: LifecycleCommand,
  changes: Partial<Receipt> = {},
): Receipt {
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    requester_id: scope.principal,
    request_digest: lifecycleBinding(scope, body).requestDigest,
    receipt_id: "result",
    expected_project_revision: 3,
    expected_authorization_revision: 4,
    operation: "suspend",
    state: "suspended",
    bootstrap_assignment_ids: [],
    blocking_codes: [],
    ...changes,
  };
}
async function setup(
  options: {
    authority?: "tenant" | "project" | "none";
    post?: (write: Write, count: number) => Response | Promise<Response>;
    poll?: () => Response;
    currentProject?: Project;
  } = {},
) {
  const queries = new QueryClient(),
    writes: Write[] = [];
  const session = federationSession(
    options.authority === "tenant" ? ["tenant.projects.manage"] : [],
  );
  session.project_permissions = {
    application_project_id: scope.project,
    authorization_revision: 3,
    permissions:
      options.authority === "none" || options.authority === "tenant"
        ? []
        : ["project.lifecycle.manage"],
  };
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith("/v1/session")) return json(session);
      if (url === path) return json(options.currentProject ?? project);
      if (url === path + "/lifecycle") {
        const write = {
          body: JSON.parse(String(init?.body)) as LifecycleCommand,
          key: new Headers(init?.headers).get("Idempotency-Key"),
        };
        writes.push(write);
        return options.post
          ? options.post(write, writes.length)
          : json(
              receipt(write.body),
              202,
              lifecycleReceiptPath(scope, "result"),
              true,
            );
      }
      if (url === lifecycleReceiptPath(scope, "result") && options.poll)
        return options.poll();
      throw new Error("Unexpected fixture route");
    },
  );
  const client = createSessionClient(queries, fetcher);
  await client.bootstrap(scope.project);
  const refreshAccess = vi.fn(async () => {});
  const context = {
    client,
    session,
    selected: scope.project,
    projects: [project],
    refreshAccess,
  };
  const router = createMemoryRouter(
    [
      {
        element: <Outlet context={context} />,
        children: [
          {
            path: "/t/:tenantId/p/:projectId/settings/lifecycle",
            element: <ProjectLifecycle />,
          },
          { path: "/away", element: <p>Away</p> },
        ],
      },
    ],
    { initialEntries: [route] },
  );
  owners.push(() => {
    router.dispose();
    client.dispose();
    queries.clear();
  });
  render(
    <QueryClientProvider client={queries}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  if (options.currentProject)
    await waitFor(() => expect(refreshAccess).toHaveBeenCalledOnce());
  else if (options.authority !== "none")
    await screen.findByText("Current status: provisioning");
  return { writes, client, router, refreshAccess, session, fetcher };
}
async function submit() {
  fireEvent.change(screen.getByLabelText("Reason for suspension"), {
    target: { value: "Review 🌱" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review suspension" }));
  expect(
    screen.getByRole("group", { name: "Review project suspension" }),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Confirm suspension" }));
}

it.each(["project", "tenant"] as const)(
  "reviews and confirms suspension using %s authority",
  async (authority) => {
    const t = await setup({ authority });
    await submit();
    await waitFor(() => expect(t.refreshAccess).toHaveBeenCalledOnce());
    expect(t.writes).toHaveLength(1);
    expect(t.writes[0].body).toEqual({
      expected_revision: 2,
      expected_authorization_revision: 3,
      operation: "suspend",
      reason: "Review 🌱",
    });
    expect(t.client.projectLifecycle(scope.project)).toBeNull();
  },
);
it("does not load or offer lifecycle commands without authority", async () => {
  const t = await setup({ authority: "none" });
  expect(
    screen.queryByLabelText("Reason for suspension"),
  ).not.toBeInTheDocument();
  expect(t.fetcher).toHaveBeenCalledTimes(1);
});
it.each(["failed", "fenced"] as const)(
  "treats terminal %s receipts as refusal",
  async (state) => {
    const t = await setup({
      post: ({ body }) =>
        json(
          receipt(body, {
            state,
            expected_project_revision: 2,
            expected_authorization_revision: 3,
            blocking_codes: ["refused"],
          }),
          202,
          lifecycleReceiptPath(scope, "result"),
        ),
    });
    await submit();
    await screen.findByText(/Suspension was refused/);
    expect(t.refreshAccess).not.toHaveBeenCalled();
    expect(t.client.projectLifecycle(scope.project)).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Confirm suspension" }),
    ).not.toBeInTheDocument();
  },
);
it("retains exact body and key for an explicit retry after a malformed response", async () => {
  const t = await setup({
    post: ({ body }, count) =>
      json(
        count === 1 ? {} : receipt(body),
        202,
        lifecycleReceiptPath(scope, "result"),
        true,
      ),
  });
  await submit();
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Retry same suspension request",
    }),
  );
  await waitFor(() => expect(t.refreshAccess).toHaveBeenCalledOnce());
  expect(t.writes).toHaveLength(2);
  expect(t.writes[1]).toEqual(t.writes[0]);
});
it("retains unknown outcome across remount and reconciles only its bound receipt", async () => {
  let bound: Receipt | undefined;
  const t = await setup({
    post: ({ body }) => {
      bound = receipt(body);
      return json({}, 202, lifecycleReceiptPath(scope, "result"), true);
    },
    poll: () => json(bound),
  });
  await submit();
  await screen.findByRole("button", { name: "Retry same suspension request" });
  await act(async () => {
    await t.router.navigate("/away");
  });
  expect(screen.getByText("Away")).toBeVisible();
  await act(async () => {
    await t.router.navigate(route);
  });
  await screen.findByText("Current status: provisioning");
  expect(
    screen.queryByLabelText("Reason for suspension"),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Retry same suspension request" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Check suspension receipt" }),
  );
  await waitFor(() => expect(t.refreshAccess).toHaveBeenCalledOnce());
  expect(t.writes).toHaveLength(1);
});
it("cannot manufacture retry permission when a response arrives after pagehide", async () => {
  let complete: ((r: Response) => void) | undefined;
  const t = await setup({
    post: () =>
      new Promise<Response>((resolve) => {
        complete = resolve;
      }),
  });
  await submit();
  await waitFor(() => expect(complete).toBeDefined());
  fireEvent(window, new Event("pagehide"));
  await act(async () =>
    complete!(json({}, 202, lifecycleReceiptPath(scope, "result"), true)),
  );
  await screen.findByText(/could not be confirmed/);
  expect(
    screen.queryByRole("button", { name: "Retry same suspension request" }),
  ).not.toBeInTheDocument();
  expect(t.client.projectLifecycle(scope.project)).not.toBeNull();
});
it("does not clear an unknown operation when a retry loses authority", async () => {
  const t = await setup({
    post: (_write, count) =>
      count === 1
        ? json({}, 202, lifecycleReceiptPath(scope, "result"), true)
        : json({}, 403),
  });
  await submit();
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Retry same suspension request",
    }),
  );
  await waitFor(() => expect(t.writes).toHaveLength(2));
  await act(async () => {
    await t.client.bootstrap(scope.project);
  });
  expect(t.client.projectLifecycle(scope.project)).not.toBeNull();
});
it("refreshes the shell when current metadata observes suspension", async () => {
  const t = await setup({
    currentProject: {
      ...project,
      status: "suspended",
      revision: 3,
      authorization_revision: 4,
    },
  });
  expect(t.refreshAccess).toHaveBeenCalledOnce();
  expect(t.writes).toHaveLength(0);
  expect(
    screen.queryByRole("button", { name: "Review suspension" }),
  ).not.toBeInTheDocument();
});
