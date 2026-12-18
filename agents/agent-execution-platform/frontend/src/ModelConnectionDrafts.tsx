import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  validateModelConnection,
  disabledModelConnection,
  modelComponent,
  modelCredentialBase,
  currentModelCredentialConnection,
} from "./lib/model-connections";
import { ModelConnectionDisable } from "./ModelConnectionDisable";
import type { ModelConnectionContracts } from "./lib/model-connections";
import {
  boundedRetryWindow,
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import { ModelCredentials } from "./ModelCredentials";

type Owner = "tenant" | "project";
type Connection = ModelConnectionContracts["ModelConnection"];
type Settings = ModelConnectionContracts["ModelConnectionSettings"];
type Fields = {
  name: string;
  environment: string;
  profile: string;
  kind: "" | "managed" | "self_hosted";
  providerProject: string;
  region: string;
  billingOwner: string;
  locality: string;
  budgetOwner: string;
};
type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  projectId: string | null;
  refreshAccess: () => Promise<void>;
};
type Pending = {
  identity: string | null;
  previous: Connection | null;
  path: string;
  key: string;
  body:
    | ModelConnectionContracts["ModelConnectionCreate"]
    | ModelConnectionContracts["ModelConnectionRevision"];
  retryWindow: RetryWindow | null;
  resolveCreate?: () => void;
};
const emptyFields: Fields = {
  name: "",
  environment: "",
  profile: "",
  kind: "",
  providerProject: "",
  region: "",
  billingOwner: "",
  locality: "",
  budgetOwner: "",
};
function fieldsFor(settings: Settings): Fields {
  const metadata = settings.provider_metadata;
  return {
    ...emptyFields,
    name: settings.name,
    environment: settings.environment_id,
    profile: settings.provider_profile_id,
    ...(metadata.kind === "managed"
      ? {
          kind: metadata.kind,
          providerProject: metadata.provider_project_ref,
          region: metadata.region,
          billingOwner: metadata.billing_owner_ref,
        }
      : {
          kind: metadata.kind,
          locality: metadata.locality,
          budgetOwner: metadata.budget_owner_ref,
        }),
  };
}
function settingsFor(fields: Fields): Settings {
  if (!fields.kind) throw new Error("Provider kind required");
  const settings: Settings = {
    name: fields.name,
    environment_id: fields.environment,
    provider_profile_id: fields.profile,
    provider_metadata:
      fields.kind === "managed"
        ? {
            kind: "managed",
            provider_project_ref: fields.providerProject,
            region: fields.region,
            billing_owner_ref: fields.billingOwner,
          }
        : {
            kind: "self_hosted",
            locality: fields.locality,
            budget_owner_ref: fields.budgetOwner,
          },
  };
  const values = [
    settings.name,
    settings.environment_id,
    settings.provider_profile_id,
    ...Object.values(settings.provider_metadata),
  ];
  if (values.some((value) => !value.trim() || value.includes("\x00")))
    throw new Error("Invalid draft text");
  return validateModelConnection("ModelConnectionSettings", settings);
}

export function ModelConnectionDrafts(props: Props) {
  const { session, projectId } = props;
  const [owner, setOwner] = useState<Owner | "">("");
  const tenantAllowed =
    session.access_state === "active" &&
    session.governance_permissions.includes("tenant.models.manage");
  const projectAllowed =
    session.access_state === "active" &&
    projectId !== null &&
    projectId === session.project_permissions?.application_project_id &&
    session.project_permissions.permissions.some(
      (permission) =>
        permission === "project.models.read" ||
        permission === "project.models.manage",
    );
  const selected =
    (owner === "tenant" && tenantAllowed) ||
    (owner === "project" && projectAllowed)
      ? owner
      : "";
  if (!tenantAllowed && !projectAllowed) return null;
  return (
    <section className="model-connections" aria-label="Model connections">
      <h3>Model connections</h3>
      <p>
        Save connection settings as drafts. References are unverified; saving
        does not enroll credentials, contact a provider or activate a model.
      </p>
      <label htmlFor="model-owner">Connection owner</label>
      <select
        id="model-owner"
        value={selected}
        onChange={(event) => setOwner(event.target.value as Owner | "")}
      >
        <option value="">Choose an owner</option>
        {tenantAllowed && (
          <option value="tenant">Tenant: {session.tenant_display_name}</option>
        )}
        {projectAllowed && <option value="project">Current project</option>}
      </select>
      {selected && (
        <ConnectionScope
          key={JSON.stringify([
            session.principal_id,
            session.tenant_id,
            selected,
            selected === "project" ? projectId : null,
            session.authorization_revision,
            session.project_permissions?.authorization_revision,
          ])}
          {...props}
          owner={selected}
        />
      )}
    </section>
  );
}

