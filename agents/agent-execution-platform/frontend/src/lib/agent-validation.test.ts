import { expect, it } from "vitest";
import platform from "../../../docs/contracts/fixtures/platform.json";
import {
  agentBlockerText,
  agentCheckBlockers,
  agentCheckCommand,
  canCheckAgent,
  checkedAgentResult,
} from "./agent-validation";
import { validateSpecialistContract } from "./specialist-contracts";
import type { SpecialistContracts } from "./specialist-contracts";

type Agent = SpecialistContracts["AgentDefinition"];
function original(): Agent {
  return {
    agent_definition_id: "agent-one",
    tenant_id: "tenant-one",
    application_project_id: "project-one",
    revision: 2,
    active_revision: 1,
    candidate_digest: "a".repeat(64),
    state: "draft",
    settings: validateSpecialistContract(
      "AgentSettings",
      structuredClone(
        platform.schemas.find((row) => row.name === "general-agent-settings")
          ?.value,
      ),
    ),
    blocking_codes: ["configuration_not_checked"],
    created_at: "2026-01-01T00:00:00Z",
  };
}
const checked = (value: Agent): Agent => ({
  ...structuredClone(value),
  blocking_codes: ["model_authority_unavailable"],
});

it("builds the closed saved-head command without changing inputs or adding capability facts", () => {
  const value = original(),
    before = structuredClone(value);
  expect(agentCheckCommand(value)).toEqual({
    expected_revision: 2,
    candidate_digest: "a".repeat(64),
  });
  expect(value).toEqual(before);
});

it.each(["draft", "validated"] as const)(
  "allows a saved %s candidate distinct from its active predecessor",
  (state) => {
    expect(canCheckAgent({ ...original(), state })).toBe(true);
  },
);

it.each([0, -1, 1.5, Number.MAX_SAFE_INTEGER + 1, NaN, Infinity])(
  "rejects unsafe saved revision %s",
  (revision) => {
    expect(() => agentCheckCommand({ ...original(), revision })).toThrow();
  },
);

it.each(["active", "disabled", "blocked"] as const)(
  "rejects an ineligible saved %s head",
  (state) => {
    expect(() => agentCheckCommand({ ...original(), state })).toThrow();
  },
);

it("rejects the current active revision", () => {
  expect(() =>
    agentCheckCommand({ ...original(), active_revision: 2 }),
  ).toThrow();
});

it("accepts all seven sorted blocker reasons as a draft without mutating either record", () => {
  const before = original(),
    result = checked(before);
  result.blocking_codes = Object.keys(agentCheckBlockers).sort();
  const snapshot = structuredClone([before, result]);
  expect(checkedAgentResult(200, result, before)).toEqual(result);
  expect([before, result]).toEqual(snapshot);
});

it.each([
  ["tenant_id", "other"],
  ["application_project_id", "other"],
  ["agent_definition_id", "other"],
  ["revision", 3],
  ["active_revision", null],
  ["candidate_digest", "b".repeat(64)],
  ["created_at", "2026-02-01T00:00:00Z"],
  ["state", "validated"],
] as const)(
  "rejects a check response that changes immutable %s",
  (field, value) => {
    const before = original();
    expect(() =>
      checkedAgentResult(200, { ...checked(before), [field]: value }, before),
    ).toThrow();
  },
);

it("rejects rewritten settings and private receipt envelopes", () => {
  const before = original(),
    result = checked(before);
  result.settings.name = "Different settings";
  expect(() => checkedAgentResult(200, result, before)).toThrow();
  expect(() =>
    checkedAgentResult(200, { record: checked(before), check: {} }, before),
  ).toThrow();
});

it.each([201, 202, 204])(
  "does not settle a schema-valid response with status %s",
  (status) => {
    const value = original();
    expect(() => checkedAgentResult(status, checked(value), value)).toThrow();
  },
);

it.each(
  [
    [],
    ["configuration_unavailable"],
    ["model_authority_unavailable", "model_authority_unavailable"],
    ["model_authority_unavailable", "configuration_unavailable"],
    ["configuration_not_checked", "model_authority_unavailable"],
    ["model_authority_unavailable", "unknown-provider-secret"],
  ].map((blocking_codes) => ({ blocking_codes })),
)(
  "rejects missing, duplicate, unsorted or undeclared blocker set $blocking_codes",
  ({ blocking_codes }) => {
    const value = original();
    expect(() =>
      checkedAgentResult(200, { ...checked(value), blocking_codes }, value),
    ).toThrow();
  },
);

it("never exposes arbitrary server blocker text", () => {
  expect(agentBlockerText("secret-private-url")).toBe(
    "An additional configuration issue needs review.",
  );
  expect(agentBlockerText("configuration_not_checked")).toBe(
    "This saved configuration has not been checked.",
  );
  for (const [code, text] of Object.entries(agentCheckBlockers))
    expect(agentBlockerText(code)).toBe(text);
});
