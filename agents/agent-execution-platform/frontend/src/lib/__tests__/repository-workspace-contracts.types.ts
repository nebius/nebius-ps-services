import type { components, operations, paths } from "../generated/api";

type Equal<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Schemas = components["schemas"];
type Resolve = operations["resolve_repository"];
type Route =
  paths["/v1/tenants/{tenant_id}/projects/{application_project_id}/repositories/{repository_id}/resolve"];

export const optionalSelection: Equal<
  Schemas["RunCreate"]["repositories"],
  Schemas["RunRepositorySelection"][] | undefined
> = true;
export const resolveRequest: Equal<
  Resolve["requestBody"]["content"]["application/json"],
  Schemas["RepositoryResolveRequest"]
> = true;
export const resolveResponse: Equal<
  Resolve["responses"][200]["content"]["application/json"],
  Schemas["RepositoryResolveResponse"]
> = true;
export const exactRoute: Equal<Route["post"], Resolve> = true;
export const resultCheckout: Equal<
  Schemas["RepositoryTaskResult"]["checkout_id"],
  string
> = true;
export const integrationManifest: Equal<
  Schemas["RepositoryIntegration"]["repository_manifest_id"],
  string
> = true;
export const checkoutBinding: Equal<
  Schemas["RepositoryCheckout"]["binding"],
  Schemas["Binding"]
> = true;
export const noExecutionPath: Equal<
  Extract<keyof Schemas["RepositoryCheckout"], "path" | "credentials">,
  never
> = true;
