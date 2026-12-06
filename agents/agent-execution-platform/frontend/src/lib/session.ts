import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { QueryClient } from "@tanstack/react-query";
import { validateSession } from "./contracts";
import type { SessionView } from "./contracts";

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

export class RequestError extends Error {
  constructor(
    readonly status: number | null,
    readonly retryWindow: RetryWindow | null,
  ) {
    super("Request denied or unavailable");
    this.name = "RequestError";
  }
}

export type MutationResult<T> = {
  value: T;
  retryWindow: RetryWindow | null;
};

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
      if (bytes > 1024 * 1024) throw new Error("Response exceeds limit");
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

export function createSessionClient(
  queries: QueryClient,
  fetcher: typeof fetch = globalThis.fetch.bind(globalThis),
) {
  let current: SessionView | null = null;
  let epoch = 0;
  const controllers = new Set<AbortController>();
  const teardowns = new Set<() => void>();
  const invalidations = new Set<(reason: "contract" | "invalidate") => void>();
  // Outcome metadata only: draft contents and retry payloads stay in the editor.
  // Access refresh/teardown must not turn an unknown create into a fresh create.
  const draftCreates = new Map<string, symbol>();
  const draftCreateListeners = new Set<() => void>();
  function draftCreateScope(
    kind: "agent" | "model",
    owner: "tenant" | "project",
  ): string | null {
    const project = current?.project_permissions?.application_project_id;
    if (
      !current?.principal_id ||
      !current.tenant_id ||
      (owner === "project" && !project)
    )
      return null;
    return JSON.stringify([
      current.principal_id,
      current.tenant_id,
      kind,
      owner,
      owner === "project" ? project : null,
    ]);
  }
  function notifyDraftCreates(): void {
    for (const listener of draftCreateListeners) listener();
  }

  function clear(
    reason: "refresh" | "contract" | "invalidate" = "invalidate",
  ): void {
    epoch += 1;
    current = null;
    for (const controller of controllers) controller.abort();
    controllers.clear();
    for (const teardown of teardowns) teardown();
    teardowns.clear();
    void queries.cancelQueries();
    queries.clear();
    if (reason !== "refresh")
      for (const invalidate of invalidations) invalidate(reason);
  }

  async function request(
    path: string,
    init: RequestInit,
    admittedEpoch: number,
    readBody = true,
  ): Promise<MutationResult<unknown>> {
    const controller = new AbortController();
    controllers.add(controller);
    const started = {
      monotonicStart: performance.now(),
      wallStart: Date.now(),
    };
    let response: Response | undefined;
    let retryWindow: RetryWindow | null = null;
    try {
      if (epoch !== admittedEpoch) throw stale();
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
            clear("contract");
            throw new ContractMismatchError();
          }
        }
        if (response.status === 401 || response.status === 403) clear();
        throw new Error("Request denied or unavailable");
      }
      if (!readBody) return { value: undefined, retryWindow };
      if (
        !response.headers
          .get("content-type")
          ?.toLowerCase()
          .startsWith("application/json")
      )
        throw new Error("Unexpected response type");
      const value = await consume(response, controller.signal);
      if (epoch !== admittedEpoch || controller.signal.aborted) throw stale();
      return { value, retryWindow };
    } catch (error) {
      if (error instanceof ContractMismatchError) throw error;
      throw new RequestError(
        response?.status ?? null,
        epoch === admittedEpoch ? retryWindow : null,
      );
    } finally {
      controllers.delete(controller);
      if (response?.body && !response.body.locked)
        await response.body.cancel().catch(() => undefined);
    }
  }

  return {
    async bootstrap(project?: string | null): Promise<SessionView> {
      clear("refresh");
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
      notifyDraftCreates();
      return value;
    },
    hasUnconfirmedCreate(
      kind: "agent" | "model",
      owner: "tenant" | "project",
    ): boolean {
      const scope = draftCreateScope(kind, owner);
      return scope !== null && draftCreates.has(scope);
    },
    beginCreate(
      kind: "agent" | "model",
      owner: "tenant" | "project",
    ): () => void {
      const scope = draftCreateScope(kind, owner);
      if (scope === null || draftCreates.has(scope))
        throw new Error("Create outcome must be resolved first");
      const operation = Symbol();
      draftCreates.set(scope, operation);
      notifyDraftCreates();
      return () => {
        if (draftCreates.get(scope) !== operation) return;
        draftCreates.delete(scope);
        notifyDraftCreates();
      };
    },
    subscribeCreates(listener: () => void): () => void {
      draftCreateListeners.add(listener);
      return () => {
        draftCreateListeners.delete(listener);
      };
    },
    async query<T = unknown>(
      key: readonly unknown[],
      path: string,
    ): Promise<T> {
      if (!current) throw new Error("Session required");
      const admitted = epoch;
      const identity = [
        current.principal_id,
        current.tenant_id,
        current.project_permissions?.application_project_id ?? null,
        current.authorization_revision,
        current.project_permissions?.authorization_revision ?? null,
      ];
      return queries.fetchQuery({
        queryKey: ["aep", ...identity, ...key],
        queryFn: async () => (await request(path, {}, admitted)).value as T,
        retry: false,
      });
    },
    async mutate<T = unknown>(
      path: string,
      value: unknown,
      retryKey: string,
    ): Promise<MutationResult<T>> {
      if (!current) throw new Error("Session required");
      if (!/^[A-Za-z0-9_.~-]{16,128}$/.test(retryKey))
        throw new Error("Invalid retry identity");
      const admitted = epoch;
      return (await request(
        path,
        {
          method: "POST",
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
      )) as MutationResult<T>;
    },
    async logout(): Promise<void> {
      const session = current;
      clear();
      draftCreates.clear();
      notifyDraftCreates();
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
        false,
      );
    },
    registerTeardown(teardown: () => void): () => void {
      teardowns.add(teardown);
      return () => {
        teardowns.delete(teardown);
      };
    },
    subscribeInvalidation(
      invalidate: (reason: "contract" | "invalidate") => void,
    ): () => void {
      invalidations.add(invalidate);
      return () => {
        invalidations.delete(invalidate);
      };
    },
    dispose(): void {
      clear();
      invalidations.clear();
      draftCreates.clear();
      notifyDraftCreates();
    },
  };
}
