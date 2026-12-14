import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useOutletContext, useParams } from "react-router";
import type { WorkspaceContext } from "./ProductLanding";
import type { Project } from "./lib/contracts";
import {
  lifecycleBinding,
  lifecyclePath,
  lifecycleReceiptIdentity,
  lifecycleReceiptPath,
  lifecycleScope,
  projectPath,
  suspensionCommand,
  validateLifecycleProject,
  validateLifecycleReceipt,
} from "./lib/project-lifecycle";
import type { LifecycleCommand, LifecycleScope } from "./lib/project-lifecycle";
import { isRetryWindowOpen, RequestError } from "./lib/session";
import type { ProjectLifecycleAttempt, RetryWindow } from "./lib/session";

type Pending = {
  body: LifecycleCommand;
  attempt: ProjectLifecycleAttempt;
  window: RetryWindow | null;
};

export function ProjectLifecycle() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId, projectId } = useParams();
  const scope = lifecycleScope(context.session, context.selected);
  if (!scope || tenantId !== scope.tenant || projectId !== scope.project)
    return (
      <section className="panel">
        <h2>Project lifecycle</h2>
        <p>Select a project you can manage to view its lifecycle settings.</p>
      </section>
    );
  return (
    <LifecyclePanel
      key={JSON.stringify([
        scope,
        context.session?.authorization_revision,
        context.session?.project_permissions?.authorization_revision,
      ])}
      context={context}
      scope={scope}
    />
  );
}

