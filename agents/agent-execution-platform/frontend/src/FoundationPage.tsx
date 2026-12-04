import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { App } from "./App";
import { areaPath } from "./ProductLanding";
import type { Project, Receipt, SessionView } from "./lib/contracts";
import { ContractMismatchError, createSessionClient } from "./lib/session";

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
          if (admitted === version.current) setProjects(page.items);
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
    setReceipt(null);
    setSession(null);
    setMessage("Refreshing access…");
    try {
      const value = await client.bootstrap(project || null);
      if (admitted === version.current) {
        setSession(value);
        setMessage("");
        void navigate(
          areaPath(
            location.pathname.endsWith("/support") ? "support" : "execution",
            value,
            project,
          ),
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
        if (admitted === version.current) setProjects(page.items);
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
      if (admitted === version.current) setProjects(page.items);
    } catch (error) {
      if (admitted === version.current && !requireReload(error))
        setMessage(
          "The request could not be confirmed. Reconcile its status before submitting again.",
        );
    } finally {
      setBusy(false);
    }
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
        context={{ session, selected, projects, client, refreshAccess: reload }}
      />
    </App>
  );
}
