import { expect, it } from "vitest";
import {
  ticketCancellationBody,
  validateTicketCancellation,
} from "./support-tickets";
import { createOutcomeRegistry } from "./session-outcomes";
import { nativeSession } from "../test/native-profile-fixtures";

const target = {
  case_id: "case-one",
  generation: 1,
  objective_revision: 3,
  run_id: null,
};
const command = {
  schema_version: 1,
  command_id: "cancel-one",
  case_id: target.case_id,
  generation: 1,
  run_id: null,
  workflow_binding_id: "binding-one",
  sequence: 4,
  status: "received",
  projection_version: 0,
};
const receipt = {
  command,
  cancellation_generation: 1,
  fence_committed: true,
  cleanup_pending: true,
  admitted_effects_may_complete: true,
};
const location = "/v1/commands/cancel-one";
const origin = "https://example.invalid";

it("binds the reason to the reviewed generation and objective revision", () => {
  expect(ticketCancellationBody("Stop this ticket", target)).toEqual({
    reason: "Stop this ticket",
    generation: 1,
    expected_objective_revision: 3,
  });
  for (const reason of ["", "\u0000", "\ud800", "x".repeat(16001)])
    expect(() => ticketCancellationBody(reason, target)).toThrow();
  expect(() =>
    ticketCancellationBody("Stop", { ...target, generation: 2 }),
  ).toThrow();
  expect(() =>
    ticketCancellationBody("Stop", { ...target, run_id: "run-one" }),
  ).toThrow();
});

it("accepts only the exact received cancellation contract and Location", () => {
  for (const path of [location, origin + location])
    expect(
      validateTicketCancellation(202, receipt, path, origin, target),
    ).toEqual(receipt);
});

it.each([
  { cleanup_pending: false },
  { fence_committed: false },
  { cancellation_generation: 2 },
  { admitted_effects_may_complete: false },
  { unknown: true },
  { command: { ...command, case_id: "foreign-case" } },
  { command: { ...command, generation: 2 } },
  { command: { ...command, run_id: "run-one" } },
  { command: { ...command, status: "applied" } },
  { command: { ...command, sequence: 1 } },
  { command: { ...command, projection_version: 1 } },
  { command: { ...command, sequence: Number.MAX_SAFE_INTEGER + 1 } },
])("rejects unsupported or unrelated cancellation evidence %j", (change) => {
  expect(() =>
    validateTicketCancellation(
      202,
      { ...receipt, ...change },
      location,
      origin,
      target,
    ),
  ).toThrow();
});

it.each([
  null,
  location + "?x=1",
  "https://foreign.invalid" + location,
  "/v1/commands/other",
])("rejects an uncorrelated Location %s", (path) =>
  expect(() =>
    validateTicketCancellation(202, receipt, path, origin, target),
  ).toThrow(),
);

it("does not infer admission from another HTTP status", () => {
  expect(() =>
    validateTicketCancellation(200, receipt, location, origin, target),
  ).toThrow();
});

it("retains a scoped cancellation barrier through refresh and settles only its operation", () => {
  let session = nativeSession(["project.view", "case.read", "task.cancel"]);
  const outcomes = createOutcomeRegistry(() => session);
  const attempt = outcomes.beginCaseCancellation(
    "case-one",
    1,
    3,
    crypto.randomUUID(),
  );
  expect(outcomes.caseCancellation("case-one", 1)).toBe(attempt);
  expect(outcomes.caseCancellation("other-case", 1)).toBeNull();
  expect(outcomes.caseCancellation("case-one", 2)).toBeNull();
  outcomes.settleCaseCancellation(Symbol(), true);
  expect(outcomes.caseCancellation("case-one", 1)?.state).toBe("unconfirmed");
  session = structuredClone(session);
  session.project_permissions!.permissions = [
    "project.view",
    "case.read",
    "chat.use",
    "case.contribute",
  ];
  expect(outcomes.caseCancellation("case-one", 1)).toBe(attempt);
  outcomes.settleCaseCancellation(attempt.operation, true);
  outcomes.settleCaseCancellation(attempt.operation, false);
  expect(outcomes.caseCancellation("case-one", 1)?.state).toBe("received");
  session.principal_id = "other-person";
  expect(outcomes.caseCancellation("case-one", 1)).toBeNull();
});

it("requires cancellation permission for a fresh operation and preserves existing uncertainty", () => {
  const session = nativeSession(["project.view", "case.read"]);
  const outcomes = createOutcomeRegistry(() => session);
  expect(() =>
    outcomes.beginCaseCancellation("case-one", 1, 1, crypto.randomUUID()),
  ).toThrow();
  session.project_permissions!.permissions.push("task.cancel");
  const attempt = outcomes.beginCaseCancellation(
    "case-one",
    1,
    1,
    crypto.randomUUID(),
  );
  expect(() =>
    outcomes.beginCaseCancellation("case-one", 1, 1, crypto.randomUUID()),
  ).toThrow();
  outcomes.settleCaseCancellation(attempt.operation, false);
  expect(outcomes.caseCancellation("case-one", 1)).toBeNull();
});
