import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { App } from "./App";
import { areaPath } from "./ProductLanding";
import type { Project, Receipt, SessionView } from "./lib/contracts";
import { validateProjectPage, validateReceipt } from "./lib/contracts";
import {
  ContractMismatchError,
  createSessionClient,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { RetryWindow } from "./lib/session";

type ProjectRequest = {
  scope: string;
  path: string;
  key: string;
  body: { display_name: string } | null;
  retryWindow: RetryWindow | null;
};
const createScope = (session: SessionView) =>
  JSON.stringify([session.principal_id, session.tenant_id]);

export function FoundationPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const queries = useQueryClient();
  const client = useMemo(() => createSessionClient(queries), [queries]);
  const version = useRef(0);
  const [session, setSession] = useState<SessionView | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProject, setSelectedProject] = useState<Project | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [pageCursor, setPageCursor] = useState<string | null>(null);
  const [paging, setPaging] = useState(false);
  const pageVersion = useRef(0);
  const retryGeneration = useRef(0);
  const [pendingCreates, setPendingCreates] = useState<
    Record<string, ProjectRequest>
  >({});
  const creating = useRef(false);
  const pendingCreate = session
    ? pendingCreates[createScope(session)]
    : undefined;
  const [selected, setSelected] = useState("");
  const [name, setName] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [message, setMessage] = useState("Loading current access…");
  const [busy, setBusy] = useState(false);
  const [reloadRequired, setReloadRequired] = useState(false);
  async function loadProjects(
    value: SessionView,
    admitted: number,
    cursor: string | null = null,
  ) {
    const pageAdmitted = ++pageVersion.current;
    const path =
      `/v1/tenants/${encodeURIComponent(value.tenant_id!)}/projects` +
      (cursor ? `?cursor=${encodeURIComponent(cursor)}` : "");
    const page = validateProjectPage(
      await client.query(["projects", cursor], path),
    );
    if (page.items.some((project) => project.tenant_id !== value.tenant_id))
      throw new Error("Foreign project page");
    let current =
      page.items.find(
        (project) => project.application_project_id === selected,
      ) ?? null;
    if (selected && !current) {
      const item = await client.query(
        ["project", selected],
        `${path.split("?")[0]}/${encodeURIComponent(selected)}`,
      );
      current = validateProjectPage({ items: [item], next_cursor: null })
        .items[0];
      if (
        current.tenant_id !== value.tenant_id ||
        current.application_project_id !== selected
      )
        throw new Error("Foreign selected project");
    }
    if (admitted !== version.current || pageAdmitted !== pageVersion.current)
      return;
    setProjects(page.items);
    setSelectedProject(current);
    setNextCursor(page.next_cursor);
    setPageCursor(cursor);
  }
  useEffect(() => {
    const invalidateRetry = () => {
      retryGeneration.current += 1;
      setPendingCreates((current) =>
        Object.fromEntries(
          Object.entries(current).map(([key, request]) => [
            key,
            { ...request, retryWindow: null },
          ]),
        ),
      );
    };
    document.addEventListener("visibilitychange", invalidateRetry);
    window.addEventListener("pagehide", invalidateRetry);
    window.addEventListener("pageshow", invalidateRetry);
    const unsubscribe = client.subscribeInvalidation((reason) => {
      version.current += 1;
      pageVersion.current += 1;
      setSession(null);
      setProjects([]);
      setSelectedProject(null);
      setNextCursor(null);
      setPageCursor(null);
      setSelected("");
      if (reason !== "contract") setName("");
      setReceipt(null);
      setBusy(false);
      setPaging(false);
      setPendingCreates((current) =>
        Object.fromEntries(
          Object.entries(current).map(([key, request]) => [
            key,
            { ...request, body: null, retryWindow: null },
          ]),
        ),
      );
      setReloadRequired(true);
      setMessage(
        reason === "contract"
          ? "The service changed. Reload current access before trying again."
          : "Current access is unavailable. Reload to try again.",
      );
    });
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
          await loadProjects(value, admitted);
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
      unsubscribe();
      document.removeEventListener("visibilitychange", invalidateRetry);
      window.removeEventListener("pagehide", invalidateRetry);
      window.removeEventListener("pageshow", invalidateRetry);
      client.dispose();
    };
  }, [client]);

  async function choose(project: string) {
    const admitted = ++version.current;
    pageVersion.current += 1;
    setPaging(false);
    setSelectedProject(
      projects.find((item) => item.application_project_id === project) ??
        selectedProject,
    );
    setSelected(project);
    setReceipt(null);
    setPendingCreates((current) =>
      Object.fromEntries(
        Object.entries(current).map(([key, request]) => [
          key,
          { ...request, retryWindow: null },
        ]),
      ),
    );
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
    pageVersion.current += 1;
    setSession(null);
    setProjects([]);
    setSelectedProject(null);
    setReceipt(null);
    setPaging(false);
    setBusy(true);
    setPendingCreates((current) =>
      Object.fromEntries(
        Object.entries(current).map(([key, request]) => [
          key,
          { ...request, retryWindow: null },
        ]),
      ),
    );
    try {
      const value = await client.bootstrap(selected || null);
      if (admitted !== version.current) return;
      setSession(value);
      setReloadRequired(false);
      setMessage(
        value.access_state === "active" ? "" : "Awaiting access assignment",
      );
      if (value.access_state === "active" && value.tenant_id) {
        await loadProjects(value, admitted);
      }
    } catch {
      if (admitted === version.current)
        setMessage("Current access is unavailable. Reload to try again.");
    } finally {
      setBusy(false);
    }
  }
  async function page(cursor: string | null) {
    if (!session?.tenant_id || paging) return;
    const admitted = version.current;
    setPaging(true);
    try {
      await loadProjects(session, admitted, cursor);
    } catch {
      if (admitted === version.current)
        setMessage("Projects are unavailable. Try loading the page again.");
    } finally {
      if (admitted === version.current) setPaging(false);
    }
  }
  async function create(retry = false) {
    if (
      !session?.tenant_id ||
      creating.current ||
      busy ||
      (!retry && pendingCreate)
    )
      return;
    if (
      retry &&
      (!pendingCreate?.body || !isRetryWindowOpen(pendingCreate.retryWindow))
    )
      return;
    const request: ProjectRequest = retry
      ? pendingCreate!
      : {
          scope: createScope(session),
          path: `/v1/tenants/${encodeURIComponent(session.tenant_id)}/projects`,
          key: crypto.randomUUID(),
          body: { display_name: name },
          retryWindow: null,
        };
    const resolved = () =>
      setPendingCreates((current) => {
        const next = { ...current };
        if (next[request.scope]?.key === request.key)
          delete next[request.scope];
        return next;
      });
    const admitted = version.current;
    creating.current = true;
    const retryEpoch = retryGeneration.current;
    setPendingCreates((current) => ({ ...current, [request.scope]: request }));
    setBusy(true);
    setMessage("");
    let retryWindow = request.retryWindow;
    try {
      const result = await client.mutate(
        request.path,
        request.body,
        request.key,
      );
      retryWindow =
        retryEpoch === retryGeneration.current ? result.retryWindow : null;
      const pending = validateReceipt(result.value);
      if (
        pending.tenant_id !== session.tenant_id ||
        pending.requester_id !== session.principal_id ||
        pending.operation !== "create"
      )
        throw new Error("Foreign project receipt");
      resolved();
      if (admitted !== version.current) return;
      setReceipt(pending);
      await loadProjects(session, admitted);
    } catch (error) {
      if (
        !retry &&
        (error instanceof ContractMismatchError ||
          (error instanceof RequestError &&
            [401, 403, 413, 422].includes(error.status ?? 0)))
      )
        resolved();
      if (admitted === version.current && !requireReload(error)) {
        if (error instanceof RequestError) {
          if (
            error.status !== null &&
            error.status >= 400 &&
            error.status < 500
          )
            retryWindow = null;
          else if (error.retryWindow !== null) retryWindow = error.retryWindow;
        }
        if (retryEpoch !== retryGeneration.current) retryWindow = null;
        setPendingCreates((current) =>
          current[request.scope]?.key === request.key
            ? {
                ...current,
                [request.scope]: {
                  ...request,
                  retryWindow,
                },
              }
            : current,
        );
        setMessage(
          "The request could not be confirmed. Reconcile its status before submitting again.",
        );
      }
    } finally {
      creating.current = false;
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
                const logout = client.logout();
                version.current += 1;
                setSession(null);
                setProjects([]);
                setReceipt(null);
                setSelected("");
                setName("");
                setPendingCreates({});
                setReloadRequired(false);
                setMessage(
                  "Signed out. Sign in through your configured identity provider to continue.",
                );
                void navigate("/");
                void logout.catch((error: unknown) => {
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
            {selectedProject &&
              !projects.some(
                (project) =>
                  project.application_project_id ===
                  selectedProject.application_project_id,
              ) && (
                <option value={selectedProject.application_project_id}>
                  {selectedProject.display_name}
                </option>
              )}
            {projects.map((project) => (
              <option
                key={project.application_project_id}
                value={project.application_project_id}
              >
                {project.display_name}
              </option>
            ))}
          </select>
          {pageCursor && (
            <button
              type="button"
              disabled={paging}
              onClick={() => void page(null)}
            >
              First projects
            </button>
          )}
          {nextCursor && (
            <button
              type="button"
              disabled={paging}
              onClick={() => void page(nextCursor)}
            >
              Next projects
            </button>
          )}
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
              <button
                type="submit"
                disabled={busy || !!pendingCreate || !name.trim()}
              >
                Create project
              </button>
              {pendingCreate && (
                <p role="status">
                  An earlier project request is unconfirmed. Reconcile it before
                  creating another project.
                </p>
              )}
              {pendingCreate?.body &&
                isRetryWindowOpen(pendingCreate.retryWindow) && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void create(true)}
                  >
                    Retry same project request
                  </button>
                )}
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
          projects: selectedProject
            ? [
                ...projects.filter(
                  (project) =>
                    project.application_project_id !==
                    selectedProject.application_project_id,
                ),
                selectedProject,
              ]
            : projects,
          client,
          refreshAccess: reload,
        }}
      />
    </App>
  );
}
