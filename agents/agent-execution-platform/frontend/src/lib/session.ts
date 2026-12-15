import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { QueryClient } from "@tanstack/react-query";
import { validateSession } from "./contracts";
import { workPage, workPath, type WorkSelection } from "./run-work";
import type { SessionView } from "./contracts";
import {
  createOutcomeRegistry,
  opaqueIdentity,
  opaqueKey,
} from "./session-outcomes";
import type { TenantRoleAttempt } from "./session-outcomes";
import {
  createExtensionUploadOwner,
  extensionUploadPath,
  MAX_EXTENSION_BYTES,
} from "./extension-upload";
import {
  extensionScope,
  extensionScopeKey,
  type ExtensionScope,
  type ExtensionPermission,
} from "./extension-scope";
export type {
  FederationUpload,
  ModelCredentialTarget,
  ModelCredentialAttempt,
  ModelCatalogAttempt,
  WorkspaceUploadAttempt,
  WorkspacePublication,
  ProjectLifecycleAttempt,
  TenantRoleAttempt,
  ExtensionAttempt,
} from "./session-outcomes";

export class ContractMismatchError extends Error {
  constructor() {
    super(
      "The service contract changed. Reload current access before acting again.",
    );
    this.name = "ContractMismatchError";
  }
}

export type RetryWindow = {
  monotonicStart: number;
  wallStart: number;
  duration: number;
};

export function isRetryWindowOpen(window: RetryWindow | null): boolean {
  if (!window) return false;
  const monotonicElapsed = performance.now() - window.monotonicStart;
  const wallElapsed = Date.now() - window.wallStart;
  return (
    [monotonicElapsed, wallElapsed, window.duration].every(Number.isFinite) &&
    monotonicElapsed >= 0 &&
    wallElapsed >= 0 &&
    Math.max(monotonicElapsed, wallElapsed) < window.duration
  );
}

export function boundedRetryWindow(
  original: RetryWindow | null,
  advertised: RetryWindow | null,
) {
  if (!original || !advertised) return advertised;
  // Respect both elapsed clocks without resetting the original start times.
  const elapsed = Math.min(
    advertised.monotonicStart - original.monotonicStart,
    advertised.wallStart - original.wallStart,
  );
  if (elapsed < 0 || !isRetryWindowOpen(original)) return null;
  return {
    ...original,
    duration: Math.min(original.duration, elapsed + advertised.duration),
  };
}

export type CreationKind =
  | "tenant-model"
  | "tenant-access"
  | "federation-test"
  | "federation-write"
  | "project-model"
  | "workspace"
  | "workspace-specification"
  | "agent"
  | "agent-validation"
  | "model-configuration"
  | "native-profile"
  | "integration-identity"
  | "connection-reservation"
  | "project-access"
  | "case"
  | "case-message";

export type ResponseActionMetadata = { location: string | null };

export class RequestError extends Error {
  constructor(
    readonly status: number | null,
    readonly retryWindow: RetryWindow | null,
    readonly actions: ResponseActionMetadata = { location: null },
  ) {
    super("Request denied or unavailable");
    this.name = "RequestError";
  }
}

export type ResponseResult<T> = {
  status: number;
  value: T;
  retryWindow: RetryWindow | null;
  actions: ResponseActionMetadata;
};

export const MAX_WORKSPACE_FILE_BYTES = 100 * 1024 * 1024;
export const MAX_WORKSPACE_MANIFEST_BYTES = 4 * 1024 * 1024;
export type DownloadExpectation = { bytes: number; sha256: string };
type ResponseBody =
  "json" | "none" | { kind: "download"; expected: DownloadExpectation };

