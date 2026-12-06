// @vitest-environment node
/** Canonical conversation schema only; no new runtime root or application grant. */
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { expect, expectTypeOf, it } from "vitest";
import schema from "../../../../docs/contracts/schemas/domain.schema.json";
import type { components } from "../generated/api";

const ajv = new Ajv2020({ strict: false, coerceTypes: false });
addFormats(ajv);
const validate = ajv.compile({
  ...schema,
  $ref: "#/$defs/ConversationMessage",
});
const message = (changes: Record<string, unknown> = {}) => ({
  message_id: "message-example",
  revision_id: "revision-example",
  case_id: "case-example",
  generation: 1,
  sequence: 1,
  created_at: "2026-12-04T00:00:00Z",
  author_kind: "human",
  content_status: "available",
  content: "Additional information",
  resource_ids: [],
  run_id: null,
  ...changes,
});

it("accepts a Case message before a Run exists", () => {
  const input = message();
  expect(validate(input)).toBe(true);
  expect(input.run_id).toBeNull();
  expectTypeOf<
    components["schemas"]["ConversationMessage"]["run_id"]
  >().toEqualTypeOf<string | null>();
});

it.each([
  { run_id: "run-example" },
  { case_id: null, generation: null, run_id: "run-example" },
  { case_id: "c".repeat(512), run_id: "r".repeat(512) },
  { content_status: "redacted", content: null },
  { content_status: "deleted", content: null },
])("preserves valid existing identity/privacy shape %j", (changes) => {
  expect(validate(message(changes))).toBe(true);
});

it.each([
  { case_id: null, generation: null },
  { case_id: null, generation: 1 },
  { case_id: null, generation: 1, run_id: "run-example" },
  { case_id: null, generation: null, run_id: "" },
  { generation: null },
  { generation: 0 },
  { generation: -1 },
  { generation: 1.5 },
  { generation: true },
  { generation: "1" },
  { case_id: "" },
  { case_id: "c".repeat(513) },
  { case_id: false },
  { run_id: "" },
  { run_id: "r".repeat(513) },
  { run_id: false },
  { run_id: 1 },
  { run_id: {} },
  { content_status: "available", content: null },
  { content_status: "redacted", content: "private" },
  { content_status: "deleted", resource_ids: ["protected-resource"] },
  { content_status: "redacted", content: null, resource_ids: ["protected"] },
  { message_id: "" },
  { revision_id: "" },
  { sequence: 0 },
  { authorized: true },
])("rejects malformed scope or private placeholder %j", (changes) => {
  expect(validate(message(changes))).toBe(false);
});

it.each(Object.keys(message()))("keeps %s required", (field) => {
  const input: Record<string, unknown> = message();
  delete input[field];
  expect(validate(input)).toBe(false);
});
