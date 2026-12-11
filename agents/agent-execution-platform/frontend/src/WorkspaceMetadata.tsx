import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import {
  validateWorkspace,
  validateWorkspaceCreated,
  validateWorkspacePage,
  workspaceIdentity,
  workspacePath,
  workspaceSubmission,
} from "./lib/workspaces";
import type {
  CloudWorkspace,
  WorkspaceContracts,
  WorkspaceScope,
} from "./lib/workspaces";
import { WorkspaceFiles } from "./WorkspaceFiles";
import { WorkspaceAccess } from "./WorkspaceAccess";
import { WorkspaceSuspend } from "./WorkspaceSuspend";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  projectId: string;
  refreshAccess: () => Promise<void>;
};
type Pending = {
  body: WorkspaceContracts["CloudWorkspaceCreate"];
  key: string;
  retryWindow: RetryWindow | null;
  resolve: () => void;
};

export function WorkspaceMetadata(props: Props) {
  const { session, projectId } = props;
  const permissions = session.project_permissions;
  if (
    session.access_state !== "active" ||
    !session.tenant_id ||
    !session.principal_id ||
    permissions?.application_project_id !== projectId ||
    ![session.tenant_id, session.principal_id, projectId].every(
      workspaceIdentity,
    )
  )
    return null;
  const canRead = permissions.permissions.includes("project.workspaces.read");
  const canCreate = permissions.permissions.includes(
    "project.workspaces.create",
  );
  const canWrite = permissions.permissions.includes("project.workspaces.write");
  const canReadSpecifications = permissions.permissions.includes(
    "project.specifications.read",
  );
  const canCreateSpecifications = permissions.permissions.includes(
    "project.specifications.write",
  );
  const canAcceptSpecifications = permissions.permissions.includes(
    "project.specifications.accept",
  );
  if (!canRead && !canCreate) return null;
  return (
    <WorkspacePanel
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        projectId,
        session.authorization_revision,
        permissions.authorization_revision,
        canRead,
        canCreate,
        canWrite,
        canReadSpecifications,
        canCreateSpecifications,
        canAcceptSpecifications,
      ])}
      {...props}
      scope={{
        tenant: session.tenant_id,
        project: projectId,
        principal: session.principal_id,
      }}
      canRead={canRead}
      canCreate={canCreate}
      canWrite={canWrite}
      canReadSpecifications={canReadSpecifications}
      canCreateSpecifications={canCreateSpecifications}
      canAcceptSpecifications={canAcceptSpecifications}
    />
  );
}

