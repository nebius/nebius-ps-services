import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  ContractMismatchError,
  RequestError,
  isRetryWindowOpen,
  type RetryWindow,
  type createSessionClient,
} from "./lib/session";
import type { ExtensionAttempt } from "./lib/session-outcomes";
import {
  commandReceipt,
  evidencePath,
  installCommand,
  installation,
  installationPage,
  lifecycleCommand,
  qualificationEvidence,
  readManifestFile,
  scopeView,
  toolsPath,
  testCommand,
  type ExtensionCommand,
  type ExtensionPackage,
  type Installation,
  type QualificationEvidence,
} from "./lib/extension-installation";
import {
  extensionScope,
  extensionScopeKey,
  type ExtensionScope,
  type ExtensionTarget,
} from "./lib/extension-scope";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  target: ExtensionTarget;
};
type Pending = {
  command: ExtensionCommand;
  attempt: ExtensionAttempt;
  window: RetryWindow | null;
};

export function ExtensionInstallation(props: Props) {
  const accessEpoch = useSyncExternalStore(
    props.client.subscribeExtensions,
    props.client.extensionAccessEpoch,
  );
  const scope = extensionScope(props.session, props.target);
  if (!scope) return null;
  return (
    <ToolsPanel
      key={JSON.stringify([
        scope,
        accessEpoch,
        props.session.authorization_revision,
        scope.kind === "project" ? props.session.project_permissions : null,
      ])}
      {...props}
      scope={scope}
    />
  );
}
function ToolsPanel({
  client,
  session,
  target,
  scope,
}: Props & { scope: ExtensionScope }) {
  const canRead = extensionScope(session, target, "read") !== null,
    canInstall = extensionScope(session, target, "install") !== null,
    canManage = extensionScope(session, target, "manage") !== null;
  const scopeKey = extensionScopeKey(scope);
  const surface = scope.kind === "tenant" ? "Foundation" : "Tools";
  const unresolved = useSyncExternalStore(client.subscribeExtensions, () =>
    client.extensionAttempt(scope),
  );
  const upload = useSyncExternalStore(client.extensionUpload.subscribe, () =>
    client.extensionUpload.snapshot(target),
  );
  const receipt =
    upload?.phase === "quarantined" &&
    extensionScopeKey(upload.scope) === scopeKey
      ? upload.receipt
      : null;
  const [revision, setRevision] = useState<number | null>(null);
  const [items, setItems] = useState<Installation[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [selected, setSelected] = useState<Installation | null>(null);
  const [evidence, setEvidence] = useState<QualificationEvidence | null>(null);
  const [manifest, setManifest] = useState<ExtensionPackage | null>(null);
  const [kind, setKind] = useState<"skill" | "plugin">("skill");
  const [roles, setRoles] = useState("");
  const [editing, setEditing] = useState(false);
  const [review, setReview] = useState<ExtensionCommand | null>(null);
  const reviewButton = useRef<HTMLButtonElement>(null);
  const reviewHeading = useRef<HTMLHeadingElement>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const lifetime = useRef(0),
    retryEpoch = useRef(0),
    working = useRef(false);
  const reader = useRef<AbortController | null>(null);
  useEffect(() => {
    const invalidate = () => {
      retryEpoch.current++;
      setPending((p) => p && { ...p, window: null });
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    return () => {
      lifetime.current++;
      retryEpoch.current++;
      reader.current?.abort();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client]);
  useEffect(() => {
    if (!pending?.window) return;
    const timer = window.setTimeout(
      () => setPending((p) => p && { ...p, window: null }),
      Math.max(
        0,
        pending.window.duration -
          Math.max(
            Date.now() - pending.window.wallStart,
            performance.now() - pending.window.monotonicStart,
          ),
      ),
    );
    return () => window.clearTimeout(timer);
  }, [pending]);
  useEffect(() => {
    setReview(null);
    setEvidence(null);
    setEditing(true);
  }, [receipt]);
  useEffect(() => {
    if (review) reviewHeading.current?.focus();
  }, [review]);
  function beginRead() {
    if (working.current) return null;
    if (!client.hasExtensionAccess(session, scope)) {
      setMessage(`Refresh current access before acting on ${surface}.`);
      return null;
    }
    working.current = true;
    setBusy(true);
    setMessage("");
    reader.current?.abort();
    const controller = new AbortController();
    reader.current = controller;
    return { epoch: lifetime.current, controller };
  }
  function finish(epoch: number) {
    if (epoch === lifetime.current) {
      working.current = false;
      setBusy(false);
    }
  }
  async function refresh(cursor?: string) {
    if (canRead && !client.hasExtensionAccess(session, scope, "read")) return;
    const job = beginRead();
    if (!job) return;
    setReview(null);
    try {
      const path =
        toolsPath(scope) +
        (canRead
          ? cursor
            ? `?cursor=${encodeURIComponent(cursor)}`
            : ""
          : "/scope");
      const result = await client.query(
        ["extensions", scopeKey, canRead ? "list" : "scope", cursor ?? null],
        path,
        job.controller.signal,
      );
      if (job.epoch !== lifetime.current) return;
      if (result.status !== 200) throw new Error();
      if (canRead) {
        const page = installationPage(result.value, scope);
        setItems(page.items);
        setNextCursor(page.next_cursor);
        setRevision(page.scope_revision);
        // A GET observes current metadata; it never resolves an uncertain command.
        setSelected(null);
      } else setRevision(scopeView(result.value, scope).scope_revision);
      setMessage(`${surface} metadata refreshed.`);
    } catch {
      if (job.epoch === lifetime.current) {
        setRevision(null);
        setItems([]);
        setNextCursor(null);
        setSelected(null);
        setMessage(
          `${surface} could not be refreshed. Check current access and try again.`,
        );
      }
    } finally {
      finish(job.epoch);
    }
  }
  async function detail(id: string) {
    if (!client.hasExtensionAccess(session, scope, "read")) return;
    const job = beginRead();
    if (!job) return;
    setReview(null);
    setEvidence(null);
    try {
      const result = await client.query(
        ["extensions", scopeKey, "detail", id],
        toolsPath(scope, id),
        job.controller.signal,
      );
      if (job.epoch !== lifetime.current) return;
      if (result.status !== 200) throw new Error();
      const record = installation(result.value, scope, id);
      setSelected(record);
      setEditing(false);
      setItems((rows) =>
        rows.map((row) => (row.installation_id === id ? record : row)),
      );
      setMessage(
        "Candidate metadata refreshed. This does not reconcile an uncertain command.",
      );
    } catch {
      if (job.epoch === lifetime.current) {
        setSelected(null);
        setMessage("The candidate could not be refreshed.");
      }
    } finally {
      finish(job.epoch);
    }
  }
  async function readEvidence() {
    if (!selected || !client.hasExtensionAccess(session, scope, "read")) return;
    const record = selected;
    const job = beginRead();
    if (!job) return;
    setEvidence(null);
    try {
      const result = await client.query(
        [
          "extensions",
          scopeKey,
          "evidence",
          record.installation_id,
          record.evidence_ids[0],
        ],
        evidencePath(scope, record),
        job.controller.signal,
      );
      if (
        job.epoch !== lifetime.current ||
        !client.hasExtensionAccess(session, scope, "read")
      )
        return;
      if (result.status !== 200) throw new Error();
      setEvidence(
        qualificationEvidence(
          result.value,
          scope,
          record,
          record.evidence_ids[0]!,
        ),
      );
      setMessage("Historical instruction-only qualification evidence loaded.");
    } catch {
      if (job.epoch === lifetime.current)
        setMessage(
          "Qualification evidence could not be verified for this candidate. Refresh current access and try again.",
        );
    } finally {
      finish(job.epoch);
    }
  }
  async function selectManifest(file?: File) {
    if (
      !file ||
      working.current ||
      unresolved ||
      !client.hasExtensionAccess(session, scope, "install")
    )
      return;
    const job = beginRead();
    if (!job) return;
    setManifest(null);
    setEditing(true);
    setReview(null);
    try {
      const value = await readManifestFile(file, job.controller.signal);
      if (job.epoch === lifetime.current) {
        setManifest(value);
        setMessage(
          "Manifest parsed. Its metadata and agent-role intent remain unverified.",
        );
      }
    } catch {
      if (job.epoch === lifetime.current)
        setMessage(
          "Choose a valid UTF-8 JSON manifest of at most 1 MiB, without duplicate keys or excessive nesting.",
        );
    } finally {
      finish(job.epoch);
    }
  }
  function inspect() {
    if (
      !manifest ||
      !receipt ||
      revision === null ||
      unresolved ||
      working.current ||
      !client.hasExtensionAccess(session, scope, "install")
    )
      return;
    try {
      setEditing(true);
      setReview(
        installCommand(
          scope,
          manifest,
          receipt,
          kind,
          roles
            .split(/[,\n]/)
            .map((role) => role.trim())
            .filter(Boolean),
          revision,
        ),
      );
      setMessage("Review the unverified candidate before admission.");
    } catch {
      setReview(null);
      setMessage(
        `The manifest, package kind and distinct agent-role intent IDs must match the current ${scope.kind}'s quarantine receipt.`,
      );
    }
  }
  async function submit(command: ExtensionCommand, retry = false) {
    if (working.current) return;
    const permission =
      command.action === "install" ||
      command.action === "validate" ||
      command.action === "test"
        ? canInstall
        : canManage;
    if (
      !permission ||
      !client.hasExtensionAccess(
        session,
        scope,
        command.action === "install" ||
          command.action === "validate" ||
          command.action === "test"
          ? "install"
          : "manage",
      )
    )
      return;
    if (
      retry &&
      (!pending ||
        unresolved?.operation !== pending.attempt.operation ||
        command !== pending.command ||
        !isRetryWindowOpen(pending.window))
    )
      return;
    if (!retry && unresolved) return;
    // A new admission must still refer to the reviewed upload. An uncertain
    // retry instead retains its original command under the session owner.
    if (
      !retry &&
      command.action === "install" &&
      (command !== review ||
        !receipt ||
        client.extensionUpload.snapshot(target)?.receipt !== receipt)
    ) {
      setReview(null);
      setMessage(
        "The upload changed. Review the current candidate before admission.",
      );
      return;
    }
    const epoch = lifetime.current,
      admittedRetry = retryEpoch.current;
    let attempt: ExtensionAttempt;
    try {
      attempt = retry
        ? pending!.attempt
        : client.beginExtension(scope, {
            operationKey: crypto.randomUUID(),
            action: command.action,
            installationId: command.installationId,
            expectedRevision: command.expectedRevision,
            requestDigest: command.requestDigest,
          });
    } catch {
      setMessage(
        `An unresolved ${surface} command must be reconciled before another change.`,
      );
      return;
    }
    working.current = true;
    setBusy(true);
    setMessage("");
    setEvidence(null);
    setPending({ command, attempt, window: null });
    try {
      // Retain the original immutable body and key only in this mounted editor/in-flight request.
      const result = await client.mutate(
        command.path,
        command.body,
        attempt.operationKey,
      );
      let record: Installation;
      try {
        record = commandReceipt(result, command);
      } catch {
        if (epoch === lifetime.current) {
          setPending({
            command,
            attempt,
            window:
              admittedRetry === retryEpoch.current ? result.retryWindow : null,
          });
          setMessage(
            "The response could not be attributed to this command. Its outcome remains unknown.",
          );
        }
        return;
      }
      // A verified late receipt settles only its exact operation, without updating stale UI.
      client.resolveExtension(attempt.operation);
      if (epoch !== lifetime.current) return;
      setSelected(record);
      setRevision(record.scope_revision);
      setEditing(false);
      setReview(null);
      setPending(null);
      // A mutation changes the inventory snapshot. Keep only its confirmed
      // receipt until an explicit refresh obtains a new bounded page.
      setItems([record]);
      setNextCursor(null);
      setMessage(
        command.action === "validate"
          ? "Validation was admitted. Refresh the candidate to observe its current structural result."
          : command.action === "test"
            ? "Instruction testing was admitted. Refresh the candidate to observe its current qualification result."
            : "The candidate command was confirmed.",
      );
    } catch (error) {
      const definite =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 409, 410, 413, 422, 429].includes(
            error.status ?? 0,
          ));
      if (!retry && definite) client.resolveExtension(attempt.operation);
      if (epoch !== lifetime.current) return;
      if (!retry && definite) {
        setPending(null);
        setReview(null);
        setRevision(null);
        setMessage(
          `The command was rejected. Refresh current ${surface} metadata before trying a new command.`,
        );
      } else {
        const window =
          error instanceof RequestError &&
          (error.status === null ||
            error.status >= 500 ||
            (error.status >= 200 && error.status < 300)) &&
          admittedRetry === retryEpoch.current
            ? error.retryWindow
            : null;
        setPending({ command, attempt, window });
        setMessage(
          "The original command's outcome remains unknown. A denied retry does not resolve it.",
        );
      }
    } finally {
      finish(epoch);
    }
  }
  function lifecycle(action: "validate" | "disable" | "remove") {
    if (!selected) return;
    try {
      void submit(lifecycleCommand(scope, selected, action));
    } catch {
      setMessage("Refresh the candidate before changing its state.");
    }
  }
  function testCandidate() {
    if (!selected) return;
    try {
      void submit(testCommand(scope, selected));
    } catch {
      setMessage("Refresh a structurally validated candidate before testing.");
    }
  }
  const blocked = busy || !!unresolved;
  const retryAvailable =
    pending &&
    unresolved?.operation === pending.attempt.operation &&
    isRetryWindowOpen(pending.window);
  const canValidateState =
    selected &&
    [
      "uploaded",
      "validation_failed",
      "policy_denied",
      "deployment_failed",
    ].includes(selected.state);
  const canChangeState =
    selected && !["validating", "testing", "removed"].includes(selected.state);
  const draft = review && "access" in review.body ? review.body : null;
  function activeStep() {
    if (unresolved) return null;
    if (selected && !editing) {
      if (selected.state === "ready_to_activate") return "Install";
      if (selected.state === "removed" || selected.state === "disabled")
        return null;
      return "Test";
    }
    if (!receipt) return "Source";
    return manifest ? "Access" : "Inspect";
  }
  const currentStep = activeStep();
  return (
    <section
      className="extension-installation"
      aria-label={
        scope.kind === "tenant"
          ? "Tenant Foundation installations"
          : "Project Tools installations"
      }
    >
      <h3>
        {scope.kind === "tenant" ? "Foundation candidates" : "Project Tools"}
      </h3>
      <p>
        Admit uploaded instruction-only skills or skill-only plugins for
        structural validation and content testing. Qualified candidates have no
        runtime authority. Activation is unavailable.
      </p>
      {canInstall ? (
        <ol
          aria-label="Extension installation steps"
          className="extension-steps"
        >
          {(
            [
              ["Source", "Upload a ZIP for quarantine."],
              ["Inspect", "Check the external manifest and version."],
              [
                "Access",
                "Review the scope and roles, then admit the candidate.",
              ],
              [
                "Test",
                "Validate the structure, test content and refresh the result.",
              ],
              [
                "Install",
                "Activation is unavailable. Active tools stay unchanged.",
              ],
            ] as const
          ).map(([title, description]) => (
            <li
              key={title}
              aria-current={currentStep === title ? "step" : undefined}
            >
              <strong>{title}</strong> {description}
            </li>
          ))}
        </ol>
      ) : (
        <p>Installing and testing require Tools install access.</p>
      )}
      {!canManage && <p>Disabling and removing require Tools manage access.</p>}
      <button type="button" disabled={busy} onClick={() => void refresh()}>
        Refresh {surface}
      </button>
      {!canRead && (
        <p>
          Inventory and candidate refresh require Tools read access. Your
          current permissions do not grant inventory access.
        </p>
      )}
      {canRead && (
        <>
          <ul aria-label="Extension candidates">
            {items.map((row) => (
              <li key={row.installation_id}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void detail(row.installation_id)}
                >
                  {row.display_name} — {row.version} ({row.state})
                </button>
              </li>
            ))}
          </ul>
          {nextCursor && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void refresh(nextCursor)}
            >
              Next candidates
            </button>
          )}
        </>
      )}
      {canInstall && (
        <fieldset disabled={blocked}>
          <legend>Admit an uploaded candidate</legend>
          <p>
            Select the separate external manifest after uploading the ZIP.
            Manifest metadata is unverified and is never executed.
          </p>
          <label>
            External manifest JSON (maximum 1 MiB)
            <input
              type="file"
              accept=".json,application/json"
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                void selectManifest(file);
              }}
            />
          </label>
          <label>
            Candidate kind
            <select
              value={kind}
              onChange={(event) => {
                setKind(event.target.value as "skill" | "plugin");
                setEditing(true);
                setReview(null);
              }}
            >
              <option value="skill">Instruction-only skill</option>
              <option value="plugin">Skill-only plugin</option>
            </select>
          </label>
          <label>
            Agent-role intent IDs
            <textarea
              value={roles}
              onChange={(event) => {
                setRoles(event.target.value);
                setEditing(true);
                setReview(null);
              }}
              maxLength={51300}
            />
          </label>
          <p>
            Enter distinct agent-role IDs separated by commas or new lines.
            These are unverified agent eligibility intentions, not human access
            roles.
          </p>
          {manifest && (
            <div aria-label="Unverified manifest preview">
              <p>Unverified name: {manifest.name}</p>
              <p>Unverified version: {manifest.version}</p>
            </div>
          )}
          {!receipt && (
            <p>Upload a ZIP to obtain a matching quarantine receipt.</p>
          )}
          {revision === null && (
            <p>Refresh {surface} to obtain current scope metadata.</p>
          )}
          <button
            ref={reviewButton}
            type="button"
            disabled={!manifest || !receipt || revision === null}
            onClick={inspect}
          >
            Review candidate
          </button>
          {review && receipt && draft?.external_manifest && (
            <section
              className="extension-review"
              aria-label="Candidate admission review"
            >
              <h4 ref={reviewHeading} tabIndex={-1}>
                Review {review.scope.kind} candidate
              </h4>
              <dl>
                <dt>Target</dt>
                <dd>
                  {review.scope.kind === "tenant"
                    ? "Tenant Foundation"
                    : "Project Tools"}
                  {" · "}
                  <bdi>{review.scope.tenant}</bdi>
                  {review.scope.kind === "project" && (
                    <>
                      {" / "}
                      <bdi>{review.scope.project}</bdi>
                    </>
                  )}
                </dd>
                <dt>Unverified package</dt>
                <dd>
                  <bdi>{draft.external_manifest.name}</bdi> ·{" "}
                  <bdi>{draft.external_manifest.version}</bdi>
                </dd>
                <dt>Source</dt>
                <dd>
                  {draft.kind === "plugin" ? "Plugin" : "Skill"} ·{" "}
                  <bdi>{draft.source.reference}</bdi>
                </dd>
                <dt>Contents</dt>
                <dd>
                  {draft.external_manifest.components.length} instruction-only{" "}
                  {draft.external_manifest.components.length === 1
                    ? "skill"
                    : "skills"}
                </dd>
                <dt>Unverified agent-role intent</dt>
                <dd>
                  {draft.access.eligible_role_ids.map((role, index) => (
                    <span key={role}>
                      {index > 0 ? ", " : ""}
                      <bdi>{role}</bdi>
                    </span>
                  ))}
                </dd>
              </dl>
              <p>
                No credentials or destinations are attached. No active tools
                will change.
              </p>
              <button
                type="button"
                onClick={() => {
                  setReview(null);
                  setMessage(
                    "Edit the candidate and review your changes before admission.",
                  );
                  reviewButton.current?.focus();
                }}
              >
                Edit candidate
              </button>
              <button type="button" onClick={() => void submit(review)}>
                Admit candidate
              </button>
            </section>
          )}
        </fieldset>
      )}
      {selected && (
        <div aria-label="Selected extension candidate">
          <h4>{selected.display_name}</h4>
          <dl>
            <dt>Version</dt>
            <dd>{selected.version}</dd>
            <dt>State</dt>
            <dd>{selected.state}</dd>
            <dt>Candidate ID</dt>
            <dd>{selected.installation_id}</dd>
          </dl>
          {selected.state === "validated" && (
            <p>
              Structural validation passed for instruction-only content. This is
              not runtime qualification or activation.
            </p>
          )}
          {selected.state === "testing" && (
            <p>
              Instruction-only content testing was admitted. Refresh to see its
              result.
            </p>
          )}
          {selected.state === "ready_to_activate" && (
            <p>
              Instruction-only content qualification passed. Activation is
              unavailable and no runtime authority was granted.
            </p>
          )}
          {canRead && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void detail(selected.installation_id)}
            >
              Refresh candidate
            </button>
          )}
          {canInstall && (
            <>
              <button
                type="button"
                disabled={blocked || !canValidateState}
                onClick={() => lifecycle("validate")}
              >
                Validate candidate
              </button>
              <button
                type="button"
                disabled={blocked || selected.state !== "validated"}
                onClick={testCandidate}
              >
                Test instruction-only content
              </button>
            </>
          )}
          {canRead && selected.evidence_ids.length === 1 && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void readEvidence()}
            >
              View qualification evidence
            </button>
          )}
          {canRead && evidence && (
            <div aria-label="Instruction-only qualification evidence">
              <h5>Instruction-only content verified</h5>
              <p>
                Historical evidence for candidate revision{" "}
                {evidence.qualified_revision}. It does not assert current
                artifact retention or activation.
              </p>
              <dl>
                <dt>Files verified</dt>
                <dd>{evidence.file_count}</dd>
                <dt>Skills verified</dt>
                <dd>{evidence.skill_count}</dd>
                <dt>Qualified at</dt>
                <dd>{evidence.created_at}</dd>
              </dl>
              <p>
                Passed: retained archive identity, archive structure, complete
                file inventory, instruction text, entrypoints and dependency
                order.
              </p>
              <p>
                Not applicable: MCP discovery, script execution and hook events.
              </p>
            </div>
          )}
          {canManage && (
            <>
              <button
                type="button"
                disabled={
                  blocked || !canChangeState || selected.state === "disabled"
                }
                onClick={() => lifecycle("disable")}
              >
                Disable candidate
              </button>
              <button
                type="button"
                disabled={blocked || !canChangeState}
                onClick={() => lifecycle("remove")}
              >
                Remove candidate
              </button>
            </>
          )}
        </div>
      )}
      {unresolved && (
        <div role="alert">
          <p>
            An earlier {surface} command is unresolved. New candidate changes
            are blocked; refreshing metadata cannot confirm that command's
            outcome.
          </p>
          {pending ? (
            <button
              type="button"
              disabled={busy || !retryAvailable}
              onClick={() => void submit(pending.command, true)}
            >
              Retry original {surface} command
            </button>
          ) : (
            <p>
              The original request body is no longer available after navigation.
              Its outcome barrier remains; do not replace it with a new command.
            </p>
          )}
          {pending && !busy && !retryAvailable && (
            <p>
              The advertised retry window is unavailable or expired. The
              original command remains unresolved.
            </p>
          )}
        </div>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
