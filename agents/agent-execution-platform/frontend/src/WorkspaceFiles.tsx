import { WorkspaceSpecifications } from "./WorkspaceSpecifications";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type {
  createSessionClient,
  RetryWindow,
  WorkspaceUploadAttempt,
  WorkspacePublication,
} from "./lib/session";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import { validateWorkspace, workspacePath } from "./lib/workspaces";
import type { CloudWorkspace, WorkspaceScope } from "./lib/workspaces";
import {
  fileDigest,
  filePath,
  readFileIntent,
  revisionBody,
  safeDownloadName,
  validateAdmission,
  validateFilePage,
  validateRevision,
} from "./lib/workspace-files";
import type {
  Admission,
  FileScope,
  ManifestEntry,
  Revision,
  RevisionBody,
  TextMedia,
  WorkspaceFileContracts,
} from "./lib/workspace-files";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  scope: WorkspaceScope;
  workspace: CloudWorkspace;
  canWrite: boolean;
  canReadSpecifications: boolean;
  canCreateSpecifications: boolean;
  canAcceptSpecifications: boolean;
  refreshSpecificationMetadata: (
    signal: AbortSignal,
  ) => Promise<CloudWorkspace>;
  onPublished: (revision: string | null) => void;
};
type AdmissionRetry = {
  body: WorkspaceFileContracts["UploadAdmissionCreate"];
  attempt: WorkspaceUploadAttempt;
  window: RetryWindow | null;
};
type PublicationRetry = {
  body: RevisionBody;
  attempt: WorkspacePublication;
  window: RetryWindow | null;
};

