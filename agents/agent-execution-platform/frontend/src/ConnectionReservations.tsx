import { ConnectionDisconnect } from "./ConnectionDisconnect";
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
  connectionAuth,
  connectionListPath,
  connectionPath,
  connectionSubmission,
  connectionTargets,
  emptyReservationFields,
  disconnectedReservation,
  reservationImmutableBytes,
  smtpTextFields,
  validateConnectionIdentityPage,
  validateReservation,
  validateReservationPage,
  validateReservationSaved,
} from "./lib/credential-connections";
import type {
  ConnectionCreate,
  ConnectionIdentityPage,
  Reservation,
  ReservationFields,
  ReservationPage,
  ReservationScope,
} from "./lib/credential-connections";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  projectId: string;
  refreshAccess: () => Promise<void>;
};
type Pending = {
  body: ConnectionCreate;
  path: string;
  key: string;
  retryWindow: RetryWindow | null;
  resolve: () => void;
};
const referenceFields = [
  ["definition", "Target definition reference"],
  ["integration", "Integration profile reference"],
  ["authentication", "Authentication profile reference"],
  ["destination", "Destination binding reference"],
] as const;

export function ConnectionReservations(props: Props) {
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
  const canCreate = permissions.permissions.includes(
    "project.integrations.manage",
  );
  const canAuthenticate = permissions.permissions.includes(
    "project.credentials.manage",
  );
  if (!canRead && !canCreate) return null;
  return (
    <EnvironmentSelection
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        projectId,
        session.authorization_revision,
        permissions.authorization_revision,
        canRead,
        canCreate,
        canAuthenticate,
      ])}
      {...props}
      tenant={session.tenant_id}
      canRead={canRead}
      canCreate={canCreate}
      canAuthenticate={canAuthenticate}
    />
  );
}

function EnvironmentSelection(
  props: Props & {
    tenant: string;
    canRead: boolean;
    canCreate: boolean;
    canAuthenticate: boolean;
  },
) {
  const [input, setInput] = useState("");
  const [environment, setEnvironment] = useState<string | null>(null);
  const [error, setError] = useState("");
  useEffect(
    () =>
      props.client.registerTeardown(() => {
        setInput("");
        setEnvironment(null);
        setError("");
      }),
    [props.client],
  );
  return (
    <section aria-label="Connection reservations">
      <h2>Connection reservations</h2>
      <p>
        Save reference metadata for configuration review. Reservations do not
        verify a provider, store credentials, connect a service, or activate a
        profile.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (!opaqueIdentity(input)) {
            setError("Enter an explicit environment reference.");
            return;
          }
          setEnvironment(input);
          setError("");
        }}
      >
        <label>
          Reservation environment
          <input
            value={input}
            onChange={(event) => setInput(event.target.value)}
            maxLength={512}
          />
        </label>
        <button type="submit">Use environment</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {environment !== null && (
        <ReservationPanel
          key={environment}
          {...props}
          scope={{
            tenant: props.tenant,
            project: props.projectId,
            environment,
          }}
        />
      )}
    </section>
  );
}

