import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { AgentDraftSteps } from "./AgentDraftSteps";
import { DraftAccessReview } from "./DraftAccessReview";
import type { SessionView } from "./lib/contracts";
import {
  boundedRetryWindow,
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { createSessionClient, RetryWindow } from "./lib/session";
import {
  draftSubmission,
  initialDraftInputs,
  validateAuthoringOptions,
  validateCreatedDraft,
  validateDraftPurpose,
} from "./lib/agent-authoring";
import { authoringContent } from "./lib/authoring-digest";
import type {
  AgentDraft,
  AuthoringOptions,
  AuthoringScope,
  DraftCreate,
  DraftInputs,
  StartingProfile,
} from "./lib/agent-authoring";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  profile: StartingProfile | null;
  onEdited?: (edited: boolean) => void;
  refreshAccess: () => Promise<void>;
};
type Pending = {
  body: DraftCreate;
  key: string;
  retryWindow: RetryWindow | null;
  resolve: () => void;
};

const specialistSetup = {
  "decision-advisor": [
    "Decision analysis",
    "No typed scorer selected. A reasoning model can compare options without one.",
  ],
  troubleshooter: [
    "Troubleshooting",
    "Repair requires separate authorization and verification. This draft grants no repair access.",
  ],
  judge: [
    "Judging",
    "A verdict does not verify completion. Independent checks still apply.",
  ],
} as const;

function ModelSetup({ profile }: { profile: StartingProfile | null }) {
  if (
    !profile ||
    profile.template_id === "managed-agent" ||
    profile.template_id === "support-agent"
  )
    return (
      <p>
        No model or scorer selected. Default model resolution and readiness have
        not been checked.
      </p>
    );
  const [purpose, boundary] = specialistSetup[profile.template_id];
  return (
    <section aria-label="Specialist setup">
      <h6>
        {purpose} · {profile.name} · revision {profile.revision}
      </h6>
      <p>{boundary}</p>
      <p>
        No provider or model selected. Recommendation unavailable. This editor
        has no eligible model list or evaluation results. Save the draft to
        continue setup later.
      </p>
      <ul aria-label="Required model capabilities">
        {profile.model_requirements.map((item) => (
          <li key={item}>
            {item === "qualified-interactive"
              ? "Qualified interactive model"
              : item === "structured-output"
                ? "Structured output"
                : item}
          </li>
        ))}
      </ul>
      <details>
        <summary>Release profile details</summary>
        <dl>
          <dt>Starting profile</dt>
          <dd>{profile.profile_id}</dd>
          <dt>Output contract</dt>
          <dd>{profile.output_contract_id}</dd>
          <dt>Profile SHA-256</dt>
          <dd>{profile.digest}</dd>
        </dl>
      </details>
    </section>
  );
}

export function AgentDraftCreate(props: Props) {
  const { session, profile } = props;
  const permissions = session.project_permissions;
  if (
    session.access_state !== "active" ||
    !session.tenant_id ||
    !permissions ||
    !permissions.permissions.includes("project.agents.read") ||
    !permissions.permissions.includes("project.agents.manage")
  )
    return null;
  return (
    <DraftEditor
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        permissions.application_project_id,
        session.authorization_revision,
        permissions.authorization_revision,
        profile?.profile_id,
        profile?.revision,
        profile?.digest,
      ])}
      {...props}
      scope={{
        tenant: session.tenant_id,
        project: permissions.application_project_id,
        release: session.contract_identity.release_id,
      }}
    />
  );
}

