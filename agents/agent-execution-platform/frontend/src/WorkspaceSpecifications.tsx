import {
  AssessmentDetails,
  FinalReviewEditor,
} from "./WorkspaceSpecificationReview";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import type { FileScope, Revision } from "./lib/workspace-files";
import { filePath } from "./lib/workspace-files";
import type { CloudWorkspace } from "./lib/workspaces";
import {
  acceptanceCommand,
  documentChoices,
  namedAnchors,
  readinessPath,
  reviewSpecification,
  specificationsPath,
  validateAcceptanceReceipt,
  validateAssessment,
  validateAssessmentReceipt,
  validatePinnedDocuments,
  validateReadinessPreview,
  validateSpecificationPage,
  validateSpecificationReceipt,
} from "./lib/workspace-specifications";
import type {
  DocumentChoice,
  SpecificationPage,
  SpecificationReview,
  Specification,
  ReadinessPreview,
  Assessment,
  AssessmentBody,
  AcceptBody,
} from "./lib/workspace-specifications";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  scope: FileScope;
  source: Revision | null;
  canRead: boolean;
  canCreate: boolean;
  canAccept: boolean;
  refreshMetadata: (signal: AbortSignal) => Promise<CloudWorkspace>;
};
type Draft = { source: Revision; choices: DocumentChoice[] };
type Pending = {
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
} & (
  | { kind: "create"; review: SpecificationReview }
  | {
      kind: "assess";
      proposal: Specification;
      preview: ReadinessPreview;
      body: AssessmentBody;
    }
  | { kind: "accept"; proposal: Specification; body: AcceptBody }
);

