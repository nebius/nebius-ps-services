import { useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  modelConnectionDisableCommand,
  modelConnectionPath,
  validateModelConnectionDisableOperation,
} from "./lib/model-connections";
import type { ModelConnectionContracts } from "./lib/model-connections";
type Connection = ModelConnectionContracts["ModelConnection"];
type ModelConnectionOperation =
  ModelConnectionContracts["ModelConnectionOperation"];
import {
  boundedRetryWindow,
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";

type Pending = {
  candidate: Connection;
  body: ReturnType<typeof modelConnectionDisableCommand>;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};
type Confirmed = {
  candidate: Connection;
  record: ModelConnectionOperation;
  location: string;
};

export function ModelConnectionDisable({
  candidate,
  session,
  client,
  blocked,
  onConfirmed,
}: {
  candidate: Connection;
  session: SessionView;
  client: ReturnType<typeof createSessionClient>;
  blocked: boolean;
  onConfirmed: (candidate: Connection) => Promise<void>;
}) {
  const [review, setReview] = useState<Connection | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [confirmed, setConfirmed] = useState<Confirmed | null>(null);
  const [busy, setBusy] = useState(false);
  const [paused, setPaused] = useState(false);
  const [message, setMessage] = useState("");
  const working = useRef(false),
    generation = useRef(0),
    retryGeneration = useRef(0);
  const refresh = useRef(onConfirmed);
  refresh.current = onConfirmed;
  const unknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("project-model"),
  );
  const authorized =
    session.access_state === "active" &&
    session.tenant_id === candidate.tenant_id &&
    session.project_permissions?.application_project_id ===
      candidate.application_project_id &&
    session.project_permissions.permissions.includes("project.models.manage");
  let valid = false;
  try {
    modelConnectionDisableCommand(candidate);
    valid = true;
  } catch {
    /* Unavailable transition. */
  }
  const canReview =
    authorized && valid && !blocked && !unknown && !busy && !paused;
  // Replace the review when the head changes, keeping the original
  // operation bound to this scoped connection until its receipt arrives.
  useLayoutEffect(() => {
    setReview(null);
  }, [candidate]);
  useLayoutEffect(() => {
    ++generation.current;
    ++retryGeneration.current;
    setBusy(false);
    setPending((v) => (v ? { ...v, window: null } : null));
    const invalidate = () => {
      ++retryGeneration.current;
      setPending((v) => (v ? { ...v, window: null } : null));
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    return () => {
      ++generation.current;
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session]);
  async function send(retry = false) {
    if (working.current || busy || blocked || paused || !authorized) return;
    let request: Pending;
    if (retry) {
      if (!pending || !unknown || !isRetryWindowOpen(pending.window)) return;
      request = pending;
    } else {
      if (!review || !canReview) return;
      try {
        request = {
          candidate: review,
          body: modelConnectionDisableCommand(review),
          key: crypto.randomUUID(),
          window: null,
          resolve: client.beginCreate("project-model"),
        };
      } catch {
        setMessage(
          "Resolve the earlier connection command before disabling this model connection.",
        );
        return;
      }
    }
    const epoch = generation.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let accepted = false;
    try {
      const result = await client.mutate(
        modelConnectionPath(request.candidate) + "/disable",
        request.body,
        request.key,
      );
      request = {
        ...request,
        window:
          retryEpoch === retryGeneration.current
            ? boundedRetryWindow(request.window, result.retryWindow)
            : null,
      };
      const operation = validateModelConnectionDisableOperation(
        result.value,
        result.status,
        result.actions.location,
        request.candidate,
      );
      request.resolve();
      accepted = true;
      if (epoch !== generation.current) return;
      setPending(null);
      setReview(null);
      setPaused(true);
      setConfirmed({
        candidate: request.candidate,
        record: operation,
        location: result.actions.location!,
      });
      setMessage(
        "Local model connection disablement confirmed. Earlier records are retained.",
      );
      await refresh.current(request.candidate);
    } catch (error) {
      if (accepted) {
        if (epoch === generation.current)
          setMessage(
            "Disablement confirmed. Refresh the saved model connection before continuing.",
          );
        return;
      }
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0));
      if (!retry && rejected) request.resolve();
      if (epoch !== generation.current) return;
      if (!retry && rejected) {
        setPending(null);
        setReview(null);
        setPaused(true);
        setMessage(
          "Disablement was refused. Refresh current access and review the saved model connection again.",
        );
        return;
      }
      if (error instanceof RequestError)
        request = {
          ...request,
          window:
            error.status !== null && error.status >= 400 && error.status < 500
              ? null
              : retryEpoch === retryGeneration.current
                ? boundedRetryWindow(request.window, error.retryWindow)
                : null,
        };
      if (retryEpoch !== retryGeneration.current)
        request = { ...request, window: null };
      setPending(request);
      setMessage(
        "Disablement remains unconfirmed. Configuration writes are paused. A detail read or denied retry cannot confirm this command.",
      );
    } finally {
      working.current = false;
      if (epoch === generation.current) setBusy(false);
    }
  }
  async function status() {
    if (!confirmed || !authorized || blocked || working.current) return;
    const epoch = generation.current;
    working.current = true;
    setBusy(true);
    try {
      const result = await client.query(
        ["model-connection-disable-operation", confirmed.record.operation_id],
        confirmed.location,
      );
      if (epoch !== generation.current) return;
      validateModelConnectionDisableOperation(
        result.value,
        result.status,
        confirmed.location,
        confirmed.candidate,
        confirmed.record,
      );
      setMessage(
        "Saved disable operation verified. This confirms the local model connection fence; this does not establish provider revocation or custody cleanup.",
      );
    } catch {
      if (epoch === generation.current)
        setMessage(
          "The saved operation could not be verified with current access. No command was resent.",
        );
    } finally {
      working.current = false;
      if (epoch === generation.current) setBusy(false);
    }
  }
  return (
    <section aria-label="Disable model connection">
      <h5>Disable saved model connection</h5>
      <p>
        This action is available only for a saved never-active model connection.
        It retains model connection metadata and earlier operation records.
      </p>
      {message && <p role="status">{message}</p>}
      <button
        type="button"
        disabled={!canReview}
        onClick={() => {
          setReview(structuredClone(candidate));
          setMessage("");
        }}
      >
        Review model connection disable
      </button>
      {review && !unknown && (
        <section aria-label="Review model connection disable">
          <p>
            Connection: {review.connection_id}. Saved revision:{" "}
            {review.revision}. Candidate digest: {review.candidate_digest}.
          </p>
          <p>
            Environment: {review.settings.environment_id}. Unsaved form changes
            are excluded.
          </p>
          <p>
            Disabling prevents new revisions, credentials and configuration
            admission. Earlier credential custody stays retained; provider
            revocation and active-work cleanup are not claimed.
          </p>
          <button
            type="button"
            disabled={!canReview}
            onClick={() => void send()}
          >
            Confirm model connection disable
          </button>
          <button type="button" disabled={busy} onClick={() => setReview(null)}>
            Cancel model connection disable review
          </button>
        </section>
      )}
      {pending && unknown && (
        <button
          type="button"
          disabled={
            busy ||
            blocked ||
            paused ||
            !authorized ||
            !isRetryWindowOpen(pending.window)
          }
          onClick={() => void send(true)}
        >
          Retry original model connection disable
        </button>
      )}
      {confirmed && (
        <>
          <p>
            Disable operation: {confirmed.record.operation_id} ·{" "}
            {confirmed.record.state}.
          </p>
          <button
            type="button"
            disabled={busy || blocked || !authorized}
            onClick={() => void status()}
          >
            Refresh connection disable operation
          </button>
        </>
      )}
    </section>
  );
}
