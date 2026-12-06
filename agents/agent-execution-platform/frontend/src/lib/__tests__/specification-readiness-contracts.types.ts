/** Compile-only route/nullable-field proof; no semantic readiness or permission claim. */
import type { components, operations, paths } from "../generated/api";

type Equal<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Preview = components["schemas"]["SpecificationReadinessPreview"];
type Command = components["schemas"]["SpecificationReadinessAssessmentCreate"];
type Assessment = components["schemas"]["SpecificationReadinessAssessment"];
type Accept = components["schemas"]["SpecificationAccept"];
type Head = components["schemas"]["SpecificationHeadReference"];
type GetPreview = operations["get_specification_readiness_preview"];
type PostAssessment = operations["create_specification_readiness_assessment"];
type GetAssessment = operations["get_specification_readiness_assessment"];
type PostAccept = operations["accept_specification_revision"];
type Scope = {
  tenant_id: string;
  application_project_id: string;
  workspace_id: string;
  id: string;
};

export const previewResponse: Equal<
  GetPreview["responses"][200]["content"]["application/json"],
  Preview
> = true;
export const assessmentResponse: Equal<
  PostAssessment["responses"][201]["content"]["application/json"],
  Assessment
> = true;
export const assessmentReadResponse: Equal<
  GetAssessment["responses"][200]["content"]["application/json"],
  Assessment
> = true;
export const assessmentBody: Equal<
  PostAssessment["requestBody"]["content"]["application/json"],
  Command
> = true;
export const acceptBody: Equal<
  PostAccept["requestBody"]["content"]["application/json"],
  Accept
> = true;
export const acceptResponse: Equal<
  PostAccept["responses"][201]["content"]["application/json"],
  components["schemas"]["SpecificationRevision"]
> = true;
export const previewScope: Equal<GetPreview["parameters"]["path"], Scope> =
  true;
export const assessmentScope: Equal<
  GetAssessment["parameters"]["path"],
  Scope
> = true;
export const previewQuery: Equal<
  GetPreview["parameters"]["query"],
  { expected_revision: number; digest: string }
> = true;
export const noReadBody: Equal<
  GetPreview["requestBody"] | GetAssessment["requestBody"],
  undefined
> = true;
export const nullableHead: Equal<
  Accept["expected_accepted_head"],
  Head | null
> = true;
export const requiredHead: Equal<
  Pick<Accept, "expected_accepted_head">,
  { expected_accepted_head: Head | null }
> = true;
export const assessmentPins: Equal<
  Pick<Accept, "readiness_assessment_id" | "readiness_assessment_digest">,
  { readiness_assessment_id: string; readiness_assessment_digest: string }
> = true;
export const nullableAnswer: Equal<
  Command["questions"][number]["answer"],
  {
    text: string;
    anchors: {
      document: "requirements" | "design";
      start_byte: number;
      end_byte: number;
    }[];
  } | null
> = true;
export const requiredAnswer: Equal<
  Pick<Command["questions"][number], "answer">,
  { answer: Command["questions"][number]["answer"] }
> = true;
export const noCommandAuthority: Equal<
  Extract<keyof Command, "ready" | "reviewer" | "blocking_codes" | "state">,
  never
> = true;
export const sourceAnchorPins: Equal<
  Pick<
    Assessment["review"]["review_statement"]["anchors"][number],
    "source_digest" | "sha256"
  >,
  { source_digest: string; sha256: string }
> = true;
export const previewRoute: Equal<
  paths["/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/specifications/{id}/readiness-preview"]["get"],
  GetPreview
> = true;
export const assessmentRoute: Equal<
  paths["/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/specifications/{id}/readiness-assessment"]["post"],
  PostAssessment
> = true;