export function WorkspaceSpecifications({
  client,
  scope,
  source,
  canRead,
  canCreate: authorizedCreate,
  canAccept: authorizedAccept,
  refreshMetadata,
}: Props) {
  const lifecycle = useSyncExternalStore(
    client.subscribeWorkspaceLifecycle,
    () =>
      !!client.workspaceLifecycle(scope.workspace) ||
      client.hasWorkspaceLifecycle(),
  );
  const canCreate = authorizedCreate && !lifecycle;
  const canAccept = authorizedAccept && !lifecycle;
  const [draft, setDraft] = useState<Draft | null>(null);
  const [requirements, setRequirements] = useState("");
  const [design, setDesign] = useState("");
  const [acceptance, setAcceptance] = useState([""]);
  const [review, setReview] = useState<SpecificationReview | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [page, setPage] = useState<SpecificationPage | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState<Specification | null>(null);
  const [preview, setPreview] = useState<ReadinessPreview | null>(null);
  const [pinned, setPinned] = useState<Revision | null>(null);
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [assessmentLoaded, setAssessmentLoaded] = useState(false);
  const [sourceMessage, setSourceMessage] = useState("");
  const epoch = useRef(0),
    working = useRef(false),
    retryEpoch = useRef(0);
  const active = useRef<AbortController | null>(null);
  const cursors = useRef(new Set<string>());
  const downloads = useRef(new Set<() => void>());
  const pageAfter = useRef<string | null>(null);
  const unknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("workspace-specification"),
  );
  const path = specificationsPath(scope);

  function clearReadiness() {
    setSelected(null);
    setPreview(null);
    setPinned(null);
    setAssessment(null);
    setAssessmentLoaded(false);
    setSourceMessage("");
    for (const release of downloads.current) release();
    downloads.current.clear();
  }

  function resetEditor() {
    setDraft(null);
    setRequirements("");
    setDesign("");
    setAcceptance([""]);
    setReview(null);
  }
  async function load(
    after: string | null,
    version: number,
    signal: AbortSignal,
  ) {
    const query = new URLSearchParams({ limit: "20" });
    if (after !== null) query.set("cursor", after);
    const result = await client.query(
      ["workspace-specifications", path, after, crypto.randomUUID()],
      `${path}?${query}`,
      signal,
    );
    const value = validateSpecificationPage(result.value, scope);
    if (version !== epoch.current) return;
    if (
      value.next_cursor !== null &&
      (value.next_cursor === after ||
        (after !== null && cursors.current.has(value.next_cursor)))
    )
      throw new Error("Repeated continuation");
    if (after === null) cursors.current.clear();
    else cursors.current.add(after);
    setPage(value);
    pageAfter.current = after;
    setSelected((current) =>
      current === null
        ? null
        : (value.items.find(
            (row) => row.specification_id === current.specification_id,
          ) ?? null),
    );
  }
  useEffect(() => {
    const version = ++epoch.current;
    resetEditor();
    clearReadiness();
    setPending(null);
    setPage(null);
    setMessage("");
    working.current = false;
    cursors.current.clear();
    setBusy(false);
    setUnavailable(false);
    function teardown() {
      ++epoch.current;
      ++retryEpoch.current;
      active.current?.abort();
      active.current = null;
      working.current = false;
      resetEditor();
      clearReadiness();
      setPending(null);
      setPage(null);
      setBusy(false);
      setMessage("");
      setUnavailable(true);
      cursors.current.clear();
    }
    const unregister = client.registerTeardown(teardown);
    const invalidateRetry = () => {
      ++retryEpoch.current;
      setPending((value) => (value ? { ...value, window: null } : null));
    };
    document.addEventListener("visibilitychange", invalidateRetry);
    window.addEventListener("pagehide", invalidateRetry);
    window.addEventListener("pageshow", invalidateRetry);
    if (canRead) {
      const controller = new AbortController();
      active.current = controller;
      working.current = true;
      setBusy(true);
      void load(null, version, controller.signal)
        .catch(() => {
          if (version === epoch.current) {
            setPage(null);
            setMessage(
              "Saved specification drafts are unavailable. Refresh to try again.",
            );
          }
        })
        .finally(() => {
          if (version === epoch.current) {
            working.current = false;
            active.current = null;
            setBusy(false);
          }
        });
    }
    return () => {
      unregister();
      ++epoch.current;
      ++retryEpoch.current;
      active.current?.abort();
      active.current = null;
      for (const release of downloads.current) release();
      downloads.current.clear();
      document.removeEventListener("visibilitychange", invalidateRetry);
      window.removeEventListener("pagehide", invalidateRetry);
      window.removeEventListener("pageshow", invalidateRetry);
    };
    // Authority changes remount through the workspace owner; source head changes do not retarget a draft.
  }, [client, path, scope.principal, canRead, canCreate, canAccept]);

  function start() {
    if (!canCreate || !source || unavailable || unknown || working.current)
      return;
    try {
      const choices = documentChoices(source, scope);
      if (!choices.length) throw new Error("No saved documents");
      resetEditor();
      setDraft({ source: structuredClone(source), choices });
      setMessage("");
    } catch {
      setMessage(
        "A complete saved file revision is needed before preparing a specification.",
      );
    }
  }
  function prepare() {
    if (!draft || unknown || unavailable || !canCreate || working.current)
      return;
    try {
      setReview(
        reviewSpecification(
          draft.source,
          scope,
          requirements,
          design,
          acceptance,
        ),
      );
      setMessage("");
    } catch {
      setReview(null);
      setMessage(
        "Choose both saved documents and enter 1–100 distinct acceptance IDs, each 1–512 characters, with valid Unicode and no NUL.",
      );
    }
  }
  async function submit(request: Pending, retry: boolean) {
    if (
      client.workspaceLifecycle(scope.workspace) !== null ||
      !(request.kind === "accept" ? canAccept : canCreate) ||
      (request.kind !== "create" && !canRead) ||
      unavailable ||
      working.current ||
      (retry && !isRetryWindowOpen(request.window))
    )
      return;
    const version = epoch.current,
      retries = retryEpoch.current;
    const controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let window = request.window;
    try {
      const result = await client.mutate(
        request.kind === "create"
          ? path
          : readinessPath(
              scope,
              request.proposal.specification_id,
              request.kind === "assess" ? "readiness-assessment" : "accept",
            ),
        request.kind === "create" ? request.review.body : request.body,
        request.key,
        controller.signal,
      );
      window = retries === retryEpoch.current ? result.retryWindow : null;
      if (result.status !== 201)
        throw new Error("Unexpected specification receipt status");
      const receipt =
        request.kind === "create"
          ? validateSpecificationReceipt(
              result.value,
              result.actions.location,
              scope,
              request.review,
            )
          : request.kind === "assess"
            ? validateAssessmentReceipt(
                result.value,
                result.actions.location,
                scope,
                request.proposal,
                request.preview,
                request.body,
              )
            : validateAcceptanceReceipt(
                result.value,
                result.actions.location,
                scope,
                request.proposal,
              );
      if (version !== epoch.current) return;
      request.resolve();
      setPending(null);
      resetEditor();
      const acknowledged =
        request.kind === "create"
          ? `Specification draft ${(receipt as Specification).specification_id} saved from file revision ${(receipt as Specification).source_revision_id}. Readiness has not been checked.`
          : request.kind === "assess"
            ? "Final assessment saved. No specification was accepted and no work started."
            : "Specification acceptance confirmed. Refreshing current heads; no work started.";
      setMessage(acknowledged);
      if (
        request.kind === "assess" &&
        selected?.specification_id === request.proposal.specification_id
      ) {
        setAssessment(receipt as Assessment);
        setAssessmentLoaded(true);
      } else if (request.kind === "accept") clearReadiness();
      // A mutation receipt is not a current list or either workspace head.
      if (canRead) {
        try {
          if (request.kind === "accept")
            await refreshMetadata(controller.signal);
          if (version !== epoch.current) return;
          await load(
            request.kind === "create" ? null : pageAfter.current,
            version,
            controller.signal,
          );
        } catch {
          if (version === epoch.current) {
            setPage(null);
            setSelected(null);
            setMessage(
              request.kind === "create"
                ? "Specification draft saved. Refresh saved drafts to view the current list."
                : `${acknowledged} Refresh saved drafts to view current state.`,
            );
          }
        }
      }
    } catch (error) {
      if (version !== epoch.current) return;
      if (
        !retry &&
        request.kind !== "create" &&
        error instanceof RequestError &&
        error.status === 409
      ) {
        request.resolve();
        setPending(null);
        clearReadiness();
        setMessage(
          "The command conflicted with current state and was not applied. Refresh and explicitly review the current proposal and accepted head; no command will be resent.",
        );
        try {
          if (request.kind === "accept")
            await refreshMetadata(controller.signal);
          if (version === epoch.current)
            await load(pageAfter.current, version, controller.signal);
        } catch {
          if (version === epoch.current) setPage(null);
        }
        return;
      }
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [401, 403, 413, 422].includes(error.status ?? 0));
      if (!retry && rejected) {
        request.resolve();
        setPending(null);
        setReview(null);
        setMessage(
          "The specification was not saved. Refresh current access or review the supplied values before trying again.",
        );
      } else {
        if (error instanceof RequestError) {
          if (
            error.status !== null &&
            error.status >= 400 &&
            error.status < 500
          )
            window = null;
          else if (error.retryWindow !== null) window = error.retryWindow;
        }
        if (retries !== retryEpoch.current) window = null;
        setPending({ ...request, window });
        setReview(null);
        setMessage(
          "Saving could not be confirmed. New specification commands in this project are paused; reads cannot confirm this request.",
        );
      }
    } finally {
      if (version === epoch.current) {
        working.current = false;
        active.current = null;
        setBusy(false);
      }
    }
  }
  function save() {
    if (!review || unknown || !canCreate || unavailable || working.current)
      return;
    const request = {
      kind: "create" as const,
      review,
      key: crypto.randomUUID(),
      window: null,
      resolve: client.beginCreate("workspace-specification"),
    };
    void submit(request, false);
  }

  async function inspectProposal(proposal: Specification) {
    if (!canRead || unavailable || working.current) return;
    const version = epoch.current,
      controller = new AbortController();
    clearReadiness();
    setSelected(proposal);
    active.current = controller;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      try {
        const result = await client.query(
          [
            "specification-assessment",
            path,
            proposal.specification_id,
            crypto.randomUUID(),
          ],
          readinessPath(
            scope,
            proposal.specification_id,
            "readiness-assessment",
          ),
          controller.signal,
        );
        const value = validateAssessment(result.value, scope, proposal);
        if (version !== epoch.current) return;
        setAssessment(value);
      } catch (error) {
        if (!(error instanceof RequestError && error.status === 404))
          throw error;
      }
      if (version === epoch.current) setAssessmentLoaded(true);
    } catch {
      if (version === epoch.current)
        setMessage(
          "Stored assessment is unavailable. Select the proposal again after refreshing access. No uncertain command has been resolved.",
        );
    } finally {
      if (version === epoch.current) {
        active.current = null;
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function loadPreview() {
    if (!selected || !canRead || unavailable || working.current) return;
    const proposal = selected,
      version = epoch.current,
      controller = new AbortController();
    setPreview(null);
    setPinned(null);
    setSourceMessage("");
    active.current = controller;
    working.current = true;
    setBusy(true);
    try {
      const params = new URLSearchParams({
        expected_revision: String(proposal.revision),
        digest: proposal.digest,
      });
      const result = await client.query(
        [
          "specification-preview",
          path,
          proposal.specification_id,
          crypto.randomUUID(),
        ],
        `${readinessPath(scope, proposal.specification_id, "readiness-preview")}?${params}`,
        controller.signal,
      );
      const value = validateReadinessPreview(result.value, scope, proposal);
      if (version !== epoch.current) return;
      setPreview(value);
      const sourceResult = await client.query(
        [
          "specification-pinned-source",
          path,
          value.source.source_revision_id,
          crypto.randomUUID(),
        ],
        filePath(scope, "revisions", value.source.source_revision_id),
        controller.signal,
      );
      const sourceValue = validatePinnedDocuments(
        sourceResult.value,
        scope,
        value,
      );
      if (version === epoch.current) setPinned(sourceValue);
    } catch {
      if (version === epoch.current)
        setSourceMessage(
          "The exact preview or pinned source is unavailable. No current Files head or different file has been substituted.",
        );
    } finally {
      if (version === epoch.current) {
        active.current = null;
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function downloadPinned(name: "requirements" | "design") {
    if (!preview || !pinned || !canRead || unavailable || working.current)
      return;
    const pin = preview.source[name];
    const entry = pinned.manifest.entries.find(
      (item) =>
        item.file_id === pin.file_id &&
        item.artifact_id === pin.artifact_id &&
        item.sha256 === pin.sha256,
    );
    if (!entry) return;
    const version = epoch.current,
      controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    try {
      const result = await client.downloadWorkspaceFile(
        filePath(scope, "files", entry.file_id, "content"),
        { bytes: entry.bytes, sha256: entry.sha256 },
        controller.signal,
      );
      if (version !== epoch.current || controller.signal.aborted) return;
      const url = URL.createObjectURL(result.value);
      const release = () => {
        URL.revokeObjectURL(url);
        clearTimeout(timer);
        downloads.current.delete(release);
      };
      const timer = setTimeout(release, 1000);
      downloads.current.add(release);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${name}.md`;
      try {
        document.body.append(link);
        link.click();
      } finally {
        link.remove();
      }
    } catch {
      if (version === epoch.current)
        setSourceMessage(
          "The exact pinned document could not be downloaded or verified.",
        );
    } finally {
      if (version === epoch.current) {
        active.current = null;
        working.current = false;
        setBusy(false);
      }
    }
  }

  function submitAssessment(body: AssessmentBody) {
    if (
      !selected ||
      !preview ||
      !pinned ||
      !assessmentLoaded ||
      assessment ||
      !canRead ||
      !canCreate ||
      unknown ||
      unavailable ||
      working.current
    )
      return;
    if (
      selected.state !== "draft" ||
      selected.blocking_codes.length !== 1 ||
      selected.blocking_codes[0] !== "SPECIFICATION_READINESS_UNASSESSED"
    )
      return;
    void submit(
      {
        kind: "assess",
        proposal: structuredClone(selected),
        preview: structuredClone(preview),
        body: structuredClone(body),
        key: crypto.randomUUID(),
        window: null,
        resolve: client.beginCreate("workspace-specification"),
      },
      false,
    );
  }

  async function acceptSpecification() {
    if (
      !selected ||
      !assessment ||
      selected.state !== "ready" ||
      assessment.blocking_codes.length ||
      !canAccept ||
      !canRead ||
      unavailable ||
      unknown ||
      working.current
    )
      return;
    const proposal = structuredClone(selected),
      stored = structuredClone(assessment);
    const version = epoch.current,
      controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    let request: Pending | null = null;
    try {
      const workspace = await refreshMetadata(controller.signal);
      if (
        version !== epoch.current ||
        controller.signal.aborted ||
        client.hasUnconfirmedCreate("workspace-specification") ||
        client.workspaceLifecycle(scope.workspace) !== null
      )
        return;
      request = {
        kind: "accept",
        proposal,
        body: acceptanceCommand(
          proposal,
          stored,
          workspace.accepted_specification_head,
        ),
        key: crypto.randomUUID(),
        window: null,
        resolve: client.beginCreate("workspace-specification"),
      };
    } catch {
      if (version === epoch.current)
        setMessage(
          "Current workspace metadata is unavailable. Acceptance was not sent.",
        );
    } finally {
      if (version === epoch.current) {
        active.current = null;
        working.current = false;
        setBusy(false);
      }
    }
    if (request && version === epoch.current) await submit(request, false);
  }
  async function refresh(after: string | null) {
    if (!canRead || unavailable || working.current) return;
    const version = epoch.current,
      controller = new AbortController();
    active.current = controller;
    working.current = true;
    setBusy(true);
    try {
      // Recover the parent head too after an acknowledged acceptance whose follow-up read failed.
      if (after === null) await refreshMetadata(controller.signal);
      if (version !== epoch.current) return;
      await load(after, version, controller.signal);
    } catch {
      if (version === epoch.current) {
        setPage(null);
        cursors.current.clear();
        setMessage(
          "Saved specification drafts are unavailable. Refresh to try again.",
        );
      }
    } finally {
      if (version === epoch.current) {
        active.current = null;
        working.current = false;
        setBusy(false);
      }
    }
  }
  return (
    <section aria-label="Specification drafts">
      {lifecycle && (
        <p>
          Specification changes are paused while workspace suspension is
          unresolved or this workspace is suspended.
        </p>
      )}
      <h4>Specification drafts</h4>
      <p>
        Propose requirements and design from saved files. Acceptance IDs are
        declarations. Review and acceptance are separate explicit decisions;
        neither starts work.
      </p>
      {message && <p role="status">{message}</p>}
      {unavailable ? (
        <p role="alert">
          Current access changed. Refresh workspace access before continuing.
        </p>
      ) : (
        <>
          {unknown && (
            <p role="status">
              An earlier specification save in this project is unconfirmed. New
              drafts remain paused.
            </p>
          )}
          {canRead && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => void refresh(null)}
              >
                Refresh specification drafts
              </button>
              {page?.items.length === 0 && (
                <p>No specification drafts found.</p>
              )}
              <ul>
                {page?.items.map((item) => (
                  <li key={item.specification_id}>
                    <strong>
                      {item.state[0]!.toUpperCase() + item.state.slice(1)}{" "}
                      {item.specification_id}
                    </strong>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void inspectProposal(item)}
                    >
                      Select specification {item.specification_id}
                    </button>
                    <dl>
                      <dt>Source file revision</dt>
                      <dd>{item.source_revision_id}</dd>
                      <dt>Requirements digest</dt>
                      <dd>{item.requirements_digest}</dd>
                      <dt>Design digest</dt>
                      <dd>{item.design_digest}</dd>
                      <dt>Readiness</dt>
                      <dd>
                        {item.blocking_codes.length
                          ? item.blocking_codes.join(" · ")
                          : item.state}
                      </dd>
                    </dl>
                    <ol
                      aria-label={`Acceptance IDs for ${item.specification_id}`}
                    >
                      {item.acceptance_ids.map((id) => (
                        <li key={id}>{id}</li>
                      ))}
                    </ol>
                  </li>
                ))}
              </ul>
              {page?.next_cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void refresh(page.next_cursor)}
                >
                  Next specification drafts
                </button>
              )}
            </>
          )}
          {selected && canRead && (
            <section aria-label="Selected specification">
              <h5>Specification {selected.specification_id}</h5>
              <p>
                Current projection: {selected.state}. Source revision:{" "}
                {selected.source_revision_id}.
              </p>
              <button
                type="button"
                disabled={busy}
                onClick={() => void loadPreview()}
              >
                Load exact readiness preview
              </button>
              {sourceMessage && <p role="alert">{sourceMessage}</p>}
              {preview && (
                <section aria-label="Readiness preview">
                  <p>
                    Titles and definitions below are excerpts. Review both
                    complete pinned documents before submitting.
                  </p>
                  <button
                    type="button"
                    disabled={busy || !pinned}
                    onClick={() => void downloadPinned("requirements")}
                  >
                    Download pinned requirements
                  </button>
                  <button
                    type="button"
                    disabled={busy || !pinned}
                    onClick={() => void downloadPinned("design")}
                  >
                    Download pinned design
                  </button>
                  <ul>
                    {preview.excerpts.requirements.map((item, index) => (
                      <li key={index}>
                        {item.requirement_id}: {item.title_excerpt} (excerpt)
                      </li>
                    ))}
                  </ul>
                  <ul>
                    {preview.excerpts.features.map((item, index) => (
                      <li key={index}>
                        {item.feature_id}: {item.title_excerpt} (excerpt)
                      </li>
                    ))}
                  </ul>
                  <ul>
                    {preview.excerpts.acceptance_criteria.map((item, index) => (
                      <li key={index}>
                        {item.acceptance_id}: {item.text_excerpt} (excerpt)
                      </li>
                    ))}
                  </ul>
                  <ul aria-label="Named source sections">
                    {namedAnchors(preview).map((item) => (
                      <li key={item.key}>{item.label}</li>
                    ))}
                  </ul>
                  <p>
                    Machine findings:{" "}
                    {preview.machine_blocking_codes.length
                      ? preview.machine_blocking_codes.join(" · ")
                      : "No structural blockers reported. Human review is still required."}
                  </p>
                  {namedAnchors(preview).length === 0 && (
                    <p>
                      No named source anchors are available. Correct the source
                      structure and explicitly create a new proposal; a final
                      review cannot be submitted here.
                    </p>
                  )}
                </section>
              )}
              {assessmentLoaded && assessment && (
                <AssessmentDetails value={assessment} preview={preview} />
              )}
              {assessmentLoaded &&
                !assessment &&
                selected.state === "draft" &&
                selected.blocking_codes.length === 1 &&
                selected.blocking_codes[0] ===
                  "SPECIFICATION_READINESS_UNASSESSED" &&
                preview && (
                  <FinalReviewEditor
                    key={selected.specification_id + preview.preview_digest}
                    preview={preview}
                    disabled={busy || unknown || !canCreate || !pinned}
                    onSubmit={submitAssessment}
                  />
                )}
              {assessmentLoaded &&
                !assessment &&
                !(
                  selected.state === "draft" &&
                  selected.blocking_codes.length === 1 &&
                  selected.blocking_codes[0] ===
                    "SPECIFICATION_READINESS_UNASSESSED"
                ) && (
                  <p>
                    The stored assessment is not available for this current
                    projection. Refresh current access; no second final review
                    is offered.
                  </p>
                )}
              {assessment &&
                selected.state === "ready" &&
                assessment.blocking_codes.length === 0 &&
                canAccept && (
                  <button
                    type="button"
                    disabled={busy || unknown}
                    onClick={() => void acceptSpecification()}
                  >
                    Accept specification
                  </button>
                )}
              {assessment && (
                <p>
                  This assessment is immutable. A blocked or mistaken review
                  requires an explicit new proposal, which may reuse the same
                  pinned documents.
                </p>
              )}
              {canCreate && (
                <button
                  type="button"
                  disabled={busy || unknown || !source}
                  onClick={() => {
                    clearReadiness();
                    start();
                  }}
                >
                  Create a new proposal for correction
                </button>
              )}
            </section>
          )}
          {canCreate && (
            <>
              <button
                type="button"
                disabled={busy || unknown || !source?.manifest.entries.length}
                onClick={start}
              >
                New specification draft
              </button>
              {!source && (
                <p>Save and load a file revision to prepare a specification.</p>
              )}
            </>
          )}
          {draft && canCreate && (
            <fieldset disabled={busy || unknown}>
              <legend>Prepare specification draft</legend>
              <p>Based on file revision {draft.source.revision_id}.</p>
              {source && source.revision_id !== draft.source.revision_id && (
                <p>
                  The Files view now shows another revision. This draft still
                  uses its original saved files.
                </p>
              )}
              {(["requirements", "design"] as const).map((kind) => (
                <label key={kind}>
                  {kind === "requirements"
                    ? "Requirements document"
                    : "Design document"}
                  <select
                    value={kind === "requirements" ? requirements : design}
                    onChange={(event) => {
                      (kind === "requirements" ? setRequirements : setDesign)(
                        event.target.value,
                      );
                      setReview(null);
                    }}
                  >
                    <option value="">Choose a saved document</option>
                    {draft.choices.map((choice) => (
                      <option key={choice.artifact} value={choice.artifact}>
                        {choice.paths.join(" · ")}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              {acceptance.map((id, index) => (
                <div key={index}>
                  <label>
                    Acceptance ID {index + 1}
                    <textarea
                      rows={1}
                      value={id}
                      onChange={(event) => {
                        setAcceptance((values) =>
                          values.map((value, position) =>
                            position === index ? event.target.value : value,
                          ),
                        );
                        setReview(null);
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    disabled={acceptance.length === 1}
                    onClick={() => {
                      setAcceptance((values) =>
                        values.filter((_, position) => position !== index),
                      );
                      setReview(null);
                    }}
                  >
                    Remove acceptance ID {index + 1}
                  </button>
                </div>
              ))}
              <button
                type="button"
                disabled={acceptance.length >= 100}
                onClick={() => {
                  setAcceptance((values) => [...values, ""]);
                  setReview(null);
                }}
              >
                Add acceptance ID
              </button>
              <button type="button" onClick={prepare}>
                Review specification draft
              </button>
            </fieldset>
          )}
          {review && canCreate && (
            <section aria-label="Review specification draft">
              <p>File revision: {review.source.revision_id}</p>
              <p>
                Requirements:{" "}
                {draft?.choices
                  .find(
                    (item) =>
                      item.artifact === review.body.requirements_artifact_id,
                  )
                  ?.paths.join(" · ")}
              </p>
              <p>
                Design:{" "}
                {draft?.choices
                  .find(
                    (item) => item.artifact === review.body.design_artifact_id,
                  )
                  ?.paths.join(" · ")}
              </p>
              <ol>
                {review.body.acceptance_ids.map((id) => (
                  <li key={id}>{id}</li>
                ))}
              </ol>
              <button type="button" disabled={busy || unknown} onClick={save}>
                Save specification draft
              </button>
            </section>
          )}
          {pending && (pending.kind === "accept" ? canAccept : canCreate) && (
            <button
              type="button"
              disabled={busy || !isRetryWindowOpen(pending.window)}
              onClick={() => void submit(pending, true)}
            >
              {pending.kind === "create"
                ? "Retry same specification save"
                : pending.kind === "assess"
                  ? "Retry same final assessment"
                  : "Retry same specification acceptance"}
            </button>
          )}
          {busy && (
            <button type="button" onClick={() => active.current?.abort()}>
              Stop waiting for specifications
            </button>
          )}
        </>
      )}
    </section>
  );
}
