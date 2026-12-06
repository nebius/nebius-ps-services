import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import { opaqueIdentity } from "./lib/session-outcomes";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import {
  initialIntegrationIdentityFields,
  integrationEnvironment,
  integrationIdentityPath,
  integrationIdentitySubmission,
  principalKinds,
  validateIntegrationIdentity,
  validateIntegrationIdentityCreated,
  validateIntegrationIdentityPage,
} from "./lib/integration-identities";
import type {
  IntegrationIdentity,
  IntegrationIdentityFields,
  IntegrationIdentityPage,
  IntegrationIdentityRequest,
  IntegrationIdentityScope,
} from "./lib/integration-identities";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  projectId: string;
  refreshAccess: () => Promise<void>;
};
type Pending = {
  body: IntegrationIdentityRequest;
  scope: IntegrationIdentityScope;
  key: string;
  retryWindow: RetryWindow | null;
  resolve: () => void;
};
const labels = [
  ["display_name", "Identity display name"],
  ["service", "Service"],
  ["owner_ref", "Owner reference"],
  ["provider_subject", "Provider subject"],
  ["provider_tenant", "Provider ownership realm"],
  ["approval_evidence_ref", "Approval evidence reference"],
  ["review_due_at", "Review due at (RFC 3339)"],
] as const;

export function IntegrationIdentityIntents(props: Props) {
  const { session, projectId } = props;
  const permissions = session.project_permissions;
  if (
    session.access_state !== "active" ||
    !session.tenant_id ||
    !session.principal_id ||
    permissions?.application_project_id !== projectId ||
    ![session.tenant_id, session.principal_id, projectId].every(opaqueIdentity)
  )
    return null;
  const canRead = permissions.permissions.includes("project.integrations.read");
  const canCreate =
    permissions.permissions.includes("project.integrations.manage") &&
    permissions.permissions.includes("project.credentials.manage");
  if (!canRead && !canCreate) return null;
  return (
    <IntentPanel
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        projectId,
        session.authorization_revision,
        permissions.authorization_revision,
        canRead,
        canCreate,
      ])}
      {...props}
      tenant={session.tenant_id}
      canRead={canRead}
      canCreate={canCreate}
    />
  );
}

