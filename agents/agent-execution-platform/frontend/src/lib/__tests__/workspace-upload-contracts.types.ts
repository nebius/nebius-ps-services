/** Compile-only wire checks; custody and source entitlement remain server-owned. */
import type { components, operations, paths } from "../generated/api";

type Equal<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Admission = components["schemas"]["UploadAdmission"];
type Artifact = components["schemas"]["Artifact"];
type Revision = components["schemas"]["WorkspaceRevision"];
type ReadRevision = operations["get_workspace_revision"];
type Route =
  paths["/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/revisions/{revision_id}"];

export const nullableArtifact: Equal<
  Admission["ready_artifact"],
  Artifact | null
> = true;
export const requiredArtifact: Equal<
  Pick<Admission, "ready_artifact">,
  { ready_artifact: Artifact | null }
> = true;
export const revisionResponse: Equal<
  ReadRevision["responses"][200]["content"]["application/json"],
  Revision
> = true;
export const exactRoute: Equal<Route["get"], ReadRevision> = true;
export const exactRevisionScope: Equal<
  ReadRevision["parameters"]["path"],
  {
    tenant_id: string;
    application_project_id: string;
    workspace_id: string;
    revision_id: string;
  }
> = true;
export const observationOnly: Equal<ReadRevision["requestBody"], undefined> =
  true;
export const noQuery: Equal<ReadRevision["parameters"]["query"], undefined> =
  true;
export const opaqueManifest: Equal<Revision["manifest_artifact_id"], string> =
  true;