function DraftEditor({
  client,
  session,
  profile,
  onEdited,
  scope,
  refreshAccess,
}: Props & { scope: AuthoringScope }) {
  const [input, setInput] = useState(() => initialDraftInputs(profile));
  const [options, setOptions] = useState<AuthoringOptions | null>(null);
  const [optionsFailed, setOptionsFailed] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [step, setStep] = useState<"purpose" | "capabilities" | "review">(
    "purpose",
  );
  const [pending, setPending] = useState<Pending | null>(null);
  const [reviewed, setReviewed] = useState<DraftCreate | null>(null);
  const [saved, setSaved] = useState<AgentDraft | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const version = useRef(0),
    retryGeneration = useRef(0),
    working = useRef(false);
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("agent"),
  );
  const base = `/v1/tenants/${encodeURIComponent(scope.tenant)}/projects/${encodeURIComponent(scope.project)}`;
  const locked = busy || Boolean(pending) || uncertain;
  useEffect(() => {
    const admitted = ++version.current;
    setOptions(null);
    setReviewed(null);
    setOptionsFailed(false);
    setInput((current) => ({ ...current, resource: "", budget: "" }));
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      setOptions(null);
      setInput(initialDraftInputs(null));
      setReviewed(null);
      setPending(null);
      setSaved(null);
      setBusy(false);
      setUnavailable(true);
      setMessage("");
    });
    const invalidate = () => {
      retryGeneration.current += 1;
      setPending((current) =>
        current ? { ...current, retryWindow: null } : null,
      );
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    void client
      .query(["agent-authoring-options"], `${base}/agent-authoring-options`)
      .then(({ value, status }) => {
        if (status !== 200) throw new Error("Unexpected choices status");
        const checked = validateAuthoringOptions(value, scope);
        if (version.current === admitted) setOptions(checked);
      })
      .catch(() => {
        if (version.current === admitted) setOptionsFailed(true);
      });
    return () => {
      version.current += 1;
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session, base, refresh]);
  function edit<Key extends keyof DraftInputs>(
    key: Key,
    value: DraftInputs[Key],
  ) {
    onEdited?.(true);
    setInput((current) => ({ ...current, [key]: value }));
    setReviewed(null);
  }
  function advance(next: "capabilities" | "review") {
    if (locked || unavailable) return;
    try {
      validateDraftPurpose(input);
      if (next === "review") {
        if (!options) throw new Error("Missing options");
        setReviewed(draftSubmission(input, profile, options));
      }
      setMessage("");
      setStep(next);
    } catch {
      setMessage(
        next === "capabilities"
          ? "Enter a name and instructions, with up to ten distinct, nonempty examples."
          : "Choose available resource and budget profiles, Conversation only, and three bounded positive usage requests.",
      );
    }
  }
  async function submit(request: Pending, retry: boolean) {
    if (
      unavailable ||
      working.current ||
      (retry && !isRetryWindowOpen(request.retryWindow))
    )
      return;
    const admitted = version.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let advertised: RetryWindow | null = null;
    try {
      const result = await client.mutate(
        `${base}/agents`,
        request.body,
        request.key,
      );
      advertised = result.retryWindow;
      if (result.status !== 201)
        throw new Error("Unexpected draft creation status");
      const record = validateCreatedDraft(result.value, scope, request.body);
      if (
        result.actions.location !==
        `${base}/agents/${encodeURIComponent(record.agent_definition_id)}`
      )
        throw new Error("Wrong draft location");
      request.resolve();
      if (version.current !== admitted) return;
      setPending(null);
      setSaved(record);
      onEdited?.(false);
      setReviewed(null);
      setInput(initialDraftInputs(profile));
      setMessage(
        "Draft revision 1 saved. Configuration not checked. No work started.",
      );
    } catch (error) {
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [401, 403, 413, 422].includes(error.status ?? 0));
      if (!retry && rejected) request.resolve();
      if (version.current !== admitted) return;
      if (
        !retry &&
        error instanceof RequestError &&
        [413, 422].includes(error.status ?? 0)
      ) {
        setPending(null);
        setStep("purpose");
        setMessage(
          "The draft was not saved. Review its contents before submitting again.",
        );
        return;
      }
      if (error instanceof RequestError)
        advertised =
          error.status !== null && error.status >= 400 && error.status < 500
            ? null
            : error.retryWindow;
      const retryWindow =
        retryEpoch === retryGeneration.current
          ? boundedRetryWindow(request.retryWindow, advertised)
          : null;
      setPending({ ...request, retryWindow });
      setMessage(
        "Draft creation could not be confirmed. New agent creates are paused; a matching saved draft does not confirm this request.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function save() {
    if (locked || unavailable || !options || step !== "review") return;
    try {
      const body = draftSubmission(input, profile, options);
      if (!reviewed || authoringContent(reviewed) !== authoringContent(body))
        throw new Error("Review the current request");
      const request = {
        body,
        key: crypto.randomUUID(),
        retryWindow: null,
        resolve: client.beginCreate("agent"),
      };
      void submit(request, false);
    } catch {
      setMessage("Review the draft and its explicit choices before saving.");
    }
  }
  const resource = options?.resource_profiles.find(
    (item) => item.profile_id === input.resource,
  );
  const budget = options?.budget_profiles.find(
    (item) => item.profile_id === input.budget,
  );
  return (
    <section className="agent-draft-create" aria-label="New agent draft">
      <h4>Save a new agent draft</h4>
      <p>
        This definition is visible to authorized agent readers in this project.
        Saving creates no workspace and starts no work.
      </p>
      {unavailable ? (
        <>
          <p role="alert">
            Your access or the service changed. Refresh current access before
            continuing.
          </p>
          <button type="button" onClick={() => void refreshAccess()}>
            Refresh draft access
          </button>
        </>
      ) : (
        <>
          {message && <p role="status">{message}</p>}
          {uncertain && !pending && (
            <p role="status">
              An earlier agent create is still unconfirmed. New agent creates
              remain paused in this project for this session.
            </p>
          )}
          {saved ? (
            <section aria-label="Saved new draft">
              <h5>{saved.settings.name}</h5>
              <p>
                Revision {saved.revision} · draft · Configuration not checked
              </p>
              <p>
                Refresh saved drafts below to open this definition.
                Configuration checks and activation are not available here.
              </p>
              <button
                type="button"
                onClick={() => {
                  setSaved(null);
                  setStep("purpose");
                  setMessage("");
                }}
              >
                Prepare another draft
              </button>
            </section>
          ) : (
            <>
              <AgentDraftSteps step={step} label="New draft steps" />
              <fieldset disabled={locked}>
                <legend>
                  {step === "purpose"
                    ? "Purpose"
                    : step === "capabilities"
                      ? "Capabilities"
                      : "Review"}
                </legend>
                {step === "purpose" ? (
                  <>
                    <label htmlFor="new-agent-name">New agent name</label>
                    <input
                      id="new-agent-name"
                      value={input.name}
                      onChange={(event) => edit("name", event.target.value)}
                    />
                    <label htmlFor="new-agent-description">
                      New agent description (optional)
                    </label>
                    <textarea
                      id="new-agent-description"
                      value={input.description}
                      onChange={(event) =>
                        edit("description", event.target.value)
                      }
                    />
                    <label htmlFor="new-agent-instructions">
                      New agent instructions
                    </label>
                    <textarea
                      id="new-agent-instructions"
                      rows={6}
                      value={input.instructions}
                      onChange={(event) =>
                        edit("instructions", event.target.value)
                      }
                    />
                    {input.examples.map((example, index) => (
                      <div key={index}>
                        <label htmlFor={`new-agent-example-${index}`}>
                          New draft example {index + 1}
                        </label>
                        <textarea
                          id={`new-agent-example-${index}`}
                          value={example}
                          onChange={(event) =>
                            edit(
                              "examples",
                              input.examples.map((item, position) =>
                                position === index ? event.target.value : item,
                              ),
                            )
                          }
                        />
                        <button
                          type="button"
                          onClick={() =>
                            edit(
                              "examples",
                              input.examples.filter(
                                (_, position) => position !== index,
                              ),
                            )
                          }
                        >
                          Remove new example {index + 1}
                        </button>
                      </div>
                    ))}
                    {input.examples.length < 10 && (
                      <button
                        type="button"
                        onClick={() =>
                          edit("examples", [...input.examples, ""])
                        }
                      >
                        Add new example
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => advance("capabilities")}
                    >
                      Choose draft capabilities
                    </button>
                  </>
                ) : (
                  <>
                    {step === "review" && (
                      <section aria-label="New draft purpose review">
                        <h5>{input.name}</h5>
                        {input.description && <p>{input.description}</p>}
                        <p className="profile-instructions">
                          {input.instructions}
                        </p>
                        <ul>
                          {input.examples.map((example, index) => (
                            <li key={index}>{example}</li>
                          ))}
                        </ul>
                        <p>
                          {profile
                            ? `${profile.name} · revision ${profile.revision} · Not evaluated`
                            : "Custom · blank General starting point"}
                        </p>
                      </section>
                    )}
                    <h5>Model</h5>
                    <ModelSetup profile={profile} />
                    <h5>Tools &amp; knowledge</h5>
                    <p>
                      No optional tools, connections, references or helpers are
                      configured. Profile recommendations remain unconfigured.
                    </p>
                    <h5>Safeguards</h5>
                    {step === "capabilities" ? (
                      <>
                        <label htmlFor="new-agent-safeguards">
                          Starting safeguards
                        </label>
                        <select
                          id="new-agent-safeguards"
                          value={input.conversationOnly ? "conversation" : ""}
                          onChange={(event) =>
                            edit(
                              "conversationOnly",
                              event.target.value === "conversation",
                            )
                          }
                        >
                          <option value="">Choose safeguards</option>
                          <option value="conversation">
                            Conversation only
                          </option>
                        </select>
                        <label htmlFor="new-agent-calls">
                          Requested maximum model calls
                        </label>
                        <input
                          id="new-agent-calls"
                          type="number"
                          min={1}
                          max={10000}
                          step={1}
                          value={input.calls}
                          onChange={(event) =>
                            edit("calls", event.target.value)
                          }
                        />
                        <label htmlFor="new-agent-cost">
                          Requested maximum cost (USD microunits)
                        </label>
                        <input
                          id="new-agent-cost"
                          type="number"
                          min={1}
                          max={1000000000}
                          step={1}
                          value={input.cost}
                          onChange={(event) => edit("cost", event.target.value)}
                        />
                        <label htmlFor="new-agent-seconds">
                          Requested maximum duration (seconds)
                        </label>
                        <input
                          id="new-agent-seconds"
                          type="number"
                          min={1}
                          max={604800}
                          step={1}
                          value={input.seconds}
                          onChange={(event) =>
                            edit("seconds", event.target.value)
                          }
                        />
                      </>
                    ) : (
                      <p>
                        Conversation only. Requested limits: {input.calls} model
                        calls, {input.cost} USD microunits, {input.seconds}{" "}
                        seconds.
                      </p>
                    )}
                    <p>
                      Web, files, code execution, external changes, memory,
                      optional helpers and background eligibility are off. These
                      requests grant no execution or spending authority.
                    </p>
                    <h5>Declared resource and budget choices</h5>
                    {!options ? (
                      <p role="status">
                        {optionsFailed
                          ? "Authoring choices are unavailable. Saving a new draft requires available choices."
                          : "Loading authoring choices…"}
                      </p>
                    ) : (
                      <>
                        {options.resource_profiles.length === 0 && (
                          <p role="status">
                            No runtime resource choices are available. Saving a
                            new draft is unavailable.
                          </p>
                        )}
                        {step === "capabilities" ? (
                          <>
                            <label htmlFor="new-agent-resource">
                              Resource profile
                            </label>
                            <select
                              id="new-agent-resource"
                              value={input.resource}
                              onChange={(event) =>
                                edit("resource", event.target.value)
                              }
                            >
                              <option value="">
                                Choose a resource profile
                              </option>
                              {options.resource_profiles.map((item) => (
                                <option
                                  key={item.profile_id}
                                  value={item.profile_id}
                                >
                                  {item.profile_id}
                                </option>
                              ))}
                            </select>
                            <label htmlFor="new-agent-budget">
                              Budget profile
                            </label>
                            <select
                              id="new-agent-budget"
                              value={input.budget}
                              onChange={(event) =>
                                edit("budget", event.target.value)
                              }
                            >
                              <option value="">Choose a budget profile</option>
                              {options.budget_profiles.map((item) => (
                                <option
                                  key={item.profile_id}
                                  value={item.profile_id}
                                >
                                  {item.profile_id}
                                </option>
                              ))}
                            </select>
                          </>
                        ) : (
                          <p>
                            Resource profile: {input.resource}. Budget profile:{" "}
                            {input.budget}.
                          </p>
                        )}
                        {resource && (
                          <details>
                            <summary>Declared resource quantities</summary>
                            <h6>Requests</h6>
                            <Quantities value={resource.requests} />
                            <h6>Limits</h6>
                            <Quantities value={resource.limits} />
                          </details>
                        )}
                        {budget && (
                          <details open>
                            <summary>Declared budget ceilings</summary>
                            <Quantities value={budget} />
                          </details>
                        )}
                        <p>
                          These startup choices are not runtime qualification.
                          Requested safeguards and declared budget ceilings are
                          separate; compatibility and current policy have not
                          been checked.
                        </p>
                      </>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        setStep("capabilities");
                        setRefresh((value) => value + 1);
                      }}
                    >
                      Refresh authoring choices
                    </button>
                    <button type="button" onClick={() => setStep("purpose")}>
                      Back to new draft purpose
                    </button>
                    {step === "capabilities" ? (
                      <button
                        type="button"
                        disabled={
                          !options || options.resource_profiles.length === 0
                        }
                        onClick={() => advance("review")}
                      >
                        Review new draft
                      </button>
                    ) : (
                      <>
                        {reviewed && (
                          <DraftAccessReview
                            settings={reviewed.settings}
                            budget={budget}
                            revision={null}
                            changed={false}
                          />
                        )}
                        <p>
                          Configuration not checked. This draft remains
                          incomplete and is not ready to run.
                        </p>
                        <button
                          type="button"
                          onClick={() => setStep("capabilities")}
                        >
                          Back to new draft capabilities
                        </button>
                        <button
                          type="button"
                          disabled={!options || !reviewed}
                          onClick={save}
                        >
                          Save new draft
                        </button>
                      </>
                    )}
                  </>
                )}
              </fieldset>
            </>
          )}
          {busy && <p role="status">Saving draft…</p>}
          {pending && !busy && (
            <button
              type="button"
              disabled={!isRetryWindowOpen(pending.retryWindow)}
              onClick={() => void submit(pending, true)}
            >
              Retry same agent create
            </button>
          )}
        </>
      )}
    </section>
  );
}

function Quantities({ value }: { value: Record<string, string | number> }) {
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
