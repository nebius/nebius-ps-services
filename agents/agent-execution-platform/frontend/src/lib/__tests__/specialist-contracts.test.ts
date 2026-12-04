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
      const value: unknown = structuredClone(call.value);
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
