import type { SpecialistContracts } from "./lib/specialist-contracts";

type Settings = SpecialistContracts["AgentSettings"];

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
      <legend>Requested Safeguards</legend>
      <p>
        Saving these requests grants no access and starts no work. Effective
        access requires configuration checks, qualified capabilities and current
        authorization. Background eligibility does not create a schedule.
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
        destination requests from this draft. Public-web research never enables
        code networking.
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
  );
}
