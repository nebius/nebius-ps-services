import { useOutletContext, useParams } from "react-router";
import { ProfileCatalog } from "./ProfileCatalog";
import { RunWork } from "./RunWork";
import { AgentDrafts } from "./AgentDrafts";
import { ModelConnectionDrafts } from "./ModelConnectionDrafts";
import { ModelConfigurationDrafts } from "./ModelConfigurationDrafts";
import { NativeProfileDrafts } from "./NativeProfileDrafts";
import { WorkspaceMetadata } from "./WorkspaceMetadata";
import { IntegrationIdentityIntents } from "./IntegrationIdentityIntents";
import { ConnectionReservations } from "./ConnectionReservations";
import { ExtensionUpload } from "./ExtensionUpload";
import { ExtensionInstallation } from "./ExtensionInstallation";
import type { Project, SessionView } from "./lib/contracts";
import type { createSessionClient } from "./lib/session";

export type WorkspaceContext = {
  session: SessionView | null;
  selected: string;
  projects: Project[];
  client: ReturnType<typeof createSessionClient>;
  refreshAccess: () => Promise<void>;
  refreshTenantAccess: () => Promise<void>;
  captureFederationHandoff: (
    tenant: string,
    provider: string,
  ) => (
    outcome: "confirmed" | "unconfirmed" | "not-sent",
    accessAlreadyCleared: boolean,
  ) => void;
};

export function areaPath(
  area: "execution" | "support",
  session: SessionView | null,
  selected: string,
) {
  return session?.tenant_id && selected
    ? `/t/${encodeURIComponent(session.tenant_id)}/p/${encodeURIComponent(selected)}/${area}`
    : `/${area}`;
}

export function ProductLanding({ area }: { area?: "execution" | "support" }) {
  const { session, selected, projects, client, refreshAccess } =
    useOutletContext<WorkspaceContext>();
  const { tenantId, projectId } = useParams();
  if (!session) return null;
  const project = projects.find(
    (item) => item.application_project_id === selected,
  );
  const matches =
    !projectId ||
    (tenantId === session.tenant_id &&
      projectId === selected &&
      projectId === session.project_permissions?.application_project_id);
  let status = "Choose a project above to continue.";
  if (session.access_state !== "active")
    status = "Awaiting access assignment. Both areas use your current access.";
  else if (!matches)
    status =
      "This link does not match your current project access. Select an authorized project above to continue.";
  else if (
    selected &&
    !session.project_permissions?.permissions.includes("project.view")
  )
    status = "Project access is unavailable.";
  else if (project)
    status = `Current project: ${project.display_name}. Status: ${project.status.replaceAll("_", " ")}.`;
  return (
    <section className="panel" aria-label="Workspace area">
      <h2>
        {area === "execution"
          ? "Agent Execution"
          : area === "support"
            ? "AI Support"
            : "Your shared workspace"}
      </h2>
      <p role="status">{status}</p>
      <div className="area-grid">
        {area !== "support" && (
          <article>
            <p className="eyebrow">AEP · Agent Execution Platform</p>
            <h3>Agents for your work</h3>
            <p>
              Create cloud agents from a profile catalog. Run one agent,
              multiple independent agents, or a coordinated team with a lead
              agent and selected helpers.
            </p>
            <p className="availability">
              Select a project to browse profiles, save or revise agent drafts,
              or prepare an empty private workspace. Configuration checks,
              activation and starting Runs are coming next.
            </p>
          </article>
        )}
        {area !== "execution" && (
          <article>
            <p className="eyebrow">ASA · AI Support Agent</p>
            <h3>Support from ticket to resolution</h3>
            <p>
              Manage support tickets and cases, investigate infrastructure and
              code, and verify authorized repairs using linked agent Runs.
            </p>
            <p className="availability">
              Coming next: case intake, ticket connections, investigations and
              resolution workflows.
            </p>
          </article>
        )}
      </div>
      {area === "execution" &&
        matches &&
        projectId &&
        project?.tenant_id === session.tenant_id &&
        project?.status === "active" &&
        session.access_state === "active" && (
          <RunWork session={session} client={client} />
        )}
      {matches && session.access_state === "active" && session.tenant_id && (
        <ModelConnectionDrafts
          client={client}
          session={session}
          projectId={
            projectId && project && project.status !== "suspended"
              ? selected
              : null
          }
          refreshAccess={refreshAccess}
        />
      )}
      {area === "execution" &&
        matches &&
        projectId &&
        project &&
        (project.status === "suspended" ||
          !session.project_permissions?.permissions.includes(
            "project.agents.read",
          )) && (
          <p>
            Agent profiles are unavailable with your current project access.
          </p>
        )}
      {area === "execution" &&
        matches &&
        projectId &&
        project &&
        project.status !== "suspended" &&
        session.access_state === "active" &&
        session.project_permissions?.permissions.includes(
          "project.agents.read",
        ) && (
          <div
            key={JSON.stringify([
              session.principal_id,
              session.tenant_id,
              selected,
              session.authorization_revision,
              session.project_permissions.authorization_revision,
            ])}
          >
            <ProfileCatalog
              client={client}
              session={session}
              refreshAccess={refreshAccess}
            />
            <AgentDrafts
              client={client}
              session={session}
              refreshAccess={refreshAccess}
            />
          </div>
        )}
      {area === "execution" &&
        matches &&
        projectId &&
        project &&
        project.status !== "suspended" && (
          <WorkspaceMetadata
            client={client}
            session={session}
            projectId={selected}
            refreshAccess={refreshAccess}
          />
        )}
      {area === "execution" &&
        matches &&
        projectId &&
        project &&
        project.status !== "suspended" &&
        session.tenant_id &&
        session.access_state === "active" && (
          <>
            <ExtensionUpload
              client={client}
              session={session}
              target={{
                kind: "project",
                tenant: session.tenant_id,
                project: selected,
              }}
            />
            <ExtensionInstallation
              client={client}
              session={session}
              target={{
                kind: "project",
                tenant: session.tenant_id,
                project: selected,
              }}
            />
            <IntegrationIdentityIntents
              client={client}
              session={session}
              projectId={selected}
              refreshAccess={refreshAccess}
            />
            <ConnectionReservations
              client={client}
              session={session}
              projectId={selected}
              refreshAccess={refreshAccess}
            />
          </>
        )}
      {matches && projectId && project && project.status !== "suspended" && (
        <>
          <ModelConfigurationDrafts
            client={client}
            session={session}
            projectId={selected}
            refreshAccess={refreshAccess}
          />
          <NativeProfileDrafts
            client={client}
            session={session}
            projectId={selected}
            refreshAccess={refreshAccess}
          />
        </>
      )}
      <p>
        Agent execution and support workflows are not available in this
        foundation build. Both areas share the same login, project context and
        permissions.
      </p>
    </section>
  );
}
