import type { SpecialistContracts } from "./lib/specialist-contracts";

type Settings = SpecialistContracts["AgentSettings"];

// Form values are intentionally incomplete until the author supplies the
// required references and limits. No deployment/profile defaults are inferred.
export function initialAgentSettings(
  profile: SpecialistContracts["AgentProfile"] | null,
): Settings {
  return {
    name: profile?.name ?? "",
    description: profile?.purpose ?? null,
    instructions: profile?.instructions ?? "",
    examples: [...(profile?.examples ?? [])],
    profile: profile
      ? {
          profile_id: profile.profile_id,
          revision: profile.revision,
          digest: profile.digest,
        }
      : null,
    template_id: profile?.template_id ?? "managed-agent",
    runtime_profile_id: "managed-sdk",
    output_contract_id: profile?.output_contract_id ?? "task-result",
    resource_profile_id: "",
    budget_profile_id: "",
    model_selection: null,
    extension_installation_ids: [],
    reference_selections: [],
    helpers: [],
    tool_selections: [],
    scorer_selection: null,
    safeguards: {
      public_web: "off",
      private_connection_ids: [],
      workspace_files: "none",
      code_execution: "off",
      code_egress: "none",
      code_destination_ids: [],
      external_effects: "none",
      optional_helpers: false,
      max_helpers: 0,
      max_parallel_helpers: 0,
      max_depth: 0,
      max_model_calls: 0,
      max_cost_microunits: 0,
      max_duration_seconds: 0,
      memory: "off",
      background_eligible: false,
    },
  };
}

export function AgentDraftCapabilities({
  settings,
  onChange,
  disabled,
}: {
  settings: Settings;
  onChange: (settings: Settings) => void;
  disabled: boolean;
}) {
  return (
    <fieldset disabled={disabled}>
      <legend>Draft configuration</legend>
      <p>
        Edit the resource and budget references, usage limits and requested
        Safeguards below. Model, tool, helper, connection and destination
        selection controls are not yet available; existing selections are
        preserved.
      </p>
      {(
        [
          ["resource_profile_id", "Resource profile reference"],
          ["budget_profile_id", "Budget profile reference"],
        ] as const
      ).map(([field, label]) => (
        <label key={field}>
          {label}
          <input
            value={settings[field]}
            required
            maxLength={512}
            onChange={(event) =>
              onChange({ ...settings, [field]: event.target.value })
            }
          />
        </label>
      ))}
      <p>
        Enter references from your deployment configuration. Saving retains
        these as unchecked draft intent.
      </p>
      {(
        [
          ["max_model_calls", "Maximum model calls", 10000],
          ["max_cost_microunits", "Maximum cost (microunits)", 1000000000],
          ["max_duration_seconds", "Maximum duration (seconds)", 604800],
        ] as const
      ).map(([field, label, maximum]) => (
        <label key={field}>
          {label}
          <input
            type="number"
            min={1}
            max={maximum}
            step={1}
            required
            value={settings.safeguards[field] || ""}
            onChange={(event) =>
              onChange({
                ...settings,
                safeguards: {
                  ...settings.safeguards,
                  [field]: event.target.valueAsNumber || 0,
                },
              })
            }
          />
        </label>
      ))}
      <fieldset>
        <legend>Requested Safeguards</legend>
        <p>
          Saving these requests grants no access and starts no work. Effective
          access requires configuration checks, qualified capabilities and
          current authorization. Background eligibility does not create a
          schedule.
        </p>
        {(
          [
            [
              "public_web",
              "Public-web research request",
              [
                ["off", "Off"],
                ["governed", "Governed web"],
              ],
            ],
            [
              "workspace_files",
              "Work files request",
              [
                ["none", "None"],
                ["read_selected", "Read selected"],
                ["write_selected", "Edit selected"],
              ],
            ],
            [
              "code_execution",
              "Code execution request",
              [
                ["off", "Off"],
                ["isolated", "Isolated"],
              ],
            ],
            [
              "external_effects",
              "External changes request",
              [
                ["none", "None"],
                ["propose", "Propose"],
                ["authorized", "Perform authorized actions"],
              ],
            ],
            [
              "memory",
              "Project memory request",
              [
                ["off", "Off"],
                ["project_scoped", "Project scoped"],
              ],
            ],
          ] as const
        ).map(([field, label, choices]) => (
          <label key={field}>
            {label}
            <select
              value={settings.safeguards[field]}
              onChange={(event) => {
                const choice = choices.find(
                  ([value]) => value === event.target.value,
                );
                if (!choice) return;
                onChange({
                  ...settings,
                  safeguards: {
                    ...settings.safeguards,
                    [field]: choice[0],
                    ...(field === "code_execution" && choice[0] === "off"
                      ? {
                          code_egress: "none" as const,
                          code_destination_ids: [],
                        }
                      : {}),
                  },
                });
              }}
            >
              {choices.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </label>
        ))}
        <p>
          Turning code execution off also clears code internet access and
          destination requests from this draft. Public-web research never
          enables code networking.
        </p>
        <label>
          <input
            type="checkbox"
            checked={settings.safeguards.background_eligible}
            onChange={(event) =>
              onChange({
                ...settings,
                safeguards: {
                  ...settings.safeguards,
                  background_eligible: event.target.checked,
                },
              })
            }
          />
          Request background eligibility
        </label>
      </fieldset>
    </fieldset>
  );
}
