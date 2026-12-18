import { useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import type { WorkspaceLifecycleAttempt } from "./lib/session-outcomes";
import {
  workspacePath,
  workspaceSuspendCommand,
  validateWorkspaceSuspended,
  workOperationPath,
} from "./lib/workspaces";
import type {
  CloudWorkspace,
  WorkspaceContracts,
  WorkspaceScope,
} from "./lib/workspaces";

type Pending = {
  saved: CloudWorkspace;
  body: WorkspaceContracts["WorkspaceLifecycleCommand"];
  attempt: WorkspaceLifecycleAttempt;
  window: RetryWindow | null;
};
type Confirmed = {
  saved: CloudWorkspace;
  operation: WorkspaceContracts["WorkOperation"];
};

export function WorkspaceSuspend({
  client,
  session,
  scope,
  workspace,
  onConfirmed,
}: {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  scope: WorkspaceScope;
  workspace: CloudWorkspace;
  onConfirmed: (saved: CloudWorkspace) => Promise<void>;
}) {
  const [review, setReview] = useState<CloudWorkspace | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [confirmed, setConfirmed] = useState<Confirmed | null>(null);
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  const epoch = useRef(0),
    retries = useRef(0),
    working = useRef(false);
  const refresh = useRef(onConfirmed);
  refresh.current = onConfirmed;
  const id = workspace.cloud_workspace_id;
  const marker = useSyncExternalStore(client.subscribeWorkspaceLifecycle, () =>
    client.workspaceLifecycle(id),
  );
  const upload = useSyncExternalStore(client.subscribeWorkspaceFiles, () =>
    client.workspaceUpload(id),
  );
  const publication = useSyncExternalStore(client.subscribeWorkspaceFiles, () =>
    client.workspacePublication(id),
  );
  const specification = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("workspace-specification"),
  );
  const authorized =
    session.access_state === "active" &&
    session.tenant_id === scope.tenant &&
    session.principal_id === scope.principal &&
    session.project_permissions?.application_project_id === scope.project &&
    session.project_permissions.permissions.includes(
      "project.workspaces.read",
    ) &&
    session.project_permissions.permissions.includes(
      "project.workspaces.manage",
    );
  let eligible = false;
  try {
    workspaceSuspendCommand(workspace);
    eligible = true;
  } catch {
    /* Server owns final eligibility. */
  }
  const canReview =
    authorized &&
    eligible &&
    !marker &&
    !upload &&
    !publication &&
    !specification &&
    !busy;
  useLayoutEffect(() => {
    ++epoch.current;
    const invalidate = () => {
      ++retries.current;
      setPending((v) => (v ? { ...v, window: null } : null));
      setReview(null);
    };
    const unregister = client.registerTeardown(() => {
      ++epoch.current;
      invalidate();
      setBusy(false);
    });
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    return () => {
      ++epoch.current;
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session, id]);
  useLayoutEffect(() => {
    setReview(null);
    ++retries.current;
    setPending((v) => (v ? { ...v, window: null } : null));
  }, [
    workspace.lifecycle_revision,
    workspace.head_revision_id,
    workspace.state,
  ]);

  async function send(retry: boolean) {
    if (
      !authorized ||
      working.current ||
      upload ||
      publication ||
      specification
    )
      return;
    let request: Pending;
    if (retry) {
      if (
        !pending ||
        marker?.operation !== pending.attempt.operation ||
        marker.state !== "unconfirmed" ||
        !isRetryWindowOpen(pending.window)
      )
        return;
      request = pending;
    } else {
      if (
        !canReview ||
        !review ||
        review.lifecycle_revision !== workspace.lifecycle_revision ||
        review.head_revision_id !== workspace.head_revision_id
      )
        return;
      try {
        request = {
          saved: review,
          body: workspaceSuspendCommand(review),
          attempt: client.beginWorkspaceLifecycle(id, crypto.randomUUID()),
          window: null,
        };
      } catch {
        setMessage("Resolve earlier workspace operations before suspension.");
        return;
      }
    }
    const version = epoch.current,
      retryEpoch = retries.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let accepted = false;
    try {
      const result = await client.mutate(
        workspacePath(scope, id) + "/lifecycle",
        request.body,
        request.attempt.operationKey,
      );
      request = {
        ...request,
        window:
          retryEpoch === retries.current
            ? (request.window ?? result.retryWindow)
            : null,
      };
      if (result.status !== 202) throw new Error("Unexpected lifecycle status");
      const operation = validateWorkspaceSuspended(
        result.value,
        scope,
        request.saved,
        result.actions.location,
      );
      // An exact late acknowledgement settles its own marker even after unmount.
      client.settleWorkspaceLifecycle(request.attempt.operation, true);
      accepted = true;
      if (version !== epoch.current) return;
      setPending(null);
      setReview(null);
      setConfirmed({ saved: request.saved, operation });
      await refresh.current(request.saved);
      if (version === epoch.current)
        setMessage(
          "Workspace suspension confirmed. Metadata is retained; new work and changes are blocked.",
        );
    } catch (error) {
      if (accepted) {
        if (version === epoch.current)
          setMessage(
            "Suspension receipt confirmed. Refresh its status and workspace metadata to finish verification.",
          );
        return;
      }
      const denied =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0));
      if (!retry && denied)
        client.settleWorkspaceLifecycle(request.attempt.operation, false);
      if (version !== epoch.current) return;
      if (!retry && denied) {
        setPending(null);
        setReview(null);
        setMessage(
          "Suspension was refused. Upload or cleanup work may still be pending, or access changed.",
        );
        return;
      }
      if (error instanceof RequestError)
        request = {
          ...request,
          window:
            error.status !== null && error.status >= 400 && error.status < 500
              ? null
              : retryEpoch === retries.current
                ? (request.window ?? error.retryWindow)
                : null,
        };
      if (retryEpoch !== retries.current)
        request = { ...request, window: null };
      setPending(request);
      setMessage(
        "Suspension remains unconfirmed. Workspace changes are paused. A metadata read or denied retry cannot resolve this command.",
      );
    } finally {
      working.current = false;
      if (version === epoch.current) setBusy(false);
    }
  }
  async function status() {
    if (!confirmed || !authorized || working.current) return;
    const version = epoch.current;
    working.current = true;
    setBusy(true);
    try {
      const path = workOperationPath(scope, confirmed.operation.operation_id);
      const result = await client.query(
        ["workspace-suspension-status", id, crypto.randomUUID()],
        path,
      );
      if (result.status !== 200) throw new Error("Unexpected operation status");
      const current = validateWorkspaceSuspended(
        result.value,
        scope,
        confirmed.saved,
        path,
      );
      if (
        Object.entries(confirmed.operation).some(
          ([key, value]) => current[key as keyof typeof current] !== value,
        )
      )
        throw new Error("Changed immutable operation");
      if (version !== epoch.current) return;
      await refresh.current(confirmed.saved);
      if (version === epoch.current)
        setMessage(
          "Workspace suspension confirmed. Status and retained metadata are current.",
        );
    } catch {
      if (version === epoch.current)
        setMessage("Suspension status is unavailable. No command was resent.");
    } finally {
      working.current = false;
      if (version === epoch.current) setBusy(false);
    }
  }
  if (!authorized && !marker && !confirmed) return null;
  return (
    <section aria-label="Workspace suspension">
      <h5>Workspace suspension</h5>
      <p>
        Suspension preserves files, specifications and storage charges. The
        server requires all upload, scan, download and cleanup work to be
        settled.
      </p>
      {eligible && (
        <button disabled={!canReview} onClick={() => setReview(workspace)}>
          Review workspace suspension
        </button>
      )}
      {review && (
        <div role="group" aria-label="Review workspace suspension">
          <p>
            Request suspension of {review.name}, lifecycle revision{" "}
            {review.lifecycle_revision}, with{" "}
            {review.head_revision_id === null
              ? "no file revision"
              : `file revision ${review.head_revision_id}`}
            . Existing work will not be canceled. Restore is not available.
          </p>
          <button disabled={!canReview} onClick={() => void send(false)}>
            Confirm workspace suspension
          </button>
          <button disabled={busy} onClick={() => setReview(null)}>
            Cancel suspension review
          </button>
        </div>
      )}
      {pending && (
        <button
          disabled={busy || !authorized || !isRetryWindowOpen(pending.window)}
          onClick={() => void send(true)}
        >
          Retry exact workspace suspension
        </button>
      )}
      {confirmed && (
        <>
          <p>
            Operation {confirmed.operation.operation_id}:{" "}
            {confirmed.operation.state}
          </p>
          <button disabled={busy || !authorized} onClick={() => void status()}>
            Refresh workspace suspension status
          </button>
        </>
      )}
      {marker?.state === "unconfirmed" && (
        <p>
          Workspace suspension outcome is unconfirmed. File and specification
          changes are paused.
        </p>
      )}
      {marker?.state === "suspended" && !confirmed && (
        <p>
          A suspension receipt has been confirmed. Refresh workspace metadata.
        </p>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
