import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import {
  AgentDraftCapabilities,
  initialAgentSettings,
} from "./AgentDraftCapabilities";
import type { SpecialistContracts } from "./lib/specialist-contracts";

type Settings = SpecialistContracts["AgentSettings"];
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

it("keeps new draft ceilings off and disables edits when authoring is unavailable", () => {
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
