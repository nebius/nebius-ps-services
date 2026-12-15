import type { SessionView } from "../lib/contracts";
import type {
  FederationConnection,
  FederationContracts,
} from "../lib/federation";
export const federationBase =
  "/v1/tenants/tenant-one/access/identity-providers";
export const federationDetail = `${federationBase}/provider-one`;
export function federationSession(
  permissions: SessionView["governance_permissions"] = [
    "tenant.federation.manage",
  ],
): SessionView {
  return {
    principal_display_name: "Tenant administrator",
    tenant_display_name: "Example tenant",
    tenant_slug: "example-tenant",
    csrf_token: "fixture-csrf",
    expires_at: "2099-01-01T00:00:00Z",
    principal_id: "person-one",
    tenant_id: "tenant-one",
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2098-01-01T00:00:00Z",
    reauthentication_due_at: "2099-01-01T00:00:00Z",
    access_state: "active",
    identity_provider_id: "issuer-one",
    governance_permissions: permissions,
    project_permissions: null,
    contract_identity: {
      release_id: "fixture",
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
      mandatory_duty_policy_sha256:
        "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
    },
  };
}
export function federationMetadata(
  status: FederationContracts["FederationCredentialMetadata"]["status"] = "absent",
  generation = 0,
): FederationContracts["FederationCredentialMetadata"] {
  return {
    credential_generation: generation,
    status,
    expires_at: generation ? "2099-01-01T00:00:00Z" : null,
    method: "client_secret",
    expires_at_source: generation ? "administrator" : "unknown",
    certificate_sha256: null,
  };
}
export function federationRecord(
  overrides: Partial<FederationConnection> = {},
): FederationConnection {
  return {
    tenant_id: "tenant-one",
    identity_provider_id: "provider-one",
    display_name: "Example sign-in",
    entra_directory_id: null,
    client_id: "existing-client",
    issuer: "https://identity.example.invalid",
    redirect_uri: "https://app.example.invalid/auth/callback/provider-one",
    scopes: ["openid", "profile", "email"],
    revision: 2,
    draft_digest: "d".repeat(64),
    active_revision: null,
    state: "draft",
    credential: federationMetadata(),
    test_receipt_id: null,
    provider_kind: "oidc",
    provider_profile_id: "approved-profile",
    metadata_digest: "e".repeat(64),
    first_activated_at: null,
    ...overrides,
  };
}
export function federationJson(
  value: unknown,
  status = 200,
  location?: string,
) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...(location ? { Location: location } : {}),
    },
  });
}
