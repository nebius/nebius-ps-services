// @vitest-environment node
/** Closed inputs only; no public mount, operator grant or activation. */
import Ajv2020 from "ajv/dist/2020";
import { expect, expectTypeOf, it } from "vitest";
import type { operations } from "../generated/api";
import schema from "../generated/runtime.schema.json";

type Platform =
  operations["platform_activate_federation"]["requestBody"]["content"]["application/json"];
type Tenant =
  operations["activate_federation"]["requestBody"]["content"]["application/json"];
const ajv = new Ajv2020({ strict: false, coerceTypes: false });
const platform = ajv.compile({
  ...schema,
  $ref: "#/$defs/PlatformFederationActivate",
});
const tenant = ajv.compile({ ...schema, $ref: "#/$defs/FederationActivate" });
const body = (reason: unknown) => ({
  expected_revision: 3,
  expected_active_revision: null,
  test_receipt_id: "test-example",
  reason,
});

it("binds the new platform request while preserving the tenant operation type", () => {
  expectTypeOf<Platform>().toEqualTypeOf<{
    expected_revision: number;
    expected_active_revision: number | null;
    test_receipt_id: string;
    reason: string;
  }>();
  expectTypeOf<keyof Tenant>().toEqualTypeOf<
    "expected_revision" | "expected_active_revision" | "test_receipt_id"
  >();
});

it.each([
  "x",
  "x".repeat(512),
  "😀".repeat(512),
  " \tApproved\n ",
  "e\u0301",
  "é",
  "\u001c",
  "\ufeff",
])("accepts exact scalar text without normalization: %j", (reason) => {
  const input = body(reason);
  const original = JSON.stringify(input);
  expect(platform(input)).toBe(true);
  expect(JSON.stringify(input)).toBe(original);
  expect(input.reason).toBe(reason);
});

it.each([
  "",
  "x".repeat(513),
  "😀".repeat(513),
  "\u0000",
  "approved\u0000",
  "\ud800",
  "\udfff",
  "a\ud800b",
  null,
  true,
  1,
  [],
])("rejects invalid scalar or shape input: %j", (reason) => {
  expect(platform(body(reason))).toBe(false);
});

it.each([
  0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x20, 0x85, 0xa0, 0x1680, 0x2000, 0x2001,
  0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a,
  0x2028, 0x2029, 0x202f, 0x205f, 0x3000,
])("rejects each declared whitespace scalar alone: %i", (point) => {
  expect(platform(body(String.fromCodePoint(point)))).toBe(false);
});

it("decodes an escaped surrogate pair as one scalar while rejecting lone halves", () => {
  const scalar: unknown = JSON.parse('"\\ud83d\\ude00"');
  expect(platform(body(scalar))).toBe(true);
  expect(platform(body(JSON.parse('"\\ud83d"')))).toBe(false);
});

it("keeps both request shapes closed and reason mandatory only for platform", () => {
  const input = body("Approved");
  const { reason: _reason, ...original } = input;
  expect(platform(original)).toBe(false);
  expect(tenant(original)).toBe(true);
  expect(tenant(input)).toBe(false);
  expect(platform({ ...input, authorized: true })).toBe(false);
  expect(platform({ ...input, expected_revision: true })).toBe(false);
  expect(platform({ ...input, expected_active_revision: -1 })).toBe(false);
});