function IntentPanel({
  client,
  session,
  projectId,
  tenant,
  refreshAccess,
  canRead,
  canCreate,
}: Props & { tenant: string; canRead: boolean; canCreate: boolean }) {
  const [environmentInput, setEnvironmentInput] = useState("");
  const [environment, setEnvironment] = useState("");
  const [fields, setFields] = useState(initialIntegrationIdentityFields);
  const [review, setReview] = useState<IntegrationIdentityRequest | null>(null);
  const [page, setPage] = useState<IntegrationIdentityPage | null>(null);
  const [detail, setDetail] = useState<IntegrationIdentity | null>(null);
  const [saved, setSaved] = useState<IntegrationIdentity | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const version = useRef(0),
    retryGeneration = useRef(0),
    working = useRef(false);
  const visited = useRef(new Set<string>());
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("integration-identity"),
  );
  const scope = { tenant, project: projectId, environment };
  const locked = busy || Boolean(pending) || uncertain;

  useEffect(() => {
    version.current += 1;
    setUnavailable(false);
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      setEnvironmentInput("");
      setEnvironment("");
      setFields(initialIntegrationIdentityFields());
      setReview(null);
      setPage(null);
      setDetail(null);
      setSaved(null);
      setPending(null);
      setBusy(false);
      setUnavailable(true);
      setMessage("");
      visited.current.clear();
    });
    const invalidate = () => {
      retryGeneration.current += 1;
      setPending((value) => (value ? { ...value, retryWindow: null } : null));
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    return () => {
      version.current += 1;
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session]);

  async function load(
    selected: IntegrationIdentityScope,
    cursor: string | null,
    identity?: string,
  ) {
    if (!canRead || unavailable || working.current) return;
    const admitted = ++version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    if (identity !== undefined) setDetail(null);
    try {
      const base = integrationIdentityPath(selected, identity);
      if (identity !== undefined) {
        const record = validateIntegrationIdentity(
          (
            await client.query(
              ["integration-identity", selected.environment, identity],
              base,
            )
          ).value,
          selected,
          identity,
        );
        if (version.current === admitted) setDetail(record);
      } else {
        const query = new URLSearchParams({
          application_project_id: selected.project,
          environment_id: selected.environment,
          limit: "50",
        });
        if (cursor) query.set("cursor", cursor);
        const result = validateIntegrationIdentityPage(
          (
            await client.query(
              ["integration-identities", selected.environment, cursor],
              `${base}?${query}`,
            )
          ).value,
          selected,
          cursor,
          page?.snapshot_id,
        );
        if (version.current !== admitted) return;
        if (cursor === null) visited.current.clear();
        if (result.next_cursor && visited.current.has(result.next_cursor))
          throw new Error("Repeated page cursor");
        if (cursor) visited.current.add(cursor);
        setPage(result);
      }
    } catch {
      if (version.current === admitted)
        setMessage(
          "Identity intents could not be loaded. Refresh current access or retry the selected environment.",
        );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function selectEnvironment() {
    if (busy || pending || unavailable) return;
    if (!integrationEnvironment(environmentInput)) {
      setMessage(
        "Enter an explicit environment identifier of at most 512 characters.",
      );
      return;
    }
    setEnvironment(environmentInput);
    setPage(null);
    setDetail(null);
    setSaved(null);
    setFields(initialIntegrationIdentityFields());
    setReview(null);
    setMessage("");
    visited.current.clear();
    void load({ ...scope, environment: environmentInput }, null);
  }
  function edit<Key extends keyof IntegrationIdentityFields>(
    key: Key,
    value: IntegrationIdentityFields[Key],
  ) {
    setFields((prior) => ({ ...prior, [key]: value }));
    setReview(null);
  }
  function prepare() {
    if (!canCreate || locked || unavailable) return;
    try {
      setReview(integrationIdentitySubmission(fields, scope));
      setMessage("");
    } catch {
      setMessage(
        "Complete the intent, conditional Entra reference, distinct resource and permission lists, and a valid RFC 3339 review date.",
      );
    }
  }
  async function submit(request: Pending, retry: boolean) {
    if (
      !canCreate ||
      unavailable ||
      working.current ||
      (retry && !isRetryWindowOpen(request.retryWindow))
    )
      return;
    const admitted = version.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow = request.retryWindow;
    try {
      const result = await client.mutate(
        integrationIdentityPath(request.scope),
        request.body,
        request.key,
      );
      retryWindow =
        retryEpoch === retryGeneration.current ? result.retryWindow : null;
      if (result.status !== 201) throw new Error("Unexpected creation status");
      const record = validateIntegrationIdentityCreated(
        result.value,
        request.scope,
        request.body,
      );
      request.resolve();
      if (version.current !== admitted) return;
      setPending(null);
      setSaved(record);
      setReview(null);
      setFields(initialIntegrationIdentityFields());
      setMessage(
        "Identity intent saved — unverified. No account, credential or connection was created.",
      );
    } catch (error) {
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [401, 403, 413, 422].includes(error.status ?? 0));
      if (!retry && rejected) request.resolve();
      if (version.current !== admitted) return;
      if (
        !retry &&
        error instanceof RequestError &&
        [413, 422].includes(error.status ?? 0)
      ) {
        setPending(null);
        setReview(null);
        setMessage(
          "The intent was not saved. Review its fields before submitting again.",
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
          retryWindow = error.retryWindow;
      }
      if (
        retryEpoch !== retryGeneration.current ||
        !isRetryWindowOpen(retryWindow)
      )
        retryWindow = null;
      setPending({ ...request, retryWindow });
      setMessage(
        "Creation could not be confirmed. New identity creates are paused in this project. Matching list or detail records cannot confirm this request.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function create() {
    if (!canCreate || locked || unavailable || !review) return;
    try {
      const body = integrationIdentitySubmission(fields, scope);
      const request = {
        body,
        scope: { ...scope },
        key: crypto.randomUUID(),
        retryWindow: null,
        resolve: client.beginCreate("integration-identity"),
      };
      void submit(request, false);
    } catch {
      setMessage("Review the complete intent before saving.");
    }
  }
  return (
    <section aria-label="Integration identity intents">
      <h3>Integration identity intents</h3>
      <p>
        Record existing ownership and declared resource permissions for this
        project. Saving does not verify ownership, provision an account, store
        credentials, activate access or start work.
      </p>
      <p>
        Use references only. Do not enter passwords, keys or confidential
        identity documents.
      </p>
      {unavailable ? (
        <>
          <p role="alert">
            Your access or the service changed. Refresh current access before
            continuing.
          </p>
          <button type="button" onClick={() => void refreshAccess()}>
            Refresh identity access
          </button>
        </>
      ) : (
        <>
          {message && <p role="status">{message}</p>}
          {uncertain && !pending && (
            <p role="status">
              An earlier identity create remains unconfirmed. New identity
              creates are paused in this project for this session.
            </p>
          )}
          <fieldset disabled={busy || Boolean(pending)}>
            <legend>Select an environment</legend>
            <label htmlFor="identity-environment">Identity environment</label>
            <input
              id="identity-environment"
              value={environmentInput}
              onChange={(event) => setEnvironmentInput(event.target.value)}
            />
            <button type="button" onClick={selectEnvironment}>
              Use identity environment
            </button>
          </fieldset>
          {environment && (
            <>
              <p>
                Project: {projectId}. Environment: {environment}.
              </p>
              {canRead && (
                <section aria-label="Saved identity intents">
                  <h4>Saved identity intents</h4>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void load(scope, null)}
                  >
                    Refresh identity intents
                  </button>
                  {page && (
                    <>
                      <ul>
                        {page.items.map((record) => (
                          <li key={record.identity_id}>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void load(scope, null, record.identity_id)
                              }
                            >
                              {record.display_name} · {record.identity_id}
                            </button>
                          </li>
                        ))}
                      </ul>
                      {!page.items.length && (
                        <p>No identity intents in this environment.</p>
                      )}
                      {page.next_cursor && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void load(scope, page.next_cursor)}
                        >
                          Next identity intents
                        </button>
                      )}
                    </>
                  )}
                  {detail && (
                    <IdentityDetails
                      record={detail}
                      label="Identity intent details"
                    />
                  )}
                </section>
              )}
              {saved && (
                <IdentityDetails
                  record={saved}
                  label="Saved identity receipt"
                />
              )}
              {canCreate && (
                <section aria-label="New integration identity intent">
                  <h4>Declare an integration identity</h4>
                  <fieldset disabled={locked}>
                    <legend>Identity intent</legend>
                    {labels.map(([key, label]) => (
                      <label key={key}>
                        {label}
                        <input
                          value={fields[key]}
                          onChange={(event) => edit(key, event.target.value)}
                        />
                      </label>
                    ))}
                    <label>
                      Principal kind
                      <select
                        value={fields.principal_kind}
                        onChange={(event) => {
                          const kind = event.target.value;
                          setFields((prior) => ({
                            ...prior,
                            principal_kind: kind,
                            entra_identity_ref:
                              kind === "provider_account"
                                ? ""
                                : prior.entra_identity_ref,
                          }));
                          setReview(null);
                        }}
                      >
                        <option value="">Choose a principal kind</option>
                        {principalKinds.map((kind) => (
                          <option key={kind} value={kind}>
                            {kind.replaceAll("_", " ")}
                          </option>
                        ))}
                      </select>
                    </label>
                    {fields.principal_kind !== "provider_account" && (
                      <label>
                        Entra identity reference
                        {["entra_user", "entra_application"].includes(
                          fields.principal_kind,
                        )
                          ? " (required)"
                          : " (optional)"}
                        <input
                          value={fields.entra_identity_ref}
                          onChange={(event) =>
                            edit("entra_identity_ref", event.target.value)
                          }
                        />
                      </label>
                    )}
                    {fields.principal_kind === "provider_account" && (
                      <p>
                        Provider accounts do not use an Entra identity
                        reference.
                      </p>
                    )}
                    <ReferenceList
                      label="Approved resource references"
                      values={fields.approved_resources}
                      change={(values) => edit("approved_resources", values)}
                    />
                    <ReferenceList
                      label="Approved permission references"
                      values={fields.approved_permissions}
                      change={(values) => edit("approved_permissions", values)}
                    />
                    <button type="button" onClick={prepare}>
                      Review identity intent
                    </button>
                  </fieldset>
                  {review && (
                    <section aria-label="Review identity intent">
                      <h5>Review declared intent</h5>
                      <IntentFields value={review} />
                      <p>
                        This intent will be saved as unverified. Approval
                        references and declared permissions do not grant access.
                      </p>
                      <button type="button" disabled={locked} onClick={create}>
                        Save identity intent
                      </button>
                    </section>
                  )}
                  {pending && (
                    <>
                      <p>
                        Keep this page open to retain the exact request and
                        retry identity.
                      </p>
                      {pending.retryWindow && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            if (!isRetryWindowOpen(pending.retryWindow)) {
                              setPending({ ...pending, retryWindow: null });
                              setMessage(
                                "The retry window has closed. Creation remains unconfirmed; do not submit a new intent to replace it.",
                              );
                              return;
                            }
                            void submit(pending, true);
                          }}
                        >
                          Retry identity creation
                        </button>
                      )}
                    </>
                  )}
                </section>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

function ReferenceList({
  label,
  values,
  change,
}: {
  label: string;
  values: string[];
  change: (values: string[]) => void;
}) {
  return (
    <fieldset>
      <legend>{label}</legend>
      {values.map((value, index) => (
        <div key={index}>
          <label>
            {label} {index + 1}
            <input
              value={value}
              onChange={(event) =>
                change(
                  values.map((prior, position) =>
                    position === index ? event.target.value : prior,
                  ),
                )
              }
            />
          </label>
          <button
            type="button"
            onClick={() =>
              change(values.filter((_, position) => position !== index))
            }
          >
            Remove {label.toLowerCase()} {index + 1}
          </button>
        </div>
      ))}
      <button
        type="button"
        disabled={values.length >= 100}
        onClick={() => change([...values, ""])}
      >
        Add {label.toLowerCase()}
      </button>
    </fieldset>
  );
}
function IntentFields({
  value,
}: {
  value: IntegrationIdentityRequest | IntegrationIdentity;
}) {
  return (
    <dl>
      <dt>Project</dt>
      <dd>{value.application_project_id}</dd>
      <dt>Environment</dt>
      <dd>{value.environment_id}</dd>
      {labels.map(([key, label]) => (
        <div key={key}>
          <dt>{label}</dt>
          <dd>{value[key]}</dd>
        </div>
      ))}
      <dt>Principal kind</dt>
      <dd>{value.principal_kind.replaceAll("_", " ")}</dd>
      <dt>Entra identity reference</dt>
      <dd>{value.entra_identity_ref ?? "None"}</dd>
      <dt>Declared approved resources</dt>
      <dd>
        {value.approved_resources.length ? (
          <ul>
            {value.approved_resources.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ) : (
          "None"
        )}
      </dd>
      <dt>Declared approved permissions</dt>
      <dd>
        {value.approved_permissions.length ? (
          <ul>
            {value.approved_permissions.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ) : (
          "None"
        )}
      </dd>
    </dl>
  );
}
function IdentityDetails({
  record,
  label,
}: {
  record: IntegrationIdentity;
  label: string;
}) {
  return (
    <article aria-label={label}>
      <h4>{record.display_name}</h4>
      <p>
        Identity: {record.identity_id} · generation {record.generation} ·
        recorded state: {record.verification_state}
      </p>
      <IntentFields value={record} />
      <details>
        <summary>Intent digest</summary>
        <p>{record.intent_digest}</p>
      </details>
    </article>
  );
}
