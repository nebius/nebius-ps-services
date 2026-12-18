import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { createSessionClient } from "./lib/session";
import {
  modelSession,
  type ModelPermissions,
} from "./test/model-configuration-fixtures";
import { group, page, run, task } from "./test/run-work-fixtures";
import { RunWork } from "./RunWork";

const base = "/v1/tenants/tenant-one/projects/project-one/runs";
const groups = base + "/run-1/groups";
const tasks = groups + "/group-1/tasks";
const rights: ModelPermissions = ["project.view", "project.runs.read"];
const response = (data: unknown) => Response.json(data);
const release: Array<() => void> = [];
afterEach(() => {
  cleanup();
  for (const close of release.splice(0)) close();
});
async function mount(replies: unknown[], permissions = rights) {
  const paths: string[] = [];
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).startsWith("/v1/session?"))
        return response(modelSession(permissions));
      paths.push(String(input));
      if (init?.method && init.method !== "GET")
        throw new Error("Unexpected write");
      const value = await replies.shift();
      return value instanceof Response ? value : response(value);
    },
  );
  const queries = new QueryClient();
  const client = createSessionClient(queries, fetcher);
  const session = await client.bootstrap("project-one");
  release.push(() => client.dispose());
  const ui = render(<RunWork session={session} client={client} />);
  return { client, paths, session, ui, fetcher, queries };
}
async function click(name: string) {
  const button = await screen.findByRole("button", { name });
  expect(button).toBeEnabled();
  fireEvent.click(button);
}
async function openTasks() {
  await click("Load runs");
  await click("Groups for run-1");
  await click("Tasks for group-1");
}

it("reads one authorized page per choice and displays the exact task pins on demand", async () => {
  const { paths } = await mount([
    page([], "r +/?"),
    page([run]),
    page([], "g&"),
    page([group]),
    page([], "t#"),
    page([task]),
  ]);
  expect(paths).toEqual([]);
  await click("Load runs");
  await click("Next runs");
  await click("Groups for run-1");
  await click("Next groups");
  await click("Tasks for group-1");
  await click("Next tasks");
  expect(
    await screen.findByRole("button", { name: "Versions for task-1" }),
  ).toBeVisible();
  expect(screen.queryByText("lint")).toBeNull();
  await click("Versions for task-1");
  expect(screen.getByText("lint")).toBeVisible();
  expect(screen.getByText("3.4.1+build.07")).toBeVisible();
  expect(screen.getByText("d".repeat(64))).toBeVisible();
  expect(screen.getByText("b".repeat(64))).toBeVisible();
  expect(document.body).not.toHaveTextContent("private-");
  expect(document.body).not.toHaveTextContent("r +/?");
  expect(paths).toEqual([
    base + "?limit=10",
    base + "?limit=10&cursor=r%20%2B%2F%3F",
    groups + "?limit=10",
    groups + "?limit=10&cursor=g%26",
    tasks + "?limit=10",
    tasks + "?limit=10&cursor=t%23",
  ]);
});
it.each([["project.view"], ["project.runs.read"]] as const)(
  "explains missing access with only %s",
  async (permission) => {
    const { paths } = await mount([], [permission]);
    expect(screen.queryByRole("button", { name: "Load runs" })).toBeNull();
    expect(screen.getByText(/permission/i)).toBeVisible();
    expect(paths).toEqual([]);
  },
);

it.each([
  { ...run, application_project_id: "foreign" },
  { ...run, tenant_id: "foreign" },
  { ...run, run_id: ".." },
  { ...run, run_id: "x/y" },
  { ...run, case_id: "private-case", case_generation: 1 },
  { ...run, graph_revision: Number.MAX_SAFE_INTEGER + 1 },
  { ...run, other: true },
])("discards unsafe or unauthorized Run data (%#)", async (value) => {
  await mount([page([value])]);
  await click("Load runs");
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(screen.queryByText(run.objective)).toBeNull();
});
it.each([
  { ...group, run_id: "foreign" },
  { ...group, task_group_id: "../other" },
  { ...group, graph_revision: 4 },
  { ...group, task_ids: ["duplicate", "duplicate"] },
])("rejects the wrong group projection (%#)", async (value) => {
  await mount([page([run]), page([value])]);
  await click("Load runs");
  await click("Groups for run-1");
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(screen.queryByText(run.objective)).toBeNull();
});
it.each([
  { ...task, task_group_id: "other" },
  ...[
    { run_id: "other" },
    { tenant_id: "other" },
    { application_project_id: "other" },
    { case_id: "case", generation: 1 },
    { task_id: "other" },
  ].map((fields) => ({ ...task, binding: { ...task.binding, ...fields } })),
  {
    ...task,
    effective_extension_versions: [
      ...task.effective_extension_versions,
      ...task.effective_extension_versions,
    ],
  },
  {
    ...task,
    effective_extension_versions: [
      { ...task.effective_extension_versions[0], artifact_digest: "wrong" },
    ],
  },
])("rejects foreign or ambiguous task pins (%#)", async (value) => {
  await mount([page([run]), page([group]), page([value])]);
  await openTasks();
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(screen.queryByText("task-1")).toBeNull();
});
it("clears prior content after denial and never retries a read automatically", async () => {
  const { paths } = await mount([
    page([run]),
    new Response(null, { status: 403 }),
  ]);
  await click("Load runs");
  await click("Groups for run-1");
  await waitFor(() => expect(screen.queryByText(run.objective)).toBeNull());
  expect(paths).toHaveLength(2);
});
it("fences a response that completes after the page is hidden", async () => {
  let resolve!: (x: unknown) => void;
  const reply = new Promise((r) => {
    resolve = r;
  });
  const { paths } = await mount([reply]);
  await click("Load runs");
  await waitFor(() => expect(paths).toHaveLength(1));
  act(() => {
    window.dispatchEvent(new Event("pagehide"));
  });
  await act(async () => {
    resolve(page([run]));
    await reply;
  });
  expect(screen.queryByText(run.objective)).toBeNull();
  expect(paths).toHaveLength(1);
});

