import { expect, it } from "vitest";
import {
  credentialSubmission,
  credentialOperationPath,
  federationPath,
  reconcileGeneration,
  reconcilePath,
  validateFederation,
  federationTestPath,
  sensitiveSignInPath,
  validateFederationTestReceipt,
  sameFederationTestCandidate,
  federationActivationCommand,
  federationActivationResource,
  sameFederationActivationCandidate,
  validateFederationActivationReceipt,
  ordinaryFederationSignInPath,
} from "./federation";
import {
  federationRecord,
  federationSession,
} from "../test/federation-fixtures";
const base = federationPath("tenant-one", "provider-one");
it("accepts only the exact relative current-scope reconcile path", () => {
  expect(
    reconcileGeneration(
      `${base}/credentials/21/reconcile`,
      "tenant-one",
      "provider-one",
    ),
  ).toBe(21);
  expect(reconcilePath("tenant-one", "provider-one", 21)).toBe(
    `${base}/credentials/21/reconcile`,
  );
});
it.each([
  null,
  "https://example.invalid/v1/tenants/tenant-one/access/identity-providers/provider-one/credentials/1/reconcile",
  `/${base}/credentials/1/reconcile`,
  `${base}/credentials/0/reconcile`,
  `${base}/credentials/01/reconcile`,
  `${base}/credentials/-1/reconcile`,
  `${base}/credentials/9007199254740992/reconcile`,
  `${base}/credentials/1/reconcile?extra=x`,
  `${base}/credentials/1/reconcile#part`,
  `${base}/credentials/1/reconcile/`,
  `${base}/credentials/1/../1/reconcile`,
  `${base.replace("tenant-one", "other")}/credentials/1/reconcile`,
  `${base.replace("provider-one", "other")}/credentials/1/reconcile`,
  `${base}/credentials/%31/reconcile`,
  `${base}\\credentials\\1\\reconcile`,
])("rejects unsafe action hint %s", (location) => {
  expect(
    reconcileGeneration(location, "tenant-one", "provider-one"),
  ).toBeNull();
});
it("encodes exact tenant/provider IDs without treating query characters as delimiters", () => {
  const path = reconcilePath("tenant-a", "provider?b", 2);
  expect(reconcileGeneration(path, "tenant-a", "provider?b")).toBe(2);
  expect(reconcileGeneration(path, "tenant", "provider")).toBeNull();
});
it("bounds decoded credential bytes and requires explicit future expiry", () => {
  expect(() =>
    credentialSubmission(1, "é".repeat(2049), "2099-01-01"),
  ).toThrow();
  expect(() => credentialSubmission(1, "secret", "2000-01-01")).toThrow();
  expect(() => credentialSubmission(1, "secret", "invalid")).toThrow();
  expect(
    credentialSubmission(7, "é".repeat(2048), "2099-01-01T10:00"),
  ).toMatchObject({ expected_revision: 7, method: "client_secret" });
});
it("does not coerce metadata or accept raw secret response properties", () => {
  const metadata = {
    credential_generation: 1,
    status: "staged",
    method: "client_secret",
    expires_at_source: "administrator",
    expires_at: "2099-01-01T00:00:00Z",
    certificate_sha256: null,
  };
  expect(validateFederation("FederationCredentialMetadata", metadata)).toEqual(
    metadata,
  );
  expect(() =>
    validateFederation("FederationCredentialMetadata", {
      ...metadata,
      credential_generation: "1",
    }),
  ).toThrow();
  expect(() =>
    validateFederation("FederationCredentialMetadata", {
      ...metadata,
      client_secret: "not-allowed",
    }),
  ).toThrow();
  expect(() =>
    validateFederation("FederationCredentialMetadata", {
      ...metadata,
      expires_at: "2099-02-30T00:00:00Z",
    }),
  ).toThrow();
});

