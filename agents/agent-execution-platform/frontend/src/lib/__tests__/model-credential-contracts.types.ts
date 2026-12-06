/** Compile-only staging metadata checks; no custody or provider qualification. */
import type { components, operations } from "../generated/api";

type Equal<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Operation = components["schemas"]["ModelConnectionOperation"];
type Command = components["schemas"]["ModelConnectionCommand"];
type Submission = components["schemas"]["ProjectModelCredentialSubmission"];
type TenantLookup = operations["get_tenant_model_credential_operation"];
type ProjectLookup = operations["get_project_model_credential_operation"];
type TenantReconcile =
  operations["reconcile_tenant_model_connection_operation"];
type ProjectReconcile =
  operations["reconcile_project_model_connection_operation"];

export const tenantLookup: Equal<
  TenantLookup["responses"][200]["content"]["application/json"],
  Operation
> = true;
export const projectLookup: Equal<
  ProjectLookup["responses"][200]["content"]["application/json"],
  Operation
> = true;
export const tenantReconcile: Equal<
  TenantReconcile["responses"][200]["content"]["application/json"],
  Operation
> = true;
export const projectReconcile: Equal<
  ProjectReconcile["responses"][200]["content"]["application/json"],
  Operation
> = true;
export const tenantCommand: Equal<
  TenantReconcile["requestBody"]["content"]["application/json"],
  Command
> = true;
export const projectCommand: Equal<
  ProjectReconcile["requestBody"]["content"]["application/json"],
  Command
> = true;
export const nullableGeneration: Equal<
  Submission["expected_credential_generation"],
  number | null
> = true;
export const noLookupBody: Equal<
  TenantLookup["requestBody"] | ProjectLookup["requestBody"],
  undefined
> = true;
export const exactSecret: Equal<Submission["secret_value"], string> = true;
export const noOperationSecret: Equal<
  Extract<keyof Operation, "secret_value" | "api_key">,
  never
> = true;
