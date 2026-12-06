import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  modelConfigurationFields,
  modelConfigurationIdentity,
  modelConfigurationPath,
  modelConfigurationSubmission,
  modelPurposes,
  validateModelConfiguration,
  validateModelConfigurationPage,
  validateModelConfigurationSaved,
} from "./lib/model-configurations";
import type {
  ModelConfiguration,
  ModelConfigurationBody,
  ModelConfigurationContracts,
  ModelConfigurationFields,
  ModelConfigurationScope,
  ModelConfigurationOperationKind,
} from "./lib/model-configurations";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import { ModelConfigurationOperations } from "./ModelConfigurationOperations";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  projectId: string;
  refreshAccess: () => Promise<void>;
};
type Pending = {
  identity: string | null;
  environment: string;
  path: string;
  body: ModelConfigurationBody;
  key: string;
  retryWindow: RetryWindow | null;
  resolve?: () => void;
};
const labels: [keyof ModelConfigurationFields, string][] = [
  ["environment", "Configuration environment"],
  ["connection", "Connection reference"],
  ["provider", "Provider profile reference"],
  ["model", "Model profile reference"],
  ["providerRevision", "Provider revision"],
  ["outputTokens", "Requested output token limit"],
  ["cost", "Requested cost limit (microunits)"],
  ["deadline", "Requested deadline (seconds)"],
];

export function ModelConfigurationDrafts(props: Props) {
  const { session, projectId } = props;
  const permissions = session.project_permissions;
  if (
    session.access_state !== "active" ||
    !session.tenant_id ||
    !session.principal_id ||
    permissions?.application_project_id !== projectId ||
    ![session.tenant_id, session.principal_id, projectId].every(
      modelConfigurationIdentity,
    )
  )
    return null;
  const canRead = permissions.permissions.includes("project.models.read");
  const canManage = permissions.permissions.includes("project.models.manage");
  if (!canRead && !canManage) return null;
  return (
    <ConfigurationPanel
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        projectId,
        session.authorization_revision,
        permissions.authorization_revision,
        canRead,
        canManage,
      ])}
      {...props}
      scope={{ tenant: session.tenant_id, project: projectId }}
      canRead={canRead}
      canManage={canManage}
    />
  );
}