function ReservationPanel({
  client,
  session,
  refreshAccess,
  scope,
  canRead,
  canCreate,
  canAuthenticate,
}: Props & {
  scope: ReservationScope;
  canRead: boolean;
  canCreate: boolean;
  canAuthenticate: boolean;
}) {
  const [page, setPage] = useState<ReservationPage | null>(null);
  const [identities, setIdentities] = useState<ConnectionIdentityPage | null>(
    null,
  );
  const [detail, setDetail] = useState<Reservation | null>(null);
  const [saved, setSaved] = useState<Reservation | null>(null);
  const [fields, setFields] = useState<ReservationFields | null>(null);
  const [review, setReview] = useState<ConnectionCreate | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const version = useRef(0),
    retryGeneration = useRef(0),
    working = useRef(false);
  const seen = useRef(new Map<string, Reservation>());
  const readEpoch = useRef(crypto.randomUUID());
  const cursors = useRef(new Set<string>()),
    identityCursors = useRef(new Set<string>());
  const snapshot = useRef<string | null>(null),
    identitySnapshot = useRef<string | null>(null);
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("connection-reservation"),
  );
  function remember(record: Reservation) {
    const previous = seen.current.get(record.connection_id);
    if (
      previous &&
      (reservationImmutableBytes(previous) !==
        reservationImmutableBytes(record) ||
        record.authorization_generation < previous.authorization_generation)
    )
      throw new Error("Reservation metadata changed or lifecycle regressed");
    seen.current.set(record.connection_id, structuredClone(record));
  }
  async function readPage(after: string | null) {
    const value = validateReservationPage(
      (
        await client.query(
          [
            "connection-reservations",
            readEpoch.current,
            scope.environment,
            after,
          ],
          connectionListPath(scope, after),
        )
      ).value,
      scope,
      after,
    );
    return value;
  }
  function installPage(value: ReservationPage, after: string | null) {
    if (
      after !== null &&
      (value.snapshot_id !== snapshot.current ||
        (value.next_cursor !== null && cursors.current.has(value.next_cursor)))
    )
      throw new Error("Reservation pagination changed");
    value.items.forEach(remember);
    if (after === null) {
      cursors.current.clear();
      snapshot.current = value.snapshot_id;
    } else cursors.current.add(after);
    setPage(value);
  }
  useEffect(() => {
    const admitted = ++version.current;
    setUnavailable(false);
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      setPage(null);
      setIdentities(null);
      setDetail(null);
      setSaved(null);
      setFields(null);
      setReview(null);
      setPending(null);
      setBusy(false);
      setUnavailable(true);
      setMessage("");
      seen.current.clear();
      cursors.current.clear();
      identityCursors.current.clear();
      snapshot.current = null;
      identitySnapshot.current = null;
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
    if (canRead) {
      working.current = true;
      setBusy(true);
      void readPage(null)
        .then((value) => {
          if (version.current === admitted) installPage(value, null);
        })
        .catch(() => {
          if (version.current === admitted)
            setMessage(
              "Reservations could not be read. Refresh current access or try an explicit refresh.",
            );
        })
        .finally(() => {
          if (version.current === admitted) {
            working.current = false;
            setBusy(false);
          }
        });
    }
    return () => {
      version.current += 1;
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
    // The verified session object is an authority/lifecycle boundary even at the same revision.
  }, [
    client,
    session,
    scope.tenant,
    scope.project,
    scope.environment,
    canRead,
  ]);

  async function refreshDisconnected(candidate: Reservation) {
    ++version.current;
    working.current = false;
    readEpoch.current = crypto.randomUUID();
    const projection = disconnectedReservation(candidate);
    remember(projection);
    setDetail(projection);
    setPage(null);
    cursors.current.clear();
    snapshot.current = null;
    await load(null, candidate.connection_id);
  }

  async function load(after: string | null, id?: string, identityList = false) {
    if (!canRead || unavailable || working.current) return;
    const admitted = ++version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      if (identityList) {
        const value = validateConnectionIdentityPage(
          (
            await client.query(
              ["connection-identities", scope.environment, after],
              connectionListPath(scope, after, true),
            )
          ).value,
          scope,
          after,
        );
        if (version.current !== admitted) return;
        if (
          after !== null &&
          (value.snapshot_id !== identitySnapshot.current ||
            (value.next_cursor !== null &&
              identityCursors.current.has(value.next_cursor)))
        )
          throw new Error("Identity pagination changed");
        if (after === null) {
          identityCursors.current.clear();
          identitySnapshot.current = value.snapshot_id;
        } else identityCursors.current.add(after);
        setIdentities(value);
      } else if (id !== undefined) {
        const value = validateReservation(
          (
            await client.query(
              ["connection-reservation", readEpoch.current, id],
              connectionPath(scope, id),
            )
          ).value,
          scope,
          id,
        );
        if (version.current !== admitted) return;
        remember(value);
        setDetail(value);
      } else {
        const value = await readPage(after);
        if (version.current !== admitted) return;
        installPage(value, after);
      }
      if (uncertain)
        setMessage(
          "An earlier connection command remains unconfirmed. Current list or detail records cannot confirm its outcome.",
        );
    } catch {
      if (version.current === admitted) {
        if (identityList) setIdentities(null);
        else if (id !== undefined) setDetail(null);
        else setPage(null);
        setMessage("Current scoped metadata could not be read.");
      }
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function start() {
    if (
      !canCreate ||
      unavailable ||
      working.current ||
      pending ||
      client.hasUnconfirmedCreate("connection-reservation")
    )
      return;
    setFields(emptyReservationFields());
    setReview(null);
    setSaved(null);
    setDetail(null);
    setMessage("");
  }
  function change<K extends keyof ReservationFields>(
    key: K,
    value: ReservationFields[K],
  ) {
    if (pending || working.current) return;
    setReview(null);
    setFields((previous) => (previous ? { ...previous, [key]: value } : null));
  }
  async function submit(request: Pending, retry: boolean) {
    if (
      !canCreate ||
      unavailable ||
      working.current ||
      (request.body.auth_profile !== "none" && !canAuthenticate) ||
      (retry && !isRetryWindowOpen(request.retryWindow))
    )
      return;
    const admitted = ++version.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow: RetryWindow | null = request.retryWindow;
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
      const result = validateReservationSaved(
        response.value,
        response.status,
        scope,
        request.body,
      );
      const known = seen.current.get(result.connection_id);
      if (
        known &&
        reservationImmutableBytes(known) !== reservationImmutableBytes(result)
      )
        throw new Error("Conflicting historical reservation receipt");
      request.resolve();
      if (version.current !== admitted) return;
      setPending(null);
      setSaved(result);
      setFields(null);
      setReview(null);
      setMessage(
        "Original reservation confirmed. Configuration review is still required.",
      );
      if (canRead) {
        try {
          const value = await readPage(null);
          if (version.current === admitted) installPage(value, null);
        } catch {
          if (version.current === admitted)
            setMessage(
              "Original reservation confirmed; the current list could not be refreshed.",
            );
        }
      }
    } catch (error) {
      const definitive =
        !retry &&
        (error instanceof ContractMismatchError ||
          (error instanceof RequestError &&
            [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0)));
      if (definitive) request.resolve();
      if (version.current !== admitted) return;
      if (definitive) {
        setPending(null);
        setReview(null);
        setMessage(
          "The request was refused. Refresh access or review the metadata before a new request.",
        );
      } else {
        if (error instanceof RequestError)
          retryWindow =
            error.status !== null && error.status >= 400 && error.status < 500
              ? null
              : retryEpoch === retryGeneration.current
                ? (request.retryWindow ?? error.retryWindow)
                : null;
        setPending({ ...request, retryWindow });
        setMessage(
          "Reservation outcome unconfirmed. New reservations are paused; only an explicit exact retry within the server window is available.",
        );
      }
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function confirm() {
    if (
      !review ||
      !canCreate ||
      unavailable ||
      working.current ||
      pending ||
      client.hasUnconfirmedCreate("connection-reservation") ||
      (review.auth_profile !== "none" && !canAuthenticate)
    )
      return;
    const key = crypto.randomUUID();
    let resolve: () => void;
    try {
      resolve = client.beginCreate("connection-reservation");
    } catch {
      return;
    }
    void submit(
      {
        body: review,
        path: connectionPath(scope),
        key,
        resolve,
        retryWindow: null,
      },
      false,
    );
  }
  const locked = busy || unavailable || pending !== null;
  const oauth =
    fields?.auth === "service_oauth" || fields?.auth === "delegated_oauth";
  return (
    <div>
      <p>Environment: {scope.environment}</p>
      <button type="button" onClick={() => void refreshAccess()}>
        Refresh reservation access
      </button>
      {message && <p role="status">{message}</p>}
      {unavailable && <p role="alert">Current access is unavailable.</p>}
      {uncertain && (
        <p>
          New connection commands are paused by an unconfirmed operation in this
          project.
        </p>
      )}
      {canRead && (
        <section aria-label="Saved reservations">
          <h3>Saved reservations</h3>
          <button
            type="button"
            disabled={busy || unavailable}
            onClick={() => void load(null)}
          >
            Refresh reservations
          </button>
          {page && (
            <>
              <ul>
                {page.items.map((item) => (
                  <li key={item.connection_id}>
                    <button
                      type="button"
                      disabled={busy || unavailable}
                      onClick={() => void load(null, item.connection_id)}
                    >
                      {item.connection_id} — {item.target.kind} /{" "}
                      {item.target.definition_id}
                    </button>
                  </li>
                ))}
              </ul>
              {page.items.length === 0 && (
                <p>No reservations in this environment.</p>
              )}
              <button
                type="button"
                disabled={busy || unavailable || page.next_cursor === null}
                onClick={() => void load(page.next_cursor)}
              >
                Next reservations
              </button>
            </>
          )}
        </section>
      )}
      {detail && (
        <section aria-label="Current reservation detail">
          <h3>Current reservation detail</h3>
          <ReservationMetadata record={detail} />
          <ConnectionDisconnect
            key={JSON.stringify([
              detail.tenant_id,
              detail.application_project_id,
              detail.environment_id,
              detail.connection_id,
            ])}
            candidate={detail}
            session={session}
            client={client}
            blocked={busy || unavailable || pending !== null}
            onConfirmed={refreshDisconnected}
          />
        </section>
      )}
      {saved && (
        <section aria-label="Original reservation receipt">
          <h3>Original reservation receipt</h3>
          <ReservationMetadata record={saved} />
          <p>
            This confirms the original saved metadata, not current provider or
            configuration approval.
          </p>
        </section>
      )}
      {canCreate && (
        <button type="button" disabled={locked || uncertain} onClick={start}>
          New reservation
        </button>
      )}
      {fields && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (locked || uncertain || !canCreate) return;
            try {
              if (fields.auth !== "none" && !canAuthenticate)
                throw new Error("Credential management required");
              setReview(connectionSubmission(fields, scope));
              setMessage("");
            } catch {
              setReview(null);
              setMessage(
                "Complete the required references and typed settings. Authenticated reservations require credential-management permission and an explicit identity reference.",
              );
            }
          }}
        >
          <fieldset disabled={locked || uncertain}>
            <legend>Reservation metadata</legend>
            <label>
              Target kind
              <select
                value={fields.target}
                onChange={(event) => change("target", event.target.value)}
              >
                <option value="">Choose target</option>
                {connectionTargets.map((kind) => (
                  <option key={kind} value={kind}>
                    {kind}
                  </option>
                ))}
              </select>
            </label>
            {referenceFields.map(([name, label]) => (
              <label key={name}>
                {label}
                <input
                  maxLength={512}
                  value={fields[name]}
                  onChange={(event) => change(name, event.target.value)}
                />
              </label>
            ))}
            <label>
              Authentication mode
              <select
                value={fields.auth}
                onChange={(event) => {
                  change("auth", event.target.value);
                  change("mechanism", "");
                }}
              >
                <option value="none">none</option>
                {connectionAuth
                  .filter((mode) => mode !== "none")
                  .map((mode) => (
                    <option disabled={!canAuthenticate} key={mode} value={mode}>
                      {mode}
                    </option>
                  ))}
              </select>
            </label>
            {!canAuthenticate && (
              <p>
                Only anonymous reservations are available without
                credential-management permission.
              </p>
            )}
            {fields.auth !== "none" && (
              <>
                <label>
                  Identity reference
                  <input
                    maxLength={512}
                    value={fields.identity}
                    onChange={(event) => change("identity", event.target.value)}
                  />
                </label>
                <p>
                  An entered identity reference is unresolved. The server must
                  admit its exact project and environment before confirming the
                  reservation; confirmation does not verify provider ownership.
                </p>
                {canRead && (
                  <>
                    <button
                      type="button"
                      onClick={() => void load(null, undefined, true)}
                    >
                      Read identities in this environment
                    </button>
                    {identities && (
                      <>
                        <ul>
                          {identities.items.map((item) => (
                            <li key={item.identity_id}>
                              <button
                                type="button"
                                onClick={() =>
                                  change("identity", item.identity_id)
                                }
                              >
                                {item.display_name} ({item.identity_id}) —{" "}
                                {item.verification_state}
                              </button>
                            </li>
                          ))}
                        </ul>
                        <button
                          type="button"
                          disabled={identities.next_cursor === null}
                          onClick={() =>
                            void load(identities.next_cursor, undefined, true)
                          }
                        >
                          Next identities
                        </button>
                      </>
                    )}
                  </>
                )}
              </>
            )}
            {fields.target === "smtp" && (
              <fieldset>
                <legend>SMTP reference settings</legend>
                <p>
                  Enter reference names only. No password, token, private key,
                  or credential material is submitted.
                </p>
                {smtpTextFields.map(([name, label]) => (
                  <label key={name}>
                    {label}
                    <input
                      value={fields[name]}
                      onChange={(event) => change(name, event.target.value)}
                    />
                  </label>
                ))}
                <label>
                  SMTP TLS port
                  <select
                    value={fields.port}
                    onChange={(event) => change("port", event.target.value)}
                  >
                    <option value="">Choose mandatory TLS</option>
                    <option value="465">465 — implicit TLS</option>
                    <option value="587">587 — required STARTTLS</option>
                  </select>
                </label>
                <p>Minimum TLS 1.2; no downgrade or port fallback.</p>
                <label>
                  SMTP authentication mechanism
                  <select
                    value={fields.mechanism}
                    onChange={(event) =>
                      change("mechanism", event.target.value)
                    }
                  >
                    <option value="">Choose mechanism</option>
                    {(oauth || fields.auth === "smtp_expiring_token"
                      ? ["XOAUTH2", "OAUTHBEARER"]
                      : ["PLAIN", "LOGIN"]
                    ).map((value) => (
                      <option key={value} value={value}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
                {oauth ? (
                  <label>
                    SMTP OAuth connection reference
                    <input
                      value={fields.oauthConnection}
                      onChange={(event) =>
                        change("oauthConnection", event.target.value)
                      }
                    />
                  </label>
                ) : (
                  <>
                    {(
                      [
                        ["namespace", "Secret namespace reference"],
                        ["secretName", "Secret name reference"],
                        ["secretKey", "Secret key reference"],
                        ["consumer", "Secret consumer reference"],
                      ] as const
                    ).map(([name, label]) => (
                      <label key={name}>
                        {label}
                        <input
                          value={fields[name]}
                          onChange={(event) => change(name, event.target.value)}
                        />
                      </label>
                    ))}
                  </>
                )}
                {fields.auth === "smtp_expiring_token" && (
                  <label>
                    Token expiry timestamp
                    <input
                      value={fields.expiresAt}
                      onChange={(event) =>
                        change("expiresAt", event.target.value)
                      }
                      placeholder="YYYY-MM-DDTHH:mm:ssZ"
                    />
                  </label>
                )}
                <label>
                  <input
                    type="checkbox"
                    style={{ width: "auto" }}
                    checked={fields.utf8}
                    onChange={(event) => change("utf8", event.target.checked)}
                  />
                  SMTP UTF-8 requested
                </label>
                <label>
                  Qualification evidence references (one per line, optional)
                  <textarea
                    value={fields.evidence}
                    onChange={(event) => change("evidence", event.target.value)}
                  />
                </label>
              </fieldset>
            )}
            <button type="submit">Review reservation</button>
          </fieldset>
          {review && (
            <section aria-label="Reservation review">
              <h3>Review reservation</h3>
              <p>
                Project {scope.project}; environment {scope.environment}.{" "}
                {review.target.kind} / {review.target.definition_id}.
                Authentication: {review.auth_profile}; identity:{" "}
                {review.identity_id ?? "anonymous"}. The settings above are the
                metadata that will be saved.
              </p>
              <button
                type="button"
                disabled={locked || uncertain}
                onClick={confirm}
              >
                Confirm reservation
              </button>
            </section>
          )}
        </form>
      )}
      {pending && (
        <button
          type="button"
          disabled={
            busy || unavailable || !isRetryWindowOpen(pending.retryWindow)
          }
          onClick={() => void submit(pending, true)}
        >
          Retry exact reservation
        </button>
      )}
    </div>
  );
}

function ReservationMetadata({ record }: { record: Reservation }) {
  const pairs: [string, string][] = [
    ["Reservation ID", record.connection_id],
    ["Project", record.application_project_id!],
    ["Environment", record.environment_id],
    [
      "State",
      record.state === "disconnected"
        ? "Disconnected — local reservation closed"
        : "Reserved — configuration review required",
    ],
    ["Authorization generation", String(record.authorization_generation)],
    ["Generation", String(record.generation)],
    ["Target", `${record.target.kind} / ${record.target.definition_id}`],
    ["Integration profile reference", record.integration_profile_id],
    ["Authentication profile reference", record.authentication_profile_id],
    ["Authentication mode", record.auth_profile],
    ["Identity reference", record.identity_id ?? "Anonymous"],
    ["Destination binding reference", record.destination_binding_id],
  ];
  const smtp = record.smtp_profile;
  if (smtp) {
    for (const [key, value] of Object.entries(smtp)) {
      if (key === "authentication") continue;
      pairs.push([
        `SMTP ${key.replaceAll("_", " ")}`,
        value === null
          ? "None"
          : Array.isArray(value)
            ? value.join(", ") || "None"
            : String(value),
      ]);
    }
    for (const [key, value] of Object.entries(smtp.authentication)) {
      if (key === "secret_ref") {
        for (const [name, reference] of Object.entries(
          value as Record<string, string>,
        ))
          pairs.push([
            `Secret ${name.replaceAll("_", " ")} reference`,
            reference,
          ]);
      } else
        pairs.push([
          `SMTP authentication ${key.replaceAll("_", " ")}`,
          String(value),
        ]);
    }
  }
  return (
    <dl>
      {pairs.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
