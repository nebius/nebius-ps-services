import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { App } from "./App";
import { areaPath } from "./ProductLanding";
import { supportSelectionPath } from "./lib/support-tickets";
import {
  federationSettingsPath,
  isFederationIdentity,
  ordinaryFederationSignInPath,
} from "./lib/federation";
import type { Project, Receipt, SessionView } from "./lib/contracts";
import { ContractMismatchError, createSessionClient } from "./lib/session";
import { accessScope, accessSettingsPath } from "./lib/project-access";
import { tenantScope, tenantMembersPath } from "./lib/tenant-membership";

export function FoundationPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const queries = useQueryClient();
  const client = useMemo(() => createSessionClient(queries), [queries]);
  const version = useRef(0);
  const [session, setSession] = useState<SessionView | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selected, setSelected] = useState("");
  const [name, setName] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [message, setMessage] = useState("Loading current access…");
  const [busy, setBusy] = useState(false);
  const [reloadRequired, setReloadRequired] = useState(false);
  const [federationSignIn, setFederationSignIn] = useState<string | null>(null);
  // React's access generation outlives the editor teardown caused by a 401/403.
  const currentSession = useRef(session);
  currentSession.current = session;
  const access = accessScope(session, selected);
  const tenantAccess = tenantScope(session);
  useEffect(() => {
    const admitted = ++version.current;
    void client
      .bootstrap()
      .then(async (value) => {
        if (admitted !== version.current) return;
        setSession(value);
        setMessage(
          value.access_state === "active" ? "" : "Awaiting access assignment",
        );
        if (value.access_state === "active" && value.tenant_id) {
          const page = await client.query<{ items: Project[] }>(
            ["projects"],
            `/v1/tenants/${encodeURIComponent(value.tenant_id)}/projects`,
          );
          if (admitted === version.current) setProjects(page.value.items);
        }
      })
      .catch(() => {
        if (admitted === version.current)
          setMessage(
            "Sign in through your configured identity provider to continue.",
          );
      });
    return () => {
      version.current += 1;
      client.dispose();
    };
  }, [client]);

  async function choose(project: string) {
    const admitted = ++version.current;
    setSelected(project);
    setFederationSignIn(null);
    setReceipt(null);
    setSession(null);
    setMessage("Refreshing access…");
    try {
      const value = await client.bootstrap(project || null);
      if (admitted === version.current) {
        setSession(value);
        setMessage("");
        void navigate(
          supportSelectionPath(location.pathname, value, project) ??
            areaPath("execution", value, project),
        );
      }
    } catch {
      if (admitted === version.current)
        setMessage("Project access is unavailable.");
    }
  }
  function requireReload(error: unknown): boolean {
    if (!(error instanceof ContractMismatchError)) return false;
    version.current += 1;
    setSession(null);
    setProjects([]);
    setReceipt(null);
    setReloadRequired(true);
    setMessage(
      "The service changed. Reload current access before trying again.",
    );
    return true;
  }
  async function reload() {
    if (busy) return;
    const admitted = ++version.current;
    setFederationSignIn(null);
    setBusy(true);
    try {
      const value = await client.bootstrap(selected || null);
      if (admitted !== version.current) return;
      setSession(value);
      setReloadRequired(false);
      setMessage(
        value.access_state === "active" ? "" : "Awaiting access assignment",
      );
      if (value.access_state === "active" && value.tenant_id) {
        const page = await client.query<{ items: Project[] }>(
          ["projects"],
          `/v1/tenants/${encodeURIComponent(value.tenant_id)}/projects`,
        );
        if (admitted === version.current) setProjects(page.value.items);
      }
    } catch {
      if (admitted === version.current)
        setMessage("Current access is unavailable. Reload to try again.");
    } finally {
      setBusy(false);
    }
  }
  async function create() {
    if (!session?.tenant_id || busy) return;
    const admitted = version.current;
    setBusy(true);
    setMessage("");
    try {
      const path = `/v1/tenants/${encodeURIComponent(session.tenant_id)}/projects`;
      const { value: pending } = await client.mutate<Receipt>(
        path,
        { display_name: name },
        crypto.randomUUID(),
      );
      if (admitted !== version.current) return;
      setReceipt(pending);
      const page = await client.query<{ items: Project[] }>(["projects"], path);
      if (admitted === version.current) setProjects(page.value.items);
    } catch (error) {
      if (admitted === version.current && !requireReload(error))
        setMessage(
          "The request could not be confirmed. Reconcile its status before submitting again.",
        );
    } finally {
      setBusy(false);
    }
  }
  async function refreshTenantAccess() {
    if (busy) throw new Error("Access refresh already in progress");
    const admitted = ++version.current;
    setFederationSignIn(null);
    setBusy(true);
    setSelected("");
    setProjects([]);
    setReceipt(null);
    try {
      const value = await client.bootstrap(null);
      if (admitted !== version.current) throw new Error("Access scope changed");
      setSession(value);
      setReloadRequired(false);
      setMessage(
        value.access_state === "active" ? "" : "Awaiting access assignment",
      );
      // Project discovery is separate from tenant authority. Its failure cannot
      // make a successful tenant refresh depend on project access.
      if (value.access_state === "active" && value.tenant_id) {
        void client
          .query<{ items: Project[] }>(
            ["projects"],
            `/v1/tenants/${encodeURIComponent(value.tenant_id)}/projects`,
          )
          .then((page) => {
            if (admitted === version.current) setProjects(page.value.items);
          })
          .catch(() => {
            /* The selector stays empty until a later access refresh. */
          });
      }
    } catch (error) {
      if (admitted === version.current) {
        setReloadRequired(true);
        setMessage(
          "Current tenant access is unavailable. Refresh before continuing.",
        );
      }
      throw error;
    } finally {
      setBusy(false);
    }
  }
  function captureFederationHandoff(tenant: string, provider: string) {
    const capturedSession = session;
    const generation = version.current;
    const href = capturedSession
      ? ordinaryFederationSignInPath(capturedSession, tenant, provider)
      : null;
    if (!href) throw new Error("Current federation access required");
    return (
      outcome: "confirmed" | "unconfirmed" | "not-sent",
      accessAlreadyCleared: boolean,
    ) => {
      if (
        generation !== version.current ||
        currentSession.current !== capturedSession
      )
        return;
      ++version.current;
      currentSession.current = null;
      setSession(null);
      setProjects([]);
      setSelected("");
      setReceipt(null);
      setName("");
      setBusy(false);
      setReloadRequired(false);
      setFederationSignIn(href);
      setMessage(
        outcome === "confirmed"
          ? "Activation confirmed. Sign in again to check current settings."
          : outcome === "not-sent"
            ? "Current access is unavailable. No activation was sent. Sign in to check current settings."
            : "Activation could not be confirmed. Sign in to check current settings.",
      );
      // Actual 401/403 already entered clear(); do not re-enter its callbacks.
      if (!accessAlreadyCleared) client.clearAccess();
    };
  }
  return (
    <App>
      {session && (
        <nav className="product-nav" aria-label="Workspace sections">
          <NavLink to={areaPath("execution", session, selected)}>
            AEP · Agent Execution
          </NavLink>
          <NavLink to={areaPath("support", session, selected)}>
            ASA · AI Support
          </NavLink>
          {access && (
            <NavLink to={accessSettingsPath(access)}>
              Settings · Groups and roles
            </NavLink>
          )}
          {tenantAccess && (
            <NavLink to={tenantMembersPath(tenantAccess)}>
              Settings · Tenant members
            </NavLink>
          )}
          {session.access_state === "active" &&
            session.tenant_id &&
            isFederationIdentity(session.tenant_id) &&
            session.governance_permissions.includes(
              "tenant.federation.manage",
            ) && (
              <NavLink to={federationSettingsPath(session.tenant_id)}>
                Settings · Identity providers
              </NavLink>
            )}
        </nav>
      )}
      <section aria-label="Current access" className="panel">
        {session && (
          <>
            <p>{session.principal_display_name}</p>
            <p>{session.tenant_display_name}</p>
            <button
              type="button"
              onClick={() => {
                version.current += 1;
                setSession(null);
                setProjects([]);
                setReceipt(null);
                setSelected("");
                setName("");
                setFederationSignIn(null);
                setMessage(
                  "Signed out. Sign in through your configured identity provider to continue.",
                );
                void navigate("/");
                void client.logout().catch((error: unknown) => {
                  if (!requireReload(error))
                    setMessage(
                      "Local access cleared; server logout could not be confirmed.",
                    );
                });
              }}
            >
              Sign out
            </button>
          </>
        )}
        {message && <p role="status">{message}</p>}
        {federationSignIn && (
          <div>
            <a href={federationSignIn}>Sign in with this provider</a>
            <p>
              If this provider is unavailable, sign in through your configured
              identity provider. A new sign-in does not resume the previous
              activation request.
            </p>
          </div>
        )}
        {reloadRequired && (
          <button type="button" disabled={busy} onClick={() => void reload()}>
            Reload current access
          </button>
        )}
      </section>
      {session?.access_state === "active" && (
        <section className="panel" aria-label="Projects">
          <label htmlFor="project">Project</label>
          <select
            id="project"
            value={selected}
            onChange={(event) => void choose(event.target.value)}
          >
            <option value="">Choose a project</option>
            {projects.map((project) => (
              <option
                key={project.application_project_id}
                value={project.application_project_id}
              >
                {project.display_name}
              </option>
            ))}
          </select>
          {session.governance_permissions.includes(
            "tenant.projects.create",
          ) && (
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void create();
              }}
            >
              <label htmlFor="project-name">Project name</label>
              <input
                id="project-name"
                value={name}
                maxLength={512}
                required
                onChange={(event) => setName(event.target.value)}
              />
              <button type="submit" disabled={busy || !name.trim()}>
                Create project
              </button>
            </form>
          )}
          {receipt && (
            <div role="status" className="receipt">
              <h2>Pending provisioning</h2>
              <p>
                Your request was accepted. Execution is unavailable until
                provisioning and qualification complete.
              </p>
              <p>Receipt: {receipt.receipt_id}</p>
            </div>
          )}
        </section>
      )}
      <Outlet
        context={{
          session,
          selected,
          projects,
          client,
          refreshAccess: reload,
          refreshTenantAccess,
          captureFederationHandoff,
        }}
      />
    </App>
  );
}