function ConfigurationPanel({
  client,
  session,
  refreshAccess,
  scope,
  canRead,
  canManage,
}: Props & {
  scope: ModelConfigurationScope;
  canRead: boolean;
  canManage: boolean;
}) {
  const base = modelConfigurationPath(scope);
  const [page, setPage] = useState<
    ModelConfigurationContracts["ProjectModelConfigurationPage"] | null
  >(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [current, setCurrent] = useState<ModelConfiguration | null>(null);
  const [fields, setFields] = useState<ModelConfigurationFields | null>(null);
  const [review, setReview] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [needsRefresh, setNeedsRefresh] = useState<{
    identity: string;
    revision: number;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const version = useRef(0),
    retryGeneration = useRef(0),
    working = useRef(false);
  const readEpoch = useRef(crypto.randomUUID());
  const disabled = useRef(new Set<string>());
  const revisions = useRef(
    new Map<string, { revision: number; digest: string }>(),
  );
  const visited = useRef(new Set<string>());
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("model-configuration"),
  );

  function fresh(record: ModelConfiguration, minimum = 0) {
    const known = revisions.current.get(record.configuration_id);
    if (
      (disabled.current.has(record.configuration_id) &&
        record.state !== "disabled") ||
      record.revision < Math.max(minimum, known?.revision ?? 0) ||
      (record.revision === known?.revision &&
        record.candidate_digest !== known.digest)
    )
      throw new Error("Older or conflicting model configuration projection");
  }
  function remember(record: ModelConfiguration) {
    if (record.state === "disabled")
      disabled.current.add(record.configuration_id);
    revisions.current.set(record.configuration_id, {
      revision: record.revision,
      digest: record.candidate_digest,
    });
  }
  async function readPage(after: string | null) {
    const params = new URLSearchParams({ limit: "50" });
    if (after !== null) params.set("cursor", after);
    return validateModelConfigurationPage(
      (
        await client.query(
          ["model-configurations", readEpoch.current, after],
          `${base}?${params}`,
        )
      ).value,
      scope,
      after,
    );
  }
  function installPage(
    result: ModelConfigurationContracts["ProjectModelConfigurationPage"],
    after: string | null,
  ) {
    result.items.forEach((record) => fresh(record));
    if (
      after !== null &&
      result.next_cursor !== null &&
      visited.current.has(result.next_cursor)
    )
      throw new Error("Model configuration cursor loop");
    if (after === null) visited.current.clear();
    else visited.current.add(after);
    result.items.forEach(remember);
    setPage(result);
    setCursor(after);
  }
  async function readCurrent(identity: string, minimum = 0) {
    const result = validateModelConfiguration(
      (
        await client.query(
          ["model-configuration", readEpoch.current, identity],
          modelConfigurationPath(scope, identity),
        )
      ).value,
      scope,
      identity,
    );
    fresh(result, minimum);
    return result;
  }
  function installCurrent(result: ModelConfiguration) {
    fresh(result);
    remember(result);
    setCurrent(result);
    setFields(modelConfigurationFields(result));
    setReview(false);
    setNeedsRefresh(null);
    setPage((prior) =>
      prior
        ? {
            ...prior,
            items: prior.items.map((item) =>
              item.configuration_id === result.configuration_id ? result : item,
            ),
          }
        : prior,
    );
  }
  useEffect(() => {
    const admitted = ++version.current;
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      setPage(null);
      setCurrent(null);
      setFields(null);
      setPending(null);
      setNeedsRefresh(null);
      setBusy(false);
      setUnavailable(true);
      setMessage("");
      revisions.current.clear();
      disabled.current.clear();
      visited.current.clear();
    });
    const invalidate = () => {
      retryGeneration.current += 1;
      setPending((request) =>
        request ? { ...request, retryWindow: null } : null,
      );
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    if (canRead)
      void readPage(null)
        .then((result) => {
          if (version.current === admitted) installPage(result, null);
        })
        .catch(() => {
          if (version.current === admitted)
            setMessage(
              "Model configurations could not be loaded. Refresh current access to try again.",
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

  async function load(after: string | null, identity?: string) {
    if (
      !canRead ||
      unavailable ||
      working.current ||
      (identity !== undefined && pending?.identity === null)
    )
      return;
    const admitted = ++version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      if (identity !== undefined) {
        const minimum =
          needsRefresh?.identity === identity ? needsRefresh.revision : 0;
        const record = await readCurrent(identity, minimum);
        if (version.current !== admitted) return;
        if (
          pending &&
          "expected_revision" in pending.body &&
          (record.revision <= pending.body.expected_revision ||
            client.hasUnconfirmedCreate("model-configuration"))
        ) {
          setMessage(
            "The current head does not yet resolve this save. Editing remains paused.",
          );
          return;
        }
        installCurrent(record);
        setPending(null);
      } else {
        const result = await readPage(after);
        if (version.current !== admitted) return;
        installPage(result, after);
        if (uncertain)
          setMessage(
            "The configuration change remains unconfirmed. Matching list rows cannot confirm that request.",
          );
      }
    } catch {
      if (version.current === admitted) {
        if (identity !== undefined) {
          setNeedsRefresh({
            identity,
            revision: revisions.current.get(identity)?.revision ?? 1,
          });
          setFields(null);
        }
        setMessage(
          identity === undefined
            ? "Saved model configurations could not be refreshed."
            : "The current model configuration could not be refreshed. Editing this saved revision remains paused.",
        );
      }
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function refreshOperation(
    candidate: ModelConfiguration,
    kind: ModelConfigurationOperationKind,
  ) {
    // A terminal operation fences reads begun before its commit, including
    // query-cache deduplication and detail requests still in flight.
    version.current += 1;
    working.current = false;
    readEpoch.current = crypto.randomUUID();
    if (kind === "disable")
      installCurrent({
        ...candidate,
        state: "disabled",
        blocking_codes: ["configuration_disabled"],
      });
    else {
      // The immutable validation receipt describes its original revision only.
      // Refresh the head without inventing a state change or regressing it.
      setNeedsRefresh({
        identity: candidate.configuration_id,
        revision: candidate.revision,
      });
      setFields(null);
      setReview(false);
    }
    await load(null, candidate.configuration_id);
  }
  function start() {
    if (
      !canManage ||
      unavailable ||
      working.current ||
      pending ||
      client.hasUnconfirmedCreate("model-configuration")
    )
      return;
    version.current += 1;
    setCurrent(null);
    setFields(modelConfigurationFields());
    setNeedsRefresh(null);
    setReview(false);
    setMessage("");
  }
  function reviewDraft() {
    if (
      !fields ||
      !canManage ||
      pending ||
      needsRefresh ||
      working.current ||
      uncertain ||
      current?.state === "disabled" ||
      current?.state === "revoked"
    )
      return;
    try {
      modelConfigurationSubmission(fields, current ?? undefined);
      setReview(true);
      setMessage("");
    } catch {
      setMessage(
        "Enter every reference, choose a purpose and use whole-number limits. Output and deadline must be positive; cost may be zero.",
      );
    }
  }
  async function submit(request: Pending, retry: boolean) {
    if (
      !canManage ||
      unavailable ||
      working.current ||
      (!retry && client.hasUnconfirmedCreate("model-configuration")) ||
      (retry && !isRetryWindowOpen(request.retryWindow))
    )
      return;
    if (!retry) {
      try {
        request = {
          ...request,
          resolve: client.beginCreate("model-configuration"),
        };
      } catch {
        setMessage(
          "An earlier configuration change is still unconfirmed. New writes remain paused.",
        );
        return;
      }
    }
    const admitted = ++version.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow = request.retryWindow;
    try {
      const response = await client.mutate(
        request.path,
        request.body,
        request.key,
      );
      retryWindow =
        retryEpoch === retryGeneration.current
          ? (request.retryWindow ?? response.retryWindow)
          : null;
      const saved = validateModelConfigurationSaved(
        response.value,
        scope,
        request.body,
        request.environment,
        request.identity ?? undefined,
      );
      // Resolve only this operation, even if its editor has left the scope.
      request.resolve?.();
      if (version.current !== admitted) return;
      setPending(null);
      setReview(false);
      setFields(null);
      setCurrent(null);
      setNeedsRefresh({
        identity: saved.configuration_id,
        revision: saved.revision,
      });
      setMessage(
        `Model configuration revision ${saved.revision} saved. Capabilities are not checked.`,
      );
      // A replay is an immutable old receipt, never proof of today's head.
      if (canRead) {
        try {
          const head = await readCurrent(
            saved.configuration_id,
            saved.revision,
          );
          if (version.current !== admitted) return;
          installCurrent(head);
          setMessage(
            `Model configuration revision ${saved.revision} saved. Current revision: ${head.revision}.`,
          );
        } catch {
          if (version.current === admitted)
            setMessage(
              `Model configuration revision ${saved.revision} saved. Refresh its current detail before editing.`,
            );
        }
      }
    } catch (error) {
      const initialDenial =
        !retry &&
        (error instanceof ContractMismatchError ||
          (error instanceof RequestError &&
            [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0)));
      if (initialDenial) request.resolve?.();
      if (version.current !== admitted) return;
      if (
        error instanceof RequestError &&
        [413, 422].includes(error.status ?? 0) &&
        !retry
      ) {
        setPending(null);
        setReview(false);
        setMessage(
          "This model configuration was rejected. Review the references and requested limits before saving again.",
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
          retryWindow = request.retryWindow ?? error.retryWindow;
      }
      if (retryEpoch !== retryGeneration.current) retryWindow = null;
      setPending({ ...request, retryWindow });
      setMessage(
        error instanceof RequestError && error.status === 409
          ? "The saved configuration changed. Refresh its current detail before editing."
          : "This save could not be confirmed. Editing and new submissions remain paused.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function save() {
    if (
      !fields ||
      !review ||
      pending ||
      needsRefresh ||
      !canManage ||
      uncertain ||
      current?.state === "disabled" ||
      current?.state === "revoked" ||
      working.current
    )
      return;
    try {
      const body = modelConfigurationSubmission(fields, current ?? undefined);
      void submit(
        {
          identity: current?.configuration_id ?? null,
          environment: fields.environment,
          path: current
            ? `${modelConfigurationPath(scope, current.configuration_id)}/revisions`
            : base,
          body,
          key: crypto.randomUUID(),
          retryWindow: null,
        },
        false,
      );
    } catch {
      setReview(false);
      setMessage(
        "Review the model references and whole-number limits before saving.",
      );
    }
  }
  function retry() {
    if (!pending) return;
    if (!isRetryWindowOpen(pending.retryWindow)) {
      setPending({ ...pending, retryWindow: null });
      setMessage(
        "The retry window has closed. The earlier save outcome remains unconfirmed.",
      );
      return;
    }
    void submit(pending, true);
  }
  const blocked =
    busy ||
    !canManage ||
    Boolean(pending) ||
    Boolean(needsRefresh) ||
    uncertain ||
    current?.state === "disabled" ||
    current?.state === "revoked";
  const refreshIdentity =
    needsRefresh?.identity ?? pending?.identity ?? current?.configuration_id;
  return (
    <section
      className="model-configurations"
      aria-label="Project model configurations"
    >
      <h3>Project model configurations</h3>
      <p>
        Prepare model settings using references supplied by your administrator.
        Saving a draft does not contact a provider or activate a model.
      </p>
      {unavailable ? (
        <>
          <p role="alert">
            Current access changed. Refresh access before continuing.
          </p>
          <button type="button" onClick={() => void refreshAccess()}>
            Refresh configuration access
          </button>
        </>
      ) : (
        <>
          {message && <p role="status">{message}</p>}
          {uncertain && !pending && (
            <p role="status">
              An earlier configuration change is still unconfirmed. New
              configuration writes are paused in this project.
            </p>
          )}
          {!canRead && (
            <p>
              Your access does not include reading saved model configurations.
            </p>
          )}
          {canRead && !page && !message && (
            <p role="status">Loading model configurations…</p>
          )}
          {canRead && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void load(cursor)}
            >
              Refresh model configurations
            </button>
          )}
          {page && (
            <>
              {page.items.length ? (
                <ul className="draft-list">
                  {page.items.map((item) => (
                    <li key={item.configuration_id}>
                      <button
                        type="button"
                        disabled={busy || Boolean(pending)}
                        onClick={() => void load(null, item.configuration_id)}
                      >
                        {item.settings.model_profile_id} ·{" "}
                        {item.configuration_id} · revision {item.revision}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>
                  {current
                    ? "Refresh the list to see saved configurations."
                    : "No model configurations in this project."}
                </p>
              )}
              {page.next_cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void load(page.next_cursor)}
                >
                  Next model configurations
                </button>
              )}
              {cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void load(null)}
                >
                  First model configurations
                </button>
              )}
            </>
          )}
          {canManage && (
            <button
              type="button"
              disabled={busy || Boolean(pending) || uncertain}
              onClick={start}
            >
              New model configuration
            </button>
          )}
          {canRead && refreshIdentity && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void load(null, refreshIdentity)}
            >
              Refresh current configuration
            </button>
          )}
          {pending && (
            <>
              <p>
                Save outcome unconfirmed. Editing remains paused; there is no
                automatic resend.
              </p>
              <button
                type="button"
                disabled={
                  busy || !canManage || !isRetryWindowOpen(pending.retryWindow)
                }
                onClick={retry}
              >
                Retry exact configuration save
              </button>
            </>
          )}
          {current && (
            <article aria-label="Current model configuration">
              <h4>{current.configuration_id}</h4>
              <p>
                Current revision: {current.revision} ·{" "}
                {current.state.replaceAll("_", " ")}
              </p>
              <p>
                Model settings:{" "}
                {current.supported_settings.state === "unavailable"
                  ? "Not checked"
                  : "Qualified"}
              </p>
              <p>
                Prompt caching:{" "}
                {current.cache_options.state === "unavailable"
                  ? "Not checked"
                  : current.cache_options.state === "not_applicable"
                    ? "Not applicable"
                    : "Available"}
              </p>
              {current.active_revision !== null && (
                <p>
                  Active predecessor: revision {current.active_revision}. A new
                  draft leaves it unchanged.
                </p>
              )}
              <ul aria-label="Model configuration blockers">
                {current.blocking_codes.map((code) => (
                  <li key={code}>{code.replaceAll("_", " ")}</li>
                ))}
              </ul>
              <ModelConfigurationOperations
                key={current.configuration_id}
                candidate={current}
                session={session}
                client={client}
                blocked={
                  busy ||
                  unavailable ||
                  Boolean(pending) ||
                  Boolean(needsRefresh)
                }
                onConfirmed={refreshOperation}
              />
            </article>
          )}
          {fields && (
            <article aria-label="Model configuration draft">
              {review ? (
                <>
                  <h4>Review model configuration</h4>
                  <dl>
                    {[...labels, ["purpose", "Model purpose"] as const].map(
                      ([name, label]) => (
                        <div key={name}>
                          <dt>{label}</dt>
                          <dd>{fields[name]}</dd>
                        </div>
                      ),
                    )}
                  </dl>
                  <button type="button" disabled={blocked} onClick={save}>
                    Save model configuration draft
                  </button>
                  <button
                    type="button"
                    disabled={blocked}
                    onClick={() => setReview(false)}
                  >
                    Edit configuration fields
                  </button>
                </>
              ) : (
                <>
                  <fieldset disabled={blocked}>
                    <legend>
                      {current
                        ? "Revise model configuration"
                        : "New model configuration fields"}
                    </legend>
                    {labels.map(([name, label]) => (
                      <label key={name} htmlFor={`model-configuration-${name}`}>
                        {label}
                        <input
                          id={`model-configuration-${name}`}
                          value={fields[name]}
                          readOnly={name === "environment" && current !== null}
                          inputMode={
                            ["outputTokens", "cost", "deadline"].includes(name)
                              ? "numeric"
                              : "text"
                          }
                          onChange={(event) =>
                            setFields({ ...fields, [name]: event.target.value })
                          }
                        />
                      </label>
                    ))}
                    <label htmlFor="model-configuration-purpose">
                      Model purpose
                    </label>
                    <select
                      id="model-configuration-purpose"
                      value={fields.purpose}
                      onChange={(event) =>
                        setFields({ ...fields, purpose: event.target.value })
                      }
                    >
                      <option value="">Choose a purpose</option>
                      {modelPurposes.map((purpose) => (
                        <option key={purpose} value={purpose}>
                          {purpose}
                        </option>
                      ))}
                    </select>
                  </fieldset>
                  {canManage && (
                    <button
                      type="button"
                      disabled={blocked}
                      onClick={reviewDraft}
                    >
                      Review model configuration
                    </button>
                  )}
                </>
              )}
            </article>
          )}
        </>
      )}
    </section>
  );
}