export function WorkspaceFiles({
  client,
  scope: owner,
  workspace,
  canWrite: authorizedWrite,
  canReadSpecifications,
  canCreateSpecifications,
  canAcceptSpecifications,
  refreshSpecificationMetadata,
  onPublished,
}: Props) {
  const scope: FileScope = {
    ...owner,
    workspace: workspace.cloud_workspace_id,
  };
  const id = scope.workspace;
  const lifecycle = useSyncExternalStore(
    client.subscribeWorkspaceLifecycle,
    () => client.workspaceLifecycle(id),
  );
  const canWrite = authorizedWrite && !lifecycle;
  const upload = useSyncExternalStore(client.subscribeWorkspaceFiles, () =>
    client.workspaceUpload(id),
  );
  const publication = useSyncExternalStore(client.subscribeWorkspaceFiles, () =>
    client.workspacePublication(id),
  );
  const [revision, setRevision] = useState<Revision | null>(null);
  const [headLoaded, setHeadLoaded] = useState(false);
  const [page, setPage] = useState<
    WorkspaceFileContracts["WorkspaceFilePage"] | null
  >(null);
  const [admission, setAdmission] = useState<Admission | null>(null);
  const [media, setMedia] = useState<TextMedia>("text/plain");
  const [purpose, setPurpose] = useState<"task_input" | "specification">(
    "task_input",
  );
  const [path, setPath] = useState("");
  const [selected, setSelected] = useState(false);
  const [review, setReview] = useState<RevisionBody | null>(null);
  const [admissionRetry, setAdmissionRetry] = useState<AdmissionRetry | null>(
    null,
  );
  const [publicationRetry, setPublicationRetry] =
    useState<PublicationRetry | null>(null);
  const [busy, setBusy] = useState(false),
    [unavailable, setUnavailable] = useState(false),
    [message, setMessage] = useState("");
  const input = useRef<HTMLInputElement>(null),
    selectedFile = useRef<File | null>(null);
  const epoch = useRef(0),
    working = useRef(false),
    active = useRef<AbortController | null>(null);
  const retryEpoch = useRef(0),
    visited = useRef(new Set<string>());
  const downloads = useRef(new Set<() => void>());
  function clearFile() {
    selectedFile.current = null;
    setSelected(false);
    if (input.current) input.current.value = "";
  }
  function teardown() {
    epoch.current++;
    active.current?.abort();
    active.current = null;
    working.current = false;
    clearFile();
    setAdmission(null);
    setRevision(null);
    setPage(null);
    setReview(null);
    setHeadLoaded(false);
    setAdmissionRetry(null);
    setPublicationRetry(null);
    setBusy(false);
    setUnavailable(true);
    visited.current.clear();
    for (const release of downloads.current) release();
    downloads.current.clear();
  }
  async function loadHead(version: number) {
    const current = validateWorkspace(
      (
        await client.query(
          ["workspace-files-head", id, crypto.randomUUID()],
          workspacePath(scope, id),
          active.current?.signal,
        )
      ).value,
      scope,
      id,
    );
    if (version !== epoch.current) return;
    if (current.state !== "active") throw new Error("Workspace is not active");
    const value =
      current.head_revision_id === null
        ? null
        : validateRevision(
            (
              await client.query(
                [
                  "workspace-files-revision",
                  id,
                  current.head_revision_id,
                  crypto.randomUUID(),
                ],
                filePath(scope, "revisions", current.head_revision_id),
                active.current?.signal,
              )
            ).value,
            scope,
            current.head_revision_id,
          );
    if (version !== epoch.current) return;
    setRevision(value);
    setHeadLoaded(true);
    setReview(null);
    onPublished(value?.revision_id ?? null);
  }
  async function loadPage(after: string | null, version: number) {
    const params = new URLSearchParams({ limit: "50" });
    if (after) params.set("cursor", after);
    const value = validateFilePage(
      (
        await client.query(
          ["workspace-files-page", id, after, crypto.randomUUID()],
          `${filePath(scope, "files")}?${params}`,
          active.current?.signal,
        )
      ).value,
      after,
    );
    if (
      after !== null &&
      value.next_cursor !== null &&
      visited.current.has(value.next_cursor)
    )
      throw new Error("File continuation repeated");
    if (version !== epoch.current) return;
    if (after === null) visited.current.clear();
    else visited.current.add(after);
    setPage(value);
  }
  function installAdmission(
    value: Admission,
    attempt: WorkspaceUploadAttempt,
    version: number,
    receiptKey?: string,
    observed = false,
  ) {
    if (version !== epoch.current) return;
    const phase = value.state === "staged" ? "admitted" : value.state;
    client.recordWorkspaceUpload(id, attempt.operation, {
      uploadId: value.upload_id,
      phase,
      receiptKey,
      ...(observed ? { observed: true as const } : {}),
    });
    setAdmission(value);
    setReview(null);
    setMedia(value.admitted_request.media_type as TextMedia);
    setPurpose(value.admitted_request.purpose);
    setPath(
      (current) =>
        current || value.admitted_request.display_name.normalize("NFC"),
    );
    setMessage(
      value.state === "ready"
        ? "File checks passed. Review a file revision to add it to this workspace."
        : value.state === "blocked"
          ? "This file was blocked. Only supported UTF-8 text and Markdown can be added."
          : value.state === "expired"
            ? "This unpublished upload expired. Its files were not added to the workspace."
            : value.state === "scanning"
              ? "File checks are still in progress. Check again when you are ready."
              : value.state === "uploaded"
                ? "File received. Check the uploaded file before reviewing a revision."
                : "Upload admitted. Its content has not been confirmed.",
    );
  }
  async function observe(attempt: WorkspaceUploadAttempt, version: number) {
    if (!attempt.uploadId) throw new Error("Upload identity is unconfirmed");
    // Unique observation key avoids joining an older in-flight cached observation.
    const result = await client.query(
      [
        "workspace-upload-observation",
        id,
        attempt.uploadId,
        crypto.randomUUID(),
      ],
      filePath(scope, "uploads", attempt.uploadId),
      active.current?.signal,
    );
    const value = validateAdmission(result.value, scope, attempt);
    if (version !== epoch.current) throw new Error("Workspace changed");
    installAdmission(value, attempt, version, undefined, true);
    return value;
  }
  async function work(
    action: (version: number, signal: AbortSignal) => Promise<void>,
  ) {
    if (working.current || unavailable) return;
    working.current = true;
    setBusy(true);
    setMessage("");
    const version = epoch.current,
      controller = new AbortController();
    active.current = controller;
    const timeout = setTimeout(() => controller.abort(), 10 * 60 * 1000);
    try {
      await action(version, controller.signal);
    } catch {
      if (version === epoch.current)
        setMessage(
          "The file operation could not be confirmed. Refresh its status before continuing; no content is sent again automatically.",
        );
    } finally {
      clearTimeout(timeout);
      if (version === epoch.current) {
        working.current = false;
        setBusy(false);
        active.current = null;
      }
    }
  }
  useEffect(() => {
    const version = ++epoch.current;
    const unregister = client.registerTeardown(teardown);
    const invalidate = () => {
      retryEpoch.current++;
      setAdmissionRetry((current) =>
        current ? { ...current, window: null } : null,
      );
      setPublicationRetry((current) =>
        current ? { ...current, window: null } : null,
      );
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    void work(async () => {
      await loadHead(version);
      await loadPage(null, version);
      const prior = client.workspaceUpload(id);
      if (prior?.uploadId) await observe(prior, version);
    });
    return () => {
      epoch.current++;
      active.current?.abort();
      active.current = null;
      selectedFile.current = null;
      working.current = false;
      for (const release of downloads.current) release();
      downloads.current.clear();
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, id, owner.tenant, owner.project, owner.principal]);

  async function sendContent(
    file: File,
    value: Admission,
    attempt: WorkspaceUploadAttempt,
    version: number,
    signal: AbortSignal,
  ) {
    const current = client.workspaceUpload(id);
    if (
      !canWrite ||
      client.workspaceLifecycle(id) !== null ||
      version !== epoch.current ||
      signal.aborted ||
      current?.operation !== attempt.operation ||
      current.phase !== "admitted" ||
      current.contentKey !== null ||
      Date.parse(value.expires_at) <= Date.now()
    )
      return;
    const key = crypto.randomUUID();
    client.recordWorkspaceUpload(id, attempt.operation, {
      uploadId: value.upload_id,
      phase: "content_unknown",
      contentKey: key,
    });
    const result = await client.uploadWorkspaceContent(
      filePath(scope, "uploads", value.upload_id, "content"),
      file,
      key,
      signal,
    );
    installAdmission(
      validateAdmission(result.value, scope, {
        ...attempt,
        uploadId: value.upload_id,
      }),
      attempt,
      version,
      undefined,
      true,
    );
  }
  async function submitAdmission(
    request: AdmissionRetry,
    version: number,
    signal: AbortSignal,
    file?: File,
    retry = false,
  ) {
    if (client.workspaceLifecycle(id)) return;
    const retries = retryEpoch.current;
    try {
      const result = await client.mutate(
        filePath(scope, "uploads"),
        request.body,
        request.attempt.operationKey,
        signal,
      );
      const value = validateAdmission(result.value, scope, request.attempt);
      if (version !== epoch.current) return;
      installAdmission(value, request.attempt, version);
      setAdmissionRetry(null);
      if (file && value.state === "staged")
        await sendContent(file, value, request.attempt, version, signal);
    } catch (error) {
      // A failed content send must retain content uncertainty, never replay admission or bytes.
      if (client.workspaceUpload(id)?.phase !== "admitting") throw error;
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [401, 403, 413, 415, 422].includes(error.status ?? 0));
      if (!retry && rejected)
        client.resolveWorkspaceUpload(
          id,
          request.attempt.operation,
          "rejected",
        );
      if (version !== epoch.current) return;
      if (!retry && rejected) {
        setAdmissionRetry(null);
        setMessage(
          "The upload was not admitted. Check its format and your current access.",
        );
        return;
      }
      const window =
        retries === retryEpoch.current &&
        error instanceof RequestError &&
        (error.status === null || error.status >= 500 || error.status < 400)
          ? error.retryWindow
          : null;
      setAdmissionRetry({ ...request, window });
      throw error;
    }
  }
  function uploadSelected() {
    const file = selectedFile.current;
    if (
      !file ||
      !canWrite ||
      publication ||
      (upload && upload.phase !== "admitted")
    )
      return;
    void work(async (version, signal) => {
      let body: WorkspaceFileContracts["UploadAdmissionCreate"];
      try {
        body = await readFileIntent(file, media, purpose, signal);
      } catch {
        if (version === epoch.current)
          setMessage(
            "The selected file could not be read as supported UTF-8 text. Choose a non-empty text or Markdown file of at most 100 MiB.",
          );
        return;
      }
      if (
        version !== epoch.current ||
        signal.aborted ||
        client.workspaceLifecycle(id)
      )
        return;
      clearFile();
      const existing = client.workspaceUpload(id);
      if (existing) {
        if (
          existing.phase !== "admitted" ||
          fileDigest(body) !== existing.intentDigest
        )
          throw new Error("Choose the exact admitted file");
        const value = await observe(existing, version);
        await sendContent(file, value, existing, version, signal);
      } else {
        const attempt = client.beginWorkspaceUpload(
          id,
          crypto.randomUUID(),
          fileDigest(body),
        );
        const pending = { body, attempt, window: null };
        setAdmissionRetry(pending);
        await submitAdmission(pending, version, signal, file);
      }
    });
  }
  function complete() {
    if (!canWrite || !upload?.uploadId || publication) return;
    void work(async (version, signal) => {
      const value = await observe(upload, version);
      if (
        signal.aborted ||
        client.workspaceLifecycle(id) !== null ||
        !["uploaded", "scanning"].includes(value.state) ||
        Date.parse(value.expires_at) <= Date.now()
      )
        return;
      const key = crypto.randomUUID();
      client.recordWorkspaceUpload(id, upload.operation, {
        uploadId: value.upload_id,
        phase: "completion_unknown",
        completionKey: key,
      });
      const result = await client.mutate(
        filePath(scope, "uploads", value.upload_id, "complete"),
        {
          sha256: value.admitted_request.sha256,
          bytes: value.admitted_request.bytes,
        },
        key,
        signal,
      );
      installAdmission(
        validateAdmission(result.value, scope, upload),
        upload,
        version,
        key,
      );
    });
  }
  function prepareRevision() {
    if (
      !canWrite ||
      !headLoaded ||
      !admission ||
      admission.state !== "ready" ||
      upload?.phase !== "ready" ||
      publication ||
      busy
    )
      return;
    try {
      setReview(revisionBody(revision, admission, path, new Set()));
      setMessage("");
    } catch {
      setMessage(
        "Choose a unique relative file path and refresh the upload before reviewing.",
      );
    }
  }
  async function save(
    request: PublicationRetry,
    version: number,
    signal: AbortSignal,
    retry: boolean,
  ) {
    if (client.workspaceLifecycle(id)) return;
    const retries = retryEpoch.current;
    try {
      const result = await client.mutate(
        filePath(scope, "revisions"),
        request.body,
        request.attempt.operationKey,
        signal,
      );
      const saved = validateRevision(result.value, scope);
      if (
        saved.parent_revision_id !== request.body.expected_head_revision_id ||
        saved.manifest_digest !== request.attempt.manifestDigest
      )
        throw new Error("Saved revision differs");
      if (version !== epoch.current) return;
      client.resolveWorkspacePublication(id, request.attempt.operation);
      if (upload?.phase === "ready")
        client.resolveWorkspaceUpload(id, upload.operation, "published");
      setPublicationRetry(null);
      setReview(null);
      setAdmission(null);
      // A correlated receipt confirms this save, but may predate another writer.
      setRevision(null);
      setHeadLoaded(false);
      setPage(null);
      setPath("");
      try {
        await loadHead(version);
        if (version !== epoch.current) return;
        await loadPage(null, version);
      } catch {
        if (version === epoch.current) {
          setPage(null);
          setMessage(
            "File revision saved. Refresh saved files to load the current revision and file list.",
          );
        }
        return;
      }
      if (version === epoch.current)
        setMessage(
          "File revision saved. No specification was accepted and no work was started.",
        );
    } catch (error) {
      if (version !== epoch.current) return;
      if (
        !retry &&
        (error instanceof ContractMismatchError ||
          (error instanceof RequestError &&
            [400, 401, 403, 409, 410, 413, 415, 422].includes(
              error.status ?? 0,
            )))
      ) {
        client.resolveWorkspacePublication(id, request.attempt.operation);
        setPublicationRetry(null);
        setReview(null);
        setHeadLoaded(false);
        setMessage(
          "The revision was not saved. Refresh the current files and review again; an uploaded file may still be available.",
        );
        return;
      }
      const window =
        retries === retryEpoch.current &&
        error instanceof RequestError &&
        (error.status === null || error.status >= 500 || error.status < 400)
          ? error.retryWindow
          : null;
      setPublicationRetry({ ...request, window });
      throw error;
    }
  }
  function publish() {
    if (
      !canWrite ||
      !review ||
      publication ||
      busy ||
      working.current ||
      unavailable
    )
      return;
    const attempt = client.beginWorkspacePublication(
      id,
      crypto.randomUUID(),
      review.expected_head_revision_id,
      fileDigest(review.manifest),
    );
    const request = { body: review, attempt, window: null };
    setPublicationRetry(request);
    void work((version, signal) => save(request, version, signal, false));
  }
  function download(entry: ManifestEntry, mediaType: TextMedia) {
    void work(async (version, signal) => {
      const result = await client.downloadWorkspaceFile(
        filePath(scope, "files", entry.file_id, "content"),
        { bytes: entry.bytes, sha256: entry.sha256 },
        signal,
      );
      if (version !== epoch.current || signal.aborted) return;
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
      link.download = safeDownloadName(entry.logical_path, mediaType);
      try {
        document.body.append(link);
        link.click();
        setMessage("Verified file prepared for download.");
      } finally {
        link.remove();
      }
    });
  }
  const maySelect =
    canWrite &&
    headLoaded &&
    page !== null &&
    !publication &&
    (!upload || upload.phase === "admitted") &&
    !unavailable;
  return (
    <section aria-label="Workspace files">
      <h4>Files</h4>
      <p>
        Add private UTF-8 text or Markdown, then review and save a file
        revision. Uploading does not accept a specification or start work.
      </p>
      {message && <p role="status">{message}</p>}
      {unavailable ? (
        <p role="alert">
          Current file access changed. Refresh workspace access before
          continuing.
        </p>
      ) : (
        <>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void work(async (version) => {
                await loadHead(version);
                await loadPage(null, version);
              })
            }
          >
            Refresh saved files
          </button>
          {headLoaded && (
            <p>
              {revision
                ? `Current file revision: ${revision.revision_id}`
                : "No saved file revision."}
            </p>
          )}
          {page?.items.length === 0 && <p>No saved files.</p>}
          <ul>
            {page?.items.map((item) => {
              const entry = revision?.manifest.entries.find(
                (value) =>
                  value.file_id === item.file_id &&
                  value.artifact_id === item.artifact_id &&
                  value.sha256 === item.sha256 &&
                  value.bytes === item.bytes &&
                  value.logical_path === item.logical_path,
              );
              return (
                <li key={item.logical_path}>
                  {item.logical_path} · {item.bytes} bytes{" "}
                  <button
                    type="button"
                    disabled={busy || !entry}
                    onClick={() =>
                      entry && download(entry, item.media_type as TextMedia)
                    }
                  >
                    Download {item.logical_path}
                  </button>
                  {!entry && (
                    <span>
                      {" "}
                      Refresh the current revision before downloading.
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
          {page?.next_cursor && (
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void work((version) => loadPage(page.next_cursor, version))
              }
            >
              Next files
            </button>
          )}
          {canWrite && (
            <>
              <label>
                Text file
                <input
                  ref={input}
                  type="file"
                  accept=".txt,.md,text/plain,text/markdown"
                  disabled={busy || !maySelect}
                  onChange={(event) => {
                    const file = event.target.files?.[0] ?? null;
                    selectedFile.current = file;
                    setSelected(Boolean(file));
                    setReview(null);
                    if (file) {
                      setPath(file.name.normalize("NFC"));
                      if (!upload)
                        setMedia(
                          file.name.toLowerCase().endsWith(".md")
                            ? "text/markdown"
                            : "text/plain",
                        );
                    }
                  }}
                />
              </label>
              <label>
                File format
                <select
                  value={media}
                  disabled={busy || !maySelect || Boolean(upload)}
                  onChange={(event) =>
                    setMedia(event.target.value as TextMedia)
                  }
                >
                  <option value="text/plain">Plain text</option>
                  <option value="text/markdown">Markdown</option>
                </select>
              </label>
              <label>
                File purpose
                <select
                  value={purpose}
                  disabled={busy || !maySelect || Boolean(upload)}
                  onChange={(event) =>
                    setPurpose(event.target.value as typeof purpose)
                  }
                >
                  <option value="task_input">Task input</option>
                  <option value="specification">Specification document</option>
                </select>
              </label>
              <button
                type="button"
                disabled={busy || !selected || !maySelect}
                onClick={uploadSelected}
              >
                {upload ? "Send selected file" : "Upload selected file"}
              </button>
            </>
          )}
          {upload && (
            <>
              <p>
                {admission
                  ? `Upload status: ${admission.state}`
                  : "An upload is unconfirmed. A new upload remains paused."}
              </p>
              {upload.uploadId && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void work((version) =>
                      observe(upload, version).then(() => undefined),
                    )
                  }
                >
                  Refresh upload status
                </button>
              )}
              {canWrite &&
                upload.uploadId &&
                !["ready", "blocked", "expired"].includes(upload.phase) && (
                  <button
                    type="button"
                    disabled={busy || Boolean(publication)}
                    onClick={complete}
                  >
                    Check uploaded file
                  </button>
                )}
              {canWrite && ["blocked", "expired"].includes(upload.phase) && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    client.resolveWorkspaceUpload(
                      id,
                      upload.operation,
                      "terminal",
                    );
                    setAdmission(null);
                    setAdmissionRetry(null);
                    setPath("");
                  }}
                >
                  Dismiss ended upload
                </button>
              )}
            </>
          )}
          {admissionRetry && upload?.phase === "admitting" && canWrite && (
            <button
              type="button"
              disabled={busy || !isRetryWindowOpen(admissionRetry.window)}
              onClick={() => {
                if (isRetryWindowOpen(admissionRetry.window))
                  void work((version, signal) =>
                    submitAdmission(
                      admissionRetry,
                      version,
                      signal,
                      undefined,
                      true,
                    ),
                  );
              }}
            >
              Retry same admission
            </button>
          )}
          {canWrite && admission?.state === "ready" && (
            <>
              <label>
                File path
                <input
                  value={path}
                  disabled={busy || Boolean(publication)}
                  onChange={(event) => {
                    setPath(event.target.value);
                    setReview(null);
                  }}
                />
              </label>
              <button
                type="button"
                disabled={busy || !headLoaded || Boolean(publication)}
                onClick={prepareRevision}
              >
                Review file revision
              </button>
            </>
          )}
          {review && (
            <section aria-label="Review file revision">
              <p>
                Keep {revision?.manifest.entries.length ?? 0} saved files and
                add {path}. This revision contains{" "}
                {review.manifest.entries.length} files.
              </p>
              <button
                type="button"
                disabled={busy || Boolean(publication)}
                onClick={publish}
              >
                Save file revision
              </button>
            </section>
          )}
          {publication && (
            <p role="status">
              A file revision save is unconfirmed. Another save remains paused
              until its exact result is confirmed.
            </p>
          )}
          {publicationRetry && canWrite && (
            <button
              type="button"
              disabled={busy || !isRetryWindowOpen(publicationRetry.window)}
              onClick={() => {
                if (isRetryWindowOpen(publicationRetry.window))
                  void work((version, signal) =>
                    save(publicationRetry, version, signal, true),
                  );
              }}
            >
              Retry same file revision
            </button>
          )}
          {busy && (
            <button type="button" onClick={() => active.current?.abort()}>
              Stop waiting
            </button>
          )}
        </>
      )}
      {(canReadSpecifications ||
        canCreateSpecifications ||
        canAcceptSpecifications) && (
        <WorkspaceSpecifications
          client={client}
          scope={scope}
          source={headLoaded && !unavailable ? revision : null}
          canRead={canReadSpecifications}
          canCreate={canCreateSpecifications}
          canAccept={canAcceptSpecifications}
          refreshMetadata={refreshSpecificationMetadata}
        />
      )}
    </section>
  );
}