function LifecyclePanel({
  context,
  scope,
}: {
  context: WorkspaceContext;
  scope: LifecycleScope;
}) {
  const { client } = context;
  const currentContext = useRef(context);
  currentContext.current = context;
  const [project, setProject] = useState<Project | null>(null);
  const [reason, setReason] = useState("");
  const [review, setReview] = useState(false);
  const [message, setMessage] = useState("Loading current project…");
  const [busy, setBusy] = useState(true);
  const [pending, setPending] = useState<Pending | null>(null);
  const working = useRef(false),
    generation = useRef(0);
  const retryGeneration = useRef(0);
  const lifetime = useRef<AbortController | null>(null);
  const marker = useSyncExternalStore(client.subscribeProjectLifecycle, () =>
    client.projectLifecycle(scope.project),
  );
  const identity = JSON.stringify(scope);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    const admitted = ++generation.current;
    const invalidRetry = () => {
      retryGeneration.current += 1;
      setPending((value) => (value ? { ...value, window: null } : null));
    };
    document.addEventListener("visibilitychange", invalidRetry);
    window.addEventListener("pagehide", invalidRetry);
    window.addEventListener("pageshow", invalidRetry);
    void client
      .query(
        ["project-lifecycle", scope.project],
        projectPath(scope),
        controller.signal,
      )
      .then(async (response) => {
        if (admitted !== generation.current) return;
        if (response.status !== 200)
          throw new Error("Project metadata unavailable");
        const value = validateLifecycleProject(response.value, scope);
        const advertised = currentContext.current.projects.find(
          (p) => p.application_project_id === scope.project,
        );
        if (
          advertised &&
          (advertised.status !== value.status ||
            advertised.revision !== value.revision ||
            advertised.authorization_revision !== value.authorization_revision)
        ) {
          await currentContext.current.refreshAccess();
          return;
        }
        setProject(value);
        setMessage("");
      })
      .catch(() => {
        if (admitted === generation.current)
          setMessage(
            "Current project metadata is unavailable. Refresh access before continuing.",
          );
      })
      .finally(() => {
        if (admitted === generation.current) setBusy(false);
      });
    return () => {
      ++generation.current;
      controller.abort();
      lifetime.current = null;
      document.removeEventListener("visibilitychange", invalidRetry);
      window.removeEventListener("pagehide", invalidRetry);
      window.removeEventListener("pageshow", invalidRetry);
    };
  }, [client, identity]);

  async function accept(
    value: unknown,
    attempt: ProjectLifecycleAttempt,
    receiptId: string,
  ) {
    const receipt = validateLifecycleReceipt(value, scope, attempt, receiptId);
    client.resolveProjectLifecycle(scope.project, attempt.operation);
    setPending(null);
    setReason("");
    setReview(false);
    if (receipt.state === "suspended") {
      setMessage("Suspension confirmed. Refreshing current access…");
      await currentContext.current.refreshAccess();
    } else {
      setProject(null);
      setMessage(
        receipt.state === "fenced"
          ? "The project changed before this request. Suspension was refused. Refresh access to review its current state."
          : "Suspension was refused. Refresh access to review the current project state.",
      );
    }
  }

  async function send(retry = false) {
    if (working.current || busy || !lifetime.current || (!retry && marker))
      return;
    let request: Pending;
    try {
      if (retry) {
        if (
          !pending ||
          !isRetryWindowOpen(pending.window) ||
          marker?.operation !== pending.attempt.operation
        )
          return;
        request = pending;
      } else {
        if (!project || !review) return;
        const body = suspensionCommand(project, scope, reason);
        const attempt = client.beginProjectLifecycle(scope.project, {
          operationKey: crypto.randomUUID(),
          ...lifecycleBinding(scope, body),
        });
        request = { body, attempt, window: null };
        setPending(request);
      }
    } catch {
      setMessage(
        "Review the current project and enter a valid reason before continuing.",
      );
      return;
    }
    working.current = true;
    setBusy(true);
    const admitted = generation.current;
    const retryAdmitted = retryGeneration.current;
    try {
      const response = await client.mutate(
        lifecyclePath(scope),
        request.body,
        request.attempt.operationKey,
        lifetime.current.signal,
      );
      if (admitted !== generation.current) return;
      setPending({
        ...request,
        window:
          retryAdmitted === retryGeneration.current
            ? response.retryWindow
            : null,
      });
      const id = lifecycleReceiptIdentity(scope, response.actions.location);
      client.recordProjectLifecycleReceipt(
        scope.project,
        request.attempt.operation,
        id,
      );
      if (response.status !== 202)
        throw new Error("Unexpected lifecycle response");
      await accept(response.value, request.attempt, id);
    } catch (error) {
      if (admitted !== generation.current) return;
      if (error instanceof RequestError) {
        setPending({
          ...request,
          window:
            retryAdmitted === retryGeneration.current
              ? error.retryWindow
              : null,
        });
        try {
          const id = lifecycleReceiptIdentity(scope, error.actions.location);
          client.recordProjectLifecycleReceipt(
            scope.project,
            request.attempt.operation,
            id,
          );
        } catch {
          /* No validated reconciliation identity was supplied. */
        }
      }
      setMessage(
        "This suspension request could not be confirmed. Check its receipt or refresh current access; do not submit a new request.",
      );
    } finally {
      working.current = false;
      if (admitted === generation.current) setBusy(false);
    }
  }

  async function reconcile() {
    if (!marker?.receiptId || working.current || busy || !lifetime.current)
      return;
    const admitted = generation.current;
    working.current = true;
    setBusy(true);
    try {
      const response = await client.query(
        ["project-lifecycle-receipt", marker.receiptId],
        lifecycleReceiptPath(scope, marker.receiptId),
        lifetime.current.signal,
      );
      if (admitted !== generation.current) return;
      if (response.status !== 200)
        throw new Error("Unexpected receipt response");
      await accept(response.value, marker, marker.receiptId);
    } catch {
      if (admitted === generation.current)
        setMessage(
          "The earlier suspension request remains unconfirmed. Current access or the receipt is unavailable.",
        );
    } finally {
      working.current = false;
      if (admitted === generation.current) setBusy(false);
    }
  }

  return (
    <section className="panel" aria-label="Project lifecycle">
      <h2>Project lifecycle</h2>
      {project && (
        <>
          <h3>{project.display_name}</h3>
          <p>Current status: {project.status.replaceAll("_", " ")}</p>
        </>
      )}
      {message && <p role="status">{message}</p>}
      {marker && (
        <p role="status">
          An earlier suspension request is unconfirmed. Its outcome must be
          resolved before another request.
        </p>
      )}
      {project?.status === "suspended" && (
        <p>
          Project content and new work are unavailable. Authorized
          administration remains available.
        </p>
      )}
      <button
        type="button"
        disabled={busy}
        onClick={() => void context.refreshAccess()}
      >
        Refresh current access
      </button>
      {marker?.receiptId && (
        <button type="button" disabled={busy} onClick={() => void reconcile()}>
          Check suspension receipt
        </button>
      )}
      {pending &&
        marker?.operation === pending.attempt.operation &&
        isRetryWindowOpen(pending.window) && (
          <button type="button" disabled={busy} onClick={() => void send(true)}>
            Retry same suspension request
          </button>
        )}
      {project &&
        ["active", "provisioning", "provisioning_failed"].includes(
          project.status,
        ) &&
        !marker &&
        !pending && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (review) void send();
              else setReview(true);
            }}
          >
            <label htmlFor="suspension-reason">Reason for suspension</label>
            <textarea
              id="suspension-reason"
              required
              maxLength={512}
              value={reason}
              disabled={busy || review}
              onChange={(event) => setReason(event.target.value)}
            />
            {review && (
              <div role="group" aria-label="Review project suspension">
                <p>
                  Suspending {project.display_name} prevents project content
                  access and new work. Existing resources remain held;
                  authorized administration remains available.
                </p>
                <p>Reason: {reason.trim()}</p>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setReview(false)}
                >
                  Back to edit
                </button>
              </div>
            )}
            <button type="submit" disabled={busy || !reason.trim()}>
              {review ? "Confirm suspension" : "Review suspension"}
            </button>
          </form>
        )}
    </section>
  );
}
