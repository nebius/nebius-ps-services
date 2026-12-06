import { useEffect, useState } from "react";
import type { SessionView } from "./lib/contracts";
import type { createSessionClient } from "./lib/session";
import { validateWorkspace } from "./lib/workspaces";
import type { CloudWorkspace, WorkspaceScope } from "./lib/workspaces";
import {
  validateWorkspaceCapabilitySelection,
  validateWorkspaceMembership,
  workspaceMetadataPath,
} from "./lib/workspace-metadata";
import type {
  WorkspaceCapabilitySelection,
  WorkspaceMembership,
} from "./lib/workspace-metadata";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  scope: WorkspaceScope;
  workspace: CloudWorkspace;
};
type Read<T> =
  { state: "loading" | "unavailable" } | { state: "ready"; value: T };

export function WorkspaceAccess(props: Props) {
  const { session, scope, workspace } = props;
  if (
    session.access_state !== "active" ||
    session.principal_id !== scope.principal ||
    session.tenant_id !== scope.tenant ||
    session.project_permissions?.application_project_id !== scope.project ||
    !session.project_permissions.permissions.includes("project.workspaces.read")
  )
    return null;
  try {
    validateWorkspace(workspace, scope, workspace.cloud_workspace_id);
  } catch {
    return <p>Workspace access and saved selections are unavailable.</p>;
  }
  return (
    <AccessDetails
      key={JSON.stringify([
        scope.tenant,
        scope.project,
        scope.principal,
        workspace.cloud_workspace_id,
        workspace.capability_selection_revision,
        workspace.lifecycle_revision,
        session.authorization_revision,
        session.project_permissions.authorization_revision,
      ])}
      {...props}
    />
  );
}

function AccessDetails({ client, session, scope, workspace }: Props) {
  const [data, setData] = useState<{
    session: SessionView;
    members: Read<WorkspaceMembership>;
    selection: Read<WorkspaceCapabilitySelection>;
  }>({
    session,
    members: { state: "loading" },
    selection: { state: "loading" },
  });
  const identity = workspace.cloud_workspace_id;
  const revision = workspace.capability_selection_revision;
  const { tenant, project, principal } = scope;
  useEffect(() => {
    let current = true;
    const abort = new AbortController();
    const binding = { tenant, project, principal };
    setData({
      session,
      members: { state: "loading" },
      selection: { state: "loading" },
    });
    const unregister = client.registerTeardown(() => {
      current = false;
      abort.abort();
      setData({
        session,
        members: { state: "unavailable" },
        selection: { state: "unavailable" },
      });
    });
    async function read(part: "members" | "capability-selection") {
      const field = part === "members" ? "members" : "selection";
      try {
        const result = await client.query(
          ["workspace-metadata", identity, revision, part],
          workspaceMetadataPath(binding, identity, part),
          abort.signal,
        );
        if (result.status !== 200)
          throw new Error("Unexpected metadata status");
        const value =
          part === "members"
            ? validateWorkspaceMembership(result.value, binding, identity)
            : validateWorkspaceCapabilitySelection(
                result.value,
                binding,
                identity,
                revision,
              );
        if (current && !abort.signal.aborted)
          setData((old) => ({ ...old, [field]: { state: "ready", value } }));
      } catch {
        if (current && !abort.signal.aborted)
          setData((old) => ({ ...old, [field]: { state: "unavailable" } }));
      }
    }
    void read("members");
    void read("capability-selection");
    return () => {
      current = false;
      abort.abort();
      unregister();
    };
  }, [client, session, tenant, project, principal, identity, revision]);
  const members =
    data.session === session ? data.members : { state: "loading" as const };
  const selection =
    data.session === session ? data.selection : { state: "loading" as const };
  return (
    <>
      <section aria-label="Workspace access">
        <h5>Workspace access</h5>
        {members.state === "loading" && <p>Loading workspace access…</p>}
        {members.state === "unavailable" && (
          <p>
            Workspace access is unavailable. Refresh current access and select
            the workspace again.
          </p>
        )}
        {members.state === "ready" && (
          <>
            <p>Membership revision {members.value.revision}</p>
            {members.value.members.length === 0 ? (
              <p>No saved members.</p>
            ) : (
              <ul>
                {members.value.members.map((member) => (
                  <li key={member.principal_id}>
                    {member.principal_id === principal
                      ? "You"
                      : member.principal_id}{" "}
                    — {member.role}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>
      <section aria-label="Saved capability selection">
        <h5>Saved capability selection</h5>
        <p>
          These saved requests do not guarantee that tools or connections are
          available at runtime.
        </p>
        {selection.state === "loading" && <p>Loading saved selections…</p>}
        {selection.state === "unavailable" && (
          <p>
            Saved selections are unavailable. Refresh current access and select
            the workspace again.
          </p>
        )}
        {selection.state === "ready" && (
          <>
            <p>Selection revision {selection.value.revision}</p>
            <h6>Requested installations</h6>
            {selection.value.installation_ids.length === 0 ? (
              <p>No saved installation requests.</p>
            ) : (
              <ul>
                {selection.value.installation_ids.map((id) => (
                  <li key={id}>{id}</li>
                ))}
              </ul>
            )}
            <h6>Requested tool components</h6>
            {selection.value.tool_selections.length === 0 ? (
              <p>No saved tool component requests.</p>
            ) : (
              <ul>
                {selection.value.tool_selections.map((tool, index) => (
                  <li key={index}>
                    <dl>
                      <dt>Installation</dt>
                      <dd>{tool.installation_id}</dd>
                      <dt>Component</dt>
                      <dd>{tool.component_id}</dd>
                      <dt>Operations</dt>
                      <dd>
                        {tool.operation_ids.length
                          ? tool.operation_ids.join(", ")
                          : "No explicit operations saved"}
                      </dd>
                      <dt>Target scopes</dt>
                      <dd>
                        {tool.target_scope_ids.length
                          ? tool.target_scope_ids.join(", ")
                          : "No explicit target scopes saved"}
                      </dd>
                      <dt>Connection</dt>
                      <dd>
                        {tool.connection_binding ? (
                          <>
                            {tool.connection_binding.connection_id},
                            configuration revision{" "}
                            {tool.connection_binding.configuration_revision},{" "}
                            {tool.connection_binding.principal_binding ===
                            "current_user"
                              ? "current user"
                              : "project service"}
                          </>
                        ) : (
                          "No connection binding saved"
                        )}
                      </dd>
                    </dl>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>
    </>
  );
}
