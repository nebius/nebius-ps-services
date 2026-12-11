import { useEffect, useRef, useState } from "react";
import { AgentDraftSteps } from "./AgentDraftSteps";
import { AgentDraftCapabilities } from "./AgentDraftCapabilities";
import { AgentToolSetupAction } from "./AgentToolSetupAction";
import { opaqueIdentity } from "./lib/session-outcomes";
import type { SessionView } from "./lib/contracts";
import { isRetryWindowOpen, RequestError } from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import type { SpecialistContracts } from "./lib/specialist-contracts";
import {
  savedDraftCapabilities,
  savedDraftSettings,
  validateAuthoringOptions,
} from "./lib/agent-authoring";
import type {
  AuthoringOptions,
  SavedDraftCapabilities,
} from "./lib/agent-authoring";
import {
  agentBlockerText,
  agentCheckCommand,
  canCheckAgent,
  checkedAgentResult,
} from "./lib/agent-validation";

type Agent = SpecialistContracts["AgentDefinition"];
type Settings = SpecialistContracts["AgentSettings"];
type PendingSave = {
  path: string;
  key: string;
  retryWindow: RetryWindow | null;
} & (
  | { kind: "save"; body: SpecialistContracts["AgentDefinitionRevision"] }
  | {
      kind: "disable";
      body: SpecialistContracts["AgentDefinitionCommand"];
      expected: Agent;
    }
);
type PendingCheck = {
  path: string;
  key: string;
  body: SpecialistContracts["AgentDefinitionCommand"];
  original: Agent;
  retryWindow: RetryWindow | null;
  uncertain: boolean;
  resolve: () => void;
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

function matchesDisabled(record: Agent, expected: Agent): boolean {
  return (
    record.revision === expected.revision &&
    record.candidate_digest === expected.candidate_digest &&
    record.created_at === expected.created_at &&
    record.state === "disabled" &&
    record.active_revision === null &&
    record.blocking_codes.length === 1 &&
    record.blocking_codes[0] === "agent_disabled" &&
    settingsContent(record.settings) === settingsContent(expected.settings)
  );
}

export function AgentDrafts({
  client,
  session,
  refreshAccess,
  requestedAgentId,
}: {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  refreshAccess: () => Promise<void>;
  requestedAgentId?: string;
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
  const optionsVersion = useRef(0);
  const working = useRef(false);
  const [loadedScope, setLoadedScope] = useState(scope);
  const [page, setPage] = useState<
    SpecialistContracts["AgentDefinitionPage"] | null
  >(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [agent, setAgent] = useState<Agent | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [capabilities, setCapabilities] =
    useState<SavedDraftCapabilities | null>(null);
  const [options, setOptions] = useState<AuthoringOptions | null>(null);
  const [optionsFailed, setOptionsFailed] = useState(false);
  const [optionsRefresh, setOptionsRefresh] = useState(0);
  const [step, setStep] = useState<"purpose" | "capabilities" | "review">(
    "purpose",
  );
  const [pending, setPending] = useState<PendingSave | null>(null);
  const [pendingCheck, setPendingCheck] = useState<PendingCheck | null>(null);
  const [checkBlocked, setCheckBlocked] = useState(() =>
    client.hasUnconfirmedCreate("agent-validation"),
  );
  const [checkNeedsRefresh, setCheckNeedsRefresh] = useState(false);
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
    setCapabilities(null);
    setOptions(null);
    optionsVersion.current += 1;
    setPending(null);
    setPendingCheck(null);
    setCheckNeedsRefresh(false);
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
      setCapabilities(null);
      setOptions(null);
      optionsVersion.current += 1;
      setPending(null);
      setPendingCheck(null);
      setCheckNeedsRefresh(false);
      setBusy(false);
      setUnavailable(true);
      setMessage("");
    });
    const invalidateRetry = () => {
      retryGeneration.current += 1;
      setPending((current) =>
        current ? { ...current, retryWindow: null } : null,
      );
      setPendingCheck((current) =>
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
        .then(({ value }) => {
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
          if (version.current === admitted) {
            setPage(result);
            if (requestedAgentId) void open(requestedAgentId, true);
          }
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
  }, [
    client,
    session,
    scope,
    cursor,
    base,
    canRead,
    refresh,
    requestedAgentId,
  ]);

  useEffect(() => {
    const update = () =>
      setCheckBlocked(client.hasUnconfirmedCreate("agent-validation"));
    update();
    return client.subscribeCreates(update);
  }, [client, session]);

  useEffect(() => {
    const admitted = ++optionsVersion.current;
    if (step !== "capabilities" || !canRead || !canManage || unavailable)
      return;
    setOptions(null);
    setOptionsFailed(false);
    void client
      .query(
        ["agent-authoring-options"],
        `${base.slice(0, -"/agents".length)}/agent-authoring-options`,
      )
      .then(({ value }) => {
        const checked = validateAuthoringOptions(value, {
          tenant: session.tenant_id!,
          project: permissions!.application_project_id!,
          release: session.contract_identity.release_id,
        });
        if (admitted === optionsVersion.current) setOptions(checked);
      })
      .catch(() => {
        if (admitted === optionsVersion.current) setOptionsFailed(true);
      });
    return () => {
      optionsVersion.current += 1;
    };
  }, [
    client,
    session,
    scope,
    base,
    canRead,
    canManage,
    step,
    unavailable,
    optionsRefresh,
  ]);

  async function open(identity: string, resumeTools = false) {
    if (working.current || !canRead || unavailable) return;
    if (!opaqueIdentity(identity)) {
      setMessage("This agent reference is unavailable.");
      return;
    }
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
      setCapabilities(null);
      setOptions(null);
      optionsVersion.current += 1;
    }
    try {
      const record = checked(
        (
          await client.query(
            ["agent-draft", identity],
            `${base}/${encodeURIComponent(identity)}`,
          )
        ).value,
        identity,
      );
      if (admitted !== version.current) return;
      if (record.revision < knownRevision)
        throw new Error("Older agent projection");
      if (pendingCheck) {
        setMessage(
          "The latest saved revision does not confirm the earlier configuration check. Retry only the original check within its advertised window.",
        );
        return;
      }
      const observedDisabled =
        pending?.kind === "disable" &&
        matchesDisabled(record, pending.expected);
      if (
        pending &&
        record.revision <= pending.body.expected_revision &&
        !observedDisabled
      ) {
        setMessage(
          pending.kind === "disable"
            ? "The latest revision does not yet confirm this disable. Keep this page open and check again before editing."
            : "The latest revision does not yet confirm this save. Keep this page open and check again before editing.",
        );
        return;
      }
      setAgent(record);
      setSettings(structuredClone(record.settings));
      setCapabilities(savedDraftCapabilities(record.settings));
      setPending(null);
      setCheckNeedsRefresh(false);
      setStep(resumeTools ? "capabilities" : "purpose");
      if (pending)
        setMessage(
          observedDisabled
            ? "The current saved agent is disabled. Review it before making further changes."
            : "A newer revision is available. Review its contents before making further changes.",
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
    if (
      !agent ||
      !settings ||
      !capabilities ||
      !canManage ||
      pending ||
      pendingCheck ||
      checkNeedsRefresh ||
      working.current ||
      unavailable
    )
      return;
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
      if (next === "review")
        setSettings(
          savedDraftSettings(settings, agent.settings, capabilities, options),
        );
      setMessage("");
      setStep(next);
    } catch {
      setMessage(
        next === "review"
          ? "Review the requested usage limits and choose available replacement profiles. Unchanged saved references can be retained."
          : "Enter a name and instructions, and use up to ten distinct, nonempty examples.",
      );
    }
  }

  async function submit(request: PendingSave) {
    if (
      !agent ||
      !canManage ||
      !canRead ||
      working.current ||
      unavailable ||
      pendingCheck ||
      checkNeedsRefresh
    )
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
      if (request.kind === "disable") {
        if (!matchesDisabled(record, request.expected))
          throw new Error("Disable response differs");
      } else if (
        record.revision !== request.body.expected_revision + 1 ||
        record.state !== "draft" ||
        settingsContent(record.settings) !==
          settingsContent(request.body.settings)
      )
        throw new Error("Save response differs");
      if (version.current !== admitted) return;
      setAgent(record);
      setSettings(structuredClone(record.settings));
      setCapabilities(savedDraftCapabilities(record.settings));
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
      setMessage(
        request.kind === "disable"
          ? "Agent disabled. Saved revisions are retained."
          : `Draft revision ${record.revision} saved. No work started.`,
      );
    } catch (error) {
      if (version.current !== admitted) return;
      if (
        error instanceof RequestError &&
        (error.status === 422 || error.status === 413)
      ) {
        setPending(null);
        setStep("purpose");
        setMessage(
          request.kind === "disable"
            ? "The disable was rejected. Check the latest revision before trying again."
            : "The draft was rejected. Review its contents and limits before saving again.",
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
          : request.kind === "disable"
            ? "This disable could not be confirmed. Check the latest revision before editing or submitting again."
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
    if (
      !agent ||
      !settings ||
      !capabilities ||
      pending ||
      pendingCheck ||
      checkNeedsRefresh ||
      unavailable
    )
      return;
    try {
      const request: PendingSave = {
        kind: "save",
        path: `${base}/${encodeURIComponent(agent.agent_definition_id)}/revisions`,
        key: crypto.randomUUID(),
        retryWindow: null,
        body: {
          expected_revision: agent.revision,
          settings: savedDraftSettings(
            settings,
            agent.settings,
            capabilities,
            options,
          ),
        },
      };
      validateSpecialistContract("AgentDefinitionRevision", request.body);
      void submit(request);
    } catch {
      setStep("capabilities");
      setMessage(
        "Review the requested usage limits and available replacement profiles before saving.",
      );
    }
  }

  function disable() {
    if (
      !agent ||
      pending ||
      pendingCheck ||
      checkNeedsRefresh ||
      checkBlocked ||
      unsaved ||
      agent.state === "disabled"
    )
      return;
    const body = validateSpecialistContract("AgentDefinitionCommand", {
      expected_revision: agent.revision,
      candidate_digest: agent.candidate_digest,
    });
    void submit({
      kind: "disable",
      path: `${base}/${encodeURIComponent(agent.agent_definition_id)}/disable`,
      key: crypto.randomUUID(),
      retryWindow: null,
      expected: structuredClone(agent),
      body,
    });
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

  async function submitCheck(request: PendingCheck) {
    if (
      !agent ||
      !canRead ||
      !canManage ||
      unavailable ||
      working.current ||
      pending
    )
      return;
    const admitted = version.current;
    const retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPendingCheck(request);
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
      const record = checkedAgentResult(
        result.status,
        result.value,
        request.original,
      );
      if (version.current !== admitted) return;
      request.resolve();
      setPendingCheck(null);
      setAgent(record);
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
      setMessage(
        `Configuration checked for saved revision ${record.revision}. It remains a draft; review the blockers below. No work started.`,
      );
    } catch (error) {
      if (version.current !== admitted) return;
      if (
        !request.uncertain &&
        error instanceof RequestError &&
        [409, 413, 422].includes(error.status ?? 0)
      ) {
        request.resolve();
        setPendingCheck(null);
        setCheckNeedsRefresh(true);
        setMessage(
          "The check was not admitted for this saved candidate. Check the latest revision before trying again.",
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
      setPendingCheck({ ...request, uncertain: true, retryWindow });
      setMessage(
        "This configuration check could not be confirmed. Its outcome remains unknown; do not submit a new check.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  function checkConfiguration() {
    if (
      !agent ||
      !canManage ||
      !canRead ||
      unavailable ||
      working.current ||
      pending ||
      pendingCheck ||
      checkBlocked ||
      checkNeedsRefresh ||
      unsaved
    )
      return;
    try {
      const body = agentCheckCommand(agent);
      const request: PendingCheck = {
        path: `${base}/${encodeURIComponent(agent.agent_definition_id)}/validate`,
        key: crypto.randomUUID(),
        body,
        original: structuredClone(agent),
        retryWindow: null,
        uncertain: false,
        resolve: client.beginCreate("agent-validation"),
      };
      void submitCheck(request);
    } catch {
      setMessage(
        "Load a compatible saved candidate before checking its configuration.",
      );
    }
  }

  function retryCheck() {
    if (!pendingCheck || pendingCheck.retryWindow === null) return;
    if (!isRetryWindowOpen(pendingCheck.retryWindow)) {
      setPendingCheck({ ...pendingCheck, retryWindow: null });
      setMessage(
        "The configuration-check retry window has closed. The original outcome remains unconfirmed.",
      );
      return;
    }
    void submitCheck(pendingCheck);
  }

  const unsaved = Boolean(
    agent &&
    settings &&
    capabilities &&
    (settingsContent(settings) !== settingsContent(agent.settings) ||
      JSON.stringify(capabilities) !==
        JSON.stringify(savedDraftCapabilities(agent.settings))),
  );
  const editingBlocked =
    busy || Boolean(pending) || Boolean(pendingCheck) || checkNeedsRefresh;

  const resourceOption = options?.resource_profiles.find(
    (item) => item.profile_id === capabilities?.resource,
  );
  const budgetOption = options?.budget_profiles.find(
    (item) => item.profile_id === capabilities?.budget,
  );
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
          <button
            type="button"
            disabled={editingBlocked}
            onClick={() => {
              setCursor(null);
              setRefresh((value) => value + 1);
            }}
          >
            Refresh saved drafts
          </button>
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
                        disabled={editingBlocked}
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
                  disabled={editingBlocked}
                  onClick={() => setCursor(page.next_cursor)}
                >
                  Next drafts
                </button>
              )}
              {cursor && (
                <button
                  type="button"
                  disabled={editingBlocked}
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
                    <li key={code}>{agentBlockerText(code)}</li>
                  ))}
                </ul>
              )}
              {!canManage && (
                <p>
                  Your current access allows viewing this draft. Editing
                  requires agent management permission.
                </p>
              )}
              {canManage && (
                <section aria-label="Saved configuration check">
                  <p>
                    Check the saved configuration without activating this agent
                    or starting work. Current model eligibility is not yet
                    available.
                  </p>
                  {unsaved && (
                    <p>
                      Save your changes before checking the saved configuration.
                    </p>
                  )}
                  {!canCheckAgent(agent) && (
                    <p>
                      Checking requires a saved draft or validated candidate
                      that is not the active revision.
                    </p>
                  )}
                  {checkBlocked && !pendingCheck && (
                    <p>
                      An earlier configuration check in this project remains
                      unconfirmed. Refreshing does not establish its outcome.
                    </p>
                  )}
                  <button
                    type="button"
                    disabled={
                      editingBlocked ||
                      checkBlocked ||
                      unsaved ||
                      !canCheckAgent(agent)
                    }
                    onClick={checkConfiguration}
                  >
                    Check configuration
                  </button>
                  {unsaved && (
                    <p>
                      Save or discard your edits before disabling this agent.
                    </p>
                  )}
                  <button
                    type="button"
                    disabled={
                      editingBlocked ||
                      checkBlocked ||
                      unsaved ||
                      agent.state === "disabled"
                    }
                    onClick={disable}
                  >
                    Disable agent
                  </button>
                  {unsaved && (
                    <button
                      type="button"
                      disabled={editingBlocked}
                      onClick={() => {
                        setSettings(structuredClone(agent.settings));
                        setCapabilities(savedDraftCapabilities(agent.settings));
                        setStep("purpose");
                        setMessage("");
                      }}
                    >
                      Discard edits
                    </button>
                  )}
                  {pendingCheck && (
                    <p>
                      Configuration check outcome unconfirmed. Editing and new
                      checks are paused.
                    </p>
                  )}
                  {pendingCheck &&
                    isRetryWindowOpen(pendingCheck.retryWindow) && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={retryCheck}
                      >
                        Retry this configuration check
                      </button>
                    )}
                </section>
              )}
              {pending && (
                <p>
                  {pending.kind === "disable" ? "Disable" : "Save"} outcome
                  unconfirmed. Editing is paused until the saved revision is
                  reconciled.
                </p>
              )}
              <AgentDraftSteps step={step} label="Draft authoring steps" />
              {step === "purpose" ? (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    advance("capabilities");
                  }}
                >
                  <fieldset disabled={editingBlocked || !canManage}>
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
                      Resource and budget references and requested usage limits
                      and independent Safeguards requests can be revised here.
                      Other selections remain as saved. Requested settings do
                      not establish effective access or a checked configuration.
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
                    {step === "capabilities" && (
                      <AgentToolSetupAction
                        key={JSON.stringify([
                          scope,
                          agent.agent_definition_id,
                          agent.revision,
                        ])}
                        client={client}
                        session={session}
                        agent={agent}
                        disabled={
                          editingBlocked ||
                          unsaved ||
                          checkBlocked ||
                          !canManage
                        }
                        lockEditor={(locked) => {
                          working.current = locked;
                          setBusy(locked);
                        }}
                      />
                    )}
                    {step === "capabilities" && (
                      <AgentDraftCapabilities
                        settings={settings}
                        onChange={setSettings}
                        disabled={editingBlocked || !canManage}
                      />
                    )}
                    {step === "review" && (
                      <p>
                        Requested access ceilings: web{" "}
                        {settings.safeguards.public_web}; files{" "}
                        {settings.safeguards.workspace_files}; code{" "}
                        {settings.safeguards.code_execution}; external changes{" "}
                        {settings.safeguards.external_effects}; memory{" "}
                        {settings.safeguards.memory}; background{" "}
                        {settings.safeguards.background_eligible
                          ? "requested"
                          : "off"}
                        . Requests grant no access and start no work.
                      </p>
                    )}
                    {capabilities &&
                      (step === "capabilities" ? (
                        <fieldset disabled={editingBlocked || !canManage}>
                          <legend>Declared choices and requested limits</legend>
                          {!options && (
                            <p role="status">
                              {optionsFailed
                                ? "Authoring choices are unavailable. Existing references and purpose-only edits can still be saved."
                                : "Loading authoring choices. Existing references can be retained."}
                            </p>
                          )}
                          <label htmlFor="draft-resource">
                            Draft resource profile
                          </label>
                          <select
                            id="draft-resource"
                            value={capabilities.resource}
                            disabled={!options}
                            onChange={(event) =>
                              setCapabilities({
                                ...capabilities,
                                resource: event.target.value,
                              })
                            }
                          >
                            {!options?.resource_profiles.some(
                              (item) =>
                                item.profile_id ===
                                agent.settings.resource_profile_id,
                            ) && (
                              <option
                                value={agent.settings.resource_profile_id}
                              >
                                {agent.settings.resource_profile_id} (saved
                                reference)
                              </option>
                            )}
                            {capabilities.resource !==
                              agent.settings.resource_profile_id &&
                              !resourceOption && (
                                <option value={capabilities.resource}>
                                  {capabilities.resource} (replacement
                                  unavailable)
                                </option>
                              )}
                            {options?.resource_profiles.map((item) => (
                              <option
                                key={item.profile_id}
                                value={item.profile_id}
                              >
                                {item.profile_id}
                              </option>
                            ))}
                          </select>
                          <label htmlFor="draft-budget">
                            Draft budget profile
                          </label>
                          <select
                            id="draft-budget"
                            value={capabilities.budget}
                            disabled={!options}
                            onChange={(event) =>
                              setCapabilities({
                                ...capabilities,
                                budget: event.target.value,
                              })
                            }
                          >
                            {!options?.budget_profiles.some(
                              (item) =>
                                item.profile_id ===
                                agent.settings.budget_profile_id,
                            ) && (
                              <option value={agent.settings.budget_profile_id}>
                                {agent.settings.budget_profile_id} (saved
                                reference)
                              </option>
                            )}
                            {capabilities.budget !==
                              agent.settings.budget_profile_id &&
                              !budgetOption && (
                                <option value={capabilities.budget}>
                                  {capabilities.budget} (replacement
                                  unavailable)
                                </option>
                              )}
                            {options?.budget_profiles.map((item) => (
                              <option
                                key={item.profile_id}
                                value={item.profile_id}
                              >
                                {item.profile_id}
                              </option>
                            ))}
                          </select>
                          <label htmlFor="draft-calls">
                            Draft maximum model calls
                          </label>
                          <input
                            id="draft-calls"
                            type="number"
                            min={1}
                            max={10000}
                            step={1}
                            value={capabilities.calls}
                            onChange={(event) =>
                              setCapabilities({
                                ...capabilities,
                                calls: event.target.value,
                              })
                            }
                          />
                          <label htmlFor="draft-cost">
                            Draft maximum cost (USD microunits)
                          </label>
                          <input
                            id="draft-cost"
                            type="number"
                            min={1}
                            max={1000000000}
                            step={1}
                            value={capabilities.cost}
                            onChange={(event) =>
                              setCapabilities({
                                ...capabilities,
                                cost: event.target.value,
                              })
                            }
                          />
                          <label htmlFor="draft-seconds">
                            Draft maximum duration (seconds)
                          </label>
                          <input
                            id="draft-seconds"
                            type="number"
                            min={1}
                            max={604800}
                            step={1}
                            value={capabilities.seconds}
                            onChange={(event) =>
                              setCapabilities({
                                ...capabilities,
                                seconds: event.target.value,
                              })
                            }
                          />
                          <button
                            type="button"
                            onClick={() =>
                              setOptionsRefresh((value) => value + 1)
                            }
                          >
                            Refresh draft authoring choices
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setCapabilities({
                                ...capabilities,
                                resource: agent.settings.resource_profile_id,
                                budget: agent.settings.budget_profile_id,
                              })
                            }
                          >
                            Keep saved profile references
                          </button>
                        </fieldset>
                      ) : (
                        <p>
                          Resource profile: {capabilities.resource}. Budget
                          profile: {capabilities.budget}. Requested limits:{" "}
                          {capabilities.calls} model calls, {capabilities.cost}{" "}
                          USD microunits, {capabilities.seconds} seconds.
                        </p>
                      ))}
                    {resourceOption && (
                      <details>
                        <summary>Declared resource quantities</summary>
                        <h6>Requests</h6>
                        <DeclaredQuantities value={resourceOption.requests} />
                        <h6>Limits</h6>
                        <DeclaredQuantities value={resourceOption.limits} />
                      </details>
                    )}
                    {budgetOption && (
                      <details open>
                        <summary>Declared budget ceilings</summary>
                        <DeclaredQuantities value={budgetOption} />
                      </details>
                    )}
                    <p>
                      Requested safeguards and declared budget ceilings are
                      separate. Compatibility and effective access have not been
                      checked. Saving starts no work.
                    </p>
                  </section>
                  <button
                    type="button"
                    disabled={editingBlocked}
                    onClick={() => setStep("purpose")}
                  >
                    Back to purpose
                  </button>
                  {step === "capabilities" ? (
                    <button
                      type="button"
                      disabled={editingBlocked}
                      onClick={() => advance("review")}
                    >
                      Review draft
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={editingBlocked}
                      onClick={() => void save()}
                    >
                      {busy ? "Saving…" : "Save draft revision"}
                    </button>
                  )}
                </>
              )}
              {pending && isRetryWindowOpen(pending.retryWindow) && (
                <button type="button" disabled={busy} onClick={retry}>
                  {pending.kind === "disable"
                    ? "Retry this disable"
                    : "Retry this save"}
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

function DeclaredQuantities({
  value,
}: {
  value: Record<string, string | number>;
}) {
  return (
    <dl>
      {Object.entries(value)
        .filter(([key]) => key !== "profile_id")
        .map(([key, quantity]) => (
          <div key={key}>
            <dt>{key.replaceAll("_", " ")}</dt>
            <dd>{quantity}</dd>
          </div>
        ))}
    </dl>
  );
}
