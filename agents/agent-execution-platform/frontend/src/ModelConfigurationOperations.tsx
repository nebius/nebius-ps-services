import { useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  modelConfigurationCommand,
  modelConfigurationPath,
  validateModelConfigurationOperation,
} from "./lib/model-configurations";
import type {
  ModelConfiguration,
  ModelConfigurationContracts,
  ModelConfigurationOperationKind,
} from "./lib/model-configurations";
import {
  boundedRetryWindow,
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";

type Pending = {
  kind: ModelConfigurationOperationKind;
  candidate: ModelConfiguration;
  body: ReturnType<typeof modelConfigurationCommand>;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};
type Confirmed = {
  kind: ModelConfigurationOperationKind;
  candidate: ModelConfiguration;
  record: ModelConfigurationContracts["ProjectModelOperation"];
  location: string;
};

export function ModelConfigurationOperations({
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
  onConfirmed: (
    candidate: ModelConfiguration,
    kind: ModelConfigurationOperationKind,
  ) => Promise<void>;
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
    session.project_permissions.permissions.includes("project.models.manage") &&
    session.project_permissions.permissions.includes("project.models.read");
  function available(kind: ModelConfigurationOperationKind) {
    try {
      modelConfigurationCommand(candidate, kind);
      return true;
    } catch {
      return false;
    }
  }
  const canStart = authorized && !blocked && !unknown && !busy && !paused;
  const canReview = canStart && available("disable");
  useLayoutEffect(() => {
    setReview(null);
    setPaused(false);
  }, [candidate]);
  // The parent keys this component by configuration within the session.
  // A head refresh invalidates review, but the original operation still
  // belongs to its saved revision and can return a terminal receipt.
  // The first enabled action must already belong to this session generation.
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
  async function send(kind: ModelConfigurationOperationKind, retry = false) {
    if (working.current || busy || blocked || paused || !authorized) return;
    let request: Pending;
    if (retry) {
      if (
        !pending ||
        pending.kind !== kind ||
        !unknown ||
        !isRetryWindowOpen(pending.window)
      )
        return;
      request = pending;
    } else {
      if (!canStart || !available(kind) || (kind === "disable" && !review))
        return;
      try {
        const saved = structuredClone(kind === "disable" ? review! : candidate);
        request = {
          kind,
          candidate: saved,
          body: modelConfigurationCommand(saved, kind),
          key: crypto.randomUUID(),
          window: null,
          resolve: client.beginCreate("model-configuration"),
        };
      } catch {
        setMessage(
          "Resolve the earlier configuration change before starting another operation.",
        );
        return;
      }
    }
    const epoch = generation.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setConfirmed(null);
    setMessage("");
    let accepted = false;
    try {
      const scope = {
        tenant: request.candidate.tenant_id,
        project: request.candidate.application_project_id,
      };
      const result = await client.mutate(
        modelConfigurationPath(scope, request.candidate.configuration_id) +
          "/" +
          request.kind,
        request.body,
        request.key,
      );
      if (epoch !== generation.current) return;
      request = {
        ...request,
        window:
          retryEpoch === retryGeneration.current
            ? boundedRetryWindow(request.window, result.retryWindow)
            : null,
      };
      setPending(request);
      const operation = validateModelConfigurationOperation(
        result.value,
        result.status,
        result.actions.location,
        request.candidate,
        request.kind,
      );
      request.resolve();
      accepted = true;
      setPending(null);
      setReview(null);
      setPaused(request.kind === "disable");
      setConfirmed({
        kind: request.kind,
        candidate: request.candidate,
        record: operation,
        location: result.actions.location!,
      });
      setMessage(
        request.kind === "disable"
          ? "Draft disablement confirmed. Credentials and earlier operations are retained."
          : "Saved configuration validated locally. Model capabilities and runtime access are not checked.",
      );
      await refresh.current(request.candidate, request.kind);
    } catch (error) {
      if (accepted) {
        if (epoch === generation.current)
          setMessage(
            request.kind === "disable"
              ? "Disablement confirmed. Refresh the saved configuration before continuing."
              : "Local validation confirmed. Refresh the saved configuration before continuing.",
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
          request.kind === "disable"
            ? "Disablement was refused. Refresh current access and review the saved draft again."
            : "Validation was refused. Refresh current access and the saved configuration before trying again.",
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
        (request.kind === "disable" ? "Disablement" : "Validation") +
          " remains unconfirmed. Configuration writes are paused. A detail read or denied retry cannot confirm this command.",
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
        ["model-configuration-operation", confirmed.record.operation_id],
        confirmed.location,
      );
      if (epoch !== generation.current) return;
      validateModelConfigurationOperation(
        result.value,
        result.status,
        confirmed.location,
        confirmed.candidate,
        confirmed.kind,
        confirmed.record,
      );
      setMessage(
        confirmed.kind === "disable"
          ? "Saved disablement operation verified. This confirms the local draft fence; credentials remain retained."
          : "Saved validation operation verified. Model capabilities and runtime access are not checked.",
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
    <section aria-label="Saved model configuration operations">
      {message && <p role="status">{message}</p>}
      <h5>Validate saved configuration</h5>
      <p>
        Check the saved configuration locally. This does not contact a provider,
        qualify model capabilities or activate the model. Unsaved form changes
        are excluded.
      </p>
      <button
        type="button"
        disabled={!canStart || !available("validate")}
        onClick={() => void send("validate")}
      >
        Validate saved model configuration
      </button>
      <h5>Disable saved draft</h5>
      <p>
        This action is available only before a configuration has an active
        revision. It retains credentials and earlier operation records.
      </p>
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
            onClick={() => void send("disable")}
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
          onClick={() => void send(pending.kind, true)}
        >
          {pending.kind === "disable"
            ? "Retry original draft disablement"
            : "Retry original configuration validation"}
        </button>
      )}
      {confirmed && (
        <>
          <p>
            {confirmed.kind === "disable" ? "Disablement" : "Validation"}
            {" operation: "}
            {confirmed.record.operation_id} · {confirmed.record.state}. Saved
            revision: {confirmed.record.revision}.
          </p>
          <button
            type="button"
            disabled={busy || blocked || !authorized}
            onClick={() => void status()}
          >
            {confirmed.kind === "disable"
              ? "Refresh disablement operation"
              : "Refresh validation operation"}
          </button>
        </>
      )}
    </section>
  );
}
