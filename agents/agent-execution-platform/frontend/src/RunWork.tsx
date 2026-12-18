import { useEffect, useRef, useState } from "react";
import type { SessionView } from "./lib/contracts";
import type { createSessionClient } from "./lib/session";
import {
  canInspectRuns,
  type WorkPage,
  type WorkSelection,
} from "./lib/run-work";

type Props = {
  session: SessionView;
  client: ReturnType<typeof createSessionClient>;
};

export function RunWork({ session, client }: Props) {
  if (!canInspectRuns(session))
    return (
      <p>Runs require permission to view this project and read its Runs.</p>
    );
  return (
    <WorkBrowser
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        session.authorization_revision,
        session.project_permissions,
      ])}
      session={session}
      client={client}
    />
  );
}

function WorkBrowser({ session, client }: Props) {
  const pending = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [page, setPage] = useState<WorkPage | null>(null);
  const [status, setStatus] = useState<"idle" | "loading" | "ready" | "error">(
    "idle",
  );
  const [taskId, setTaskId] = useState<string | null>(null);
  useEffect(() => {
    const cancel = () => {
      pending.current?.abort();
      pending.current = null;
    };
    const clear = () => {
      cancel();
      setPage(null);
      setTaskId(null);
      setStatus("idle");
    };
    const unregister = client.registerTeardown(clear);
    window.addEventListener("pagehide", clear);
    window.addEventListener("pageshow", clear);
    document.addEventListener("visibilitychange", clear);
    return () => {
      cancel();
      unregister();
      window.removeEventListener("pagehide", clear);
      window.removeEventListener("pageshow", clear);
      document.removeEventListener("visibilitychange", clear);
    };
  }, [client, session]);

  async function load(selection: WorkSelection, cursor: string | null = null) {
    if (pending.current) return;
    const job = new AbortController();
    pending.current = job;
    setPage(null);
    setTaskId(null);
    setStatus("loading");
    heading.current?.focus();
    try {
      const result = await client.readRunWork(
        session,
        selection,
        cursor,
        job.signal,
      );
      if (pending.current !== job) return;
      setPage(result);
      setStatus("ready");
    } catch {
      if (pending.current === job) setStatus("error");
    } finally {
      if (pending.current === job) pending.current = null;
    }
  }
  function stopLoading() {
    pending.current?.abort();
    pending.current = null;
    setStatus("idle");
    heading.current?.focus();
  }
  const busy = status === "loading";
  return (
    <section className="run-work" aria-label="Project Runs">
      <h3 ref={heading} tabIndex={-1}>
        Runs
      </h3>
      <p>
        Inspect groups, tasks and the extension versions used by each task. Load
        a page to see its current state.
      </p>
      <div className="run-navigation">
        <button disabled={busy} onClick={() => void load({ kind: "runs" })}>
          {page ? "Reload runs" : "Load runs"}
        </button>
        {busy && <button onClick={stopLoading}>Stop loading</button>}
        {page?.kind === "tasks" && (
          <button onClick={() => void load({ kind: "groups", run: page.run })}>
            Back to groups
          </button>
        )}
      </div>
      {status === "error" && (
        <p role="alert">
          Run data is unavailable or has changed. Check project access and load
          runs again.
        </p>
      )}
      <p role="status">
        {busy
          ? "Loading Run data…"
          : page
            ? page.items.length === 0
              ? "No " + page.kind + " on this page."
              : "Showing " +
                page.items.length +
                " " +
                (page.items.length === 1 ? page.kind.slice(0, -1) : page.kind) +
                " on this page."
            : ""}
      </p>
      {page && page.kind !== "runs" && (
        <p>
          Run <bdi>{page.run.run_id}</bdi> · Graph revision{" "}
          {page.run.graph_revision}
          {page.kind === "tasks" && (
            <>
              {" "}
              · Group <bdi>{page.group.task_group_id}</bdi>
            </>
          )}
        </p>
      )}
      {page?.kind === "runs" && (
        <ul>
          {page.items.map((run) => (
            <li key={run.run_id}>
              <strong>
                <bdi>{run.run_id}</bdi>
              </strong>{" "}
              · {run.state}
              {run.cleanup_pending && " · Cleanup pending"}
              <p>
                <bdi>{run.objective}</bdi>
              </p>
              <p>
                Agent <bdi>{run.agent_definition_id}</bdi> · Revision{" "}
                {run.agent_revision} · Updated{" "}
                <time dateTime={run.updated_at}>{run.updated_at}</time>
              </p>
              {run.wait_reason && (
                <p>Waiting for {run.wait_reason.replaceAll("_", " ")}</p>
              )}
              <button onClick={() => void load({ kind: "groups", run })}>
                Groups for <bdi>{run.run_id}</bdi>
              </button>
            </li>
          ))}
        </ul>
      )}
      {page?.kind === "groups" && (
        <ul>
          {page.items.map((group) => (
            <li key={group.task_group_id}>
              <strong>
                <bdi>{group.task_group_id}</bdi>
              </strong>{" "}
              · {group.state}
              <p>
                Tasks {group.task_ids.length} · Dependencies{" "}
                {group.dependency_group_ids.length}
              </p>
              <button
                onClick={() =>
                  void load({ kind: "tasks", run: page.run, group })
                }
              >
                Tasks for <bdi>{group.task_group_id}</bdi>
              </button>
            </li>
          ))}
        </ul>
      )}
      {page?.kind === "tasks" && (
        <ul>
          {page.items.map((task) => {
            const id = task.binding.task_id;
            const expanded = taskId === id;
            return (
              <li key={id}>
                <strong>
                  <bdi>{id}</bdi>
                </strong>{" "}
                · {task.state.replaceAll("_", " ")}
                <p>
                  Objective revision {task.binding.objective_revision} ·{" "}
                  {task.verified ? "Verified" : "Unverified"}
                  {task.cleanup_pending && " · Cleanup pending"}
                </p>
                <button
                  aria-expanded={expanded}
                  onClick={() => setTaskId(expanded ? null : id)}
                >
                  Versions for <bdi>{id}</bdi>
                </button>
                {expanded && (
                  <section aria-label="Effective extension versions">
                    <h4>Effective extension versions</h4>
                    <p>Task bundle SHA-256</p>
                    <code>{task.effective_bundle_digest}</code>
                    {task.effective_extension_versions.length === 0 ? (
                      <p>No extension versions reported for this task.</p>
                    ) : (
                      <dl>
                        {task.effective_extension_versions.map((pin) => (
                          <div key={pin.component_id}>
                            <dt>
                              <bdi>{pin.component_id}</bdi>
                            </dt>
                            <dd>
                              Version <bdi>{pin.version}</bdi>
                            </dd>
                            <dd>
                              Artifact SHA-256{" "}
                              <code>{pin.artifact_digest}</code>
                            </dd>
                          </div>
                        ))}
                      </dl>
                    )}
                  </section>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {page?.next && (
        <button onClick={() => void load(page, page.next)}>
          Next {page.kind}
        </button>
      )}
    </section>
  );
}
