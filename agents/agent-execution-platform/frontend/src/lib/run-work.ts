import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { SessionView } from "./contracts";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";

type Run = components["schemas"]["Run"];
type Group = components["schemas"]["TaskGroup"];
type Task = components["schemas"]["TaskView"];
export type WorkSelection =
  | { kind: "runs" }
  | { kind: "groups"; run: Run }
  | { kind: "tasks"; run: Run; group: Group };
export type WorkPage =
  | { kind: "runs"; items: Run[]; next: string | null }
  | { kind: "groups"; run: Run; items: Group[]; next: string | null }
  | {
      kind: "tasks";
      run: Run;
      group: Group;
      items: Task[];
      next: string | null;
    };

const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
});
addFormats(ajv);
const compile = <K extends keyof components["schemas"]>(name: K) =>
  ajv.compile<components["schemas"][K]>({ ...schema, $ref: "#/$defs/" + name });
const runs = compile("RunPage");
const groups = compile("TaskGroupPage");
const tasks = compile("TaskViewPage");

const limit = 10;
function requireValid(ok: unknown): asserts ok {
  if (!ok) throw new Error("Unavailable Run projection");
}
function pathId(value: string) {
  requireValid(/^[A-Za-z0-9_-]{1,512}$/.test(value));
  return value;
}
// A displayed version or identifier must remain distinguishable as text.
// Reject ambiguous records instead of trimming or rewriting their pins.
function exactLabel(value: string) {
  requireValid(
    value.trim() === value &&
      !/[\p{Cc}\p{Cs}\p{Bidi_Control}\p{Zl}\p{Zp}]/u.test(value),
  );
}
function distinct(ids: string[]) {
  requireValid(new Set(ids).size === ids.length);
}
function revisions(...values: number[]) {
  requireValid(values.every(Number.isSafeInteger));
}

export function canInspectRuns(session: SessionView) {
  const project = session.project_permissions;
  return (
    session.access_state === "active" &&
    !!session.tenant_id &&
    !!project &&
    project.permissions.includes("project.view") &&
    project.permissions.includes("project.runs.read")
  );
}

function checkRun(session: SessionView, run: Run) {
  requireValid(
    run.tenant_id === session.tenant_id &&
      run.application_project_id ===
        session.project_permissions?.application_project_id &&
      (run.case_id === null ||
        session.project_permissions.permissions.includes("case.read")),
  );
  pathId(run.run_id);
  exactLabel(run.agent_definition_id);
  revisions(
    run.graph_revision,
    run.objective_revision,
    run.agent_revision,
    run.projection_version,
    run.case_generation ?? 0,
  );
}
function checkGroup(run: Run, group: Group) {
  pathId(group.task_group_id);
  requireValid(
    group.run_id === run.run_id && group.graph_revision === run.graph_revision,
  );
}

export function workPath(
  session: SessionView,
  selection: WorkSelection,
  cursor: string | null,
) {
  requireValid(canInspectRuns(session));
  let path =
    "/v1/tenants/" +
    pathId(session.tenant_id!) +
    "/projects/" +
    pathId(session.project_permissions!.application_project_id) +
    "/runs";
  if (selection.kind !== "runs") {
    checkRun(session, selection.run);
    path += "/" + selection.run.run_id + "/groups";
    if (selection.kind === "tasks") {
      checkGroup(selection.run, selection.group);
      path += "/" + selection.group.task_group_id + "/tasks";
    }
  }
  return (
    path +
    "?limit=" +
    limit +
    (cursor === null ? "" : "&cursor=" + encodeURIComponent(cursor))
  );
}

// Only render a complete, consistent page. Never fill missing pins from the
// installation inventory or substitute the parent Run's bundle for a task's.
export function workPage(
  session: SessionView,
  selection: WorkSelection,
  cursor: string | null,
  value: unknown,
): WorkPage {
  function next(page: { items: unknown[]; next_cursor: string | null }) {
    requireValid(
      page.items.length <= limit &&
        (page.next_cursor === null || page.next_cursor !== cursor),
    );
    return page.next_cursor;
  }
  switch (selection.kind) {
    case "runs":
      requireValid(runs(value));
      distinct(value.items.map((run) => run.run_id));
      for (const run of value.items) checkRun(session, run);
      return { ...selection, items: value.items, next: next(value) };
    case "groups":
      requireValid(groups(value));
      distinct(value.items.map((group) => group.task_group_id));
      for (const group of value.items) checkGroup(selection.run, group);
      return { ...selection, items: value.items, next: next(value) };
    case "tasks": {
      requireValid(tasks(value));
      const { run, group } = selection;
      distinct(value.items.map((task) => task.binding.task_id));
      for (const task of value.items) {
        const b = task.binding;
        requireValid(
          b.tenant_id === run.tenant_id &&
            b.application_project_id === run.application_project_id &&
            b.run_id === run.run_id &&
            b.case_id === run.case_id &&
            b.generation === run.case_generation &&
            task.task_group_id === group.task_group_id &&
            group.task_ids.includes(b.task_id),
        );
        revisions(b.objective_revision, b.execution_epoch);
        exactLabel(b.task_id);
        distinct(task.effective_extension_versions.map((x) => x.component_id));
        for (const pin of task.effective_extension_versions) {
          exactLabel(pin.component_id);
          exactLabel(pin.version);
        }
      }
      return { ...selection, items: value.items, next: next(value) };
    }
  }
}
