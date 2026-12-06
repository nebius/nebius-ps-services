import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { AgentDraftCapabilities } from "./AgentDraftCapabilities";
import type { SpecialistContracts } from "./lib/specialist-contracts";

type Settings = SpecialistContracts["AgentSettings"];
function initialAgentSettings(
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

afterEach(cleanup);

function editor(initial: Settings, disabled = false) {
  let observed = initial;
  function Editor() {
    const [settings, setSettings] = useState(initial);
    return (
      <AgentDraftCapabilities
        settings={settings}
        disabled={disabled}
        onChange={(next) => {
          observed = next;
          setSettings(next);
        }}
      />
    );
  }
  render(<Editor />);
  return () => observed;
}

it("edits independent requested ceilings without selecting tools or granting access", () => {
  const initial = initialAgentSettings(null);
  const before = structuredClone(initial);
  const observed = editor(initial);
  for (const [label, value] of [
    ["Public-web research request", "governed"],
    ["Work files request", "write_selected"],
    ["Code execution request", "isolated"],
    ["External changes request", "propose"],
    ["Project memory request", "project_scoped"],
  ])
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  fireEvent.click(screen.getByLabelText("Request background eligibility"));
  expect(observed().safeguards).toEqual({
    ...before.safeguards,
    public_web: "governed",
    workspace_files: "write_selected",
    code_execution: "isolated",
    external_effects: "propose",
    memory: "project_scoped",
    background_eligible: true,
  });
  expect({ ...observed(), safeguards: before.safeguards }).toEqual(before);
  expect(initial).toEqual(before);
  expect(
    screen.getByText(/Saving these requests grants no access/),
  ).toBeInTheDocument();
});

it("turning code off clears only its dependent networking requests", () => {
  const initial = initialAgentSettings(null);
  initial.safeguards = {
    ...initial.safeguards,
    public_web: "governed",
    code_execution: "isolated",
    code_egress: "allowlisted",
    code_destination_ids: ["destination-one"],
    private_connection_ids: ["connection-one"],
  };
  const observed = editor(initial);
  fireEvent.change(screen.getByLabelText("Code execution request"), {
    target: { value: "off" },
  });
  expect(observed().safeguards).toEqual({
    ...initial.safeguards,
    code_execution: "off",
    code_egress: "none",
    code_destination_ids: [],
  });
  expect(initial.safeguards.code_destination_ids).toEqual(["destination-one"]);
  expect(
    screen.getByText(/Turning code execution off also clears/),
  ).toBeInTheDocument();
});

it("preserves saved off ceilings and disables edits when authoring is unavailable", () => {
  const initial = initialAgentSettings(null);
  editor(initial, true);
  for (const label of [
    "Public-web research request",
    "Work files request",
    "Code execution request",
    "External changes request",
    "Project memory request",
    "Request background eligibility",
  ])
    expect(screen.getByLabelText(label)).toBeDisabled();
  expect(screen.getByLabelText("Public-web research request")).toHaveValue(
    "off",
  );
  expect(screen.getByLabelText("Code execution request")).toHaveValue("off");
  expect(
    screen.getByLabelText("Request background eligibility"),
  ).not.toBeChecked();
});
