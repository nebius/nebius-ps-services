/// <reference types="node" />
// @vitest-environment node
/** Independent foundation shape oracle; no runtime or provider admission. */
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";

type ObjectValue = Record<string, unknown>;
type Call = {
  boundary: "contract" | "input" | "result";
  selector: string;
  value: unknown;
  accepted: boolean;
};
type Case = { id: string; consumer: string; calls: Call[] };

// These frozen positive TaskLaunch calls predate the required model-call bound.
// Supply one explicit synthetic call only after matching the complete old input.
const currentBudgetCalls = new Map([
  [
    "S21-SCHEMA-26-VALID--single",
    "08e1d228074315cd40dc7b9103422a8557d500a2b443d65079ba092d56a689d1",
  ],
  [
    "S21-ALIAS-07-launch-match--decision-advisor",
    "08e1d228074315cd40dc7b9103422a8557d500a2b443d65079ba092d56a689d1",
  ],
  [
    "S21-ALIAS-07-launch-match--troubleshooter",
    "aa6f849326e3baee105a9c152cc0171ef2fe7f1dd5bc907a946d947246e4fa24",
  ],
  [
    "S21-ALIAS-07-launch-match--judge",
    "fc8c0170e215a1e2fab6cabcb22f5b49deaf90909b831b029556a7e1ebe7116a",
  ],
  [
    "S21-JOINS-01-binding-reference--launch_valid",
    "08e1d228074315cd40dc7b9103422a8557d500a2b443d65079ba092d56a689d1",
  ],
]);

function currentBudgetValue(identifier: string, call: Call): ObjectValue {
  const expected = currentBudgetCalls.get(identifier);
  const actual = createHash("sha256")
    .update(JSON.stringify(call))
    .digest("hex");
  if (expected === undefined || actual !== expected)
    throw new Error("Unrecognized historical budget call");
  const value = object(structuredClone(call.value));
  object(value.budget).max_model_calls = 1;
  return value;
}

// Keep the historical corpus immutable. Only these complete calls receive the
// current correlation field, as synthetic shape data without command authority.
const currentSupportCalls = new Map([
  [
    "S21-JOINS-04-support-link--support_with_case",
    "eb900a54101adf0a02d8b6eebbadb282c054dd34e322339fbc6108c8da6907a5",
  ],
  [
    "S21-JOINS-04-support-link--general_with_case",
    "2c5557f237369e04ae683942ff6d78cc0dd68fa3335b9d9187cf36ca95eaf213",
  ],
]);

function currentSupportValue(identifier: string, call: Call): ObjectValue {
  const expected = currentSupportCalls.get(identifier);
  const actual = createHash("sha256")
    .update(JSON.stringify(call))
    .digest("hex");
  if (expected === undefined || actual !== expected)
    throw new Error("Unrecognized historical support call");
  const value = object(structuredClone(call.value));
  object(value.support_case).admission_command_id =
    "s21-synthetic-investigate-command";
  return value;
}

function supportCompositionControls(identifier: string, call: Call): void {
  const before = structuredClone(call);
  expect(() => currentSupportValue("unrecognized-vector", call)).toThrow(
    "Unrecognized historical support call",
  );
  for (const other of currentSupportCalls.keys()) {
    if (other !== identifier)
      expect(() => currentSupportValue(other, call)).toThrow(
        "Unrecognized historical support call",
      );
  }
  for (const [field, replacement] of [
    ["admission_command_id", "caller-supplied-command"],
    ["case_generation", true],
    ["case_id", "another-case"],
    ["unexpected", "not-permitted"],
  ] as const) {
    const changed = structuredClone(call);
    object(object(changed.value).support_case)[field] = replacement;
    expect(() => currentSupportValue(identifier, changed)).toThrow(
      "Unrecognized historical support call",
    );
  }
  expect(call).toStrictEqual(before);
}

function object(value: unknown): ObjectValue {
  if (value === null || typeof value !== "object" || Array.isArray(value))
    throw new Error("Malformed independent oracle object");
  return value as ObjectValue;
}

function checkPublicError(error: unknown, seen = new Set<unknown>()): void {
  if (seen.has(error)) return;
  seen.add(error);
  const marker = "S21_SYNTHETIC_VALUE_MUST_NOT_APPEAR";
  expect(String(error)).not.toContain(marker);
  if (error !== null && typeof error === "object") {
    for (const key of ["message", "stack", "cause"]) {
      if (key in error) checkPublicError(Reflect.get(error, key), seen);
    }
  }
}

