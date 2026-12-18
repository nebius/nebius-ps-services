import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, useOutletContext, useParams } from "react-router";
import type { WorkspaceContext } from "./ProductLanding";
import type { SessionView } from "./lib/contracts";
import { CaseCancellation } from "./CaseCancellation";
import { isRetryWindowOpen, RequestError } from "./lib/session";
import type { RetryWindow } from "./lib/session";
import {
  receiptPath,
  supportPath,
  ticketIdentity,
  ticketMessageBody,
  ticketPath,
  validateTicket,
  validateTicketAdmission,
  validateTicketBody,
  validateTicketMessageAdmission,
  validateTicketMessageReceipt,
  validateTicketReceipt,
} from "./lib/support-tickets";
import type {
  Ticket,
  TicketBody,
  TicketMessageBody,
  TicketMessageReceipt,
  TicketReceipt,
  TicketScope,
} from "./lib/support-tickets";

type Pending = {
  body: TicketBody;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};

export function SupportTickets() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId, projectId, caseId } = useParams();
  const { session, selected } = context;
  const matches =
    session?.access_state === "active" &&
    session.principal_type === "tenant_user" &&
    tenantId === session.tenant_id &&
    projectId === selected &&
    projectId === session.project_permissions?.application_project_id;
  return (
    <section className="panel" aria-label="Support tickets">
      <h2>AI Support · Tickets</h2>
      {!matches || !tenantId || !projectId || !session ? (
        <p role="status">
          Choose the matching authorized project above to open Support tickets.
        </p>
      ) : caseId !== undefined && !ticketIdentity(caseId) ? (
        <p role="status">This ticket link is invalid.</p>
      ) : (
        <TicketWorkspace
          key={JSON.stringify([
            session.principal_id,
            tenantId,
            projectId,
            caseId ?? null,
          ])}
          context={context}
          session={session}
          scope={{ tenant: tenantId, project: projectId }}
          caseId={caseId}
        />
      )}
    </section>
  );
}

