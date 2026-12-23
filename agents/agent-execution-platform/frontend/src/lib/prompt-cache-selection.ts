import type { CacheContracts } from "./prompt-cache-contracts";
import type {
  ModelConfiguration,
  ModelConfigurationScope,
} from "./model-configurations";
import {
  modelConfigurationPath,
  validateModelConfiguration,
} from "./model-configurations";
import type { createSessionClient } from "./session";

type Option = CacheContracts["PromptCacheOption"];
export type Choice = CacheContracts["PromptCacheChoice"] | null;
type Menu =
  | { state: "unavailable"; reason: string }
  | { state: "not_applicable" }
  | {
      state: "ready";
      entries: { choice: NonNullable<Choice>; text: string }[];
      defaultText: string;
    };

const reasons = {
  cache_qualification_required:
    "Ask a model administrator to check this model before use.",
  cache_policy_denied:
    "Project policy does not permit caching. Check with a model administrator.",
  cache_selection_stale: "Refresh the model and review the current choices.",
  cache_option_unsupported:
    "This model does not support the requested option. Review the model configuration.",
};

const unavailable: Menu = {
  state: "unavailable",
  reason: "Refresh the model configuration before choosing a cache option.",
};

const lifetimes = {
  "30m": "30 minutes",
  "12h": "12 hours",
  "5m": "5 minutes",
  "1h": "1 hour",
  provider_managed: "managed by provider",
  none: "",
};

// Use bounded display text. The API owns provider mappings and policy.
// Do not put raw option identifiers, provider parameters or labels in the DOM.
function caption(option: Option) {
  if (option.mode === "disabled") return option.ttl === "none" ? "Off" : null;
  if (option.ttl === "none") return null;
  if (option.ttl === "provider_managed")
    return "Automatic — managed by provider";
  return "Automatic (" + lifetimes[option.ttl] + ")";
}

// The caller has validated the closed ProjectModelConfiguration response.
export function cacheMenu(view: ModelConfiguration["cache_options"]): Menu {
  if (view.state === "unavailable")
    return view.blocking_code
      ? { state: "unavailable", reason: reasons[view.blocking_code] }
      : unavailable;
  if (view.blocking_code || view.capability_digest?.length !== 64)
    return unavailable;
  if (view.state === "not_applicable") return { state: "not_applicable" };
  if (view.policy_digest?.length !== 64) return unavailable;
  const ids = new Set<string>(),
    labels = new Set<string>();
  const entries = [];
  let defaultText: string | undefined;
  for (const option of view.options) {
    const text = caption(option);
    if (
      !text ||
      !option.option_id.trim() ||
      labels.has(text) ||
      ids.has(option.option_id)
    )
      return unavailable;
    ids.add(option.option_id);
    labels.add(text);
    if (option.option_id === view.default_option_id) defaultText = text;
    entries.push({
      text,
      choice: {
        option_id: option.option_id,
        capability_digest: view.capability_digest,
        policy_digest: view.policy_digest,
      },
    });
  }
  return defaultText ? { state: "ready", entries, defaultText } : unavailable;
}

export function sameChoice(a: Choice, b: Choice) {
  return (
    a === b ||
    Boolean(
      a &&
      b &&
      a.option_id === b.option_id &&
      a.capability_digest === b.capability_digest &&
      a.policy_digest === b.policy_digest,
    )
  );
}

export async function readCacheModel(
  client: ReturnType<typeof createSessionClient>,
  scope: ModelConfigurationScope,
  id: string,
) {
  const response = await client.query(
    ["agent-cache-model", crypto.randomUUID(), id],
    modelConfigurationPath(scope, id),
  );
  const model = validateModelConfiguration(response.value, scope, id);
  if (
    model.state !== "active" ||
    model.revision !== model.active_revision ||
    model.blocking_codes.length
  )
    throw new Error("Model unavailable");
  return model;
}

export function checkSelection(
  model: ModelConfiguration,
  configuration: string,
  choice: Choice,
) {
  const menu = cacheMenu(model.cache_options);
  if (
    model.configuration_id !== configuration ||
    menu.state !== "ready" ||
    (choice !== null &&
      !menu.entries.some((entry) => sameChoice(entry.choice, choice)))
  )
    throw new Error("Review prompt caching");
}