const corpusBytes = readFileSync(
  fileURLToPath(
    new URL("../../../../tests/slice021/corpus.json", import.meta.url),
  ),
);
if (
  createHash("sha256").update(corpusBytes).digest("hex") !==
  "44d26badca0bc48ac72de496c1385e0b6a76419eba942b76c843e7346b0dd2e0"
)
  throw new Error("Frozen independent corpus differs");
const corpus = object(JSON.parse(corpusBytes.toString("utf8")));
if (
  corpus.schema !== "aep/specialist-contract-corpus-v1" ||
  !Array.isArray(corpus.wire_cases) ||
  !Array.isArray(corpus.vectors)
)
  throw new Error("Missing declared case inventory");
const cases: Case[] = corpus.wire_cases
  .map((entry: unknown) => {
    const row = object(entry);
    if (
      typeof row.id !== "string" ||
      typeof row.consumer !== "string" ||
      !Array.isArray(row.calls) ||
      row.calls.length === 0
    )
      throw new Error("Malformed independent vector");
    const calls: Call[] = row.calls.map((entry: unknown) => {
      const call = object(entry);
      if (
        !["contract", "input", "result"].includes(String(call.boundary)) ||
        typeof call.selector !== "string" ||
        typeof call.accepted !== "boolean" ||
        !Object.hasOwn(call, "value") ||
        Object.keys(call).sort().join(",") !==
          "accepted,boundary,selector,value"
      )
        throw new Error("Malformed independent call");
      return call as Call;
    });
    return { id: row.id, consumer: row.consumer, calls };
  })
  .filter((row) => ["frontend", "backend_and_frontend"].includes(row.consumer));
if (cases.length !== 168 || new Set(cases.map((row) => row.id)).size !== 168)
  throw new Error("Wrong framework vector selection");

for (const row of cases) {
  it(row.id, async () => {
    // The original generator and consumer are loaded only in the test body.
    // Absent production code produces an executed RED, not a skipped node.
    const modulePath = "../specialist-contracts";
    const owner: typeof import("../specialist-contracts") = await import(
      /* @vite-ignore */ modulePath
    );
    for (const call of row.calls) {
      let value: unknown = structuredClone(call.value);
      if (currentBudgetCalls.has(row.id)) {
        const original = structuredClone(call);
        expect(() =>
          owner.validateSpecialistContract("TaskLaunch", value),
        ).toThrow();
        expect(() => currentBudgetValue("unknown-vector", call)).toThrow();
        const changed = structuredClone(call);
        object(object(changed.value).budget).max_model_calls = 1;
        expect(() => currentBudgetValue(row.id, changed)).toThrow();
        value = currentBudgetValue(row.id, call);
        for (const bound of [0, true, 10001]) {
          const invalid = object(structuredClone(value));
          object(invalid.budget).max_model_calls = bound;
          expect(() =>
            owner.validateSpecialistContract("TaskLaunch", invalid),
          ).toThrow();
        }
        expect(call).toStrictEqual(original);
      }
      if (currentSupportCalls.has(row.id)) {
        supportCompositionControls(row.id, call);
        const missingId = structuredClone(value);
        expect(() =>
          owner.validateSpecialistContract("RunCreate", value),
        ).toThrow();
        expect(value).toStrictEqual(missingId);
        value = currentSupportValue(row.id, call);
        const withValidReference = object(structuredClone(value));
        withValidReference.entry_point = "support_agent";
        withValidReference.workspace = null;
        expect(
          owner.validateSpecialistContract("RunCreate", withValidReference),
        ).toBe(withValidReference);
        if (object(value).entry_point === "project_run") {
          const withoutCase = object(structuredClone(value));
          withoutCase.support_case = null;
          expect(
            owner.validateSpecialistContract("RunCreate", withoutCase),
          ).toBe(withoutCase);
        }
      }
      const before: unknown = structuredClone(value);
      const validator =
        call.boundary === "contract"
          ? owner.validateSpecialistContract
          : call.boundary === "input"
            ? owner.validateSpecialistInput
            : owner.validateSpecialistResult;
      // This is deliberately the runtime boundary, including unknown selectors
      // which cannot be represented by the successful TypeScript name union.
      const invoke = (): unknown =>
        Reflect.apply(validator, undefined, [call.selector, value]);
      try {
        if (call.accepted) expect(invoke()).toBe(value);
        else {
          let rejected = false;
          try {
            invoke();
          } catch (error: unknown) {
            rejected = true;
            checkPublicError(error);
          }
          expect(rejected).toBe(true);
        }
      } finally {
        expect(value).toStrictEqual(before);
      }
    }
  });
}