function TicketWorkspace({
  context,
  session,
  scope,
  caseId,
}: {
  context: WorkspaceContext;
  session: SessionView;
  scope: TicketScope;
  caseId: string | undefined;
}) {
  const { client, refreshAccess } = context;
  const permissions = session.project_permissions?.permissions ?? [];
  const canCreate = permissions.includes("chat.use");
  const canRead = permissions.includes("case.read");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [receipt, setReceipt] = useState<TicketReceipt | null>(null);
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [notice, setNotice] = useState("");
  const [available, setAvailable] = useState(true);
  const [busy, setBusy] = useState(false);
  const epoch = useRef(0),
    working = useRef(false),
    authorized = useRef(true);
  const active = useRef<AbortController | null>(null);
  const unknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("case"),
  );

  useEffect(() => {
    authorized.current = true;
    setAvailable(true);
    function clear(reason?: 401 | 403) {
      ++epoch.current;
      authorized.current = false;
      active.current?.abort();
      active.current = null;
      working.current = false;
      setBusy(false);
      setAvailable(false);
      setMessage("");
      setPending(null);
      setReceipt(null);
      setTicket(null);
      setNotice(
        reason
          ? "Current ticket access is unavailable. Refresh access before continuing."
          : "",
      );
    }
    const unregister = client.registerTeardown(clear);
    return () => {
      unregister();
      clear();
    };
  }, [client, session]);

  async function loadTicket() {
    if (!caseId || !canRead || !authorized.current || working.current) return;
    const version = epoch.current;
    const controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    setNotice("");
    try {
      const result = await client.query(
        ["support-ticket", caseId],
        ticketPath(caseId),
        controller.signal,
      );
      if (version !== epoch.current) return;
      if (result.status !== 200) throw new Error("Invalid ticket read status");
      setTicket(
        validateTicket(
          result.value,
          caseId,
          scope.project,
          ticket ?? undefined,
        ),
      );
    } catch {
      if (version === epoch.current)
        setNotice("Ticket metadata is unavailable. Refresh to try again.");
    } finally {
      if (version === epoch.current) {
        working.current = false;
        setBusy(false);
        active.current = null;
      }
    }
  }
  useEffect(() => {
    if (caseId && canRead) void loadTicket();
    // Each freshly published session or locator admits one read. Refresh is explicit.
  }, [caseId, client, session, canRead]);

  async function submit(retry: boolean) {
    if (!canCreate || !authorized.current || working.current || caseId) return;
    let intent = pending;
    if (retry) {
      if (!intent || !isRetryWindowOpen(intent.window)) {
        setNotice(
          "The original retry window is unavailable or expired. The outcome remains unconfirmed.",
        );
        return;
      }
    } else {
      if (unknown || intent) return;
      try {
        const body = validateTicketBody(
          { message, application_project_id: scope.project },
          scope.project,
        );
        const key = crypto.randomUUID();
        intent = {
          body,
          key,
          window: null,
          resolve: client.beginCreate("case"),
        };
        setReceipt(null);
      } catch {
        setNotice("Enter a message of 1–16000 valid characters.");
        return;
      }
    }
    const selected = intent!;
    setPending(selected);
    const version = epoch.current;
    const controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    setNotice("");
    try {
      const result = await client.mutate(
        "/v1/cases",
        selected.body,
        selected.key,
        controller.signal,
      );
      if (version !== epoch.current) return;
      if (!retry) selected.window = result.retryWindow;
      const confirmed = validateTicketAdmission(
        result.status,
        result.value,
        result.actions.location,
        window.location.origin,
      );
      // The admission receipt settles this send, independent of later reads.
      selected.resolve();
      setPending(null);
      setMessage("");
      setReceipt(confirmed);
      setNotice(
        "Ticket admission confirmed. The receipt describes the command, not an agent or completed investigation.",
      );
    } catch (error) {
      if (version !== epoch.current) return;
      if (!retry && error instanceof RequestError)
        selected.window = error.retryWindow;
      setPending({ ...selected });
      setNotice(
        "Ticket admission could not be confirmed. Keep the original request for an explicit retry while its server window is valid.",
      );
    } finally {
      if (version === epoch.current) {
        working.current = false;
        setBusy(false);
        active.current = null;
      }
    }
  }

  async function refreshReceipt() {
    if (!receipt || !canCreate || !authorized.current || working.current)
      return;
    const original = receipt;
    const version = epoch.current;
    const controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    try {
      const result = await client.query(
        ["support-receipt", original.command_id],
        receiptPath(original.command_id),
        controller.signal,
      );
      if (version !== epoch.current) return;
      if (result.status !== 200) throw new Error("Invalid receipt read status");
      setReceipt(validateTicketReceipt(result.value, original));
      setNotice("Receipt refreshed. Ticket admission remains confirmed.");
    } catch {
      if (version === epoch.current)
        setNotice(
          "Receipt refresh is unavailable. The observed ticket admission remains confirmed.",
        );
    } finally {
      if (version === epoch.current) {
        working.current = false;
        setBusy(false);
        active.current = null;
      }
    }
  }

  return (
    <>
      <button
        type="button"
        disabled={busy}
        onClick={() =>
          void refreshAccess().catch(() =>
            setNotice("Current access is unavailable."),
          )
        }
      >
        Refresh ticket access
      </button>
      {!available && <p>Current ticket access is unavailable.</p>}
      {notice && <p role="status">{notice}</p>}
      {unknown && (
        <p role="status">
          A ticket admission in this project remains unconfirmed. New intake is
          paused; a read or access refresh cannot resolve it.
        </p>
      )}
      {!caseId ? (
        <>
          <p>
            Create a manual support ticket. No agent or team selection is
            needed.
          </p>
          {!canCreate && <p>Ticket intake requires chat.use.</p>}
          {canCreate && available && (
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void submit(false);
              }}
            >
              <label>
                Ticket message
                <textarea
                  value={message}
                  maxLength={32000}
                  disabled={busy || unknown}
                  onChange={(event) => setMessage(event.target.value)}
                />
              </label>
              <button type="submit" disabled={busy || unknown || !message}>
                Submit ticket
              </button>
            </form>
          )}
          {pending && available && canCreate && (
            <button
              type="button"
              disabled={busy || !isRetryWindowOpen(pending.window)}
              onClick={() => void submit(true)}
            >
              Retry original ticket request
            </button>
          )}
          {receipt && available && (
            <article aria-label="Ticket admission receipt">
              <h3>Ticket admission receipt</h3>
              <p>Command: {receipt.command_id}</p>
              <p>Receipt status: {receipt.status}</p>
              <p>Ticket: {receipt.case_id}</p>
              {canCreate && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void refreshReceipt()}
                >
                  Refresh ticket receipt
                </button>
              )}
              {canRead && (
                <Link to={supportPath(scope, receipt.case_id!)}>
                  Open ticket metadata
                </Link>
              )}
            </article>
          )}
        </>
      ) : (
        <>
          <Link to={supportPath(scope)}>Manual ticket intake</Link>
          {!canRead && <p>Ticket metadata requires case.read.</p>}
          {canRead && available && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void loadTicket()}
            >
              Refresh ticket metadata
            </button>
          )}
          {ticket && available && (
            <>
              <article aria-label="Ticket metadata">
                <h3>Ticket {ticket.case_id}</h3>
                <p>Phase: {ticket.phase}</p>
                <p>Case workflow health: {ticket.execution_health}</p>
                <p>Updated: {ticket.updated_at}</p>
                <p>Delivery: {ticket.delivery_status}</p>
                <p>Cleanup pending: {ticket.cleanup_pending ? "Yes" : "No"}</p>
                <p>
                  {ticket.run_id === null
                    ? "No current Run is recorded."
                    : `Current Run reference: ${ticket.run_id}`}
                </p>
                <p>
                  {ticket.investigation_command_id === null
                    ? "No investigation command is recorded."
                    : `Investigation command reference: ${ticket.investigation_command_id}`}
                </p>
                <p>
                  This view contains ticket metadata. Conversation history is
                  not included in this projection.
                </p>
              </article>
              <CaseCancellation
                key={JSON.stringify([ticket.case_id, ticket.generation])}
                client={client}
                session={session}
                scope={scope}
                ticket={ticket}
              />
              <TicketMessages
                context={context}
                session={session}
                ticket={ticket}
              />
            </>
          )}
        </>
      )}
    </>
  );
}

