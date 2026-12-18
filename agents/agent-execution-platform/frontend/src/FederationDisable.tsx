import { useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { WorkspaceContext } from "./ProductLanding";
import type { SessionView } from "./lib/contracts";
import type { FederationConnection } from "./lib/federation";
import { federationActivationResource } from "./lib/federation";
import {
  federationDisableCommand,
  freezeDisableCandidate,
  validateFederationDisableResult,
} from "./lib/federation-disable";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { RetryWindow } from "./lib/session";

type Pending = {
  candidate: FederationConnection;
  body: ReturnType<typeof federationDisableCommand>;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};

export function FederationDisable({
  candidate,
  session,
  client,
  blocked,
  refreshTenantAccess,
}: {
  candidate: FederationConnection;
  session: SessionView;
  client: WorkspaceContext["client"];
  blocked: boolean;
  refreshTenantAccess: WorkspaceContext["refreshTenantAccess"];
}) {
  const [review, setReview] = useState<FederationConnection | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [paused, setPaused] = useState(false);
  const [message, setMessage] = useState("");
  const working = useRef(false),
    generation = useRef(0),
    retryGeneration = useRef(0);
  const refresh = useRef(refreshTenantAccess);
  refresh.current = refreshTenantAccess;
  const unknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("federation-write"),
  );
  const alternate =
    session.access_state === "active" &&
    !!session.identity_provider_id &&
    session.tenant_id === candidate.tenant_id &&
    session.identity_provider_id !== candidate.identity_provider_id &&
    session.governance_permissions.includes("tenant.federation.manage");
  let valid = false;
  try {
    federationDisableCommand(candidate);
    valid = true;
  } catch {
    /* Not a supported current candidate. */
  }
  const canReview =
    alternate && valid && !blocked && !unknown && !busy && !paused;

  useLayoutEffect(() => {
    ++generation.current;
    ++retryGeneration.current;
    setReview(null);
    setPending((value) => (value ? { ...value, window: null } : null));
    const invalidate = () => {
      ++retryGeneration.current;
      setPending((value) => (value ? { ...value, window: null } : null));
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
    if (working.current || busy || blocked || paused || !alternate) return;
    let request: Pending;
    if (retry) {
      if (!pending || !unknown || !isRetryWindowOpen(pending.window)) return;
      request = pending;
    } else {
      if (!review || !canReview) return;
      try {
        request = {
          candidate: review,
          body: federationDisableCommand(review),
          key: crypto.randomUUID(),
          window: null,
          resolve: client.beginCreate("federation-write"),
        };
      } catch {
        setMessage(
          "Resolve the earlier federation change before disabling this provider.",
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
    let confirmed = false;
    try {
      const result = await client.mutate(
        federationActivationResource(
          request.candidate.tenant_id,
          request.candidate.identity_provider_id,
        ) + "/disable",
        request.body,
        request.key,
      );
      if (epoch !== generation.current) return;
      request = {
        ...request,
        window:
          retryEpoch === retryGeneration.current
            ? (request.window ?? result.retryWindow)
            : null,
      };
      setPending(request);
      validateFederationDisableResult(
        result.value,
        result.status,
        result.actions.location,
        request.candidate,
      );
      request.resolve();
      confirmed = true;
      setPending(null);
      setReview(null);
      setPaused(true);
      setMessage("Disablement confirmed. Refreshing current tenant access…");
      await refresh.current();
    } catch (error) {
      if (confirmed) {
        if (epoch === generation.current)
          setMessage(
            "Disablement confirmed, but current access could not be refreshed. Refresh tenant access before continuing.",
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
          "Disablement was refused. Refresh current tenant access and review the saved provider again. The server requires an alternate tenant-administrator session.",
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
        "Disablement remains unconfirmed. New federation changes are paused. A provider read or denied retry cannot confirm the original command.",
      );
    } finally {
      working.current = false;
      if (epoch === generation.current) setBusy(false);
    }
  }

  return (
    <section aria-label="Disable saved sign-in settings">
      <h4>Disable sign-in</h4>
      <p>
        A tenant administrator signed in through a different provider can
        disable these saved settings. The server verifies that authority.
      </p>
      {!alternate && (
        <p>
          Sign in through a different provider with tenant-administrator access
          before disabling this provider.
        </p>
      )}
      {message && <p role="status">{message}</p>}
      <button
        type="button"
        disabled={!canReview}
        onClick={() => {
          setReview(freezeDisableCandidate(candidate));
          setMessage("");
        }}
      >
        Review disablement
      </button>
      {review && !unknown && (
        <section aria-label="Review provider disablement">
          <h5>Disable {review.display_name}</h5>
          <p>
            Saved provider: {review.identity_provider_id}. Expected revision:{" "}
            {review.revision}.
          </p>
          <p>
            Issuer: {review.issuer}. Client ID: {review.client_id}. Unsaved form
            changes are not included.
          </p>
          <p>
            This stops new sign-in and pending callbacks, revokes existing
            sessions using this provider and clears its candidate credential.
            Activation history is retained. Your alternate-provider session
            remains subject to current access checks.
          </p>
          <button
            type="button"
            disabled={!canReview}
            onClick={() => void send()}
          >
            Confirm disablement
          </button>
          <button type="button" disabled={busy} onClick={() => setReview(null)}>
            Cancel disablement review
          </button>
        </section>
      )}
      {pending && unknown && (
        <>
          <button
            type="button"
            disabled={
              busy ||
              blocked ||
              paused ||
              !alternate ||
              !isRetryWindowOpen(pending.window)
            }
            onClick={() => void send(true)}
          >
            Retry original disablement
          </button>
          <p>
            Only this mounted control retains the original body and key. Leaving
            it discards retry material without resolving the outcome.
          </p>
        </>
      )}
    </section>
  );
}
