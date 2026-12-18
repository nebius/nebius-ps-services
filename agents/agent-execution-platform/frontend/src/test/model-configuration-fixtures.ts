import type { SessionView } from "../lib/contracts";
import type { ModelConfiguration } from "../lib/model-configurations";

export const modelScope = { tenant: "tenant-one", project: "project-one" };
export type ModelPermissions = NonNullable<
  SessionView["project_permissions"]
>["permissions"];
export const modelBase =
  "/v1/tenants/tenant-one/projects/project-one/model-configurations";
export function modelRecord(revision = 1): ModelConfiguration {
  return {
    configuration_id: "configuration-one",
    tenant_id: modelScope.tenant,
    application_project_id: modelScope.project,
    environment_id: "environment-explicit",
    revision,
    candidate_digest: String(revision).padStart(64, "a"),
    settings: {
      connection_id: "connection-explicit",
      connection_grant_id: null,
      provider_profile_id: "provider-explicit",
      model_profile_id: "model-explicit",
      provider_revision: "provider-revision-explicit",
      purpose: "general",
      max_output_tokens: 100,
      max_cost_microunits: 20,
      deadline_seconds: 30,
      cache_policy: null,
    },
    credential_generation: null,
    active_revision: null,
    state: "draft",
    blocking_codes: ["configuration_not_checked"],
    cache_options: {
      state: "unavailable",
      capability_digest: null,
      policy_digest: null,
      default_option_id: null,
      options: [],
      blocking_code: "cache_qualification_required",
    },
    supported_settings: {
      state: "unavailable",
      qualification_record_id: null,
      reasoning_effort_values: [],
      recommended_reasoning_effort: null,
      temperature_range: null,
      max_output_tokens: null,
      settings_digest: null,
    },
  };
}
export function modelSession(
  permissions: ModelPermissions = [
    "project.view",
    "project.models.read",
    "project.models.manage",
  ],
  project = modelScope.project,
): SessionView {
  return {
    principal_display_name: "Model author",
    tenant_display_name: "Draft tenant",
    tenant_slug: "example-tenant",
    csrf_token: "fixture-csrf",
    expires_at: "2099-01-01T00:00:00Z",
    principal_id: "person-one",
    tenant_id: modelScope.tenant,
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2098-01-01T00:00:00Z",
    reauthentication_due_at: "2099-01-01T00:00:00Z",
    access_state: "active",
    identity_provider_id: "issuer-one",
    governance_permissions: [],
    project_permissions: {
      application_project_id: project,
      authorization_revision: 1,
      permissions,
    },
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
