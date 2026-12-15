import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link } from "react-router";
import type { SessionView } from "./lib/contracts";
import {
  boundedRetryWindow,
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import {
  agentEditorPath,
  agentPath,
  matchesSetup,
  setupRecord,
  setupWrite,
  toolSetupScope,
} from "./lib/agent-tool-setup";
import type {
  SavedAgent,
  ToolSetup,
  ToolSetupWrite,
} from "./lib/agent-tool-setup";

type Attempt = {
  operation: symbol;
  body: ToolSetupWrite;
  key: string;
  window: RetryWindow | null;
};

export function AgentToolSetupAction({
  client,
  session,
  agent,
  disabled,
  lockEditor,
}: {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  agent: SavedAgent;
  disabled: boolean;
  lockEditor: (locked: boolean) => void;
}) {
  const scope = toolSetupScope(session);
  const canManage = Boolean(
    session.project_permissions?.permissions.includes("project.agents.manage"),
  );
  const [saved, setSaved] = useState<ToolSetup | null>(null);
  const marker = useSyncExternalStore(client.subscribeToolSetup, () =>
    client.toolSetupAttempt(session, agent.agent_definition_id),
  );
  const [local, setPending] = useState<Attempt | null>(null);
  const pending = local && local.operation === marker?.operation ? local : null;
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const generation = useRef(0),
    ownsLock = useRef(false),
    inFlight = useRef(false);
  const retryGeneration = useRef(0);
  const lock = useRef(lockEditor);
  lock.current = lockEditor;
  const identity = JSON.stringify([
    scope,
    agent.agent_definition_id,
    agent.revision,
    agent.candidate_digest,
    session.authorization_revision,
    session.project_permissions?.authorization_revision,
  ]);

  function release() {
    if (ownsLock.current) {
      ownsLock.current = false;
      lock.current(false);
    }
  }
  useEffect(() => {
    generation.current++;
    inFlight.current = false;
    setSaved(null);
    setPending(null);
    setBusy(false);
    setMessage("");
    setUnavailable(false);
    const invalidateRetry = () => {
      retryGeneration.current++;
      setPending((value) => (value ? { ...value, window: null } : null));
    };
    const unregister = client.registerTeardown(() => {
      generation.current++;
      setSaved(null);
      setPending(null);
      setBusy(false);
      setUnavailable(true);
      release();
    });
    document.addEventListener("visibilitychange", invalidateRetry);
    window.addEventListener("pagehide", invalidateRetry);
    window.addEventListener("pageshow", invalidateRetry);
    return () => {
      generation.current++;
      unregister();
      release();
      document.removeEventListener("visibilitychange", invalidateRetry);
      window.removeEventListener("pagehide", invalidateRetry);
      window.removeEventListener("pageshow", invalidateRetry);
    };
  }, [client, identity]);

  useEffect(() => {
    if (unavailable || busy) return;
    if (marker) {
      setSaved(null);
      if (!disabled && !ownsLock.current) {
        ownsLock.current = true;
        lock.current(true);
      }
    } else {
      setPending(null);
      release();
    }
  }, [marker, busy, disabled, unavailable]);

  async function read(): Promise<ToolSetup | null> {
    if (!scope) throw new Error("Current project access is required");
    try {
      const result = await client.query(
        ["agent-tool-setup", agent.agent_definition_id],
        agentPath(scope, agent.agent_definition_id) + "/tool-setup",
      );
      if (result.status !== 200)
        throw new Error("Unexpected setup read status");
      return setupRecord(result.value, scope, agent.agent_definition_id);
    } catch (error) {
      if (error instanceof RequestError && error.status === 404) return null;
      throw error;
    }
  }

  async function act(mode: "save" | "retry" | "recover") {
    if (
      !scope ||
      !canManage ||
      unavailable ||
      inFlight.current ||
      (disabled && !ownsLock.current)
    )
      return;
    if (mode === "retry" && (!pending || !isRetryWindowOpen(pending.window)))
      return;
    if (
      (mode === "save") !== (marker === null) ||
      client.toolSetupAttempt(session, agent.agent_definition_id) !== marker
    )
      return;
    const admitted = generation.current,
      retryEpoch = retryGeneration.current;
    inFlight.current = true;
    ownsLock.current = true;
    lock.current(true);
    setBusy(true);
    setMessage("");
    setSaved(null);
    let attempt = pending;
    try {
      if (mode !== "retry") {
        const current = await read();
        if (generation.current !== admitted) return;
        if (
          client.toolSetupAttempt(session, agent.agent_definition_id) !== marker
        ) {
          release();
          return;
        }
        if (marker) {
          // A strictly newer private revision precludes another commit with
          // this expected revision. It need not be our own write.
          if (!current || current.setup_revision <= marker.expectedRevision) {
            setMessage(
              "The saved context does not confirm this setup yet. No new setup was submitted.",
            );
            return;
          }
          client.resolveToolSetup(marker.operation);
          setPending(null);
          if (matchesSetup(current, agent)) setSaved(current);
          else
            setMessage(
              "A newer setup refers to a different draft. Review the latest draft before saving again.",
            );
          release();
          return;
        }
        if (current && matchesSetup(current, agent)) {
          setSaved(current);
          release();
          return;
        }
        const body = setupWrite(agent, current?.setup_revision ?? 0);
        const key = crypto.randomUUID();
        const { operation } = client.beginToolSetup(
          session,
          agent.agent_definition_id,
          body.expected_setup_revision,
        );
        attempt = { operation, body, key, window: null };
        setPending(attempt);
      }
      if (!attempt) return;
      const response = await client.mutate(
        agentPath(scope, agent.agent_definition_id) + "/tool-setup",
        attempt.body,
        attempt.key,
        undefined,
        "PUT",
      );
      if (response.status !== 200)
        throw new Error("Unexpected setup save status");
      const record = setupRecord(
        response.value,
        scope,
        agent.agent_definition_id,
      );
      if (
        !matchesSetup(record, agent) ||
        record.setup_revision !== attempt.body.expected_setup_revision + 1
      )
        throw new Error("Unexpected saved context");
      const resolved = client.resolveToolSetup(attempt.operation);
      if (!resolved || generation.current !== admitted) return;
      setSaved(record);
      setPending(null);
      release();
    } catch (error) {
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 405, 406, 409, 410, 413, 415, 422, 429].includes(
            error.status ?? 0,
          ));
      if (mode === "save" && attempt && rejected)
        client.resolveToolSetup(attempt.operation);
      if (generation.current !== admitted) return;
      if (mode === "recover") {
        // A status read can neither adjudicate a failed PUT nor create
        // or extend its retry window. Keep the pending attempt intact.
        setMessage(
          "The saved context is unavailable. The original save is still unconfirmed.",
        );
      } else if (!attempt) {
        setMessage(
          "Saved tool setup is unavailable. Refresh current access before trying again.",
        );
        release();
      } else if (rejected) {
        if (mode === "retry") {
          setPending({ ...attempt, window: null });
          setMessage(
            "The retry was rejected. Check the saved context to recover the original save.",
          );
        } else {
          setPending(null);
          release();
          setMessage(
            "The setup was not admitted. Refresh the saved draft and current access before trying again.",
          );
        }
      } else {
        const window =
          retryEpoch === retryGeneration.current &&
          error instanceof RequestError
            ? boundedRetryWindow(attempt.window, error.retryWindow)
            : null;
        setPending({ ...attempt, window });
        setMessage(
          "Tool setup could not be confirmed. Check the saved context or retry only the original request within its advertised window.",
        );
      }
    } finally {
      if (generation.current === admitted) {
        inFlight.current = false;
        setBusy(false);
      }
    }
  }

  if (!scope || !canManage) return null;
  return (
    <section aria-label="Agent tool setup">
      <h5>Tools &amp; knowledge</h5>
      <p>
        Save your place before opening project tools. Uploading or connecting
        does not select tools for this agent.
      </p>
      {disabled && !ownsLock.current && (
        <p>
          Save draft changes and resolve pending operations before setting up
          tools.
        </p>
      )}
      {unavailable ? (
        <p role="alert">Refresh current access before continuing tool setup.</p>
      ) : (
        <>
          {!marker && (
            <button
              type="button"
              disabled={disabled || busy}
              onClick={() => void act("save")}
            >
              Save tool setup
            </button>
          )}
          {marker && (
            <>
              {!pending && !busy && !message && (
                <p role="status">
                  A previous save is unconfirmed. Check its saved context before
                  continuing.
                </p>
              )}
              <button
                type="button"
                disabled={busy || (disabled && !ownsLock.current)}
                onClick={() => void act("recover")}
              >
                Check saved tool setup
              </button>
              {pending && (
                <button
                  type="button"
                  disabled={busy || !isRetryWindowOpen(pending.window)}
                  onClick={() => void act("retry")}
                >
                  Retry original tool setup
                </button>
              )}
            </>
          )}
          {busy && <p role="status">Checking and saving tool setup…</p>}
          {message && <p role="status">{message}</p>}
          {saved && matchesSetup(saved, agent) && !disabled && !marker && (
            <p>
              Draft revision {saved.context.expected_revision} is saved for tool
              setup.{" "}
              <Link
                to={
                  agentEditorPath(scope, agent.agent_definition_id) +
                  "/tool-setup"
                }
              >
                Open project tools
              </Link>
            </p>
          )}
        </>
      )}
    </section>
  );
}
