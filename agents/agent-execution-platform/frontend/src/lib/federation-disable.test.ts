import { expect, it } from "vitest";
import {
  federationRecord,
  federationMetadata,
} from "../test/federation-fixtures";
import {
  federationDisableCommand,
  freezeDisableCandidate,
  validateFederationDisableResult,
} from "./federation-disable";

const candidate = federationRecord({
  state: "active",
  active_revision: 1,
  first_activated_at: "2026-01-01T00:00:00Z",
});
const location =
  "/v1/tenants/tenant-one/access/identity-providers/provider-one";
const disabled = () => ({
  ...candidate,
  revision: candidate.revision + 1,
  state: "disabled",
  credential: federationMetadata("absent"),
  test_receipt_id: null,
});
it("freezes the exact saved candidate and revision without mutable caller references", () => {
  const value = structuredClone(candidate);
  const frozen = freezeDisableCandidate(value);
  value.display_name = "Changed";
  value.scopes.push("openid");
  expect(frozen).toEqual(candidate);
  expect(Object.isFrozen(frozen.scopes)).toBe(true);
  expect(Object.isFrozen(frozen.credential)).toBe(true);
  expect(federationDisableCommand(frozen)).toEqual({
    expected_revision: candidate.revision,
  });
});
it.each([
  { state: "disabled" },
  { state: "retired" },
  { client_id: null },
  { revision: -1 },
  { revision: Number.MAX_SAFE_INTEGER },
  { active_revision: Number.MAX_SAFE_INTEGER + 1 },
])("rejects an unavailable candidate %j", (fields) =>
  expect(() =>
    federationDisableCommand({ ...candidate, ...fields } as typeof candidate),
  ).toThrow(),
);
it("binds a disable response to the exact successor, identity, history and relative location", () => {
  expect(
    validateFederationDisableResult(disabled(), 200, location, candidate),
  ).toEqual(disabled());
  for (const fields of [
    { tenant_id: "foreign" },
    { identity_provider_id: "other" },
    { revision: candidate.revision },
    { state: "active" },
    { first_activated_at: null },
    { active_revision: 2 },
    { draft_digest: "f".repeat(64) },
    { client_id: "other-client" },
    { scopes: ["openid"] },
    { test_receipt_id: "other-test" },
    { credential: federationMetadata("staged", 2) },
  ])
    expect(() =>
      validateFederationDisableResult(
        { ...disabled(), ...fields },
        200,
        location,
        candidate,
      ),
    ).toThrow();
  for (const status of [201, 202, 204])
    expect(() =>
      validateFederationDisableResult(disabled(), status, location, candidate),
    ).toThrow();
  for (const path of [
    null,
    location + "/",
    location + "?x=1",
    "https://example.invalid" + location,
  ])
    expect(() =>
      validateFederationDisableResult(disabled(), 200, path, candidate),
    ).toThrow();
});
