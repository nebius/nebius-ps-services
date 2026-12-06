import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import type { SessionView } from "./contracts";

const names = [
  "FederationConnection",
  "FederationConnectionPage",
  "FederationDraftCommand",
  "FederationCredentialSubmission",
  "FederationCredentialMetadata",
  "AccessRevisionCommand",
  "FederationTestStart",
  "FederationActivate",
] as const;
export type FederationContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
export type FederationConnection = FederationContracts["FederationConnection"];
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);
export function validateFederation<Name extends keyof FederationContracts>(
  name: Name,
  value: unknown,
): FederationContracts[Name] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid identity provider response");
  return value as FederationContracts[Name];
}
export function isFederationIdentity(value: string): boolean {
  return (
    value.length > 0 &&
    value !== "." &&
    value !== ".." &&
    !value.includes("/") &&
    !value.includes("\\") &&
    !Array.from(value).some(
      (character) =>
        character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127,
    )
  );
}
export function federationPath(tenant: string, provider?: string): string {
  if (
    !isFederationIdentity(tenant) ||
    (provider !== undefined && !isFederationIdentity(provider))
  )
    throw new Error("Invalid identity provider path");
  return (
    `/v1/tenants/${encodeURIComponent(tenant)}/access/identity-providers` +
    (provider === undefined ? "" : `/${encodeURIComponent(provider)}`)
  );
}
export function federationSettingsPath(tenant: string): string {
  if (!isFederationIdentity(tenant)) throw new Error("Invalid tenant path");
  return `/t/${encodeURIComponent(tenant)}/settings/identity-providers`;
}
export function validateFederationConnection(
  value: unknown,
  tenant: string,
  provider?: string,
): FederationConnection {
  const result = validateFederation("FederationConnection", value);
  if (
    !isFederationIdentity(result.tenant_id) ||
    !isFederationIdentity(result.identity_provider_id) ||
    result.tenant_id !== tenant ||
    (provider !== undefined && result.identity_provider_id !== provider)
  )
    throw new Error("Identity provider scope mismatch");
  return result;
}
export function validateFederationPage(value: unknown, tenant: string) {
  const page = validateFederation("FederationConnectionPage", value);
  const ids = new Set<string>();
  for (const item of page.items) {
    validateFederationConnection(item, tenant);
    if (ids.has(item.identity_provider_id))
      throw new Error("Duplicate identity provider");
    ids.add(item.identity_provider_id);
  }
  return page;
}
// Never follow arbitrary server hints. Accept only the canonical relative action
// for this exact tenant/provider and a positive safe integer generation.
export function reconcileGeneration(
  location: string | null,
  tenant: string,
  provider: string,
): number | null {
  if (
    !location ||
    !isFederationIdentity(tenant) ||
    !isFederationIdentity(provider)
  )
    return null;
  const prefix = federationPath(tenant, provider) + "/credentials/";
  if (!location.startsWith(prefix)) return null;
  const match = /^([1-9][0-9]*)\/reconcile$/.exec(
    location.slice(prefix.length),
  );
  if (!match) return null;
  const generation = Number(match[1]);
  return Number.isSafeInteger(generation) ? generation : null;
}
export function reconcilePath(
  tenant: string,
  provider: string,
  generation: number,
): string {
  if (!Number.isSafeInteger(generation) || generation <= 0)
    throw new Error("Invalid credential generation");
  return `${federationPath(tenant, provider)}/credentials/${generation}/reconcile`;
}
export function credentialSubmission(
  revision: number,
  secret: string,
  expires: string,
) {
  if (!secret || new TextEncoder().encode(secret).byteLength > 4096)
    throw new Error("Enter a client secret of at most 4096 bytes.");
  const expiry = Date.parse(expires);
  if (!Number.isFinite(expiry) || expiry <= Date.now())
    throw new Error("Choose a future expiry date and time.");
  return validateFederation("FederationCredentialSubmission", {
    expected_revision: revision,
    method: "client_secret",
    client_secret: secret,
    declared_expires_at: new Date(expiry).toISOString(),
  });
}

export function credentialOperationPath(
  tenant: string,
  provider: string,
  key: string,
): string {
  if (!/^[A-Za-z0-9_-]{16,128}$/.test(key))
    throw new Error("Invalid credential operation key");
  return `${federationPath(tenant, provider)}/credentials/operations/${key}`;
}