it.each([".", "..", "a/b", "a\\b", "a\u0000b"])(
  "rejects identity path normalization %s",
  (value) => {
    expect(() => federationPath("tenant", value)).toThrow();
    expect(() => federationPath(value, "provider")).toThrow();
    expect(
      reconcileGeneration(
        "/v1/tenants/tenant/access/identity-providers/../credentials/1/reconcile",
        "tenant",
        value,
      ),
    ).toBeNull();
  },
);

it.each([
  "short",
  "key/with/separators-0001",
  "key.with-dot-0001",
  "x".repeat(129),
])("rejects unsafe operation key %s", (key) => {
  expect(() => credentialOperationPath("tenant", "provider", key)).toThrow();
});
it("addresses only the original opaque operation key in the current provider", () => {
  expect(
    credentialOperationPath("tenant-one", "provider-one", "original-key-0001"),
  ).toBe(`${base}/credentials/operations/original-key-0001`);
});

function testReceipt() {
  const candidate = federationRecord();
  const query = new URLSearchParams({
    response_type: "code",
    client_id: candidate.client_id!,
    redirect_uri: candidate.redirect_uri,
    scope: candidate.scopes.join(" "),
    state: "opaque_state=",
    nonce: "opaque_nonce",
    code_challenge: "x".repeat(43),
    code_challenge_method: "S256",
    max_age: "0",
  });
  return {
    test_id: "test-one",
    redirect_url: `https://approved.example.invalid/authorize?${query}`,
    expires_at: "2099-01-01T00:00:00Z",
  };
}
function accepted(
  value = testReceipt(),
  status = 200,
  location: string | null = base + "/test",
) {
  return validateFederationTestReceipt(
    value,
    status,
    location,
    federationRecord(),
  );
}
it("uses the authoritative slug and current session provider for sensitive sign-in", () => {
  const path = sensitiveSignInPath({
    ...federationSession(),
    tenant_slug: "actual-slug",
    identity_provider_id: "current-provider!",
  });
  const url = new URL(path!, "https://app.example.invalid");
  expect(url.pathname).toBe("/auth/login");
  expect(Object.fromEntries(url.searchParams)).toEqual({
    tenant: "actual-slug",
    connection_id: "current-provider!",
    purpose: "sensitive_reauthentication",
  });
  expect(url.searchParams.has("return_to")).toBe(false);
});
it.each([null, ""])(
  "does not guess a missing tenant slug %s",
  (tenant_slug) => {
    expect(
      sensitiveSignInPath({ ...federationSession(), tenant_slug }),
    ).toBeNull();
  },
);
it("does not offer sensitive sign-in without current federation authority", () => {
  expect(
    sensitiveSignInPath({
      ...federationSession([]),
      tenant_slug: "actual-slug",
    }),
  ).toBeNull();
});
it("uses Python-compatible quoted Location components for literal Unicode and punctuation", () => {
  expect(federationTestPath("tenant-é!", "provider'()*")).toBe(
    "/v1/tenants/tenant-%C3%A9%21/access/identity-providers/provider%27%28%29%2A/test",
  );
});
it.each([201, 202, 204])(
  "rejects a matching test body with wrong successful HTTP %s",
  (status) => {
    expect(() => accepted(testReceipt(), status)).toThrow();
  },
);
it.each([
  null,
  base + "/test?return_to=bad",
  base.replace("tenant-one", "other") + "/test",
  base.replace("provider-one", "other") + "/test",
  "https://app.example.invalid" + base + "/test",
])("rejects foreign or unbounded test Location %s", (location) => {
  expect(() => accepted(testReceipt(), 200, location)).toThrow();
});
it("accepts an expired exact admission independently of navigation eligibility", () => {
  expect(
    accepted({ ...testReceipt(), expires_at: "2000-01-01T00:00:00Z" }).test_id,
  ).toBe("test-one");
});
it.each([
  "http://approved.example.invalid/a",
  "//approved.example.invalid/a",
  "/relative",
  "https:approved.example.invalid/a",
  "https:///approved.example.invalid/a",
  "https://name@approved.example.invalid/a",
  "https://@approved.example.invalid/a",
  "https://approved.example.invalid/a#",
  "https://approved.example.invalid/a\\b",
  "https://approved.example.invalid/a b",
  "https://approved.example.invalid/a\n",
  "https://approved.example.invalid/a\u007f",
  "https://approved.example.invalid/\ud800",
])("rejects unsafe original navigation URL %s", (redirect_url) => {
  expect(() => accepted({ ...testReceipt(), redirect_url })).toThrow();
});
it.each([
  "response_type",
  "client_id",
  "redirect_uri",
  "scope",
  "code_challenge_method",
  "max_age",
  "state",
  "nonce",
  "code_challenge",
])("rejects missing, duplicated and encoded duplicate %s", (name) => {
  const original = testReceipt();
  const url = new URL(original.redirect_url);
  url.searchParams.delete(name);
  expect(() => accepted({ ...original, redirect_url: url.href })).toThrow();
  expect(() =>
    accepted({
      ...original,
      redirect_url:
        original.redirect_url +
        `&${name}=${encodeURIComponent(new URL(original.redirect_url).searchParams.get(name)!)}`,
    }),
  ).toThrow();
  const encoded = `%${name.charCodeAt(0).toString(16)}${name.slice(1)}`;
  expect(() =>
    accepted({
      ...original,
      redirect_url: original.redirect_url + `&${encoded}=`,
    }),
  ).toThrow();
});
it.each([
  "client_id",
  "redirect_uri",
  "scope",
  "response_type",
  "max_age",
  "code_challenge_method",
])("binds generated %s to the saved candidate", (name) => {
  const receipt = testReceipt();
  const url = new URL(receipt.redirect_url);
  url.searchParams.set(name, "foreign");
  expect(() => accepted({ ...receipt, redirect_url: url.href })).toThrow();
});
it.each(["state", "nonce", "code_challenge"])(
  "refuses decoded control characters in %s",
  (name) => {
    const receipt = testReceipt();
    const url = new URL(receipt.redirect_url);
    url.searchParams.set(name, url.searchParams.get(name)! + "\n");
    expect(() => accepted({ ...receipt, redirect_url: url.href })).toThrow();
  },
);
it.each(["request", "request_uri", "response_mode"])(
  "rejects an OIDC request override %s, including encoded query names",
  (name) => {
    const receipt = testReceipt();
    expect(() =>
      accepted({
        ...receipt,
        redirect_url:
          receipt.redirect_url +
          `&%${name.charCodeAt(0).toString(16)}${name.slice(1)}=override`,
      }),
    ).toThrow();
  },
);
it("preserves an approved endpoint's unrelated encoded Unicode parameters without reconstructing it", () => {
  const receipt = testReceipt();
  receipt.redirect_url += "&presentation=%c3%a9%F0%9F%98%80";
  expect(accepted(receipt).redirect_url).toBe(receipt.redirect_url);
  expect(new URL(receipt.redirect_url).hostname).not.toBe(
    new URL(federationRecord().issuer).hostname,
  );
});
it("bounds the original encoded URI at32768 UTF-8 bytes without changing its bytes", () => {
  const receipt = testReceipt();
  const prefix = receipt.redirect_url + "&presentation=";
  const remaining = 32768 - new TextEncoder().encode(prefix).byteLength;
  const exact = prefix + "a".repeat(remaining);
  expect(accepted({ ...receipt, redirect_url: exact }).redirect_url).toBe(
    exact,
  );
  expect(() => accepted({ ...receipt, redirect_url: exact + "a" })).toThrow();
  expect(() =>
    accepted({ ...receipt, redirect_url: prefix + "é😀" }),
  ).toThrow();
});
it("compares saved candidate bindings independently of JSON property ordering and test projection", () => {
  const original = federationRecord();
  const reordered = Object.fromEntries(
    Object.entries(original).reverse(),
  ) as typeof original;
  reordered.credential = Object.fromEntries(
    Object.entries(original.credential).reverse(),
  ) as typeof original.credential;
  expect(
    sameFederationTestCandidate(original, {
      ...reordered,
      state: "tested",
      test_receipt_id: "different-receipt",
    }),
  ).toBe(true);
  expect(
    sameFederationTestCandidate(original, { ...reordered, revision: 3 }),
  ).toBe(false);
  expect(
    sameFederationTestCandidate(original, {
      ...reordered,
      credential: { ...original.credential, credential_generation: 2 },
    }),
  ).toBe(false);
  expect(
    sameFederationTestCandidate(original, { ...reordered, state: "disabled" }),
  ).toBe(false);
});

