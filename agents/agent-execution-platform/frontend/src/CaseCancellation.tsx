import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import type { CaseCancellationAttempt } from "./lib/session-outcomes";
import {
  receiptPath,
  ticketCancellationBody,
  ticketPath,
  validateTicketCancellation,
  validateTicketMessageReceipt,
} from "./lib/support-tickets";
import type {
  Ticket,
  TicketCancellationBody,
  TicketCancellationReceipt,
  TicketScope,
} from "./lib/support-tickets";

type Review = { ticket: Ticket; body: TicketCancellationBody };
type Pending = Review & {
  attempt: CaseCancellationAttempt;
  window: RetryWindow | null;
};

export function CaseCancellation({
  client,
  session,
  scope,
  ticket,
}: {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  scope: TicketScope;
  ticket: Ticket;
}) {
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [receipt, setReceipt] = useState<TicketCancellationReceipt | null>(
    null,
  );
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const epoch = useRef(0),
    retryEpoch = useRef(0),
    working = useRef(false);
  const marker = useSyncExternalStore(client.subscribeCaseCancellation, () =>
    client.caseCancellation(ticket.case_id, ticket.generation),
  );
  const permissions = session.project_permissions?.permissions ?? [];
  const authorized =
    session.access_state === "active" &&
    session.principal_type === "tenant_user" &&
    session.tenant_id === scope.tenant &&
    session.project_permissions?.application_project_id === scope.project &&
    ticket.application_project_id === scope.project &&
    permissions.includes("case.read") &&
    permissions.includes("task.cancel");
  const eligible =
    ticket.generation === 1 &&
    ticket.run_id === null &&
    !ticket.cancellation &&
    !["canceled", "canceling", "resolved", "unresolved", "rejected"].includes(
      ticket.phase,
    );

  useEffect(() => {
    ++epoch.current;
    const invalidate = () => {
      ++retryEpoch.current;
      setReview(null);
      setPending((value) => (value ? { ...value, window: null } : null));
    };
    const unregister = client.registerTeardown(() => {
      ++epoch.current;
      invalidate();
      setReason("");
      setPending(null);
      setReceipt(null);
      setNotice("");
      setBusy(false);
    });
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    return () => {
      ++epoch.current;
      ++retryEpoch.current;
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session, ticket.case_id, ticket.generation]);
  useEffect(() => {
    ++retryEpoch.current;
    setReview(null);
    setPending((value) => (value ? { ...value, window: null } : null));
  }, [ticket.objective_revision, ticket.run_id]);

  function prepare() {
    if (!authorized || !eligible || working.current || marker) return;
    try {
      setReview({ ticket, body: ticketCancellationBody(reason, ticket) });
      setNotice("");
    } catch {
      setNotice("Enter a cancellation reason of 1–16000 valid characters.");
    }
  }

  async function send(retry: boolean) {
    if (!authorized || working.current) return;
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
        !eligible ||
        marker ||
        !review ||
        review.ticket.case_id !== ticket.case_id ||
        review.body.generation !== ticket.generation ||
        review.body.expected_objective_revision !== ticket.objective_revision
      )
        return;
      try {
        request = {
          ...review,
          window: null,
          attempt: client.beginCaseCancellation(
            ticket.case_id,
            ticket.generation,
            ticket.objective_revision,
            crypto.randomUUID(),
          ),
        };
      } catch {
        setNotice(
          "Resolve the existing cancellation request before continuing.",
        );
        return;
      }
    }
    const version = epoch.current,
      retryVersion = retryEpoch.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setNotice("");
    try {
      const result = await client.mutate(
        ticketPath(request.ticket.case_id) + "/cancel",
        request.body,
        request.attempt.operationKey,
      );
      request = {
        ...request,
        window:
          retryVersion === retryEpoch.current
            ? (request.window ?? result.retryWindow)
            : null,
      };
      const confirmed = validateTicketCancellation(
        result.status,
        result.value,
        result.actions.location,
        window.location.origin,
        request.ticket,
      );
      // Only this exact acknowledgement may settle its own original scope.
      client.settleCaseCancellation(request.attempt.operation, true);
      if (version !== epoch.current) return;
      setReceipt(confirmed);
      setPending(null);
      setReview(null);
      setReason("");
      setNotice(
        "Cancellation admission confirmed. New ticket work is fenced; cleanup and already-admitted effects are not confirmed complete.",
      );
    } catch (error) {
      const definite =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0));
      if (!retry && definite)
        client.settleCaseCancellation(request.attempt.operation, false);
      if (version !== epoch.current) return;
      if (!retry && definite) {
        setPending(null);
        setReview(null);
        setNotice(
          "Cancellation was refused. Refresh current access and ticket metadata before reviewing again.",
        );
        return;
      }
      if (error instanceof RequestError)
        request = {
          ...request,
          window:
            error.status !== null && error.status >= 400 && error.status < 500
              ? null
              : retryVersion === retryEpoch.current
                ? (request.window ?? error.retryWindow)
                : null,
        };
      if (retryVersion !== retryEpoch.current)
        request = { ...request, window: null };
      setPending(request);
      setReview(null);
      setNotice(
        "Cancellation remains unconfirmed. Ticket messages are paused; metadata and access refresh cannot resolve this request.",
      );
    } finally {
      working.current = false;
      if (version === epoch.current) setBusy(false);
    }
  }

  async function refreshReceipt() {
    if (!authorized || !receipt || working.current) return;
    const previous = receipt,
      version = epoch.current;
    working.current = true;
    setBusy(true);
    try {
      const result = await client.query(
        [
          "case-cancellation-receipt",
          previous.command.command_id,
          crypto.randomUUID(),
        ],
        receiptPath(previous.command.command_id),
      );
      if (result.status !== 200) throw new Error("Invalid command status");
      const command = validateTicketMessageReceipt(result.value, ticket, {
        ...previous.command,
        case_id: ticket.case_id,
        generation: ticket.generation,
      });
      if (version !== epoch.current) return;
      setReceipt({ ...previous, command });
      setNotice(
        "Cancellation command receipt refreshed. Cleanup remains pending; this read does not confirm stopped effects.",
      );
    } catch {
      if (version === epoch.current)
        setNotice(
          "Cancellation receipt refresh is unavailable. The confirmed admission fence remains in place.",
        );
    } finally {
      working.current = false;
      if (version === epoch.current) setBusy(false);
    }
  }

  return (
    <section aria-label="Ticket cancellation">
      <h3>Cancel ticket work</h3>
      <p>
        Cancellation blocks new work. Cleanup may remain pending, and
        already-admitted effects may complete.
      </p>
      {!authorized && (
        <p>
          Cancellation requires current case.read and task.cancel permission.
        </p>
      )}
      {!eligible && !marker && (
        <p>Cancellation is unavailable for this ticket state.</p>
      )}
      {notice && <p role="status">{notice}</p>}
      {marker?.state === "unconfirmed" && (
        <p role="status">
          An earlier cancellation request remains unconfirmed. New ticket
          messages are paused.
        </p>
      )}
      {marker?.state === "received" && (
        <p role="status">
          Cancellation admission is fenced. Cleanup remains pending;
          already-admitted effects may complete.
        </p>
      )}
      {authorized && eligible && !marker && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            prepare();
          }}
        >
          <label>
            Cancellation reason
            <textarea
              value={reason}
              maxLength={32000}
              disabled={busy}
              onChange={(event) => {
                setReason(event.target.value);
                setReview(null);
              }}
            />
          </label>
          <button type="submit" disabled={busy || !reason}>
            Review ticket cancellation
          </button>
        </form>
      )}
      {review && !marker && authorized && (
        <div role="group" aria-label="Review ticket cancellation">
          <p>
            Ticket {review.ticket.case_id}, generation {review.body.generation},
            objective revision {review.body.expected_objective_revision}.
          </p>
          <p>Reason: {review.body.reason}</p>
          <p>
            Only new admission is fenced. This request does not prove that
            existing work stopped.
          </p>
          <button
            type="button"
            disabled={busy}
            onClick={() => void send(false)}
          >
            Confirm ticket cancellation
          </button>
          <button type="button" disabled={busy} onClick={() => setReview(null)}>
            Dismiss cancellation review
          </button>
        </div>
      )}
      {pending && authorized && marker?.state === "unconfirmed" && (
        <button
          type="button"
          disabled={busy || !isRetryWindowOpen(pending.window)}
          onClick={() => void send(true)}
        >
          Retry original cancellation request
        </button>
      )}
      {receipt && authorized && (
        <article aria-label="Cancellation admission receipt">
          <p>Cancellation command: {receipt.command.command_id}</p>
          <p>Command receipt status: {receipt.command.status}</p>
          <p>Cancellation generation: {receipt.cancellation_generation}</p>
          <button
            type="button"
            disabled={busy}
            onClick={() => void refreshReceipt()}
          >
            Refresh cancellation receipt
          </button>
        </article>
      )}
    </section>
  );
}
