import type {
  AccessAssignment,
  AccessContracts,
  AccessGroup,
  AccessRole,
} from "./lib/project-access";
import type { TenantCommand, TenantProject } from "./lib/tenant-membership";

export type TenantRoleReview = {
  command: Extract<TenantCommand, { kind: "grant" | "revoke" }>;
  role: AccessRole;
  project: TenantProject | null;
};

// Presentation only: TenantMembership owns every query, review and command.
export function TenantRoleAssignmentsView({
  group,
  roles,
  assignments,
  projects,
  roleNames,
  projectNames,
  selectedRole,
  selectedProject,
  review,
  message,
  busy,
  blocked,
  onLoad,
  onRole,
  onProject,
  onReviewGrant,
  onReviewRevoke,
  onSubmit,
}: {
  group: AccessGroup;
  roles: AccessContracts["AccessRolePage"] | null;
  assignments: AccessContracts["AccessRoleAssignmentPage"] | null;
  projects: { items: TenantProject[]; next_cursor: string | null } | null;
  roleNames: ReadonlyMap<string, AccessRole>;
  projectNames: ReadonlyMap<string, TenantProject>;
  selectedRole: AccessRole | null;
  selectedProject: TenantProject | null;
  review: TenantRoleReview | null;
  message: string;
  busy: boolean;
  blocked: boolean;
  onLoad: (
    kind: "roles" | "assignments" | "projects",
    after: string | null,
  ) => void;
  onRole: (id: string) => void;
  onProject: (id: string) => void;
  onReviewGrant: () => void;
  onReviewRevoke: (assignment: AccessAssignment) => void;
  onSubmit: () => void;
}) {
  const listed = assignments?.items.filter(
    (item) => item.group_id === group.group_id,
  );
  return (
    <section aria-label="Tenant group roles">
      <h3>Roles for {group.name}</h3>
      <p>
        Roles apply to this tenant or to one named project. These assignments do
        not describe a person's effective rights.
      </p>
      {message && <p role="status">{message}</p>}
      <button
        type="button"
        disabled={busy}
        onClick={() => onLoad("roles", null)}
      >
        Load roles
      </button>
      <ul aria-label="Assignable roles">
        {roles?.items.map((role) => (
          <li key={role.role_id}>
            <button
              type="button"
              disabled={blocked}
              onClick={() => onRole(role.role_id)}
            >
              Use role {role.name}
            </button>
            <span> · {role.scope}</span>
            <details>
              <summary>Role details for {role.name}</summary>
              <p>Role identifier: {role.role_id}</p>
              <p>Permissions: {role.permissions.join(", ")}</p>
            </details>
          </li>
        ))}
      </ul>
      <button
        type="button"
        disabled={busy || !roles?.next_cursor}
        onClick={() => {
          if (roles?.next_cursor) onLoad("roles", roles.next_cursor);
        }}
      >
        Next roles
      </button>
      {selectedRole && (
        <p>
          Selected role: {selectedRole.name} · {selectedRole.scope}
        </p>
      )}
      <h4>Project choices</h4>
      <p>
        Only projects returned by your current project access can be selected.
        This choice does not change the project open elsewhere. Tenant roles
        need no project.
      </p>
      <button
        type="button"
        disabled={busy}
        onClick={() => onLoad("projects", null)}
      >
        Load project choices
      </button>
      {projects && projects.items.length === 0 && (
        <p>
          No named projects are available on this page. Project actions need a
          visible named target; tenant roles remain available.
        </p>
      )}
      <ul aria-label="Role target projects">
        {projects?.items.map((project) => (
          <li key={project.application_project_id}>
            <button
              type="button"
              disabled={blocked || selectedRole?.scope !== "project"}
              onClick={() => onProject(project.application_project_id)}
            >
              Target project {project.display_name}
            </button>
            <span> · {project.status}</span>
            <details>
              <summary>Project details for {project.display_name}</summary>
              <p>Project identifier: {project.application_project_id}</p>
            </details>
          </li>
        ))}
      </ul>
      <button
        type="button"
        disabled={busy || !projects?.next_cursor}
        onClick={() => {
          if (projects?.next_cursor) onLoad("projects", projects.next_cursor);
        }}
      >
        Next project choices
      </button>
      {selectedRole?.scope === "project" && selectedProject && (
        <p>Selected project target: {selectedProject.display_name}</p>
      )}
      <button
        type="button"
        disabled={
          blocked ||
          !selectedRole ||
          (selectedRole.scope === "project" && !selectedProject)
        }
        onClick={onReviewGrant}
      >
        Review role grant
      </button>
      <h4>Current assignment page</h4>
      <button
        type="button"
        disabled={busy}
        onClick={() => onLoad("assignments", null)}
      >
        Load role assignments
      </button>
      <p>
        {assignments
          ? `Showing ${listed?.length ?? 0} assignments for this group from a tenant-wide page of ${assignments.items.length}.`
          : "Assignment page not loaded."}{" "}
        A page is not a complete inventory. Load relevant role and project pages
        to resolve names; only the 200 most recently discovered names of each
        kind are retained.
      </p>
      <ul aria-label="Tenant group role assignments">
        {listed?.map((assignment) => {
          const role = roleNames.get(assignment.role_id);
          const project = projectNames.get(
            assignment.scope.application_project_id ?? "",
          );
          const resolved =
            role?.scope === assignment.scope.kind &&
            (assignment.scope.kind === "tenant" || project !== undefined);
          return (
            <li key={assignment.assignment_id}>
              <p>
                {role?.name ?? "Unresolved role"} ·{" "}
                {assignment.scope.kind === "tenant"
                  ? "Tenant scope"
                  : `Project: ${project?.display_name ?? "name unavailable"}`}
              </p>
              {!resolved && (
                <p>
                  Load the current named role and project, if applicable, before
                  revoking this assignment.
                </p>
              )}
              <details>
                <summary>Assignment details</summary>
                <p>Assignment identifier: {assignment.assignment_id}</p>
                <p>Role identifier: {assignment.role_id}</p>
                <p>
                  Project identifier:{" "}
                  {assignment.scope.application_project_id ?? "None"}
                </p>
                <p>Revision: {assignment.revision}</p>
              </details>
              <button
                type="button"
                disabled={blocked || !resolved}
                onClick={() => onReviewRevoke(assignment)}
              >
                Review revocation of {role?.name ?? "unresolved role"}
                {project ? ` for ${project.display_name}` : ""}
              </button>
            </li>
          );
        })}
      </ul>
      <button
        type="button"
        disabled={busy || !assignments?.next_cursor}
        onClick={() => {
          if (assignments?.next_cursor)
            onLoad("assignments", assignments.next_cursor);
        }}
      >
        Next role assignments
      </button>
      {review && (
        <section aria-label="Tenant role review">
          <h4>
            {review.command.kind === "grant" ? "Grant" : "Revoke"}{" "}
            {review.role.name}
          </h4>
          <p>Group: {group.name}</p>
          <p>
            {review.project
              ? `Project scope: ${review.project.display_name}`
              : "Tenant scope; no project target."}
          </p>
          <p>Role permissions: {review.role.permissions.join(", ")}</p>
          <p>
            This changes this group's assignment. The server checks current
            authority and administrator protections.
          </p>
          <button type="button" disabled={blocked} onClick={onSubmit}>
            {review.command.kind === "grant" ? "Grant role" : "Revoke role"}
          </button>
        </section>
      )}
    </section>
  );
}