function wellFormed(value: string): boolean {
  return !Array.from(value).some((character) => {
    const code = character.codePointAt(0)!;
    return code >= 0xd800 && code <= 0xdfff;
  });
}

function quotedComponent(value: string): string {
  if (!isFederationIdentity(value) || !wellFormed(value))
    throw new Error("Invalid identity provider path");
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (character) => `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
  );
}

export function federationTestPath(tenant: string, provider: string): string {
  return `/v1/tenants/${quotedComponent(tenant)}/access/identity-providers/${quotedComponent(provider)}/test`;
}

export function federationActivationResource(
  tenant: string,
  provider: string,
): string {
  if (Array.from(tenant).length > 512 || Array.from(provider).length > 512)
    throw new Error("Invalid activation identity");
  return `/v1/tenants/${quotedComponent(tenant)}/access/identity-providers/${quotedComponent(provider)}`;
}

export function federationActivationCommand(
  candidate: FederationConnection,
): FederationContracts["FederationActivate"] {
  validateFederationConnection(
    candidate,
    candidate.tenant_id,
    candidate.identity_provider_id,
  );
  federationActivationResource(
    candidate.tenant_id,
    candidate.identity_provider_id,
  );
  if (
    candidate.state !== "tested" ||
    candidate.credential.status !== "staged" ||
    !Number.isSafeInteger(candidate.revision) ||
    candidate.revision < 0 ||
    (candidate.active_revision !== null &&
      (!Number.isSafeInteger(candidate.active_revision) ||
        candidate.active_revision < 0)) ||
    !Number.isSafeInteger(candidate.credential.credential_generation) ||
    candidate.credential.credential_generation < 1 ||
    !candidate.test_receipt_id ||
    Array.from(candidate.test_receipt_id).length > 512 ||
    !wellFormed(candidate.test_receipt_id) ||
    Array.from(candidate.test_receipt_id).some((character) => {
      const code = character.codePointAt(0)!;
      return code < 32 || code === 127;
    })
  )
    throw new Error("No tested activation candidate");
  return validateFederation("FederationActivate", {
    expected_revision: candidate.revision,
    expected_active_revision: candidate.active_revision,
    test_receipt_id: candidate.test_receipt_id,
  });
}

export function sameFederationActivationCandidate(
  original: FederationConnection,
  current: FederationConnection,
): boolean {
  return (
    original.state === current.state &&
    original.test_receipt_id === current.test_receipt_id &&
    sameFederationTestCandidate(original, current)
  );
}

export function validateFederationActivationReceipt(
  value: unknown,
  status: number,
  location: string | null,
  candidate: FederationConnection,
): FederationConnection {
  federationActivationCommand(candidate);
  const result = validateFederationConnection(
    value,
    candidate.tenant_id,
    candidate.identity_provider_id,
  );
  if (
    status !== 200 ||
    location !==
      federationActivationResource(
        candidate.tenant_id,
        candidate.identity_provider_id,
      ) ||
    result.state !== "active" ||
    result.active_revision !== candidate.revision ||
    result.credential.status !== "verified" ||
    result.first_activated_at === null ||
    !Number.isFinite(Date.parse(result.first_activated_at)) ||
    (candidate.first_activated_at !== null &&
      result.first_activated_at !== candidate.first_activated_at) ||
    !sameFederationActivationCandidate(candidate, {
      ...result,
      state: candidate.state,
      active_revision: candidate.active_revision,
      first_activated_at: candidate.first_activated_at,
      credential: { ...result.credential, status: candidate.credential.status },
    })
  )
    throw new Error("Invalid activation acknowledgement");
  return result;
}

export function ordinaryFederationSignInPath(
  session: SessionView,
  tenant: string,
  provider: string,
): string | null {
  if (
    session.principal_type !== "tenant_user" ||
    session.access_state !== "active" ||
    session.tenant_id !== tenant ||
    !session.governance_permissions.includes("tenant.federation.manage") ||
    !session.tenant_slug ||
    Array.from(session.tenant_slug).length > 512 ||
    !wellFormed(session.tenant_slug)
  )
    return null;
  try {
    federationActivationResource(tenant, provider);
  } catch {
    return null;
  }
  return `/auth/login?${new URLSearchParams({ tenant: session.tenant_slug, connection_id: provider, purpose: "login" })}`;
}

export function sensitiveSignInPath(session: SessionView): string | null {
  if (
    session.principal_type !== "tenant_user" ||
    session.access_state !== "active" ||
    !session.tenant_slug ||
    !session.identity_provider_id ||
    !session.governance_permissions.includes("tenant.federation.manage") ||
    !wellFormed(session.tenant_slug) ||
    !isFederationIdentity(session.identity_provider_id) ||
    !wellFormed(session.identity_provider_id)
  )
    return null;
  const query = new URLSearchParams({
    tenant: session.tenant_slug,
    connection_id: session.identity_provider_id,
    purpose: "sensitive_reauthentication",
  });
  return `/auth/login?${query}`;
}

// The server owns approval of the endpoint. This checks the original URL's
// syntax and exact candidate parameters, without inventing a hostname allowlist.
export function validateFederationTestReceipt(
  value: unknown,
  status: number,
  location: string | null,
  candidate: FederationConnection,
): FederationContracts["FederationTestStart"] {
  if (
    status !== 200 ||
    location !==
      federationTestPath(candidate.tenant_id, candidate.identity_provider_id)
  )
    throw new Error("Unexpected test admission receipt");
  const result = validateFederation("FederationTestStart", value);
  const raw = result.redirect_url;
  if (
    !wellFormed(raw) ||
    new TextEncoder().encode(raw).byteLength > 32768 ||
    !/^https:\/\/[^/?#]+/i.test(raw) ||
    Array.from(raw).some((character) => {
      const code = character.codePointAt(0)!;
      return (
        code <= 32 || code === 127 || character === "\\" || character === "#"
      );
    })
  )
    throw new Error("Invalid sign-in test destination");
  const url = new URL(raw);
  const authority = raw.slice(8).split(/[/?#]/, 1)[0]!;
  if (
    url.protocol !== "https:" ||
    !url.hostname ||
    authority.includes("@") ||
    url.username ||
    url.password ||
    url.hash
  )
    throw new Error("Invalid sign-in test destination");
  if (
    ["request", "request_uri", "response_mode"].some((name) =>
      url.searchParams.has(name),
    )
  )
    throw new Error("Unexpected OIDC request override");
  const expected = {
    response_type: "code",
    client_id: candidate.client_id,
    redirect_uri: candidate.redirect_uri,
    scope: candidate.scopes.join(" "),
    code_challenge_method: "S256",
    max_age: "0",
  };
  for (const [name, expectedValue] of Object.entries(expected)) {
    const values = url.searchParams.getAll(name);
    if (values.length !== 1 || !expectedValue || values[0] !== expectedValue)
      throw new Error("Sign-in test candidate differs");
  }
  for (const name of ["state", "nonce"]) {
    const values = url.searchParams.getAll(name);
    if (
      values.length !== 1 ||
      !values[0] ||
      values[0].length > 16384 ||
      /[^A-Za-z0-9_=-]/.test(values[0])
    )
      throw new Error("Invalid opaque sign-in parameter");
  }
  const challenge = url.searchParams.getAll("code_challenge");
  if (
    challenge.length !== 1 ||
    challenge[0]!.length !== 43 ||
    /[^A-Za-z0-9_-]/.test(challenge[0]!)
  )
    throw new Error("Invalid sign-in challenge");
  // Expiry belongs to Continue eligibility, not acknowledgement of a historical
  // exact receipt. Never decode state or equate test_id with test_receipt_id.
  if (!Number.isFinite(Date.parse(result.expires_at)))
    throw new Error("Invalid test expiry");
  return result;
}

export function sameFederationTestCandidate(
  original: FederationConnection,
  current: FederationConnection,
): boolean {
  if (current.state === "retired" || current.state === "disabled") return false;
  // Test projection alone may change after an attempt. Every other saved field
  // must still match; neither an old receipt nor its test ID is a current head.
  const candidate = (value: FederationConnection) => {
    const {
      state: _state,
      test_receipt_id: _receipt,
      credential,
      scopes,
      ...fields
    } = value;
    return [
      Object.entries(fields).sort(),
      Object.entries(credential).sort(),
      scopes,
    ];
  };
  return (
    JSON.stringify(candidate(original)) === JSON.stringify(candidate(current))
  );
}
