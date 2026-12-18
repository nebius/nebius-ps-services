import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, useOutletContext, useParams } from "react-router";
import { AgentDrafts } from "./AgentDrafts";
import { ConnectionReservations } from "./ConnectionReservations";
import { ExtensionUpload } from "./ExtensionUpload";
import { ExtensionInstallation } from "./ExtensionInstallation";
import { IntegrationIdentityIntents } from "./IntegrationIdentityIntents";
import type { WorkspaceContext } from "./ProductLanding";
import { opaqueIdentity } from "./lib/session-outcomes";
import {
  agentEditorPath,
  agentPath,
  matchesSetup,
  setupAgent,
  setupRecord,
  toolSetupScope,
} from "./lib/agent-tool-setup";
import type {
  SavedAgent,
  ToolSetup,
  ToolSetupScope,
} from "./lib/agent-tool-setup";

function RouteHeading({ children }: { children: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);
  return (
    <h2 ref={heading} tabIndex={-1}>
      {children}
    </h2>
  );
}

function routeScope(
  context: WorkspaceContext,
  tenant?: string,
  project?: string,
  agent?: string,
) {
  const scope = toolSetupScope(context.session);
  if (
    !scope ||
    !agent ||
    !opaqueIdentity(agent) ||
    tenant !== scope.tenant ||
    project !== scope.project ||
    project !== context.selected ||
    !context.projects.some(
      (p) => p.application_project_id === project && p.status !== "suspended",
    )
  )
    return null;
  return scope;
}

export function AgentDraftPage() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId, projectId, agentId } = useParams();
  const scope = routeScope(context, tenantId, projectId, agentId);
  return (
    <section className="panel" aria-label="Agent tools and knowledge">
      <RouteHeading>Agent tools &amp; knowledge</RouteHeading>
      {scope && context.session && agentId ? (
        <AgentDrafts
          client={context.client}
          session={context.session}
          refreshAccess={context.refreshAccess}
          requestedAgentId={agentId}
        />
      ) : (
        <p>Select the matching authorized project to recover this draft.</p>
      )}
    </section>
  );
}

export function AgentToolSetupPage() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId, projectId, agentId } = useParams();
  const scope = routeScope(context, tenantId, projectId, agentId);
  if (!scope || !context.session || !agentId)
    return (
      <section className="panel">
        <RouteHeading>Project tool setup</RouteHeading>
        <p>
          Select the matching authorized project to recover this tool setup.
        </p>
      </section>
    );
  return (
    <SetupPanel
      key={JSON.stringify([
        scope,
        agentId,
        context.session.authorization_revision,
        context.session.project_permissions?.authorization_revision,
      ])}
      context={context}
      scope={scope}
      agentId={agentId}
    />
  );
}

function SetupPanel({
  context,
  scope,
  agentId,
}: {
  context: WorkspaceContext;
  scope: ToolSetupScope;
  agentId: string;
}) {
  const { client, session, refreshAccess } = context;
  const marker = useSyncExternalStore(client.subscribeToolSetup, () =>
    client.toolSetupAttempt(session, agentId),
  );
  const [saved, setSaved] = useState<{
    record: ToolSetup;
    agent: SavedAgent;
  } | null>(null);
  const [message, setMessage] = useState("Recovering your saved tool setup…");
  const [refresh, setRefresh] = useState(0);
  const generation = useRef(0);
  const path = agentPath(scope, agentId);
  const identity = JSON.stringify(scope);
  useEffect(() => {
    const admitted = ++generation.current;
    const pending = client.toolSetupAttempt(session, agentId);
    setSaved(null);
    setMessage("Recovering your saved tool setup…");
    const unregister = client.registerTeardown(() => {
      generation.current++;
      setSaved(null);
      setMessage(
        "Your access changed. Refresh current access before continuing.",
      );
    });
    void Promise.all([
      client.query(["agent-tool-setup", agentId], path + "/tool-setup"),
      client.query(["agent-draft", agentId], path),
    ])
      .then(([setup, draft]) => {
        if (admitted !== generation.current) return;
        if (setup.status !== 200 || draft.status !== 200)
          throw new Error("Unexpected tool setup recovery status");
        const record = setupRecord(setup.value, scope, agentId);
        const agent = setupAgent(draft.value, scope, agentId);
        if (client.toolSetupAttempt(session, agentId) !== pending)
          throw new Error("Tool setup changed during recovery");
        if (pending) {
          if (record.setup_revision <= pending.expectedRevision) {
            setMessage(
              "A previous save is unconfirmed. Reload the saved context before continuing.",
            );
            return;
          }
          client.resolveToolSetup(pending.operation);
        }
        setSaved({ record, agent });
        setMessage("");
      })
      .catch(() => {
        if (admitted === generation.current)
          setMessage(
            "Your saved tool setup is unavailable. Return to the agent to review its current saved draft.",
          );
      });
    return () => {
      generation.current++;
      unregister();
    };
  }, [client, session, identity, agentId, path, refresh]);
  const current = saved !== null && matchesSetup(saved.record, saved.agent);
  const canManage = Boolean(
    session?.project_permissions?.permissions.includes("project.agents.manage"),
  );
  return (
    <section className="panel" aria-label="Saved project tool setup">
      <RouteHeading>Project tool setup</RouteHeading>
      <p>
        <Link to={agentEditorPath(scope, agentId)}>
          Return to agent tools &amp; knowledge
        </Link>
      </p>
      {message && <p role="status">{message}</p>}
      {saved && !marker && (
        <>
          <h3>{saved.agent.settings.name}</h3>
          <p>
            Saved setup revision {saved.record.setup_revision} refers to draft
            revision {saved.record.context.expected_revision}.
          </p>
          {!current && (
            <p role="alert">
              The agent draft has changed. Return to the agent, review its
              current revision and save tool setup again before continuing.
            </p>
          )}
          {current && !canManage && (
            <p>
              Your current access allows recovery only. Agent management
              permission is required to continue setup.
            </p>
          )}
          {current && canManage && session && (
            <>
              <p>
                Your draft is preserved. Project Tools can admit and
                structurally validate instruction-only candidates. Agent
                selection and runtime activation are not available yet.
              </p>
              <ExtensionUpload
                client={client}
                session={session}
                target={{
                  kind: "project",
                  tenant: scope.tenant,
                  project: scope.project,
                }}
              />
              <ExtensionInstallation
                client={client}
                session={session}
                target={{
                  kind: "project",
                  tenant: scope.tenant,
                  project: scope.project,
                }}
              />
              <IntegrationIdentityIntents
                client={client}
                session={session}
                projectId={scope.project}
                refreshAccess={refreshAccess}
              />
              <ConnectionReservations
                client={client}
                session={session}
                projectId={scope.project}
                refreshAccess={refreshAccess}
              />
            </>
          )}
        </>
      )}
      <button type="button" onClick={() => setRefresh((v) => v + 1)}>
        Reload saved tool setup
      </button>
      <button type="button" onClick={() => void refreshAccess()}>
        Refresh current access
      </button>
    </section>
  );
}
