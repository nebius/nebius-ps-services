/** Compile-only binding to the existing four native-profile operations. */
import type { components, operations, paths } from "../generated/api";
import type {
  NativeProfile,
  NativeProfileCreate,
  NativeProfileContracts,
} from "../native-profiles";
type Equal<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
export const exactCreate: Equal<
  operations["create_native_integration_profile"]["requestBody"]["content"]["application/json"],
  NativeProfileCreate
> = true;
export const exactCreated: Equal<
  operations["create_native_integration_profile"]["responses"][201]["content"]["application/json"],
  NativeProfile
> = true;
export const exactRevision: Equal<
  operations["revise_nativeintegrationprofile"]["requestBody"]["content"]["application/json"],
  NativeProfileContracts["NativeIntegrationProfileRevision"]
> = true;
export const exactRevised: Equal<
  operations["revise_nativeintegrationprofile"]["responses"][200]["content"]["application/json"],
  NativeProfile
> = true;
export const exactDetail: Equal<
  operations["get_native_integration_profile"]["responses"][200]["content"]["application/json"],
  NativeProfile
> = true;
export const exactPage: Equal<
  operations["list_native_integration_profile"]["responses"][200]["content"]["application/json"],
  NativeProfileContracts["NativeIntegrationProfilePage"]
> = true;
export const exactRevisionRoute: Equal<
  paths["/v1/tenants/{tenant_id}/projects/{application_project_id}/native-integration-profiles/{id}/revisions"]["post"],
  operations["revise_nativeintegrationprofile"]
> = true;
export const nullableConnection: Equal<
  NativeProfileCreate["connection_id"],
  string | null
> = true;
export const fixedSecurityFlags: Equal<
  Pick<
    components["schemas"]["NativeEndpointPolicy"],
    "credentials_in_urls" | "unapproved_redirects" | "metadata_access"
  >,
  {
    credentials_in_urls: false;
    unapproved_redirects: false;
    metadata_access: false;
  }
> = true;
export const allTenFields: Equal<
  keyof NativeProfileCreate,
  | "target"
  | "transport"
  | "authentication_profile_id"
  | "connection_id"
  | "endpoint_policy"
  | "resource_allowlist"
  | "operations"
  | "max_concurrency"
  | "deadline_seconds"
  | "environment_id"
> = true;