function ConnectionScope({
  client,
  session,
  projectId,
  refreshAccess,
  owner,
}: Props & { owner: Owner }) {
  const project = owner === "project" ? projectId : null;
  const permissions: readonly string[] =
    owner === "tenant"
      ? session.governance_permissions
      : (session.project_permissions?.permissions ?? []);
  const canRead = permissions.includes(
    owner === "tenant" ? "tenant.models.manage" : "project.models.read",
  );
  const canCreate = permissions.includes(`${owner}.models.manage`);
  const canRevise =
    canCreate && permissions.includes(`${owner}.credentials.manage`);
  const unconfirmedCreate = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate(`${owner}-model`),
  );
  const base = `/v1/tenants/${modelComponent(session.tenant_id ?? "")}${project ? `/projects/${modelComponent(project)}` : ""}/model-connections`;
  const version = useRef(0);
  const readEpoch = useRef(crypto.randomUUID());
  const seenHeads = useRef(new Map<string, Connection>());
  const retryGeneration = useRef(0);
  const working = useRef(false);
  const [page, setPage] = useState<
    ModelConnectionContracts["ModelConnectionPage"] | null
  >(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [connection, setConnection] = useState<Connection | null>(null);
  const [stale, setStale] = useState(false);
  const [fields, setFields] = useState<Fields | null>(null);
  const [review, setReview] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");

  function checked(
    value: unknown,
    identity?: string,
    current = true,
  ): Connection {
    const record = validateModelConnection("ModelConnection", value);
    modelCredentialBase(record);
    if (
      record.tenant_id !== session.tenant_id ||
      record.owner_scope !== owner ||
      record.application_project_id !== project ||
      record.connection_id === "." ||
      record.connection_id === ".." ||
      (identity !== undefined && record.connection_id !== identity)
    )
      throw new Error("Wrong model owner");
    if (current) {
      const seen = seenHeads.current.get(record.connection_id);
      if (seen) currentModelCredentialConnection(record, seen);
      if (
        record.owner_scope === "project" &&
        record.state === "disabled" &&
        (record.active_revision !== null ||
          record.credential_generation !== null ||
          JSON.stringify(record.blocking_codes) !==
            JSON.stringify(["connection_disabled"]))
      )
        throw new Error("Unsupported disabled connection projection");
    }
    return record;
  }
  function checkedPage(value: unknown, after: string | null) {
    const result = validateModelConnection("ModelConnectionPage", value);
    if (
      result.items.length > 50 ||
      new Set(result.items.map((item) => item.connection_id)).size !==
        result.items.length ||
      (result.next_cursor !== null &&
        (result.items.length === 0 || result.next_cursor === after))
    )
      throw new Error("Invalid connection page");
    result.items.forEach((item) => checked(item));
    result.items.forEach((item) =>
      seenHeads.current.set(item.connection_id, item),
    );
    return result;
  }
  async function readPage(after: string | null) {
    const query = new URLSearchParams({ limit: "50" });
    if (after) query.set("cursor", after);
    const response = await client.query(
      ["model-connections", owner, readEpoch.current, after],
      `${base}?${query}`,
    );
    if (response.status !== 200)
      throw new Error("Incomplete model connections");
    return response.value;
  }
  useEffect(() => {
    const admitted = ++version.current;
    working.current = false;
    setStale(false);
    setPage(null);
    setCursor(null);
    setConnection(null);
    setFields(null);
    setPending(null);
    setReview(false);
    setBusy(false);
    setUnavailable(false);
    setMessage("");
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      seenHeads.current.clear();
      working.current = false;
      setPage(null);
      setConnection(null);
      setFields(null);
      setPending(null);
      setBusy(false);
      setUnavailable(true);
      setMessage("");
    });
    const invalidateRetry = () => {
      retryGeneration.current += 1;
      setPending((current) =>
        current ? { ...current, retryWindow: null } : null,
      );
    };
    document.addEventListener("visibilitychange", invalidateRetry);
    window.addEventListener("pagehide", invalidateRetry);
    window.addEventListener("pageshow", invalidateRetry);
    if (canRead)
      void readPage(null)
        .then((result) => {
          if (version.current === admitted) setPage(checkedPage(result, null));
        })
        .catch(() => {
          if (version.current === admitted)
            setMessage(
              "Model connections are unavailable. Refresh current access to try again.",
            );
        });
    return () => {
      version.current += 1;
      unregister();
      document.removeEventListener("visibilitychange", invalidateRetry);
      window.removeEventListener("pagehide", invalidateRetry);
      window.removeEventListener("pageshow", invalidateRetry);
    };
  }, [client, session, base, canRead]);

  async function reloadList(after: string | null) {
    if (!canRead || unavailable || working.current) return;
    const admitted = version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      const value = await readPage(after);
      if (version.current !== admitted) return;
      const result = checkedPage(value, after);
      const selected = result.items.find(
        (item) => item.connection_id === connection?.connection_id,
      );
      if (
        selected &&
        connection &&
        (selected.revision !== connection.revision ||
          selected.state !== connection.state ||
          selected.active_revision !== connection.active_revision ||
          selected.credential_generation !== connection.credential_generation)
      ) {
        setStale(true);
        setMessage(
          "The connection changed. Load the latest model revision before editing or staging credentials.",
        );
      }
      setPage(result);
      setCursor(after);
      if (pending?.identity === null)
        setMessage(
          "The model connection command remains unconfirmed. Current list records cannot establish its outcome.",
        );
    } catch {
      if (version.current === admitted)
        setMessage("Saved connections could not be refreshed.");
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function open(identity: string) {
    if (
      !canRead ||
      unavailable ||
      working.current ||
      pending?.identity === null
    )
      return;
    const known = Math.max(
      connection?.connection_id === identity ? connection.revision : 0,
      page?.items.find((item) => item.connection_id === identity)?.revision ??
        0,
    );
    const admitted = version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      const response = await client.query(
        ["model-connection", owner, readEpoch.current, identity],
        `${base}/${modelComponent(identity)}`,
      );
      if (version.current !== admitted) return;
      if (response.status !== 200)
        throw new Error("Incomplete connection detail");
      const record = checked(response.value, identity);
      if (record.revision < known)
        throw new Error("Older connection projection");
      seenHeads.current.set(record.connection_id, record);
      setStale(false);
      setConnection(record);
      setFields(fieldsFor(record.settings));
      setReview(false);
      if (pending)
        setMessage(
          "Current metadata does not confirm the earlier save. Retry only its exact original request while available.",
        );
    } catch {
      if (version.current === admitted) {
        if (connection?.connection_id === identity) setStale(true);
        setMessage("The latest model connection could not be loaded.");
      }
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function refreshDisabled(candidate: Connection) {
    ++version.current;
    working.current = false;
    readEpoch.current = crypto.randomUUID();
    const projection = checked(disabledModelConnection(candidate));
    seenHeads.current.set(projection.connection_id, projection);
    setStale(false);
    setConnection(projection);
    setPage(null);
    setCursor(null);
    await open(candidate.connection_id);
  }
  function start() {
    if (
      !canCreate ||
      unavailable ||
      working.current ||
      pending ||
      client.hasUnconfirmedCreate(`${owner}-model`)
    )
      return;
    setConnection(null);
    setStale(false);
    setFields({ ...emptyFields });
    setReview(false);
    setMessage("");
  }
  function reviewDraft() {
    if (
      !fields ||
      stale ||
      pending ||
      working.current ||
      client.hasUnconfirmedCreate(`${owner}-model`) ||
      (connection && ["disabled", "revoked"].includes(connection.state)) ||
      (connection ? !canRevise : !canCreate)
    )
      return;
    try {
      settingsFor(fields);
      setReview(true);
      setMessage("");
    } catch {
      setMessage(
        "Enter all required references and choose the provider type. Use plain text without NUL characters.",
      );
    }
  }
  async function submit(request: Pending, retry = false) {
    if (
      unavailable ||
      working.current ||
      (request.identity ? !canRevise : !canCreate) ||
      (!retry &&
        connection !== null &&
        ["disabled", "revoked"].includes(connection.state))
    )
      return;
    if (!retry) {
      try {
        request = {
          ...request,
          resolveCreate: client.beginCreate(`${owner}-model`),
        };
      } catch {
        setMessage(
          "An earlier create is still unconfirmed. Resolve its outcome before creating another connection.",
        );
        return;
      }
    }
    const admitted = version.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow = request.retryWindow;
    try {
      const result = await client.mutate(
        request.path,
        request.body,
        request.key,
      );
      retryWindow =
        retryEpoch === retryGeneration.current
          ? boundedRetryWindow(request.retryWindow, result.retryWindow)
          : null;
      const record = checked(
        result.value,
        request.identity ?? undefined,
        false,
      );
      if (
        result.status !== (request.identity === null ? 201 : 200) ||
        record.revision !== (request.previous?.revision ?? 0) + 1 ||
        (request.previous &&
          record.credential_connection_id !==
            request.previous.credential_connection_id) ||
        record.active_revision !==
          (request.previous?.active_revision ?? null) ||
        record.credential_generation !==
          (request.previous?.credential_generation ?? null) ||
        record.blocking_codes.length !== 1 ||
        record.blocking_codes[0] !== "provider_not_qualified" ||
        record.state !== "draft" ||
        JSON.stringify(fieldsFor(record.settings)) !==
          JSON.stringify(fieldsFor(request.body.settings))
      )
        throw new Error("Model save response differs");
      const currentHead = seenHeads.current.get(record.connection_id);
      if (
        currentHead &&
        (currentHead.credential_connection_id !==
          record.credential_connection_id ||
          (currentHead.revision === record.revision &&
            currentHead.candidate_digest !== record.candidate_digest))
      )
        throw new Error("Conflicting model save receipt");
      // A validated outcome can resolve its own marker after the editor left
      // this scope. Protected response data still cannot enter the new view.
      request.resolveCreate?.();
      if (version.current !== admitted) return;
      setStale(false);
      if (currentHead && currentHead.revision >= record.revision) {
        setConnection(currentHead);
        setFields(fieldsFor(currentHead.settings));
        setPending(null);
        setReview(false);
        setMessage(
          currentHead.state === "disabled"
            ? "Original save confirmed. The current connection remains disabled."
            : "Original save confirmed. The current revision is retained.",
        );
        return;
      }
      checked(record);
      seenHeads.current.set(record.connection_id, record);
      setConnection(record);
      setFields(fieldsFor(record.settings));
      setPending(null);
      setReview(false);
      setPage((current) =>
        current
          ? {
              ...current,
              items: current.items.map((item) =>
                item.connection_id === record.connection_id ? record : item,
              ),
            }
          : current,
      );
      setMessage(
        `Model draft revision ${record.revision} saved. No provider contacted.`,
      );
    } catch (error) {
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0));
      if (!retry && rejected) request.resolveCreate?.();
      if (version.current !== admitted) return;
      if (!retry && rejected) {
        setPending(null);
        setReview(false);
        if (
          request.previous &&
          error instanceof RequestError &&
          error.status === 409
        )
          setStale(true);
        setMessage(
          "The model draft was rejected. Refresh current access and saved metadata before reviewing again.",
        );
        return;
      }
      if (error instanceof RequestError) {
        if (error.status !== null && error.status >= 400 && error.status < 500)
          retryWindow = null;
        else if (retryEpoch === retryGeneration.current)
          retryWindow = boundedRetryWindow(
            request.retryWindow,
            error.retryWindow,
          );
      }
      if (retryEpoch !== retryGeneration.current) retryWindow = null;
      setPending({ ...request, retryWindow });
      setMessage(
        error instanceof RequestError && error.status === 409
          ? "This model revision conflicts with the saved connection. Load the latest revision before editing."
          : "This save could not be confirmed. Reconcile the saved connection before submitting again.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function save() {
    if (!fields || pending || stale || !review) return;
    const settings = settingsFor(fields);
    const body = connection
      ? validateModelConnection("ModelConnectionRevision", {
          expected_revision: connection.revision,
          settings,
        })
      : validateModelConnection("ModelConnectionCreate", { settings });
    void submit({
      identity: connection?.connection_id ?? null,
      previous: connection,
      path: connection
        ? `${base}/${modelComponent(connection.connection_id)}/revisions`
        : base,
      body,
      key: crypto.randomUUID(),
      retryWindow: null,
    });
  }
  function retry() {
    if (!pending) return;
    if (!isRetryWindowOpen(pending.retryWindow)) {
      setPending({ ...pending, retryWindow: null });
      setMessage(
        "The retry window has closed. Reconcile the saved connection before editing.",
      );
      return;
    }
    void submit(pending, true);
  }
  const editable =
    (connection
      ? canRevise && !["disabled", "revoked"].includes(connection.state)
      : canCreate) &&
    !unconfirmedCreate &&
    !stale;
  const formFields: [keyof Fields, string][] = [
    ["name", "Connection name"],
    ["environment", "Environment reference"],
    ["profile", "Provider profile reference"],
    ...(fields?.kind === "managed"
      ? ([
          ["providerProject", "Provider project reference"],
          ["region", "Region"],
          ["billingOwner", "Billing owner reference"],
        ] as [keyof Fields, string][])
      : []),
    ...(fields?.kind === "self_hosted"
      ? ([
          ["locality", "Locality"],
          ["budgetOwner", "Budget owner reference"],
        ] as [keyof Fields, string][])
      : []),
  ];
  return (
    <section
      aria-label={`${owner === "tenant" ? "Tenant" : "Project"} model drafts`}
    >
      <h4>{owner === "tenant" ? "Tenant" : "Project"} model drafts</h4>
      {unavailable ? (
        <>
          <p role="alert">
            Your access or the service changed. Refresh current access before
            continuing.
          </p>
          <button type="button" onClick={() => void refreshAccess()}>
            Refresh current access
          </button>
        </>
      ) : (
        <>
          {message && <p role="status">{message}</p>}
          {unconfirmedCreate && !pending && (
            <p role="status">
              An earlier model connection command is still unconfirmed.
              Configuration writes are paused in this scope until its outcome is
              resolved. Saved-list matches cannot confirm that command.
            </p>
          )}
          {canRead && !page && !message && (
            <p role="status">Loading model connections…</p>
          )}
          {canRead && !page && message && (
            <button type="button" onClick={() => void refreshAccess()}>
              Refresh current access
            </button>
          )}
          {!canRead && (
            <p>
              Your current access does not include viewing saved connections.
            </p>
          )}
          {page && (
            <>
              {page.items.length ? (
                <ul className="draft-list">
                  {page.items.map((item) => (
                    <li key={item.connection_id}>
                      <button
                        type="button"
                        disabled={busy || Boolean(pending)}
                        onClick={() => void open(item.connection_id)}
                      >
                        {item.settings.name} · revision {item.revision}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>
                  {connection
                    ? "Refresh saved connections to update the list."
                    : "No model connections in this scope."}
                </p>
              )}
              {page.next_cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void reloadList(page.next_cursor)}
                >
                  Next model connections
                </button>
              )}
              {cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void reloadList(null)}
                >
                  First model connections
                </button>
              )}
            </>
          )}
          {canRead && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void reloadList(cursor)}
            >
              Refresh saved connections
            </button>
          )}
          {canCreate && (
            <button
              type="button"
              disabled={busy || Boolean(pending) || unconfirmedCreate}
              onClick={start}
            >
              New model connection
            </button>
          )}
          {fields && (
            <article aria-label="Model connection draft">
              {connection && (
                <>
                  <h5>{connection.settings.name}</h5>
                  {owner === "project" && (
                    <ModelConnectionDisable
                      key={JSON.stringify([
                        connection.tenant_id,
                        connection.application_project_id,
                        connection.connection_id,
                      ])}
                      candidate={connection}
                      session={session}
                      client={client}
                      blocked={busy || unavailable || pending !== null || stale}
                      onConfirmed={refreshDisabled}
                    />
                  )}
                  <p>
                    Revision {connection.revision} · {connection.state}
                  </p>
                  {connection.active_revision !== null && (
                    <p>
                      Active revision: {connection.active_revision}. Saving a
                      draft leaves it unchanged.
                    </p>
                  )}
                  <ul aria-label="Model configuration blockers">
                    {connection.blocking_codes.map((code) => (
                      <li key={code}>{code.replaceAll("_", " ")}</li>
                    ))}
                  </ul>
                  {!canRevise && (
                    <p>
                      Revising an existing connection requires both model
                      management and credential management permission.
                    </p>
                  )}
                </>
              )}
              <p>
                Use references supplied by your administrator. These settings
                are saved as unverified draft intent.
              </p>
              {pending && (
                <p>
                  Save outcome unconfirmed. Editing and new submissions are
                  paused.
                </p>
              )}
              {review ? (
                <>
                  <h5>Review model draft</h5>
                  <dl>
                    {formFields.map(([key, label]) => (
                      <div key={key}>
                        <dt>{label}</dt>
                        <dd>{fields[key]}</dd>
                      </div>
                    ))}
                    <dt>Provider type</dt>
                    <dd>
                      {fields.kind === "managed"
                        ? "Managed provider"
                        : "Self-hosted"}
                    </dd>
                  </dl>
                  <button
                    type="button"
                    disabled={busy || Boolean(pending)}
                    onClick={() => setReview(false)}
                  >
                    Edit model settings
                  </button>
                  <button
                    type="button"
                    disabled={
                      busy ||
                      Boolean(pending) ||
                      !editable ||
                      (!connection && unconfirmedCreate)
                    }
                    onClick={save}
                  >
                    {connection ? "Save model revision" : "Save model draft"}
                  </button>
                </>
              ) : (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    reviewDraft();
                  }}
                >
                  <fieldset disabled={busy || Boolean(pending) || !editable}>
                    <legend>Model connection settings</legend>
                    <label htmlFor="model-kind">Provider type</label>
                    <select
                      id="model-kind"
                      value={fields.kind}
                      required
                      onChange={(event) =>
                        setFields({
                          ...fields,
                          kind: event.target.value as Fields["kind"],
                        })
                      }
                    >
                      <option value="">Choose a provider type</option>
                      <option value="managed">Managed provider</option>
                      <option value="self_hosted">Self-hosted</option>
                    </select>
                    {formFields.map(([key, label]) => (
                      <div key={key}>
                        <label htmlFor={`model-${key}`}>{label}</label>
                        <input
                          id={`model-${key}`}
                          value={fields[key]}
                          required
                          maxLength={key === "name" ? 120 : 512}
                          onChange={(event) =>
                            setFields({ ...fields, [key]: event.target.value })
                          }
                        />
                      </div>
                    ))}
                    {editable && (
                      <button type="submit">Review model draft</button>
                    )}
                  </fieldset>
                </form>
              )}
              {pending && isRetryWindowOpen(pending.retryWindow) && (
                <button type="button" disabled={busy} onClick={retry}>
                  Retry this model save
                </button>
              )}
              {connection && canRead && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void open(connection.connection_id)}
                >
                  Load latest model revision
                </button>
              )}
              {connection && canRead && (
                <ModelCredentials
                  client={client}
                  session={session}
                  connection={connection}
                  disabled={unavailable}
                  mutationsDisabled={busy || Boolean(pending) || stale}
                  refreshAccess={refreshAccess}
                />
              )}
            </article>
          )}
        </>
      )}
    </section>
  );
}