function WorkspacePanel({
  client,
  session,
  scope,
  canRead,
  canCreate,
  canWrite,
  canReadSpecifications,
  canCreateSpecifications,
  canAcceptSpecifications,
  refreshAccess,
}: Props & {
  scope: WorkspaceScope;
  canRead: boolean;
  canCreate: boolean;
  canWrite: boolean;
  canReadSpecifications: boolean;
  canCreateSpecifications: boolean;
  canAcceptSpecifications: boolean;
}) {
  const [page, setPage] = useState<
    WorkspaceContracts["CloudWorkspacePage"] | null
  >(null);
  const [record, setRecord] = useState<CloudWorkspace | null>(null);
  const [metadataSelection, setMetadataSelection] = useState<string | null>(
    null,
  );
  const selectedWorkspace = useRef<string | null>(null);
  selectedWorkspace.current = record?.cloud_workspace_id ?? null;
  const [name, setName] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const version = useRef(0),
    retryGeneration = useRef(0),
    working = useRef(false);
  const visited = useRef(new Set<string>());
  const knownWorkspaces = useRef(new Map<string, CloudWorkspace>());
  const readEpoch = useRef(0);
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("workspace"),
  );
  const base = workspacePath(scope);

  function fresh(record: CloudWorkspace) {
    const prior = knownWorkspaces.current.get(record.cloud_workspace_id);
    if (
      prior &&
      (record.lifecycle_revision < prior.lifecycle_revision ||
        record.capability_selection_revision <
          prior.capability_selection_revision ||
        (record.lifecycle_revision === prior.lifecycle_revision &&
          record.state !== prior.state))
    )
      throw new Error("Older workspace projection");
    if (
      client.workspaceLifecycle(record.cloud_workspace_id)?.state ===
        "suspended" &&
      record.state !== "suspended"
    )
      throw new Error("Workspace suspension has already been confirmed");
  }
  function remember(record: CloudWorkspace) {
    knownWorkspaces.current.set(record.cloud_workspace_id, record);
  }
  async function readPage(after: string | null) {
    const params = new URLSearchParams({ limit: "50" });
    if (after) params.set("cursor", after);
    const result = validateWorkspacePage(
      (
        await client.query(
          ["workspaces", after, readEpoch.current],
          `${base}?${params}`,
        )
      ).value,
      scope,
      after,
    );
    result.items.forEach(fresh);
    if (
      after !== null &&
      result.next_cursor !== null &&
      visited.current.has(result.next_cursor)
    )
      throw new Error("Workspace cursor loop");
    return result;
  }
  function installPage(
    value: WorkspaceContracts["CloudWorkspacePage"],
    after: string | null,
  ) {
    if (after === null) visited.current.clear();
    if (after !== null) visited.current.add(after);
    value.items.forEach(remember);
    const selected = value.items.find(
      (item) => item.cloud_workspace_id === selectedWorkspace.current,
    );
    if (selected && selected.state !== "active") setRecord(selected);
    setPage(value);
  }
  useEffect(() => {
    const admitted = ++version.current;
    setUnavailable(false);
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      setPage(null);
      setRecord(null);
      setMetadataSelection(null);
      setName("");
      setPending(null);
      setBusy(false);
      setUnavailable(true);
      knownWorkspaces.current.clear();
      visited.current.clear();
    });
    const invalidate = () => {
      retryGeneration.current += 1;
      setPending((current) =>
        current ? { ...current, retryWindow: null } : null,
      );
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    if (canRead)
      void readPage(null)
        .then((value) => {
          if (version.current === admitted) installPage(value, null);
        })
        .catch(() => {
          if (version.current === admitted)
            setMessage(
              "Workspaces are unavailable. Refresh current access to try again.",
            );
        });
    return () => {
      version.current += 1;
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session, base, canRead]);

  async function refreshSpecificationMetadata(
    identity: string,
    signal: AbortSignal,
  ): Promise<CloudWorkspace> {
    if (
      !canRead ||
      unavailable ||
      signal.aborted ||
      selectedWorkspace.current !== identity
    )
      throw new Error("Workspace metadata is unavailable");
    const admitted = version.current;
    const value = validateWorkspace(
      (
        await client.query(
          ["workspace-specification-head", identity, crypto.randomUUID()],
          workspacePath(scope, identity),
          signal,
        )
      ).value,
      scope,
      identity,
    );
    if (
      admitted !== version.current ||
      signal.aborted ||
      selectedWorkspace.current !== identity ||
      client.workspaceLifecycle(identity) !== null ||
      value.state !== "active"
    )
      throw new Error("Workspace metadata changed");
    fresh(value);
    remember(value);
    setRecord(value);
    return value;
  }
  async function load(after: string | null, identity?: string) {
    if (!canRead || unavailable || working.current) return;
    const admitted = version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      if (identity !== undefined) {
        setMetadataSelection(null);
        setRecord(null);
        const value = validateWorkspace(
          (
            await client.query(
              ["workspace-detail", identity, readEpoch.current],
              workspacePath(scope, identity),
            )
          ).value,
          scope,
          identity,
        );
        fresh(value);
        if (version.current !== admitted) return;
        remember(value);
        setRecord(value);
        setMetadataSelection(identity);
      } else {
        const value = await readPage(after);
        if (version.current !== admitted) return;
        installPage(value, after);
      }
    } catch {
      if (version.current === admitted) {
        setRecord(null);
        setMessage(
          "This workspace view is unavailable. Refresh current access to try again.",
        );
      }
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function confirmSuspension(saved: CloudWorkspace) {
    const identity = saved.cloud_workspace_id;
    ++version.current;
    ++readEpoch.current;
    working.current = false;
    setBusy(false);
    const bound: CloudWorkspace = {
      ...saved,
      state: "suspended",
      lifecycle_revision: 1,
    };
    fresh(bound);
    remember(bound);
    if (selectedWorkspace.current === identity) setRecord(bound);
    setPage((current) =>
      current
        ? {
            ...current,
            items: current.items.map((item) =>
              item.cloud_workspace_id === identity ? bound : item,
            ),
          }
        : null,
    );
    const admitted = version.current;
    const current = validateWorkspace(
      (
        await client.query(
          ["workspace-suspension-head", identity, readEpoch.current],
          workspacePath(scope, identity),
        )
      ).value,
      scope,
      identity,
    );
    fresh(current);
    if (
      current.state !== "suspended" ||
      current.lifecycle_revision !== 1 ||
      current.head_revision_id !== null ||
      current.accepted_specification_head !== null
    )
      throw new Error("Workspace suspension metadata differs");
    if (admitted !== version.current) throw new Error("Workspace view changed");
    remember(current);
    if (selectedWorkspace.current === identity) setRecord(current);
  }
  async function submit(request: Pending, retry: boolean) {
    if (
      !canCreate ||
      unavailable ||
      working.current ||
      (retry && !isRetryWindowOpen(request.retryWindow))
    )
      return;
    const admitted = version.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow = request.retryWindow;
    try {
      const result = await client.mutate(base, request.body, request.key);
      retryWindow =
        retryEpoch === retryGeneration.current ? result.retryWindow : null;
      const value = validateWorkspaceCreated(
        result.value,
        scope,
        request.body.name,
      );
      if (
        result.actions.location !== null &&
        result.actions.location !==
          workspacePath(scope, value.cloud_workspace_id)
      )
        throw new Error("Wrong workspace location");
      request.resolve();
      if (version.current !== admitted) return;
      setPending(null);
      setName("");
      if (canRead) {
        // A creation receipt proves its original outcome, not today's head.
        const current =
          knownWorkspaces.current.get(value.cloud_workspace_id) ?? value;
        fresh(current);
        remember(current);
        setMetadataSelection(null);
        setRecord(current);
      }
      setMessage("Private workspace created. No work has started.");
    } catch (error) {
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [401, 403, 413, 422].includes(error.status ?? 0));
      if (!retry && rejected) request.resolve();
      if (version.current !== admitted) return;
      if (
        !retry &&
        error instanceof RequestError &&
        [413, 422].includes(error.status ?? 0)
      ) {
        setPending(null);
        setMessage(
          "The workspace was not created. Check its name before submitting again.",
        );
        return;
      }
      if (error instanceof RequestError) {
        if (error.status !== null && error.status >= 400 && error.status < 500)
          retryWindow = null;
        else if (
          error.retryWindow !== null &&
          retryEpoch === retryGeneration.current
        )
          retryWindow = error.retryWindow;
      }
      if (retryEpoch !== retryGeneration.current) retryWindow = null;
      setPending({ ...request, retryWindow });
      setMessage(
        "Workspace creation could not be confirmed. New creates are paused; a matching list entry does not confirm this request.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function create() {
    if (!canCreate || unavailable || working.current || pending || uncertain)
      return;
    try {
      const body = workspaceSubmission(name);
      const request = {
        body,
        key: crypto.randomUUID(),
        retryWindow: null,
        resolve: client.beginCreate("workspace"),
      };
      void submit(request, false);
    } catch {
      setMessage("Enter a non-empty workspace name of at most 120 characters.");
    }
  }
  return (
    <section className="workspace-metadata" aria-label="Private workspaces">
      <h3>Private workspaces</h3>
      <p>
        Prepare a private place for your work and text files. Sharing and Runs
        are not available yet.
      </p>
      {unavailable ? (
        <>
          <p role="alert">
            Your access or the service changed. Refresh current access before
            continuing.
          </p>
          <button type="button" onClick={() => void refreshAccess()}>
            Refresh workspace access
          </button>
        </>
      ) : (
        <>
          {message && <p role="status">{message}</p>}
          {uncertain && !pending && (
            <p role="status">
              An earlier workspace create is still unconfirmed. New creates
              remain paused in this project for this session.
            </p>
          )}
          {canRead && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => void load(null)}
              >
                Refresh workspaces
              </button>
              {page?.items.length === 0 && <p>No private workspaces found.</p>}
              <ul className="draft-list">
                {page?.items.map((item) => (
                  <li key={item.cloud_workspace_id}>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void load(null, item.cloud_workspace_id)}
                    >
                      {item.name}
                    </button>
                  </li>
                ))}
              </ul>
              {page?.next_cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void load(page.next_cursor)}
                >
                  Next workspaces
                </button>
              )}
              {record && (
                <section aria-label="Workspace details">
                  <h4>{record.name}</h4>
                  <dl>
                    <dt>Visibility</dt>
                    <dd>Private</dd>
                    <dt>Status</dt>
                    <dd>{record.state}</dd>
                    <dt>Created</dt>
                    <dd>
                      <time dateTime={record.created_at}>
                        {new Date(record.created_at).toLocaleString()}
                      </time>
                    </dd>
                    <dt>Files</dt>
                    <dd>
                      {record.head_revision_id === null
                        ? "No file revision"
                        : "File revision recorded"}
                    </dd>
                    <dt>Specification</dt>
                    <dd>
                      {record.accepted_specification_head === null
                        ? "No accepted specification"
                        : "Accepted specification recorded"}
                    </dd>
                  </dl>
                  {metadataSelection === record.cloud_workspace_id && (
                    <WorkspaceAccess
                      client={client}
                      session={session}
                      scope={scope}
                      workspace={record}
                    />
                  )}
                  <WorkspaceSuspend
                    key={record.cloud_workspace_id}
                    client={client}
                    session={session}
                    scope={scope}
                    workspace={record}
                    onConfirmed={confirmSuspension}
                  />
                  {record.state === "active" && (
                    <WorkspaceFiles
                      key={record.cloud_workspace_id}
                      client={client}
                      scope={scope}
                      workspace={record}
                      canWrite={canWrite}
                      canReadSpecifications={canReadSpecifications}
                      canCreateSpecifications={canCreateSpecifications}
                      canAcceptSpecifications={canAcceptSpecifications}
                      refreshSpecificationMetadata={(signal) =>
                        refreshSpecificationMetadata(
                          record.cloud_workspace_id,
                          signal,
                        )
                      }
                      onPublished={(revision) =>
                        setRecord((current) =>
                          current?.cloud_workspace_id ===
                            record.cloud_workspace_id &&
                          current.state === "active" &&
                          !client.workspaceLifecycle(record.cloud_workspace_id)
                            ? { ...current, head_revision_id: revision }
                            : current,
                        )
                      }
                    />
                  )}
                </section>
              )}
            </>
          )}
          {canCreate && (
            <form
              onSubmit={(event) => {
                event.preventDefault();
                create();
              }}
            >
              <label htmlFor="workspace-name">Workspace name</label>
              <input
                id="workspace-name"
                value={name}
                maxLength={120}
                disabled={busy || Boolean(pending) || uncertain}
                onChange={(event) => setName(event.target.value)}
              />
              <button
                type="submit"
                disabled={busy || Boolean(pending) || uncertain}
              >
                Create private workspace
              </button>
            </form>
          )}
          {pending && (
            <button
              type="button"
              disabled={busy || !isRetryWindowOpen(pending.retryWindow)}
              onClick={() => void submit(pending, true)}
            >
              Retry same workspace create
            </button>
          )}
        </>
      )}
    </section>
  );
}