type PendingMessage = {
  path: string;
  caseId: string;
  body: TicketMessageBody;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};

function TicketMessages({
  context,
  session,
  ticket,
}: {
  context: WorkspaceContext;
  session: SessionView;
  ticket: Ticket;
}) {
  const { client } = context;
  const permissions = session.project_permissions?.permissions ?? [];
  const canContribute =
    permissions.includes("chat.use") && permissions.includes("case.contribute");
  const cancellation = useSyncExternalStore(
    client.subscribeCaseCancellation,
    () => client.caseCancellation(ticket.case_id, ticket.generation),
  );
  const cancellationFenced =
    cancellation !== null ||
    ticket.cancellation !== undefined ||
    ticket.phase === "canceling" ||
    ticket.phase === "canceled";
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState<PendingMessage | null>(null);
  const [receipt, setReceipt] = useState<TicketMessageReceipt | null>(null);
  const [notice, setNotice] = useState("");
  const [available, setAvailable] = useState(true);
  const [busy, setBusy] = useState(false);
  const epoch = useRef(0),
    working = useRef(false),
    authorized = useRef(true);
  const active = useRef<AbortController | null>(null);
  const unknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("case-message"),
  );

  useEffect(() => {
    authorized.current = true;
    setAvailable(true);
    function clear() {
      ++epoch.current;
      authorized.current = false;
      active.current?.abort();
      active.current = null;
      working.current = false;
      setBusy(false);
      setAvailable(false);
      setMessage("");
      setPending(null);
      setReceipt(null);
      setNotice("");
    }
    const unregister = client.registerTeardown(clear);
    return () => {
      unregister();
      clear();
    };
  }, [client, session]);

  async function send(retry: boolean) {
    if (
      !canContribute ||
      !authorized.current ||
      working.current ||
      cancellationFenced ||
      client.caseCancellation(ticket.case_id, ticket.generation) !== null
    )
      return;
    let intent = pending;
    if (retry) {
      if (!intent || !isRetryWindowOpen(intent.window)) {
        setNotice(
          "The original retry window is unavailable or expired. The message outcome remains unconfirmed.",
        );
        return;
      }
    } else {
      if (unknown || intent) return;
      try {
        intent = {
          path: `${ticketPath(ticket.case_id)}/messages`,
          caseId: ticket.case_id,
          body: ticketMessageBody(message, ticket),
          key: crypto.randomUUID(),
          window: null,
          resolve: client.beginCreate("case-message"),
        };
        setReceipt(null);
      } catch {
        setNotice("Enter a message of 1–16000 valid characters.");
        return;
      }
    }
    const selected = intent!;
    setPending(selected);
    const version = epoch.current;
    const controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    setNotice("");
    try {
      const result = await client.mutate(
        selected.path,
        selected.body,
        selected.key,
        controller.signal,
      );
      if (version !== epoch.current) return;
      if (!retry) selected.window = result.retryWindow;
      const confirmed = validateTicketMessageAdmission(
        result.status,
        result.value,
        result.actions.location,
        window.location.origin,
        { case_id: selected.caseId, generation: selected.body.generation },
      );
      selected.resolve();
      setPending(null);
      setMessage("");
      setReceipt(confirmed);
      setNotice(
        "Message admission confirmed. This receipt does not confirm application to the conversation or investigation progress.",
      );
    } catch (error) {
      if (version !== epoch.current) return;
      if (!retry && error instanceof RequestError)
        selected.window = error.retryWindow;
      setPending({ ...selected });
      setNotice(
        error instanceof RequestError && error.status === 409
          ? "The ticket message request conflicts with current ticket state. Admission remains unconfirmed; refreshing metadata cannot settle this send or reopen the ticket."
          : "Message admission could not be confirmed. Keep the original request for an explicit retry while its server window is valid.",
      );
    } finally {
      if (version === epoch.current) {
        working.current = false;
        setBusy(false);
        active.current = null;
      }
    }
  }

  async function refreshReceipt() {
    if (!receipt || !canContribute || !authorized.current || working.current)
      return;
    const original = receipt;
    const version = epoch.current;
    const controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    try {
      const result = await client.query(
        ["support-message-receipt", original.command_id],
        receiptPath(original.command_id),
        controller.signal,
      );
      if (version !== epoch.current) return;
      if (result.status !== 200)
        throw new Error("Invalid message receipt read status");
      setReceipt(
        validateTicketMessageReceipt(result.value, original, original),
      );
      setNotice(
        "Message receipt refreshed. Message admission remains confirmed.",
      );
    } catch {
      if (version === epoch.current)
        setNotice(
          "Message receipt refresh is unavailable. The observed message admission remains confirmed.",
        );
    } finally {
      if (version === epoch.current) {
        working.current = false;
        setBusy(false);
        active.current = null;
      }
    }
  }

  return (
    <section aria-label="Ticket messages">
      <h3>Add a ticket message</h3>
      {!canContribute && (
        <p>Ticket messages require chat.use and case.contribute.</p>
      )}
      {cancellationFenced && (
        <p role="status">
          Ticket message submissions are blocked by cancellation.
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {unknown && (
        <p role="status">
          A ticket message in this project remains unconfirmed. New messages are
          paused; a read or access refresh cannot resolve it.
        </p>
      )}
      {canContribute && available && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void send(false);
          }}
        >
          <label>
            New ticket message
            <textarea
              value={message}
              maxLength={32000}
              disabled={busy || unknown || cancellationFenced}
              onChange={(event) => setMessage(event.target.value)}
            />
          </label>
          <button
            type="submit"
            disabled={busy || unknown || cancellationFenced || !message}
          >
            Send ticket message
          </button>
        </form>
      )}
      {pending && available && canContribute && (
        <button
          type="button"
          disabled={
            busy || cancellationFenced || !isRetryWindowOpen(pending.window)
          }
          onClick={() => void send(true)}
        >
          Retry original message request
        </button>
      )}
      {receipt && available && (
        <article aria-label="Ticket message admission receipt">
          <h3>Ticket message admission receipt</h3>
          <p>Message command: {receipt.command_id}</p>
          <p>Message receipt status: {receipt.status}</p>
          <p>
            Ticket: {receipt.case_id}; generation: {receipt.generation};
            sequence: {receipt.sequence}
          </p>
          {canContribute && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void refreshReceipt()}
            >
              Refresh message receipt
            </button>
          )}
        </article>
      )}
    </section>
  );
}
