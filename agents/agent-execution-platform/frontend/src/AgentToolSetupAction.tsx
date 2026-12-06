import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import type { SessionView } from "./lib/contracts";
import { isRetryWindowOpen, RequestError } from "./lib/session";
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
  const [pending, setPending] = useState<Attempt | null>(null);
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

  async function read(): Promise<ToolSetup | null> {
    if (!scope) throw new Error("Current project access is required");
    try {
      return setupRecord(
        (
          await client.query(
            ["agent-tool-setup", agent.agent_definition_id],
            agentPath(scope, agent.agent_definition_id) + "/tool-setup",
          )
        ).value,
        scope,
        agent.agent_definition_id,
      );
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
    if (mode === "save" && pending) return;
    const admitted = generation.current,
      retryEpoch = retryGeneration.current;
    inFlight.current = true;
    ownsLock.current = true;
    lock.current(true);
    setBusy(true);
    setMessage("");
    let attempt = pending;
    try {
      if (mode !== "retry") {
        const current = await read();
        if (generation.current !== admitted) return;
        if (
          current &&
          matchesSetup(current, agent) &&
          (!attempt ||
            current.setup_revision > attempt.body.expected_setup_revision)
        ) {
          setSaved(current);
          setPending(null);
          release();
          return;
        }
        if (mode === "recover") {
          setMessage(
            "The saved context does not confirm this setup yet. Keep its original retry identity; no new setup was submitted.",
          );
          return;
        }
        attempt = {
          body: setupWrite(agent, current?.setup_revision ?? 0),
          key: crypto.randomUUID(),
          window: null,
        };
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
      if (generation.current !== admitted) return;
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
      setSaved(record);
      setPending(null);
      release();
    } catch (error) {
      if (generation.current !== admitted) return;
      if (!attempt) {
        setMessage(
          "Saved tool setup is unavailable. Refresh current access before trying again.",
        );
        release();
      } else if (
        error instanceof RequestError &&
        error.status !== null &&
        error.status >= 400 &&
        error.status < 500
      ) {
        setPending(null);
        setSaved(null);
        release();
        setMessage(
          "The setup was not admitted. Refresh the saved draft and current access before trying again.",
        );
      } else {
        const window =
          retryEpoch === retryGeneration.current &&
          error instanceof RequestError
            ? error.retryWindow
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
          {!pending && (
            <button
              type="button"
              disabled={disabled || busy}
              onClick={() => void act("save")}
            >
              Save tool setup
            </button>
          )}
          {pending && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => void act("recover")}
              >
                Check saved tool setup
              </button>
              <button
                type="button"
                disabled={busy || !isRetryWindowOpen(pending.window)}
                onClick={() => void act("retry")}
              >
                Retry original tool setup
              </button>
            </>
          )}
          {busy && <p role="status">Checking and saving tool setup…</p>}
          {message && <p role="status">{message}</p>}
          {saved && matchesSetup(saved, agent) && !disabled && !pending && (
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