function advertisedRetryWindow(
  response: Response,
  started: Omit<RetryWindow, "duration">,
): RetryWindow | null {
  if (
    !Number.isFinite(started.monotonicStart) ||
    !Number.isFinite(started.wallStart)
  )
    return null;
  const value = response.headers.get("Idempotency-Key-Expires-At");
  if (
    !value ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(
      value,
    )
  )
    return null;
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed)) return null;
  // UTC round-trip rejects normalized invalid dates such as February 30.
  if (new Date(parsed).toISOString().slice(0, 19) !== value.slice(0, 19))
    return null;
  const serverDate = response.headers.get("Date");
  if (!serverDate) return null;
  const serverTime = Date.parse(serverDate);
  if (
    !Number.isFinite(serverTime) ||
    new Date(serverTime).toUTCString() !== serverDate
  )
    return null;
  // Both elapsed clocks start before transit; static browser clock lag cancels.
  // Wall elapsed time also counts sleep when a browser pauses its monotonic clock.
  // Subtract HTTP Date's one-second precision rather than extending its window.
  return { ...started, duration: parsed - serverTime - 1000 };
}

function stale(): Error {
  return new Error("Session scope changed");
}
function endpoint(path: string): string {
  if (
    !path.startsWith("/") ||
    path.startsWith("//") ||
    path.includes("\\") ||
    !/^\/(?:v1|auth)\//.test(path)
  )
    throw new Error("A same-origin API path is required");
  return path;
}
function identityDigest(identity: SessionView["contract_identity"]): string {
  const ordered = Object.fromEntries(
    Object.entries(identity).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
  );
  return bytesToHex(sha256(new TextEncoder().encode(JSON.stringify(ordered))));
}
function abortable<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const abort = () => reject(stale());
    if (signal.aborted) {
      reject(stale());
      return;
    }
    signal.addEventListener("abort", abort, { once: true });
    promise
      .then(resolve, reject)
      .finally(() => signal.removeEventListener("abort", abort));
  });
}
async function consume(
  response: Response,
  signal: AbortSignal,
  limit = 1024 * 1024,
): Promise<unknown> {
  if (!response.body) throw new Error("Missing JSON response");
  const reader = response.body.getReader();
  const cancel = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal.addEventListener("abort", cancel, { once: true });
  let bytes = 0;
  const chunks: Uint8Array[] = [];
  try {
    if (signal.aborted) throw stale();
    for (;;) {
      const next = await abortable(reader.read(), signal);
      if (next.done) break;
      bytes += next.value.byteLength;
      if (bytes > limit) throw new Error("Response exceeds limit");
      chunks.push(next.value);
    }
    if (signal.aborted) throw stale();
    const buffer = new Uint8Array(bytes);
    let offset = 0;
    for (const chunk of chunks) {
      buffer.set(chunk, offset);
      offset += chunk.length;
    }
    return JSON.parse(
      new TextDecoder("utf-8", { fatal: true }).decode(buffer),
    ) as unknown;
  } finally {
    signal.removeEventListener("abort", cancel);
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

async function consumeDownload(
  response: Response,
  signal: AbortSignal,
  expected: DownloadExpectation,
): Promise<Blob> {
  if (
    !response.body ||
    response.headers
      .get("content-type")
      ?.split(";", 1)[0]
      .trim()
      .toLowerCase() !== "application/octet-stream" ||
    !/^attachment(?:;|$)/i.test(
      response.headers.get("content-disposition") ?? "",
    ) ||
    response.headers.get("x-content-type-options")?.toLowerCase() !== "nosniff"
  )
    throw new Error("Invalid file response");
  const advertised = response.headers.get("content-length");
  if (advertised !== null && advertised !== String(expected.bytes))
    throw new Error("File length differs");
  const reader = response.body.getReader(),
    hash = sha256.create();
  const chunks: Uint8Array<ArrayBuffer>[] = [];
  let count = 0;
  const cancel = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    if (signal.aborted) throw stale();
    for (;;) {
      const next = await abortable(reader.read(), signal);
      if (next.done) break;
      count += next.value.byteLength;
      if (count > expected.bytes)
        throw new Error("File exceeds expected length");
      hash.update(next.value);
      chunks.push(new Uint8Array(next.value));
    }
    if (signal.aborted) throw stale();
    if (
      count !== expected.bytes ||
      bytesToHex(hash.digest()) !== expected.sha256
    )
      throw new Error("File content differs");
    return new Blob(chunks, { type: "application/octet-stream" });
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
    reader.releaseLock();
    hash.destroy();
    chunks.length = 0;
  }
}

export function createSessionClient(
  queries: QueryClient,
  fetcher: typeof fetch = globalThis.fetch.bind(globalThis),
) {
  let current: SessionView | null = null;
  let epoch = 0;
  const controllers = new Set<AbortController>();
  const invalidations = new Set<(reason: "invalidate" | "contract") => void>();
  const teardowns = new Set<(reason?: 401 | 403) => void>();
  // Outcome metadata only: draft contents and retry payloads stay in the editor.
  // Access refresh/teardown must not turn an unknown create into a fresh create.
  const creates = new Map<string, symbol>();
  const createListeners = new Set<() => void>();
  const outcomes = createOutcomeRegistry(() => current);
  const extensionUploads = createExtensionUploadOwner(
    () => current,
    async (originalScope, path, file, retryKey, signal) => {
      const scope = extensionScope(current, originalScope, "install");
      if (
        !scope ||
        extensionScopeKey(scope) !== extensionScopeKey(originalScope) ||
        path !== extensionUploadPath(scope) ||
        !opaqueKey(retryKey) ||
        !(file instanceof File) ||
        !Number.isSafeInteger(file.size) ||
        file.size < 1 ||
        file.size > MAX_EXTENSION_BYTES
      )
        throw new Error("Current scoped ZIP upload required");
      const session = current!;
      return request(
        path,
        {
          method: "POST",
          redirect: "error",
          cache: "no-store",
          signal,
          headers: {
            "Content-Type": "application/zip",
            "X-CSRF-Token": session.csrf_token,
            "X-AEP-Contract-Identity": identityDigest(
              session.contract_identity,
            ),
            "Idempotency-Key": retryKey,
          },
          body: file,
        },
        epoch,
      );
    },
  );
  function creationScope(kind: CreationKind): string | null {
    const project = current?.project_permissions?.application_project_id;
    if (
      !current?.principal_id ||
      !current.tenant_id ||
      (kind !== "tenant-model" &&
        kind !== "tenant-access" &&
        kind !== "federation-test" &&
        kind !== "federation-write" &&
        !project)
    )
      return null;
    return JSON.stringify([
      current.principal_id,
      current.tenant_id,
      kind,
      kind === "tenant-model" ||
      kind === "tenant-access" ||
      kind === "federation-test" ||
      kind === "federation-write"
        ? null
        : project,
    ]);
  }
  function notifyCreates(): void {
    for (const listener of createListeners) listener();
  }

  function clear(
    reason?: 401 | 403,
    notification?: "invalidate" | "contract",
  ): void {
    epoch += 1;
    current = null;
    extensionUploads.invalidate();
    outcomes.notify();
    for (const controller of controllers) controller.abort();
    controllers.clear();
    for (const teardown of teardowns) teardown(reason);
    teardowns.clear();
    void queries.cancelQueries();
    queries.clear();
    if (notification)
      for (const listener of invalidations) listener(notification);
  }

  async function request(
    path: string,
    init: RequestInit,
    admittedEpoch: number,
    body: ResponseBody = "json",
  ): Promise<ResponseResult<unknown>> {
    const controller = new AbortController();
    controllers.add(controller);
    const ownerSignal = init.signal;
    const cancel = () => controller.abort();
    ownerSignal?.addEventListener("abort", cancel, { once: true });
    if (ownerSignal?.aborted) cancel();
    const deadline =
      /\/workspaces\/[^/]+\/(?:uploads|files|revisions)(?:\/|$)/.test(path) ||
      /\/(?:tools|foundation)\/uploads$/.test(path)
        ? setTimeout(cancel, 10 * 60 * 1000)
        : null;
    const started = {
      monotonicStart: performance.now(),
      wallStart: Date.now(),
    };
    let response: Response | undefined;
    let retryWindow: RetryWindow | null = null;
    let actions: ResponseActionMetadata = { location: null };
    try {
      if (epoch !== admittedEpoch || controller.signal.aborted) throw stale();
      // Even a custom transport ignoring AbortSignal cannot install a late body.
      const pending = fetcher(endpoint(path), {
        ...init,
        credentials: "same-origin",
        signal: controller.signal,
      });
      void pending.then(
        (late) => {
          if (controller.signal.aborted)
            void late.body?.cancel().catch(() => undefined);
        },
        () => undefined,
      );
      response = await abortable(pending, controller.signal);
      if (epoch !== admittedEpoch || controller.signal.aborted) throw stale();
      retryWindow = advertisedRetryWindow(response, started);
      const location = response.headers.get("Location");
      actions = {
        location: location && location.length <= 8192 ? location : null,
      };
      if (!response.ok) {
        if (
          response.status === 409 &&
          response.headers
            .get("content-type")
            ?.toLowerCase()
            .split(";", 1)[0]
            ?.trim() === "application/problem+json"
        ) {
          const value = await consume(response, controller.signal);
          if (epoch !== admittedEpoch || controller.signal.aborted)
            throw stale();
          if (
            typeof value === "object" &&
            value !== null &&
            "status" in value &&
            value.status === 409 &&
            "code" in value &&
            value.code === "contract_mismatch"
          ) {
            clear(undefined, "contract");
            throw new ContractMismatchError();
          }
        }
        if (response.status === 401 || response.status === 403)
          clear(response.status, "invalidate");
        throw new Error("Request denied or unavailable");
      }
      if (body === "none")
        return {
          status: response.status,
          value: undefined,
          retryWindow,
          actions,
        };
      if (typeof body === "object") {
        const value = await consumeDownload(
          response,
          controller.signal,
          body.expected,
        );
        if (epoch !== admittedEpoch || controller.signal.aborted) throw stale();
        return { status: response.status, value, retryWindow, actions };
      }
      if (
        !response.headers
          .get("content-type")
          ?.toLowerCase()
          .startsWith("application/json")
      )
        throw new Error("Unexpected response type");
      // The complete immutable manifest may use 4 MiB, plus its bounded DTO envelope.
      // All unrelated JSON responses retain the original 1 MiB ceiling.
      const limit =
        /^\/v1\/tenants\/[^/]+\/projects\/[^/]+\/workspaces\/[^/]+\/revisions(?:\/[^/?#]+)?$/.test(
          path,
        )
          ? MAX_WORKSPACE_MANIFEST_BYTES + 64 * 1024
          : 1024 * 1024;
      const value = await consume(response, controller.signal, limit);
      if (epoch !== admittedEpoch || controller.signal.aborted) throw stale();
      return { status: response.status, value, retryWindow, actions };
    } catch (error) {
      if (error instanceof ContractMismatchError) throw error;
      throw new RequestError(
        response?.status ?? null,
        epoch === admittedEpoch ? retryWindow : null,
        epoch === admittedEpoch ? actions : { location: null },
      );
    } finally {
      if (deadline !== null) clearTimeout(deadline);
      ownerSignal?.removeEventListener("abort", cancel);
      controllers.delete(controller);
      if (response?.body && !response.body.locked) {
        const canceled = response.body.cancel().catch(() => undefined);
        if (typeof body !== "object") await canceled;
      }
    }
  }

  function workspaceBinaryPath(path: string, upload: boolean): string {
    const project = current?.project_permissions;
    if (
      !current ||
      current.access_state !== "active" ||
      !current.tenant_id ||
      !project ||
      !project.permissions.includes("project.workspaces.read") ||
      (upload && !project.permissions.includes("project.workspaces.write"))
    )
      throw new Error("Current file permission required");
    const prefix = `/v1/tenants/${encodeURIComponent(current.tenant_id)}/projects/${encodeURIComponent(project.application_project_id)}/workspaces/`;
    if (!path.startsWith(prefix)) throw new Error("Foreign file scope");
    const parts = path.slice(prefix.length).split("/");
    if (
      parts.length !== 4 ||
      parts[1] !== (upload ? "uploads" : "files") ||
      parts[3] !== "content" ||
      ![parts[0], parts[2]].every((value) => {
        try {
          const decoded = decodeURIComponent(value);
          return (
            opaqueIdentity(decoded) && encodeURIComponent(decoded) === value
          );
        } catch {
          return false;
        }
      })
    )
      throw new Error("Invalid file path");
    return path;
  }

  return {
    extensionUpload: {
      snapshot: extensionUploads.snapshot,
      subscribe: extensionUploads.subscribe,
      select: extensionUploads.select,
      submit: extensionUploads.submit,
    },
    // Invalidation keeps unresolved operation metadata; only logout/disposal
    // erase it. This performs no request and grants no new session authority.
    clearAccess(): void {
      clear();
    },
    async bootstrap(project?: string | null): Promise<SessionView> {
      clear();
      const admitted = epoch;
      const path =
        "/v1/session" +
        (project
          ? "?application_project_id=" + encodeURIComponent(project)
          : "");
      const value = validateSession((await request(path, {}, admitted)).value);
      if (epoch !== admitted) throw stale();
      if (
        (value.project_permissions?.application_project_id ?? null) !==
        (project || null)
      )
        throw new Error("Wrong project bootstrap");
      current = value;
      notifyCreates();
      outcomes.notify();
      return value;
    },
    hasUnconfirmedCreate(kind: CreationKind): boolean {
      const scope = creationScope(kind);
      return (
        scope !== null &&
        (creates.has(scope) ||
          (kind === "tenant-access" && outcomes.tenantRole() !== null))
      );
    },
    beginCreate(kind: CreationKind): () => void {
      const scope = creationScope(kind);
      if (
        scope === null ||
        creates.has(scope) ||
        (kind === "workspace-specification" &&
          outcomes.hasWorkspaceLifecycle()) ||
        (kind === "tenant-access" && outcomes.tenantRole() !== null)
      )
        throw new Error("Create outcome must be resolved first");
      const operation = Symbol();
      creates.set(scope, operation);
      notifyCreates();
      return () => {
        if (creates.get(scope) !== operation) return;
        creates.delete(scope);
        notifyCreates();
      };
    },
    subscribeCreates(listener: () => void): () => void {
      createListeners.add(listener);
      return () => {
        createListeners.delete(listener);
      };
    },
    ...(() => {
      const { notify: _notify, clear: _clear, ...api } = outcomes;
      return api;
    })(),
    beginWorkspaceLifecycle(workspace: string, operationKey: string) {
      const scope = creationScope("workspace-specification");
      if (scope !== null && creates.has(scope))
        throw new Error("Resolve the specification operation first");
      return outcomes.beginWorkspaceLifecycle(workspace, operationKey);
    },
    beginTenantRole(input: Omit<TenantRoleAttempt, "operation">) {
      const scope = creationScope("tenant-access");
      if (scope === null || creates.has(scope))
        throw new Error("Resolve the previous tenant access command first");
      const attempt = outcomes.beginTenantRole(input);
      notifyCreates();
      return attempt;
    },
    resolveTenantRole(operation: symbol) {
      outcomes.resolveTenantRole(operation);
      notifyCreates();
    },
    extensionAccessEpoch: () => epoch,
    hasExtensionAccess(
      expected: SessionView,
      scope: ExtensionScope,
      permission?: ExtensionPermission,
    ): boolean {
      const observed = extensionScope(current, scope, permission);
      const original = extensionScope(expected, scope, permission);
      return (
        !!observed &&
        !!original &&
        extensionScopeKey(observed) === extensionScopeKey(scope) &&
        extensionScopeKey(original) === extensionScopeKey(scope) &&
        current!.authorization_revision === expected.authorization_revision &&
        (scope.kind === "tenant" ||
          current!.project_permissions!.authorization_revision ===
            expected.project_permissions!.authorization_revision)
      );
    },
    // Do not retain Run objectives, opaque cursors or task metadata in the
    // shared query cache after navigating away from a page.
    async readRunWork(
      expected: SessionView,
      selection: WorkSelection,
      cursor: string | null,
      signal: AbortSignal,
    ) {
      if (current !== expected) throw stale();
      const result = await request(
        workPath(expected, selection, cursor),
        { cache: "no-store", redirect: "error", signal },
        epoch,
      );
      if (current !== expected || signal.aborted || result.status !== 200)
        throw stale();
      return workPage(expected, selection, cursor, result.value);
    },
    async query<T = unknown>(
      key: readonly unknown[],
      path: string,
      signal?: AbortSignal,
    ): Promise<ResponseResult<T>> {
      if (!current) throw new Error("Session required");
      const admitted = epoch;
      const identity = [
        current.principal_id,
        current.tenant_id,
        current.project_permissions?.application_project_id ?? null,
        current.authorization_revision,
        current.project_permissions?.authorization_revision ?? null,
      ];
      const result = await queries.fetchQuery({
        queryKey: ["aep", ...identity, ...key],
        queryFn: () => request(path, { cache: "no-store", signal }, admitted),
        staleTime: 0,
        retry: false,
      });
      if (epoch !== admitted) throw stale();
      return result as ResponseResult<T>;
    },
    async mutate<T = unknown>(
      path: string,
      value: unknown,
      retryKey: string,
      signal?: AbortSignal,
      method: "POST" | "PUT" = "POST",
    ): Promise<ResponseResult<T>> {
      if (!current) throw new Error("Session required");
      if (!/^[A-Za-z0-9_.~-]{16,128}$/.test(retryKey))
        throw new Error("Invalid retry identity");
      const admitted = epoch;
      return (await request(
        path,
        {
          method,
          redirect: "error",
          signal,
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": current.csrf_token,
            "X-AEP-Contract-Identity": identityDigest(
              current.contract_identity,
            ),
            "Idempotency-Key": retryKey,
          },
          body: JSON.stringify(value),
        },
        admitted,
      )) as ResponseResult<T>;
    },
    async uploadWorkspaceContent<T = unknown>(
      path: string,
      file: Blob,
      retryKey: string,
      signal: AbortSignal,
    ): Promise<ResponseResult<T>> {
      workspaceBinaryPath(path, true);
      if (
        !opaqueKey(retryKey) ||
        !Number.isSafeInteger(file.size) ||
        file.size < 1 ||
        file.size > MAX_WORKSPACE_FILE_BYTES
      )
        throw new Error("Invalid file submission");
      const session = current!;
      return (await request(
        path,
        {
          method: "PUT",
          redirect: "error",
          cache: "no-store",
          signal,
          headers: {
            "Content-Type": "application/octet-stream",
            "X-CSRF-Token": session.csrf_token,
            "X-AEP-Contract-Identity": identityDigest(
              session.contract_identity,
            ),
            "Idempotency-Key": retryKey,
          },
          body: file,
        },
        epoch,
      )) as ResponseResult<T>;
    },
    async downloadWorkspaceFile(
      path: string,
      expected: DownloadExpectation,
      signal: AbortSignal,
    ): Promise<ResponseResult<Blob>> {
      workspaceBinaryPath(path, false);
      if (
        !Number.isSafeInteger(expected.bytes) ||
        expected.bytes < 1 ||
        expected.bytes > MAX_WORKSPACE_FILE_BYTES ||
        expected.sha256.length !== 64 ||
        /[^a-f0-9]/.test(expected.sha256)
      )
        throw new Error("Invalid file identity");
      return (await request(
        path,
        { cache: "no-store", redirect: "error", signal },
        epoch,
        { kind: "download", expected: { ...expected } },
      )) as ResponseResult<Blob>;
    },
    async logout(): Promise<void> {
      const session = current;
      clear();
      creates.clear();
      notifyCreates();
      outcomes.clear();
      extensionUploads.dispose();
      if (!session) return;
      await request(
        "/auth/logout",
        {
          method: "POST",
          headers: {
            "X-CSRF-Token": session.csrf_token,
            "X-AEP-Contract-Identity": identityDigest(
              session.contract_identity,
            ),
          },
        },
        epoch,
        "none",
      );
    },
    subscribeInvalidation(
      listener: (reason: "invalidate" | "contract") => void,
    ): () => void {
      invalidations.add(listener);
      return () => {
        invalidations.delete(listener);
      };
    },
    registerTeardown(teardown: (reason?: 401 | 403) => void): () => void {
      teardowns.add(teardown);
      return () => {
        teardowns.delete(teardown);
      };
    },
    dispose(): void {
      clear();
      creates.clear();
      notifyCreates();
      outcomes.clear();
      extensionUploads.dispose();
    },
  };
}
