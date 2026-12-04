import { useEffect, useRef, useState } from "react";
import type { SessionView } from "./lib/contracts";
import { isRetryWindowOpen, RequestError } from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import type { SpecialistContracts } from "./lib/specialist-contracts";

type Agent = SpecialistContracts["AgentDefinition"];
type Settings = SpecialistContracts["AgentSettings"];
type PendingSave = {
  path: string;
  key: string;
  retryWindow: RetryWindow | null;
  body: SpecialistContracts["AgentDefinitionRevision"];
};

function settingsContent(value: Settings): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    item && typeof item === "object" && !Array.isArray(item)
      ? Object.fromEntries(
          Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
        )
      : item,
  );
}

export function AgentDrafts({
  client,
  session,
  refreshAccess,
}: {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  refreshAccess: () => Promise<void>;
}) {
  const permissions = session.project_permissions;
  const canRead =
    session.access_state === "active" &&
    Boolean(permissions?.permissions.includes("project.agents.read"));
  const canManage = Boolean(
    permissions?.permissions.includes("project.agents.manage"),
  );
  const scope = JSON.stringify([
    session.principal_id,
    session.tenant_id,
    permissions?.application_project_id,
    session.authorization_revision,
    permissions?.authorization_revision,
    canRead,
    canManage,
  ]);
  const base = `/v1/tenants/${encodeURIComponent(session.tenant_id ?? "")}/projects/${encodeURIComponent(permissions?.application_project_id ?? "")}/agents`;
  const version = useRef(0);
  const retryGeneration = useRef(0);
  const working = useRef(false);
  const [loadedScope, setLoadedScope] = useState(scope);
  const [page, setPage] = useState<
    SpecialistContracts["AgentDefinitionPage"] | null
  >(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [agent, setAgent] = useState<Agent | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [step, setStep] = useState<"purpose" | "capabilities" | "review">(
    "purpose",
  );
  const [pending, setPending] = useState<PendingSave | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");

  function checked(value: unknown, identity?: string): Agent {
    const record = validateSpecialistContract("AgentDefinition", value);
    if (
      record.tenant_id !== session.tenant_id ||
      record.application_project_id !== permissions?.application_project_id ||
      record.agent_definition_id === "." ||
      record.agent_definition_id === ".." ||
      (identity !== undefined && record.agent_definition_id !== identity)
    )
      throw new Error("Wrong agent scope");
    return record;
  }

  useEffect(() => {
    const admitted = ++version.current;
    working.current = false;
    setLoadedScope(scope);
    setPage(null);
    setAgent(null);
    setSettings(null);
    setPending(null);
    setStep("purpose");
    setBusy(false);
    setUnavailable(false);
    setMessage("");
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      setPage(null);
      setAgent(null);
      setSettings(null);
      setPending(null);
      setBusy(false);
      setUnavailable(true);
      setMessage("");
    });
    const invalidateRetry = () => {
      retryGeneration.current += 1;
      setPending((current) =>
        current ? { ...current, retryWindow: null } : null,
      );
    };
    document.addEventListener("visibilitychange", invalidateRetry);
    window.addEventListener("pagehide", invalidateRetry);
    window.addEventListener("pageshow", invalidateRetry);
    if (canRead) {
      const query = new URLSearchParams({ limit: "50" });
      if (cursor) query.set("cursor", cursor);
      void client
        .query(["agent-drafts", cursor], `${base}?${query}`)
        .then((value) => {
          const result = validateSpecialistContract(
            "AgentDefinitionPage",
            value,
          );
          result.items.forEach((item) => checked(item));
          if (
            new Set(result.items.map((item) => item.agent_definition_id))
              .size !== result.items.length ||
            (result.next_cursor !== null &&
              (result.items.length === 0 || result.next_cursor === cursor))
          )
            throw new Error("Invalid agent page");
          if (version.current === admitted) setPage(result);
        })
        .catch(() => {
          if (version.current === admitted)
            setMessage(
              "Saved drafts are unavailable. Refresh current access to try again.",
            );
        });
    }
    return () => {
      version.current += 1;
      unregister();
      document.removeEventListener("visibilitychange", invalidateRetry);
      window.removeEventListener("pagehide", invalidateRetry);
      window.removeEventListener("pageshow", invalidateRetry);
    };
  }, [client, session, scope, cursor, base, canRead]);

  async function open(identity: string) {
    if (working.current || !canRead || unavailable) return;
    const sameAgent = agent?.agent_definition_id === identity;
    const knownRevision = Math.max(
      sameAgent ? agent.revision : 0,
      page?.items.find((item) => item.agent_definition_id === identity)
        ?.revision ?? 0,
    );
    const admitted = ++version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    if (!pending && !sameAgent) {
      setAgent(null);
      setSettings(null);
    }
    try {
      const record = checked(
        await client.query(
          ["agent-draft", identity],
          `${base}/${encodeURIComponent(identity)}`,
        ),
        identity,
      );
      if (admitted !== version.current) return;
      if (record.revision < knownRevision)
        throw new Error("Older agent projection");
      if (pending && record.revision <= pending.body.expected_revision) {
        setMessage(
          "The latest revision does not yet confirm this save. Keep this page open and check again before editing.",
        );
        return;
      }
      setAgent(record);
      setSettings(structuredClone(record.settings));
      setPending(null);
      setStep("purpose");
      if (pending)
        setMessage(
          "A newer revision is available. Review its contents before making further changes.",
        );
    } catch {
      if (admitted === version.current)
        setMessage(
          "The latest draft could not be loaded. Check again before editing.",
        );
    } finally {
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  function advance(next: "capabilities" | "review") {
    if (!settings || !canManage || pending || working.current) return;
    try {
      validateSpecialistContract("AgentSettings", settings);
      if (
        !settings.name.trim() ||
        !settings.instructions.trim() ||
        [
          settings.name,
          settings.description ?? "",
          settings.instructions,
          ...settings.examples,
        ].some((value) => value.includes("\x00"))
      )
        throw new Error("Invalid purpose");
      setMessage("");
      setStep(next);
    } catch {
      setMessage(
        "Enter a name and instructions, and use up to ten distinct, nonempty examples.",
      );
    }
  }

  async function submit(request: PendingSave) {
    if (!agent || !canManage || !canRead || working.current || unavailable)
      return;
    const admitted = version.current;
    const retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow = request.retryWindow;
    try {
      const result = await client.mutate(
        request.path,
        request.body,
        request.key,
      );
      retryWindow =
        retryEpoch === retryGeneration.current ? result.retryWindow : null;
      const record = checked(result.value, agent.agent_definition_id);
      if (
        record.revision !== request.body.expected_revision + 1 ||
        record.state !== "draft" ||
        settingsContent(record.settings) !==
          settingsContent(request.body.settings)
      )
        throw new Error("Save response differs");
      if (version.current !== admitted) return;
      setAgent(record);
      setSettings(structuredClone(record.settings));
      setPending(null);
      setStep("purpose");
      setPage((current) =>
        current
          ? {
              ...current,
              items: current.items.map((item) =>
                item.agent_definition_id === record.agent_definition_id
                  ? record
                  : item,
              ),
            }
          : current,
      );
      setMessage(`Draft revision ${record.revision} saved. No work started.`);
    } catch (error) {
      if (version.current !== admitted) return;
      if (
        error instanceof RequestError &&
        (error.status === 422 || error.status === 413)
      ) {
        setPending(null);
        setStep("purpose");
        setMessage(
          "The draft was rejected. Review its contents and limits before saving again.",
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
          retryWindow = error.retryWindow;
      }
      if (retryEpoch !== retryGeneration.current) retryWindow = null;
      setPending({ ...request, retryWindow });
      setMessage(
        error instanceof RequestError && error.status === 409
          ? "This revision conflicts with the saved draft. Check the latest revision and review it before editing."
          : "This save could not be confirmed. Check the latest revision before editing or submitting again.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  function save() {
    if (!agent || !settings || pending) return;
    const request: PendingSave = {
      path: `${base}/${encodeURIComponent(agent.agent_definition_id)}/revisions`,
      key: crypto.randomUUID(),
      retryWindow: null,
      body: {
        expected_revision: agent.revision,
        settings: structuredClone(settings),
      },
    };
    validateSpecialistContract("AgentDefinitionRevision", request.body);
    void submit(request);
  }

  function retry() {
    if (!pending || pending.retryWindow === null) return;
    if (!isRetryWindowOpen(pending.retryWindow)) {
      setPending({ ...pending, retryWindow: null });
      setMessage(
        "The retry window has closed. Check the latest revision before editing.",
      );
      return;
    }
    void submit(pending);
  }

  if (!canRead) return null;
  if (loadedScope !== scope) return <p role="status">Loading saved drafts…</p>;
  return (
    <section className="agent-drafts" aria-label="Saved agent drafts">
      <h3>Saved agent drafts</h3>
      <p>
        Review and revise an existing draft. Saving does not activate an agent
        or start work.
      </p>
      {unavailable ? (
        <>
          <p role="alert">
            Your access or the service changed. Refresh current access before
            continuing.
          </p>
          <button type="button" onClick={() => void refreshAccess()}>
            Refresh current access
          </button>
        </>
      ) : (
        <>
          {message && <p role="status">{message}</p>}
          {!page && !message && <p role="status">Loading saved drafts…</p>}
          {!page && message && (
            <button type="button" onClick={() => void refreshAccess()}>
              Refresh current access
            </button>
          )}
          {page && (
            <>
              {page.items.length ? (
                <ul className="draft-list">
                  {page.items.map((item) => (
                    <li key={item.agent_definition_id}>
                      <button
                        type="button"
                        disabled={busy || Boolean(pending)}
                        onClick={() => void open(item.agent_definition_id)}
                      >
                        {item.settings.name} · revision {item.revision}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>No saved agent drafts in this project.</p>
              )}
              {page.next_cursor && (
                <button
                  type="button"
                  disabled={busy || Boolean(pending)}
                  onClick={() => setCursor(page.next_cursor)}
                >
                  Next drafts
                </button>
              )}
              {cursor && (
                <button
                  type="button"
                  disabled={busy || Boolean(pending)}
                  onClick={() => setCursor(null)}
                >
                  First drafts
                </button>
              )}
            </>
          )}
          {agent && settings && (
            <article aria-label="Selected agent draft">
              <h4>{agent.settings.name}</h4>
              <p>
                Revision {agent.revision} · {agent.state}
              </p>
              {agent.active_revision !== null && (
                <p>
                  Active revision: {agent.active_revision}. Saving a draft
                  leaves it unchanged.
                </p>
              )}
              {agent.blocking_codes.length > 0 && (
                <ul aria-label="Configuration blockers">
                  {agent.blocking_codes.map((code) => (
                    <li key={code}>{code.replaceAll("_", " ")}</li>
                  ))}
                </ul>
              )}
              {!canManage && (
                <p>
                  Your current access allows viewing this draft. Editing
                  requires agent management permission.
                </p>
              )}
              {pending && (
                <p>
                  Save outcome unconfirmed. Editing is paused until the saved
                  revision is reconciled.
                </p>
              )}
              <p aria-label="Draft authoring steps">
                Purpose → Capabilities → Review
              </p>
              {step === "purpose" ? (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    advance("capabilities");
                  }}
                >
                  <fieldset disabled={busy || Boolean(pending) || !canManage}>
                    <legend>Purpose</legend>
                    <label htmlFor="draft-name">Agent name</label>
                    <input
                      id="draft-name"
                      value={settings.name}
                      maxLength={120}
                      required
                      onChange={(event) =>
                        setSettings({ ...settings, name: event.target.value })
                      }
                    />
                    <label htmlFor="draft-description">Description</label>
                    <textarea
                      id="draft-description"
                      value={settings.description ?? ""}
                      maxLength={16000}
                      onChange={(event) =>
                        setSettings({
                          ...settings,
                          description: event.target.value || null,
                        })
                      }
                    />
                    <label htmlFor="draft-instructions">Instructions</label>
                    <textarea
                      id="draft-instructions"
                      value={settings.instructions}
                      maxLength={32768}
                      required
                      rows={6}
                      onChange={(event) =>
                        setSettings({
                          ...settings,
                          instructions: event.target.value,
                        })
                      }
                    />
                    {settings.examples.map((example, index) => (
                      <div key={index}>
                        <label htmlFor={`draft-example-${index}`}>
                          Example {index + 1}
                        </label>
                        <textarea
                          id={`draft-example-${index}`}
                          value={example}
                          required
                          maxLength={16000}
                          onChange={(event) =>
                            setSettings({
                              ...settings,
                              examples: settings.examples.map((value, i) =>
                                i === index ? event.target.value : value,
                              ),
                            })
                          }
                        />
                        <button
                          type="button"
                          onClick={() =>
                            setSettings({
                              ...settings,
                              examples: settings.examples.filter(
                                (_, i) => i !== index,
                              ),
                            })
                          }
                        >
                          Remove example {index + 1}
                        </button>
                      </div>
                    ))}
                    {settings.examples.length < 10 && (
                      <button
                        type="button"
                        onClick={() =>
                          setSettings({
                            ...settings,
                            examples: [...settings.examples, ""],
                          })
                        }
                      >
                        Add example
                      </button>
                    )}
                    {canManage && (
                      <button type="submit">Review capabilities</button>
                    )}
                  </fieldset>
                </form>
              ) : (
                <>
                  {step === "review" && (
                    <section aria-label="Purpose review">
                      <h5>{settings.name}</h5>
                      {settings.description && <p>{settings.description}</p>}
                      <p className="profile-instructions">
                        {settings.instructions}
                      </p>
                      <ul>
                        {settings.examples.map((example, index) => (
                          <li key={index} className="profile-instructions">
                            {example}
                          </li>
                        ))}
                      </ul>
                    </section>
                  )}
                  <section aria-label="Saved capability requests">
                    <h5>Capabilities</h5>
                    <p>
                      These saved requests are preserved. They do not establish
                      effective access or a checked configuration.
                    </p>
                    <dl>
                      <dt>Model</dt>
                      <dd>
                        {settings.model_selection
                          ? "A model is selected"
                          : "No model selected"}
                      </dd>
                      <dt>Tools &amp; knowledge</dt>
                      <dd>
                        {settings.tool_selections.length} tool selections;{" "}
                        {settings.reference_selections.length} reference
                        selections
                      </dd>
                      <dt>Safeguards</dt>
                      <dd>
                        Up to {settings.safeguards.max_model_calls} model calls
                        over {settings.safeguards.max_duration_seconds} seconds;{" "}
                        {settings.safeguards.max_helpers} helpers
                      </dd>
                    </dl>
                  </section>
                  <button
                    type="button"
                    disabled={busy || Boolean(pending)}
                    onClick={() => setStep("purpose")}
                  >
                    Back to purpose
                  </button>
                  {step === "capabilities" ? (
                    <button type="button" onClick={() => advance("review")}>
                      Review draft
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={busy || Boolean(pending)}
                      onClick={() => void save()}
                    >
                      {busy ? "Saving…" : "Save draft revision"}
                    </button>
                  )}
                </>
              )}
              {pending && isRetryWindowOpen(pending.retryWindow) && (
                <button type="button" disabled={busy} onClick={retry}>
                  Retry this save
                </button>
              )}
              <button
                type="button"
                disabled={busy}
                onClick={() => void open(agent.agent_definition_id)}
              >
                Check latest revision
              </button>
            </article>
          )}
        </>
      )}
    </section>
  );
}
