import type { components } from "../lib/generated/api";

export const run = {
  run_id: "run-1",
  tenant_id: "tenant-one",
  application_project_id: "project-one",
  case_id: null,
  case_generation: null,
  objective: "Check the rollout",
  objective_revision: 2,
  graph_revision: 3,
  state: "active",
  cancellation_generation: 0,
  budget_ledger_id: "budget-1",
  effective_bundle_digest: "a".repeat(64),
  projection_version: 4,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:01:00Z",
  result_artifact_id: null,
  agent_definition_id: "agent-one",
  agent_revision: 5,
  execution_snapshot_id: "snapshot-one",
  events_cursor: "private-stream-cursor",
  cleanup_pending: false,
  wait_reason: null,
  authorization: null,
  steering: null,
  control_revision: 1,
} satisfies components["schemas"]["Run"];

export const group = {
  task_group_id: "group-1",
  run_id: run.run_id,
  graph_revision: run.graph_revision,
  task_ids: ["task-1", "task-2"],
  dependency_group_ids: ["earlier"],
  budget_reservation_id: "private-reservation",
  state: "active",
} satisfies components["schemas"]["TaskGroup"];

export const task = {
  binding: {
    tenant_id: run.tenant_id,
    application_project_id: run.application_project_id,
    run_id: run.run_id,
    case_id: null,
    generation: null,
    task_id: "task-1",
    objective_revision: 2,
    execution_epoch: 1,
    recovery_generation: "recovery-1",
    principal_id: "private-worker",
    audience_id: "private-audience",
    project_authorization_revision: 1,
  },
  task_group_id: group.task_group_id,
  state: "running",
  last_progress_at: null,
  reported_outcome: "private-unverified-result",
  verified: false,
  cleanup_pending: true,
  authorization: null,
  permission_review_id: null,
  assignment_digest: "c".repeat(64),
  effective_bundle_digest: "b".repeat(64),
  effective_extension_versions: [
    {
      component_id: "lint",
      version: "3.4.1+build.07",
      artifact_digest: "d".repeat(64),
    },
  ],
} satisfies components["schemas"]["TaskView"];

export function page(items: unknown[], next_cursor: string | null = null) {
  return { items, next_cursor };
}
