import { useEffect, useId, useState } from "react";
import type { ModelConfiguration } from "./lib/model-configurations";
import type { SpecialistContracts } from "./lib/specialist-contracts";
import type { SessionView } from "./lib/contracts";
import type { createSessionClient } from "./lib/session";
import {
  cacheMenu,
  readCacheModel,
  sameChoice,
} from "./lib/prompt-cache-selection";
import type { Choice } from "./lib/prompt-cache-selection";

type Agent = SpecialistContracts["AgentDefinition"];
type Observation = {
  agent: Agent;
  session: SessionView;
  model: ModelConfiguration | null;
};

export function useAgentCacheModel(
  client: ReturnType<typeof createSessionClient>,
  session: SessionView,
  agent: Agent | null,
  enabled: boolean,
) {
  const [result, setResult] = useState<Observation | null>(null);
  const [refresh, setRefresh] = useState(0);
  const id = agent?.settings.model_selection?.configuration_id;
  const access = Boolean(
    enabled &&
    id &&
    agent &&
    session.access_state === "active" &&
    agent.tenant_id === session.tenant_id &&
    agent.application_project_id ===
      session.project_permissions?.application_project_id &&
    session.project_permissions.permissions.includes("project.models.read"),
  );
  useEffect(() => {
    setResult(null);
    if (!access || !agent || !id) return;
    let current = true;
    const scope = {
      tenant: agent.tenant_id,
      project: agent.application_project_id,
    };
    void readCacheModel(client, scope, id).then(
      (model) => {
        if (current) setResult({ agent, session, model });
      },
      () => {
        if (current) setResult({ agent, session, model: null });
      },
    );
    return () => {
      current = false;
    };
  }, [client, session, access, agent, id, refresh]);
  return {
    access,
    model:
      access && result?.agent === agent && result?.session === session
        ? result.model
        : undefined,
    invalidate() {
      if (agent) setResult({ agent, session, model: null });
    },
    reload() {
      setResult(null);
      setRefresh((n) => n + 1);
    },
  };
}

function Details() {
  return (
    <details>
      <summary>How prompt caching works</summary>
      <p>
        Reuse can reduce processing for repeated input. Savings vary and writing
        to a cache may cost extra. The full prompt still counts toward the
        context limit.
      </p>
      <p>
        The reuse period does not guarantee deletion. Check the provider’s
        isolation and retention terms before sending sensitive data. Missing
        usage counts do not prove a cache miss or a saving.
      </p>
    </details>
  );
}

export function ModelCacheSummary({ model }: { model: ModelConfiguration }) {
  const menu = cacheMenu(model.cache_options);
  if (menu.state === "not_applicable")
    return <p>Prompt caching: Not applicable</p>;
  if (menu.state === "unavailable")
    return (
      <>
        <p>
          Prompt caching:{" "}
          {model.cache_options.blocking_code === "cache_qualification_required"
            ? "Not checked"
            : "Unavailable"}
        </p>
        <p>{menu.reason}</p>
      </>
    );
  return (
    <>
      <p>Prompt caching: {menu.defaultText}</p>
      {menu.entries.length > 1 ? (
        <ul aria-label="Permitted cache options">
          {menu.entries.map(({ text }) => (
            <li key={text}>
              {text}
              {text === menu.defaultText ? " (default)" : ""}
            </li>
          ))}
        </ul>
      ) : null}
      <Details />
    </>
  );
}

export function AgentPromptCaching({
  model,
  reload,
  value,
  change,
  disabled,
  review,
}: {
  model: ModelConfiguration | null | undefined;
  reload: () => void;
  value: Choice;
  change: (value: Choice) => void;
  disabled: boolean;
  review: boolean;
}) {
  const id = useId(),
    hint = useId();
  if (model === undefined) return <p role="status">Checking prompt caching…</p>;
  if (!model)
    return (
      <p>
        Prompt caching: Unavailable. Check access to the active model before
        changing this setting.
        {!review && (
          <button type="button" disabled={disabled} onClick={reload}>
            Check current model
          </button>
        )}
      </p>
    );
  const menu = cacheMenu(model.cache_options);
  if (menu.state === "unavailable")
    return <p>Prompt caching: Unavailable. {menu.reason}</p>;
  if (menu.state === "not_applicable" && value === null)
    return <p>Prompt caching: Not applicable</p>;
  const selected =
    menu.state === "ready"
      ? menu.entries.findIndex((e) => sameChoice(e.choice, value))
      : -1;
  if (value !== null && selected === -1)
    return (
      <p role="alert">
        The saved caching choice is out of date. Review the current model before
        replacing it.{" "}
        {menu.state === "ready" && !review && (
          <button
            type="button"
            disabled={disabled}
            onClick={() => change(null)}
          >
            Use current default — {menu.defaultText}
          </button>
        )}
      </p>
    );
  if (menu.state !== "ready") return null;
  const inherited = "Use model default — " + menu.defaultText;
  return (
    <section aria-label="Model caching">
      <p>
        {model.configuration_id} · revision {model.revision}
      </p>
      {review || menu.entries.length === 1 ? (
        <>
          <p>
            Prompt caching:{" "}
            {selected === -1
              ? review
                ? inherited
                : menu.defaultText
              : menu.entries[selected].text}
          </p>
          {menu.entries.length === 1 && (
            <p>
              This is the only permitted choice. Other lifetimes and modes are
              unavailable.
            </p>
          )}
        </>
      ) : (
        <>
          <label htmlFor={id}>Prompt caching</label>
          <select
            id={id}
            aria-describedby={hint}
            disabled={disabled}
            value={String(selected)}
            onChange={(event) => {
              const key = event.currentTarget.value;
              if (key === "-1") change(null);
              else {
                const entry = menu.entries.find(
                  (_, index) => String(index) === key,
                );
                if (entry) change(entry.choice);
              }
            }}
          >
            <option value="-1">{inherited}</option>
            {menu.entries.map(({ text }, index) => (
              <option key={text} value={index}>
                {text}
              </option>
            ))}
          </select>
          <p id={hint}>
            Automatic caching can reuse repeated input. The model default can
            change for future runs. Choose a specific option to request it for
            this model.
          </p>
        </>
      )}
      <Details />
    </section>
  );
}