it.each([
  page(Array.from({ length: 11 }, (_, i) => ({ ...run, run_id: "run-" + i }))),
  page([run, { ...run, state: "completed" }]),
  new Response(JSON.stringify(page([run])), {
    status: 202,
    headers: { "content-type": "application/json" },
  }),
])(
  "rejects duplicate identities, overdelivery or non-200 success (%#)",
  async (value) => {
    await mount([value]);
    await click("Load runs");
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByText(run.objective)).toBeNull();
  },
);

it("refuses a repeated continuation and never sends another request on its own", async () => {
  const { paths } = await mount([page([], "same"), page([run], "same")]);
  await click("Load runs");
  await click("Next runs");
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(paths).toHaveLength(2);
});
it("binds case-linked work to the correct generation", async () => {
  const caseRun = { ...run, case_id: "case-one", case_generation: 3 };
  await mount(
    [
      page([caseRun]),
      page([group]),
      page([
        {
          ...task,
          binding: { ...task.binding, case_id: "case-one", generation: 2 },
        },
      ]),
    ],
    [...rights, "case.read"],
  );
  await openTasks();
  expect(await screen.findByRole("alert")).toBeVisible();
});
it("never reuses a cached page or pins for another task or after a session refresh", async () => {
  const second = {
    ...task,
    binding: { ...task.binding, task_id: "task-2" },
    effective_extension_versions: [],
  };
  const { client, queries, paths, fetcher } = await mount([
    page([run]),
    page([group]),
    page([task, second]),
  ]);
  await openTasks();
  await click("Versions for task-1");
  await click("Versions for task-2");
  expect(screen.queryByText("lint")).toBeNull();
  expect(screen.getByText(/No extension versions/)).toBeVisible();
  expect(queries.getQueryCache().getAll()).toHaveLength(0);
  expect(fetcher.mock.calls[1][1]).toMatchObject({
    cache: "no-store",
    redirect: "error",
  });
  await act(async () => {
    await client.bootstrap("project-one");
  });
  expect(screen.queryByText(/No extension versions/)).toBeNull();
  await click("Load runs");
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(paths).toHaveLength(3);
});
it.each(["\u202e1.0", "\ud800", "a\nb", " "])(
  "does not present misleading version text (%#)",
  async (version) => {
    await mount([
      page([run]),
      page([group]),
      page([
        {
          ...task,
          effective_extension_versions: [
            { ...task.effective_extension_versions[0], version },
          ],
        },
      ]),
    ]);
    await openTasks();
    expect(await screen.findByRole("alert")).toBeVisible();
  },
);
it("loads a fresh parent on return without retaining the selected task", async () => {
  const { paths } = await mount([
    page([run]),
    page([group]),
    page([task]),
    page([]),
  ]);
  await openTasks();
  await click("Versions for task-1");
  await click("Back to groups");
  expect(await screen.findByText("No groups on this page.")).toBeVisible();
  expect(screen.queryByText("lint")).toBeNull();
  expect(paths.at(-1)).toBe(groups + "?limit=10");
  expect(screen.getByRole("heading", { name: "Runs" })).toHaveFocus();
});

it("stops only the read and fences a late response after a fresh page", async () => {
  let resolve!: (x: unknown) => void;
  const reply = new Promise((r) => {
    resolve = r;
  });
  const { paths, fetcher } = await mount([
    reply,
    page([{ ...run, objective: "Current objective" }]),
  ]);
  await click("Load runs");
  await click("Stop loading");
  expect(fetcher.mock.calls[1][1]?.signal?.aborted).toBe(true);
  await click("Load runs");
  expect(await screen.findByText("Current objective")).toBeVisible();
  await act(async () => {
    resolve(page([run]));
    await reply;
  });
  expect(screen.queryByText(run.objective)).toBeNull();
  expect(screen.getByText("Current objective")).toBeVisible();
  expect(paths).toEqual([base + "?limit=10", base + "?limit=10"]);
});