function activationCandidate() {
  const candidate = federationRecord({
    state: "tested",
    test_receipt_id: "public-receipt",
    active_revision: 2,
    first_activated_at: "1999-01-01T00:00:00Z",
  });
  candidate.credential = {
    ...candidate.credential,
    status: "staged",
    credential_generation: 3,
    expires_at: "2000-01-01T00:00:00Z",
    expires_at_source: "administrator",
  };
  return candidate;
}
function activationPublished() {
  const candidate = activationCandidate();
  return {
    ...candidate,
    state: "active" as const,
    active_revision: candidate.revision,
    first_activated_at: "1999-01-01T00:00:00Z",
    credential: { ...candidate.credential, status: "verified" as const },
  };
}
function acknowledgeActivation(
  value: unknown = activationPublished(),
  status = 200,
  location: string | null = base,
) {
  return validateFederationActivationReceipt(
    value,
    status,
    location,
    activationCandidate(),
  );
}
it("activation uses exact independent CAS and acknowledges expired historical credentials", () => {
  expect(federationActivationCommand(activationCandidate())).toEqual({
    expected_revision: 2,
    expected_active_revision: 2,
    test_receipt_id: "public-receipt",
  });
  expect(acknowledgeActivation()).toEqual(activationPublished());
});
it.each([
  null,
  base + "/activate",
  base + "?x=1",
  base + "/",
  "https://example.invalid" + base,
  base.replace("tenant-one", "other"),
  base.replace("provider-one", "other"),
])("requires the exact activation resource Location %s", (location) => {
  expect(() => acknowledgeActivation(undefined, 200, location)).toThrow();
});
it.each([201, 202, 204, 409])("rejects activation status %s", (status) => {
  expect(() => acknowledgeActivation(undefined, status)).toThrow();
});
it.each([
  ["tenant_id", "other"],
  ["identity_provider_id", "other"],
  ["display_name", "Changed"],
  ["entra_directory_id", "other"],
  ["client_id", "other"],
  ["issuer", "https://other.example.invalid"],
  ["redirect_uri", "https://other.example.invalid/callback"],
  ["scopes", ["openid"]],
  ["revision", 3],
  ["draft_digest", "f".repeat(64)],
  ["active_revision", null],
  ["state", "tested"],
  ["test_receipt_id", "internal-test-id"],
  ["provider_kind", "entra"],
  ["provider_profile_id", "other"],
  ["metadata_digest", "f".repeat(64)],
  ["first_activated_at", null],
  ["first_activated_at", "invalid"],
  ["first_activated_at", "2099-02-30T00:00:00Z"],
])("activation keeps frozen field %s exact", (field, value) => {
  expect(() =>
    acknowledgeActivation({
      ...activationPublished(),
      [field as string]: value,
    }),
  ).toThrow();
});
it.each([
  ["credential_generation", 4],
  ["credential_generation", 3.5],
  ["status", "staged"],
  ["expires_at", "2099-01-01T00:00:00Z"],
  ["expires_at_source", "unknown"],
  ["method", "certificate"],
  ["certificate_sha256", "a".repeat(64)],
])("activation keeps credential field %s exact", (field, value) => {
  const result = activationPublished();
  expect(() =>
    acknowledgeActivation({
      ...result,
      credential: { ...result.credential, [field]: value },
    }),
  ).toThrow();
});
it("preserves first activation and compares receipt/generation despite equal revisions", () => {
  const candidate = {
    ...activationCandidate(),
    first_activated_at: "1998-01-01T00:00:00Z",
  };
  expect(() =>
    validateFederationActivationReceipt(
      activationPublished(),
      200,
      base,
      candidate,
    ),
  ).toThrow();
  expect(
    validateFederationActivationReceipt(
      {
        ...activationPublished(),
        first_activated_at: candidate.first_activated_at,
      },
      200,
      base,
      candidate,
    ),
  ).toBeDefined();
  expect(
    sameFederationActivationCandidate(candidate, {
      ...candidate,
      test_receipt_id: "other",
    }),
  ).toBe(false);
  expect(
    sameFederationActivationCandidate(candidate, {
      ...candidate,
      credential: { ...candidate.credential, credential_generation: 4 },
    }),
  ).toBe(false);
});
it.each([NaN, Infinity, -1, 1.1, Number.MAX_SAFE_INTEGER + 1])(
  "rejects unsafe activation revisions %s",
  (revision) => {
    expect(() =>
      federationActivationCommand({ ...activationCandidate(), revision }),
    ).toThrow();
    expect(() =>
      federationActivationCommand({
        ...activationCandidate(),
        active_revision: revision,
      }),
    ).toThrow();
  },
);
it.each(["", "x".repeat(513), "bad\u0000receipt", "bad\ud800"])(
  "rejects unsafe activation receipt IDs",
  (receipt) => {
    expect(() =>
      federationActivationCommand({
        ...activationCandidate(),
        test_receipt_id: receipt,
      }),
    ).toThrow();
  },
);
it("shares Python-equivalent component quoting and constructs only ordinary same-origin sign-in", () => {
  expect(federationActivationResource("t!'()*", "p?&=!")).toBe(
    "/v1/tenants/t%21%27%28%29%2A/access/identity-providers/p%3F%26%3D%21",
  );
  const view = {
    ...federationSession(),
    tenant_slug: "slug?connection_id=foreign&purpose=x",
  };
  const url = new URL(
    ordinaryFederationSignInPath(view, "tenant-one", "target?x=1&purpose=bad")!,
    "https://app.example.invalid",
  );
  expect(url.pathname).toBe("/auth/login");
  expect([...url.searchParams]).toEqual([
    ["tenant", view.tenant_slug],
    ["connection_id", "target?x=1&purpose=bad"],
    ["purpose", "login"],
  ]);
  expect(ordinaryFederationSignInPath(view, "other", "target")).toBeNull();
  expect(
    ordinaryFederationSignInPath(
      { ...view, tenant_slug: null },
      "tenant-one",
      "target",
    ),
  ).toBeNull();
  expect(
    ordinaryFederationSignInPath(federationSession([]), "tenant-one", "target"),
  ).toBeNull();
});

it("uses Unicode scalar limits for activation scope, receipts and ordinary sign-in", () => {
  const astral = "😀".repeat(300);
  const candidate = {
    ...activationCandidate(),
    tenant_id: astral,
    identity_provider_id: astral,
    test_receipt_id: astral,
  };
  expect(federationActivationCommand(candidate).test_receipt_id).toBe(astral);
  expect(federationActivationResource(astral, astral)).toContain(
    encodeURIComponent(astral),
  );
  expect(
    ordinaryFederationSignInPath(
      { ...federationSession(), tenant_id: astral },
      astral,
      astral,
    ),
  ).not.toBeNull();
  for (const invalid of ["😀".repeat(513), "bad\ud800"]) {
    expect(() => federationActivationResource(invalid, "provider")).toThrow();
    expect(() => federationActivationResource("tenant", invalid)).toThrow();
    expect(() =>
      federationActivationCommand({
        ...activationCandidate(),
        test_receipt_id: invalid,
      }),
    ).toThrow();
  }
});
