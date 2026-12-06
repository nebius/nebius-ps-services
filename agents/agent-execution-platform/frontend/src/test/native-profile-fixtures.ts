import type {
  NativeProfile,
  NativeProfileCreate,
} from "../lib/native-profiles";
import { nativeProfileDigest } from "../lib/native-profiles";
import { modelSession } from "./model-configuration-fixtures";
import type { SessionView } from "../lib/contracts";

export const nativeScope = { tenant: "tenant-one", project: "project-one" };
export const nativeBase =
  "/v1/tenants/tenant-one/projects/project-one/native-integration-profiles";
export type NativePermissions = NonNullable<
  SessionView["project_permissions"]
>["permissions"];
export function nativeConfiguration(): NativeProfileCreate {
  return {
    target: { kind: "git", definition_id: "definition-explicit" },
    transport: "https",
    authentication_profile_id: "authentication-explicit",
    connection_id: null,
    endpoint_policy: {
      destination_binding_id: "destination-explicit",
      approved_origin_ids: ["origin-explicit"],
      trust_bundle_ref: "trust-explicit",
      ssh_host_key_fingerprints: [],
      authentication_origin_ids: [],
      private_route_binding_id: null,
      credentials_in_urls: false,
      unapproved_redirects: false,
      metadata_access: false,
    },
    resource_allowlist: ["resource-explicit"],
    operations: ["fetch"],
    max_concurrency: 2,
    deadline_seconds: 30,
    environment_id: "environment-explicit",
  };
}
export function nativeRecord(
  revision = 1,
  configuration = nativeConfiguration(),
): NativeProfile {
  return {
    ...structuredClone(configuration),
    profile_id: "profile-one",
    tenant_id: nativeScope.tenant,
    application_project_id: nativeScope.project,
    revision,
    configuration_digest: nativeProfileDigest(configuration),
    state: "draft",
    qualification_evidence_ref: null,
    configuration_review_evidence_ref: null,
  };
}
export function nativeSession(
  permissions: NativePermissions = [
    "project.view",
    "project.integrations.manage",
    "project.credentials.manage",
  ],
  project = nativeScope.project,
): SessionView {
  return modelSession(permissions, project);
}
