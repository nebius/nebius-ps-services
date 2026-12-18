import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { NativeProfileDisable } from "./NativeProfileDisable";
import { opaqueIdentity } from "./lib/session-outcomes";
import type { SessionView } from "./lib/contracts";
import {
  nativeProfileFields,
  nativeProfilePath,
  nativeProfileSubmission,
  nativeTargets,
  nativeOperations,
  validateNativeProfile,
  validateNativeProfilePage,
  validateNativeProfileSaved,
} from "./lib/native-profiles";
import type {
  NativeProfile,
  NativeProfileBody,
  NativeProfileContracts,
  NativeProfileFields,
  NativeProfileScope,
} from "./lib/native-profiles";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  projectId: string;
  refreshAccess: () => Promise<void>;
};
type Pending = {
  identity: string | null;
  path: string;
  body: NativeProfileBody;
  key: string;
  retryWindow: RetryWindow | null;
  resolveCommand?: () => void;
  rejectedRevision?: boolean;
};
const labels = [
  ["environment", "Profile environment"],
  ["targetDefinition", "Target definition reference"],
  ["authentication", "Authentication profile reference"],
  ["connection", "Reserved connection reference (optional)"],
  ["destination", "Destination binding reference"],
  ["trustBundle", "Trust bundle reference"],
  ["privateRoute", "Private route reference (optional)"],
  ["concurrency", "Requested maximum concurrency"],
  ["deadline", "Requested deadline (seconds)"],
] as const;
const lists = [
  ["origins", "Approved origin references"],
  ["hostKeys", "SSH host-key fingerprints"],
  ["authenticationOrigins", "Authentication origin references"],
  ["resources", "Resource allowlist"],
] as const;

