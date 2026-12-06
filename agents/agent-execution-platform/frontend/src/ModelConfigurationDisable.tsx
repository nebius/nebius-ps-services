import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  modelConfigurationDisableCommand,
  modelConfigurationPath,
  validateModelConfigurationDisableOperation,
} from "./lib/model-configurations";
import type {
  ModelConfiguration,
  ModelConfigurationContracts,
} from "./lib/model-configurations";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";

type Pending = {
  candidate: ModelConfiguration;
  body: ReturnType<typeof modelConfigurationDisableCommand>;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};
type Confirmed = {
  candidate: ModelConfiguration;
  record: ModelConfigurationContracts["ProjectModelOperation"];
  location: string;
};

export function ModelConfigurationDisable({
  candidate,
  session,
  client,
  blocked,
  onConfirmed,
}: {
  candidate: ModelConfiguration;
  session: SessionView;
  client: ReturnType<typeof createSessionClient>;
  blocked: boolean;
  onConfirmed: (candidate: ModelConfiguration) => Promise<void>;
}) {
  const [review, setReview] = useState<ModelConfiguration | null>(null);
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
    client.hasUnconfirmedCreate("model-configuration"),
  );
  const authorized =
    session.access_state === "active" &&
    session.tenant_id === candidate.tenant_id &&
    session.project_permissions?.application_project_id ===
      candidate.application_project_id &&
    session.project_permissions.permissions.includes("project.models.manage");
  let valid = false;
  try {
    modelConfigurationDisableCommand(candidate);
    valid = true;
  } catch {
    /* Unavailable transition. */
  }
  const canReview =
    authorized && valid && !blocked && !unknown && !busy && !paused;
  useEffect(() => {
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
          body: modelConfigurationDisableCommand(review),
          key: crypto.randomUUID(),
          window: null,
          resolve: client.beginCreate("model-configuration"),
        };
      } catch {
        setMessage(
          "Resolve the earlier configuration change before disabling this draft.",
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
        project: request.candidate.application_project_id,
      };
      const result = await client.mutate(
        modelConfigurationPath(scope, request.candidate.configuration_id) +
          "/disable",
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
      const operation = validateModelConfigurationDisableOperation(
        result.value,
        result.status,
        result.actions.location,
        request.candidate,
      );
      request.resolve();
      accepted = true;
      setPending(null);
      setReview(null);
      setPaused(true);
      setConfirmed({
        candidate: request.candidate,
        record: operation,
        location: result.actions.location!,
      });
      setMessage(
        "Draft disablement confirmed. Credentials and earlier operations are retained.",
      );
      await refresh.current(request.candidate);
    } catch (error) {
      if (accepted) {
        if (epoch === generation.current)
          setMessage(
            "Disablement confirmed. Refresh the saved configuration before continuing.",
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
          "Disablement was refused. Refresh current access and review the saved draft again.",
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
        ["model-disable-operation", confirmed.record.operation_id],
        confirmed.location,
      );
      if (epoch !== generation.current) return;
      validateModelConfigurationDisableOperation(
        result.value,
        result.status,
        confirmed.location,
        confirmed.candidate,
        confirmed.record,
      );
      setMessage(
        "Saved disablement operation verified. This confirms the local draft fence; credentials remain retained.",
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
    <section aria-label="Disable model configuration">
      <h5>Disable saved draft</h5>
      <p>
        This action is available only before a configuration has an active
        revision. It retains credentials and earlier operation records.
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
        Review draft disablement
      </button>
      {review && !unknown && (
        <section aria-label="Review model draft disablement">
          <p>
            Configuration: {review.configuration_id}. Saved revision:{" "}
            {review.revision}. Candidate digest: {review.candidate_digest}.
          </p>
          <p>
            Model: {review.settings.model_profile_id}. Environment:{" "}
            {review.environment_id}. Unsaved form changes are excluded.
          </p>
          <p>
            Disabling prevents further draft edits, validation and new probe
            admission. It does not revoke credentials or prove cleanup of
            earlier admitted work.
          </p>
          <button
            type="button"
            disabled={!canReview}
            onClick={() => void send()}
          >
            Confirm draft disablement
          </button>
          <button type="button" disabled={busy} onClick={() => setReview(null)}>
            Cancel draft disablement review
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
          Retry original draft disablement
        </button>
      )}
      {confirmed && (
        <>
          <p>
            Disablement operation: {confirmed.record.operation_id} ·{" "}
            {confirmed.record.state}.
          </p>
          <button
            type="button"
            disabled={busy || blocked || !authorized}
            onClick={() => void status()}
          >
            Refresh disablement operation
          </button>
        </>
      )}
    </section>
  );
}
