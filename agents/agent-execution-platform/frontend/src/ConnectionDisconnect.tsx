import { useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  connectionDisconnectCommand,
  connectionPath,
  validateConnectionDisconnectOperation,
} from "./lib/credential-connections";
import type {
  Reservation,
  ConnectionOperation,
} from "./lib/credential-connections";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";

type Pending = {
  candidate: Reservation;
  body: ReturnType<typeof connectionDisconnectCommand>;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};
type Confirmed = {
  candidate: Reservation;
  record: ConnectionOperation;
  location: string;
};

export function ConnectionDisconnect({
  candidate,
  session,
  client,
  blocked,
  onConfirmed,
}: {
  candidate: Reservation;
  session: SessionView;
  client: ReturnType<typeof createSessionClient>;
  blocked: boolean;
  onConfirmed: (candidate: Reservation) => Promise<void>;
}) {
  const [review, setReview] = useState<Reservation | null>(null);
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
    client.hasUnconfirmedCreate("connection-reservation"),
  );
  const authorized =
    session.access_state === "active" &&
    session.tenant_id === candidate.tenant_id &&
    session.project_permissions?.application_project_id ===
      candidate.application_project_id &&
    session.project_permissions.permissions.includes(
      "project.credentials.manage",
    );
  let valid = false;
  try {
    connectionDisconnectCommand(candidate);
    valid = true;
  } catch {
    /* Unavailable transition. */
  }
  const canReview =
    authorized && valid && !blocked && !unknown && !busy && !paused;
  // Bind the displayed reservation before its enabled controls can receive input.
  useLayoutEffect(() => {
    ++generation.current;
    ++retryGeneration.current;
    setReview(null);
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
  }, [client, session, candidate]);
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
          body: connectionDisconnectCommand(review),
          key: crypto.randomUUID(),
          window: null,
          resolve: client.beginCreate("connection-reservation"),
        };
      } catch {
        setMessage(
          "Resolve the earlier connection command before disconnecting this reservation.",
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
      const scope = {
        tenant: request.candidate.tenant_id,
        project: request.candidate.application_project_id!,
      };
      const result = await client.mutate(
        connectionPath(scope, request.candidate.connection_id) + "/disconnect",
        request.body,
        request.key,
      );
      request = {
        ...request,
        window:
          retryEpoch === retryGeneration.current
            ? (request.window ?? result.retryWindow)
            : null,
      };
      const operation = validateConnectionDisconnectOperation(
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
        "Local reservation disconnection confirmed. Earlier records are retained.",
      );
      await refresh.current(request.candidate);
    } catch (error) {
      if (accepted) {
        if (epoch === generation.current)
          setMessage(
            "Disconnection confirmed. Refresh the saved reservation before continuing.",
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
          "Disconnection was refused. Refresh current access and review the saved reservation again.",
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
                ? (request.window ?? error.retryWindow)
                : null,
        };
      if (retryEpoch !== retryGeneration.current)
        request = { ...request, window: null };
      setPending(request);
      setMessage(
        "Disconnection remains unconfirmed. Configuration writes are paused. A detail read or denied retry cannot confirm this command.",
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
        ["connection-disconnect-operation", confirmed.record.operation_id],
        confirmed.location,
      );
      if (epoch !== generation.current) return;
      validateConnectionDisconnectOperation(
        result.value,
        result.status,
        confirmed.location,
        confirmed.candidate,
        confirmed.record,
      );
      setMessage(
        "Saved disconnect operation verified. This confirms the local reservation fence; no provider revocation was needed.",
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
    <section aria-label="Disconnect connection reservation">
      <h5>Disconnect saved reservation</h5>
      <p>
        This action is available only for a saved never-enrolled reservation. It
        retains reservation metadata and earlier operation records.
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
        Review connection reservation disconnect
      </button>
      {review && !unknown && (
        <section aria-label="Review connection reservation disconnect">
          <p>
            Connection: {review.connection_id}. Saved generation:{" "}
            {review.generation}. Authorization generation:{" "}
            {review.authorization_generation}.
          </p>
          <p>
            Environment: {review.environment_id}. Unsaved form changes are
            excluded.
          </p>
          <p>
            Disconnecting prevents new attachment of this reservation. No
            credentials were enrolled, and no provider revocation or active-work
            cleanup is claimed.
          </p>
          <button
            type="button"
            disabled={!canReview}
            onClick={() => void send()}
          >
            Confirm connection reservation disconnect
          </button>
          <button type="button" disabled={busy} onClick={() => setReview(null)}>
            Cancel connection reservation disconnect review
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
          Retry original connection reservation disconnect
        </button>
      )}
      {confirmed && (
        <>
          <p>
            Disconnect operation: {confirmed.record.operation_id} ·{" "}
            {confirmed.record.state}.
          </p>
          <button
            type="button"
            disabled={busy || blocked || !authorized}
            onClick={() => void status()}
          >
            Refresh connection disconnect operation
          </button>
        </>
      )}
    </section>
  );
}