export function NativeProfileDrafts(props: Props) {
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
  const canRead = permissions.permissions.includes(
    "project.integrations.manage",
  );
  const canManage =
    canRead && permissions.permissions.includes("project.credentials.manage");
  if (!canRead && !canManage) return null;
  return (
    <NativeProfilePanel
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

function NativeProfilePanel({
  client,
  session,
  refreshAccess,
  scope,
  canRead,
  canManage,
}: Props & {
  scope: NativeProfileScope;
  canRead: boolean;
  canManage: boolean;
}) {
  const base = nativeProfilePath(scope);
  const [page, setPage] = useState<
    NativeProfileContracts["NativeIntegrationProfilePage"] | null
  >(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [current, setCurrent] = useState<NativeProfile | null>(null);
  const [savedResult, setSavedResult] = useState<NativeProfile | null>(null);
  const [fields, setFields] = useState<NativeProfileFields | null>(null);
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
    client.hasUnconfirmedCreate("native-profile"),
  );

  function fresh(record: NativeProfile, minimum = 0) {
    const known = revisions.current.get(record.profile_id);
    if (
      (disabled.current.has(record.profile_id) &&
        record.state !== "disabled") ||
      record.revision < Math.max(minimum, known?.revision ?? 0) ||
      (record.revision === known?.revision &&
        record.configuration_digest !== known.digest)
    )
      throw new Error(
        "Older or conflicting native integration profile projection",
      );
  }
  function remember(record: NativeProfile) {
    if (record.state === "disabled") disabled.current.add(record.profile_id);
    revisions.current.set(record.profile_id, {
      revision: record.revision,
      digest: record.configuration_digest,
    });
  }
  async function readPage(after: string | null) {
    const params = new URLSearchParams({ limit: "50" });
    if (after !== null) params.set("cursor", after);
    return validateNativeProfilePage(
      (
        await client.query(
          ["native-profiles", readEpoch.current, after],
          `${base}?${params}`,
        )
      ).value,
      scope,
      after,
    );
  }
  function installPage(
    result: NativeProfileContracts["NativeIntegrationProfilePage"],
    after: string | null,
  ) {
    result.items.forEach((record) => fresh(record));
    if (
      after !== null &&
      result.next_cursor !== null &&
      visited.current.has(result.next_cursor)
    )
      throw new Error("Native integration profile cursor loop");
    if (after === null) visited.current.clear();
    else visited.current.add(after);
    result.items.forEach(remember);
    setPage(result);
    setCursor(after);
  }
  async function readCurrent(identity: string, minimum = 0) {
    const result = validateNativeProfile(
      (
        await client.query(
          ["native-profile", readEpoch.current, identity],
          nativeProfilePath(scope, identity),
        )
      ).value,
      scope,
      identity,
    );
    fresh(result, minimum);
    return result;
  }
  function installCurrent(result: NativeProfile) {
    fresh(result);
    remember(result);
    setCurrent(result);
    setFields(nativeProfileFields(result));
    setReview(false);
    setNeedsRefresh(null);
    setPage((prior) =>
      prior
        ? {
            ...prior,
            items: prior.items.map((item) =>
              item.profile_id === result.profile_id ? result : item,
            ),
          }
        : prior,
    );
  }
  useEffect(() => {
    const admitted = ++version.current;
    // A fresh verified session can retain the same authority revision and key.
    setUnavailable(false);
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      setPage(null);
      setCurrent(null);
      setSavedResult(null);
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
              "Native integration profiles could not be loaded. Refresh current access to try again.",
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
          !pending.rejectedRevision &&
          record.revision <= pending.body.expected_revision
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
            "The native profile change remains unconfirmed. Matching list rows cannot confirm that request.",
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
            ? "Saved native integration drafts could not be refreshed."
            : "The current native integration profile could not be refreshed. Editing this saved revision remains paused.",
        );
      }
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function refreshDisabled(candidate: NativeProfile) {
    version.current += 1;
    working.current = false;
    readEpoch.current = crypto.randomUUID();
    installCurrent({ ...candidate, state: "disabled" });
    await load(null, candidate.profile_id);
  }
  function start() {
    if (
      !canManage ||
      unavailable ||
      working.current ||
      pending ||
      client.hasUnconfirmedCreate("native-profile")
    )
      return;
    version.current += 1;
    setCurrent(null);
    setSavedResult(null);
    setFields(nativeProfileFields());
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
      current?.state === "disabled"
    )
      return;
    try {
      nativeProfileSubmission(fields, current ?? undefined);
      setReview(true);
      setMessage("");
    } catch {
      setMessage(
        "Complete every required reference, choose a target and transport, and use positive whole-number limits. SSH requires a Git target and host-key fingerprints.",
      );
    }
  }
  async function submit(request: Pending, retry: boolean) {
    if (
      !canManage ||
      unavailable ||
      working.current ||
      (retry && !isRetryWindowOpen(request.retryWindow)) ||
      (!retry && client.hasUnconfirmedCreate("native-profile"))
    )
      return;
    if (!retry) {
      try {
        request = {
          ...request,
          resolveCommand: client.beginCreate("native-profile"),
        };
      } catch {
        setMessage(
          "An earlier native profile command is still unconfirmed. New commands remain paused.",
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
      const saved = validateNativeProfileSaved(
        response.value,
        response.status,
        scope,
        request.body,
        request.identity ?? undefined,
      );
      // Resolve only this operation, even if its editor has left the scope.
      request.resolveCommand?.();
      if (version.current !== admitted) return;
      setPending(null);
      setSavedResult(saved);
      setReview(false);
      setFields(null);
      setCurrent(null);
      setNeedsRefresh({
        identity: saved.profile_id,
        revision: saved.revision,
      });
      setMessage(
        `Native integration profile revision ${saved.revision} saved. Declarations are not qualified.`,
      );
      // A replay is an immutable old receipt, never proof of today's head.
      if (canRead) {
        try {
          const head = await readCurrent(saved.profile_id, saved.revision);
          if (version.current !== admitted) return;
          installCurrent(head);
          setMessage(
            `Native integration profile revision ${saved.revision} saved. Current revision: ${head.revision}.`,
          );
        } catch {
          if (version.current === admitted)
            setMessage(
              `Native integration profile revision ${saved.revision} saved. Refresh its current detail before editing.`,
            );
        }
      }
    } catch (error) {
      const initialDenial =
        !retry &&
        (error instanceof ContractMismatchError ||
          (error instanceof RequestError &&
            [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0)));
      if (initialDenial) request.resolveCommand?.();
      if (version.current !== admitted) return;
      if (
        error instanceof RequestError &&
        [413, 422].includes(error.status ?? 0) &&
        !retry
      ) {
        setPending(null);
        setReview(false);
        setMessage(
          "This native integration profile was rejected. Review the references and requested limits before saving again.",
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
      const rejectedRevision =
        !retry &&
        request.identity !== null &&
        error instanceof RequestError &&
        [404, 409].includes(error.status ?? 0);
      setPending({ ...request, retryWindow, rejectedRevision });
      setMessage(
        rejectedRevision
          ? "This revision was rejected. Refresh the current profile and review its references before editing."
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
      working.current ||
      uncertain ||
      current?.state === "disabled"
    )
      return;
    try {
      const body = nativeProfileSubmission(fields, current ?? undefined);
      void submit(
        {
          identity: current?.profile_id ?? null,
          path: current
            ? `${nativeProfilePath(scope, current.profile_id)}/revisions`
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
        "Review the native integration references and whole-number limits before saving.",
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
    current?.state === "disabled";
  const refreshIdentity =
    needsRefresh?.identity ?? pending?.identity ?? current?.profile_id;
  return (
    <section className="native-profiles" aria-label="Native integration drafts">
      <h3>Native integration drafts</h3>
      <p>
        Prepare native integration declarations using explicit reference IDs.
        References, resources and operation limits are unqualified declarations.
        Saving does not contact a provider or grant access.
      </p>
      <p>
        Create without a connection, then use the assigned profile ID to reserve
        a connection through its existing owner. A later revision can attach
        that reserved ID; the server validates its scope and binding. No
        credentials are entered here.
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
          {savedResult && (
            <article aria-label="Saved native profile receipt">
              <p>
                Saved profile: {savedResult.profile_id} · revision{" "}
                {savedResult.revision}.
              </p>
              <p>
                Saved configuration digest: {savedResult.configuration_digest}
              </p>
              <p>
                This is the saved request result. Current head is read
                separately.
              </p>
            </article>
          )}
          {uncertain && !pending && (
            <p role="status">
              An earlier configuration create is still unconfirmed. New
              configurations are paused in this project.
            </p>
          )}
          {!canRead && (
            <p>
              Your access does not include reading saved native integration
              drafts.
            </p>
          )}
          {canRead && !page && !message && (
            <p role="status">Loading native integration drafts…</p>
          )}
          {canRead && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void load(cursor)}
            >
              Refresh native integration drafts
            </button>
          )}
          {page && (
            <>
              {page.items.length ? (
                <ul className="draft-list">
                  {page.items.map((item) => (
                    <li key={item.profile_id}>
                      <button
                        type="button"
                        disabled={busy || Boolean(pending)}
                        onClick={() => void load(null, item.profile_id)}
                      >
                        {item.target.definition_id} · {item.profile_id} ·
                        revision {item.revision}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>
                  {current
                    ? "Refresh the list to see saved configurations."
                    : "No native integration drafts in this project."}
                </p>
              )}
              {page.next_cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void load(page.next_cursor)}
                >
                  Next native integration drafts
                </button>
              )}
              {cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void load(null)}
                >
                  First native integration drafts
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
              New native integration profile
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
                {pending.rejectedRevision
                  ? "Revision rejected. Explicitly refresh current detail before another review and save."
                  : "Save outcome unconfirmed. Editing remains paused; there is no automatic resend."}
              </p>
              <button
                type="button"
                disabled={
                  busy || !canManage || !isRetryWindowOpen(pending.retryWindow)
                }
                onClick={retry}
              >
                Retry exact native profile save
              </button>
            </>
          )}
          {current && (
            <article aria-label="Current native integration profile">
              <h4>{current.profile_id}</h4>
              <p>
                Current revision: {current.revision} ·{" "}
                {current.state.replaceAll("_", " ")}
              </p>
              <p>Environment: {current.environment_id}</p>
              <p>Configuration digest: {current.configuration_digest}</p>
              <p>Qualification and configuration review: Not checked.</p>
              <NativeProfileDisable
                key={current.profile_id + ":" + current.revision}
                candidate={current}
                session={session}
                client={client}
                blocked={
                  busy ||
                  unavailable ||
                  Boolean(pending) ||
                  Boolean(needsRefresh)
                }
                onConfirmed={refreshDisabled}
              />
            </article>
          )}
          {fields && (
            <article aria-label="Native integration profile draft">
              {review ? (
                <>
                  <h4>Review native integration profile</h4>
                  <dl>
                    {[
                      ...labels,
                      ["targetKind", "Target kind"] as const,
                      ["transport", "Transport"] as const,
                    ].map(([name, label]) => (
                      <div key={name}>
                        <dt>{label}</dt>
                        <dd>{fields[name] || "None"}</dd>
                      </div>
                    ))}
                    {[
                      ...lists,
                      ["operations", "Requested operations"] as const,
                    ].map(([name, label]) => (
                      <div key={name}>
                        <dt>{label}</dt>
                        <dd>
                          {fields[name].length ? (
                            <ul>
                              {fields[name].map((value, index) => (
                                <li key={index}>{value}</li>
                              ))}
                            </ul>
                          ) : (
                            "None"
                          )}
                        </dd>
                      </div>
                    ))}
                  </dl>
                  <p>
                    Credentials in URLs, unapproved redirects and metadata
                    access: false.
                  </p>
                  <button type="button" disabled={blocked} onClick={save}>
                    Save native integration profile draft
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
                        ? "Revise native integration profile"
                        : "New native integration profile fields"}
                    </legend>
                    {labels.map(([name, label]) => (
                      <label key={name} htmlFor={`native-profile-${name}`}>
                        {label}
                        <input
                          id={`native-profile-${name}`}
                          value={fields[name]}
                          readOnly={
                            (name === "environment" && current !== null) ||
                            (name === "connection" && current === null)
                          }
                          inputMode={
                            ["concurrency", "deadline"].includes(name)
                              ? "numeric"
                              : "text"
                          }
                          onChange={(event) =>
                            setFields({ ...fields, [name]: event.target.value })
                          }
                        />
                      </label>
                    ))}
                    <label htmlFor="native-profile-target">Target kind</label>
                    <select
                      id="native-profile-target"
                      value={fields.targetKind}
                      onChange={(event) =>
                        setFields({ ...fields, targetKind: event.target.value })
                      }
                    >
                      <option value="">Choose a target kind</option>
                      {nativeTargets.map((kind) => (
                        <option key={kind} value={kind}>
                          {kind}
                        </option>
                      ))}
                    </select>
                    <label htmlFor="native-profile-transport">Transport</label>
                    <select
                      id="native-profile-transport"
                      value={fields.transport}
                      onChange={(event) =>
                        setFields({ ...fields, transport: event.target.value })
                      }
                    >
                      <option value="">Choose a transport</option>
                      <option value="https">HTTPS</option>
                      <option value="ssh">SSH</option>
                    </select>
                    {lists.map(([name, label]) => (
                      <fieldset key={name}>
                        <legend>{label}</legend>
                        {fields[name].map((value, index) => (
                          <div key={index}>
                            <label htmlFor={`native-profile-${name}-${index}`}>
                              {label} {index + 1}
                            </label>
                            <input
                              id={`native-profile-${name}-${index}`}
                              value={value}
                              onChange={(event) =>
                                setFields({
                                  ...fields,
                                  [name]: fields[name].map((item, at) =>
                                    at === index ? event.target.value : item,
                                  ),
                                })
                              }
                            />
                            <button
                              type="button"
                              onClick={() =>
                                setFields({
                                  ...fields,
                                  [name]: fields[name].filter(
                                    (_, at) => at !== index,
                                  ),
                                })
                              }
                            >
                              Remove {label.toLowerCase()} {index + 1}
                            </button>
                          </div>
                        ))}
                        <button
                          type="button"
                          disabled={fields[name].length >= 100}
                          onClick={() =>
                            setFields({
                              ...fields,
                              [name]: [...fields[name], ""],
                            })
                          }
                        >
                          Add {label.toLowerCase()}
                        </button>
                      </fieldset>
                    ))}
                    <fieldset>
                      <legend>Requested operations</legend>
                      {nativeOperations.map((operation) => (
                        <label key={operation}>
                          <input
                            type="checkbox"
                            checked={fields.operations.includes(operation)}
                            onChange={(event) =>
                              setFields({
                                ...fields,
                                operations: event.target.checked
                                  ? [...fields.operations, operation]
                                  : fields.operations.filter(
                                      (value) => value !== operation,
                                    ),
                              })
                            }
                          />
                          {operation}
                        </label>
                      ))}
                    </fieldset>
                    <p>
                      Credentials in URLs: false. Unapproved redirects: false.
                      Metadata access: false.
                    </p>
                  </fieldset>
                  {canManage && (
                    <button
                      type="button"
                      disabled={blocked}
                      onClick={reviewDraft}
                    >
                      Review native integration profile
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
