import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import { fileDigest, validateRevision } from "./workspace-files";
import type { FileScope, Revision } from "./workspace-files";

const names = [
  "SpecificationRevisionCreate",
  "SpecificationRevision",
  "SpecificationRevisionPage",
  "SpecificationReadinessPreview",
  "SpecificationReadinessAssessmentCreate",
  "SpecificationReadinessAssessment",
  "SpecificationAccept",
] as const;
type Contracts = Pick<components["schemas"], (typeof names)[number]>;
export type Specification = Contracts["SpecificationRevision"];
export type SpecificationPage = Contracts["SpecificationRevisionPage"];
export type SpecificationBody = Contracts["SpecificationRevisionCreate"];
export type ReadinessPreview = Contracts["SpecificationReadinessPreview"];
export type AssessmentBody =
  Contracts["SpecificationReadinessAssessmentCreate"];
export type Assessment = Contracts["SpecificationReadinessAssessment"];
export type AcceptBody = Contracts["SpecificationAccept"];
export type ReviewAnchor =
  AssessmentBody["review_statement"]["anchors"][number];
export type AnchorChoice = { key: string; label: string; anchor: ReviewAnchor };
export type FinalReview = Pick<
  AssessmentBody,
  | "dispositions"
  | "questions"
  | "external_normative_dependencies"
  | "review_statement"
>;
export type DocumentChoice = {
  artifact: string;
  file: string;
  sha256: string;
  paths: string[];
};
export type SpecificationReview = {
  source: Revision;
  body: SpecificationBody;
  digest: string;
};
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
});
addFormats(ajv);
ajv.addSchema(schema, "workspace-specifications");
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ $ref: `workspace-specifications#/$defs/${name}` }),
  ]),
);
function validate<Name extends (typeof names)[number]>(
  name: Name,
  value: unknown,
): Contracts[Name] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid specification contract");
  return value as Contracts[Name];
}
function identity(value: string): boolean {
  const points = [...value];
  return (
    points.length >= 1 &&
    points.length <= 512 &&
    !points.some((point) => {
      const code = point.codePointAt(0)!;
      return code === 0 || (code >= 0xd800 && code <= 0xdfff);
    })
  );
}
const digest = (value: string) =>
  value.length === 64 && !/[^a-f0-9]/.test(value);
function component(value: string): string {
  if (!identity(value)) throw new Error("Invalid specification scope");
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (char) => "%" + char.charCodeAt(0).toString(16).toUpperCase(),
  );
}
export function specificationsPath(scope: FileScope): string {
  return `/v1/tenants/${component(scope.tenant)}/projects/${component(scope.project)}/workspaces/${component(scope.workspace)}/specifications`;
}
export function documentChoices(
  source: Revision,
  scope: FileScope,
): DocumentChoice[] {
  validateRevision(source, scope, source.revision_id);
  const choices = new Map<string, DocumentChoice>();
  for (const entry of source.manifest.entries) {
    if (
      ![entry.artifact_id, entry.file_id].every(identity) ||
      !digest(entry.sha256)
    )
      throw new Error("Invalid specification document");
    const prior = choices.get(entry.artifact_id);
    if (prior) {
      if (prior.file !== entry.file_id || prior.sha256 !== entry.sha256)
        throw new Error("Inconsistent document aliases");
      prior.paths.push(entry.logical_path);
    } else {
      choices.set(entry.artifact_id, {
        artifact: entry.artifact_id,
        file: entry.file_id,
        sha256: entry.sha256,
        paths: [entry.logical_path],
      });
    }
  }
  return [...choices.values()];
}
export function reviewSpecification(
  source: Revision,
  scope: FileScope,
  requirements: string,
  design: string,
  acceptance: string[],
): SpecificationReview {
  const choices = documentChoices(source, scope);
  const body = validate("SpecificationRevisionCreate", {
    source_revision_id: source.revision_id,
    requirements_artifact_id: requirements,
    design_artifact_id: design,
    acceptance_ids: [...acceptance],
  });
  if (
    ![body.source_revision_id, requirements, design, ...acceptance].every(
      identity,
    )
  )
    throw new Error("Invalid specification values");
  function document(id: string) {
    const choice = choices.find((item) => item.artifact === id);
    if (!choice) throw new Error("Document is outside this saved revision");
    return {
      file_id: choice.file,
      artifact_id: choice.artifact,
      sha256: choice.sha256,
    };
  }
  const semantic = {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: scope.workspace,
    source_revision_id: source.revision_id,
    source_manifest_digest: source.manifest_digest,
    requirements: document(requirements),
    design: document(design),
    acceptance_ids: body.acceptance_ids,
  };
  return {
    source: structuredClone(source),
    body,
    digest: fileDigest(semantic),
  };
}
function checkedRecord(value: unknown, scope: FileScope): Specification {
  const row = validate("SpecificationRevision", value);
  if (
    row.tenant_id !== scope.tenant ||
    row.application_project_id !== scope.project ||
    row.cloud_workspace_id !== scope.workspace ||
    !identity(row.specification_id) ||
    !identity(row.source_revision_id) ||
    row.revision !== 1 ||
    !["draft", "ready", "accepted", "superseded"].includes(row.state) ||
    (row.state === "draft"
      ? row.blocking_codes.length === 0
      : row.blocking_codes.length !== 0) ||
    ![row.digest, row.requirements_digest, row.design_digest].every(digest) ||
    !row.acceptance_ids.every(identity)
  )
    throw new Error("Specification identity differs");
  return row;
}
export function validateSpecificationReceipt(
  value: unknown,
  location: string | null,
  scope: FileScope,
  review: SpecificationReview,
): Specification {
  const expected = reviewSpecification(
    review.source,
    scope,
    review.body.requirements_artifact_id,
    review.body.design_artifact_id,
    review.body.acceptance_ids,
  );
  const row = checkedRecord(value, scope);
  const choices = documentChoices(review.source, scope);
  if (
    row.state !== "draft" ||
    row.blocking_codes.length !== 1 ||
    row.blocking_codes[0] !== "SPECIFICATION_READINESS_UNASSESSED" ||
    location !== specificationsPath(scope) ||
    review.body.source_revision_id !== review.source.revision_id ||
    row.source_revision_id !== review.body.source_revision_id ||
    row.digest !== expected.digest ||
    review.digest !== expected.digest ||
    row.requirements_digest !==
      choices.find(
        (item) => item.artifact === review.body.requirements_artifact_id,
      )?.sha256 ||
    row.design_digest !==
      choices.find((item) => item.artifact === review.body.design_artifact_id)
        ?.sha256 ||
    JSON.stringify(row.acceptance_ids) !==
      JSON.stringify(review.body.acceptance_ids)
  )
    throw new Error("Specification receipt differs");
  return row;
}
export function validateSpecificationPage(
  value: unknown,
  scope: FileScope,
): SpecificationPage {
  const page = validate("SpecificationRevisionPage", value);
  const ids = new Set<string>();
  for (const item of page.items) {
    const row = checkedRecord(item, scope);
    if (ids.has(row.specification_id))
      throw new Error("Repeated specification");
    ids.add(row.specification_id);
  }
  if (page.next_cursor !== null && !identity(page.next_cursor))
    throw new Error("Invalid specification continuation");
  return page;
}

export function readinessPath(
  scope: FileScope,
  id: string,
  action: "readiness-preview" | "readiness-assessment" | "accept",
): string {
  return `${specificationsPath(scope)}/${component(id)}/${action}`;
}

function same(left: unknown, right: unknown): boolean {
  return fileDigest(left) === fileDigest(right);
}

function strictScalars(value: unknown): void {
  if (typeof value === "string") {
    for (const point of value) {
      const code = point.codePointAt(0)!;
      if (code === 0 || (code >= 0xd800 && code <= 0xdfff))
        throw new Error("Invalid review text");
    }
  } else if (typeof value === "number") {
    if (!Number.isSafeInteger(value)) throw new Error("Invalid review integer");
  } else if (Array.isArray(value)) value.forEach(strictScalars);
  else if (value !== null && typeof value === "object")
    Object.values(value).forEach(strictScalars);
}

function proposalIdentity(proposal: Specification) {
  return {
    tenant_id: proposal.tenant_id,
    application_project_id: proposal.application_project_id,
    cloud_workspace_id: proposal.cloud_workspace_id,
    specification_id: proposal.specification_id,
    revision: proposal.revision,
    digest: proposal.digest,
  };
}

function immutableRecord(row: Specification, original: Specification): boolean {
  const { state: _state, blocking_codes: _codes, ...current } = row;
  const {
    state: _originalState,
    blocking_codes: _originalCodes,
    ...prior
  } = original;
  return same(current, prior);
}

export function validateReadinessPreview(
  value: unknown,
  scope: FileScope,
  original: Specification,
): ReadinessPreview {
  checkedRecord(original, scope);
  const preview = validate("SpecificationReadinessPreview", value);
  strictScalars(preview);
  const source = preview.source;
  if (
    !same(preview.proposal, proposalIdentity(original)) ||
    source.tenant_id !== scope.tenant ||
    source.application_project_id !== scope.project ||
    source.cloud_workspace_id !== scope.workspace ||
    source.source_revision_id !== original.source_revision_id ||
    source.requirements.sha256 !== original.requirements_digest ||
    source.design.sha256 !== original.design_digest ||
    !same(source.acceptance_ids, original.acceptance_ids) ||
    fileDigest(source) !== original.digest ||
    fileDigest({
      profile: preview.profile,
      proposal: preview.proposal,
      source,
      inventory: preview.inventory,
      machine_blocking_codes: preview.machine_blocking_codes,
    }) !== preview.preview_digest ||
    new TextEncoder().encode(JSON.stringify(preview)).length > 1048576
  )
    throw new Error("Readiness preview identity differs");
  for (const fact of previewFacts(preview)) {
    const anchor = fact.anchor;
    if (
      anchor.start_byte >= anchor.end_byte ||
      anchor.source_digest !== source[anchor.document].sha256
    )
      throw new Error("Readiness anchor identity differs");
  }
  return preview;
}

function previewFacts(preview: ReadinessPreview) {
  return [
    ...preview.inventory.requirements.flatMap((row) => [
      { label: `Requirement ${row.requirement_id}`, anchor: row.anchor },
      ...row.sections.map((section) => ({
        label: `${row.requirement_id} · ${section.kind.replaceAll("_", " ")}`,
        anchor: section.anchor,
      })),
    ]),
    ...preview.inventory.features.flatMap((row) => [
      { label: `Feature ${row.feature_id}`, anchor: row.anchor },
      ...row.sections.map((section) => ({
        label: `${row.feature_id} · ${section.kind.replaceAll("_", " ")}`,
        anchor: section.anchor,
      })),
    ]),
    ...preview.inventory.acceptance_criteria.map((row) => ({
      label: `Acceptance ${row.acceptance_id} · ${row.requirement_id}`,
      anchor: row.anchor,
    })),
  ];
}

export function namedAnchors(preview: ReadinessPreview): AnchorChoice[] {
  const seen = new Set<string>();
  return previewFacts(preview).flatMap((fact, index) => {
    const key = JSON.stringify(fact.anchor);
    if (seen.has(key)) return [];
    seen.add(key);
    const { document, start_byte, end_byte } = fact.anchor;
    return [
      {
        key,
        label: `${fact.label} · ${document} · source item ${index + 1}`,
        anchor: { document, start_byte, end_byte },
      },
    ];
  });
}

export function validatePinnedDocuments(
  value: unknown,
  scope: FileScope,
  preview: ReadinessPreview,
): Revision {
  const revision = validateRevision(
    value,
    scope,
    preview.source.source_revision_id,
  );
  if (revision.manifest_digest !== preview.source.source_manifest_digest)
    throw new Error("Pinned manifest differs");
  for (const name of ["requirements", "design"] as const) {
    const pin = preview.source[name];
    const entry = revision.manifest.entries.find(
      (item) =>
        item.file_id === pin.file_id &&
        item.artifact_id === pin.artifact_id &&
        item.sha256 === pin.sha256,
    );
    if (!entry || entry.bytes > 1048576)
      throw new Error("Pinned document is unavailable");
    if (
      previewFacts(preview).some(
        ({ anchor }) =>
          anchor.document === name && anchor.end_byte > entry.bytes,
      )
    )
      throw new Error("Readiness anchor exceeds pinned document");
  }
  return revision;
}

export function assessmentCommand(
  preview: ReadinessPreview,
  review: FinalReview,
): AssessmentBody {
  const body = validate("SpecificationReadinessAssessmentCreate", {
    expected_revision: preview.proposal.revision,
    digest: preview.proposal.digest,
    preview_digest: preview.preview_digest,
    ...structuredClone(review),
  });
  strictScalars(body);
  if (new TextEncoder().encode(JSON.stringify(body)).length > 65536)
    throw new Error("Final review exceeds 64 KiB");
  const requirements = new Set(
    preview.inventory.requirements.map((item) => item.requirement_id),
  );
  const selected = body.dispositions.map((item) => item.requirement_id);
  if (
    new Set(selected).size !== selected.length ||
    selected.length !== requirements.size ||
    selected.some((id) => !requirements.has(id))
  )
    throw new Error("Choose exactly one disposition for every requirement");
  const narratives = [
    body.review_statement,
    ...body.questions,
    ...body.questions.flatMap((item) =>
      item.answer === null ? [] : [item.answer],
    ),
    ...body.external_normative_dependencies,
  ];
  const anchors = narratives.flatMap((item) => item.anchors);
  const allowed = namedAnchors(preview).map((choice) => choice.anchor);
  if (
    anchors.length > 64 ||
    body.questions.length + body.external_normative_dependencies.length > 64 ||
    anchors.some((anchor) => !allowed.some((item) => same(item, anchor)))
  )
    throw new Error(
      "Use at most 64 named source anchors and 64 questions or dependencies",
    );
  if (
    narratives.some(
      (item) => !("description" in item ? item.description : item.text).trim(),
    ) ||
    body.dispositions.some(
      (item) => item.rationale !== null && !item.rationale.trim(),
    )
  )
    throw new Error("Review text must be nonempty");
  return body;
}

export function validateAssessment(
  value: unknown,
  scope: FileScope,
  proposal: Specification,
): Assessment {
  checkedRecord(proposal, scope);
  const record = validate("SpecificationReadinessAssessment", value);
  strictScalars(record);
  const { digest: expected, ...semantic } = record;
  if (
    !same(record.proposal, proposalIdentity(proposal)) ||
    record.reviewer.tenant_id !== scope.tenant ||
    fileDigest(semantic) !== expected ||
    new TextEncoder().encode(JSON.stringify(record)).length > 131072
  )
    throw new Error("Stored assessment identity differs");
  for (const narrative of [
    record.review.review_statement,
    ...record.review.questions,
    ...record.review.questions.flatMap((item) =>
      item.answer === null ? [] : [item.answer],
    ),
    ...record.review.external_normative_dependencies,
  ])
    for (const anchor of narrative.anchors)
      if (
        anchor.start_byte >= anchor.end_byte ||
        anchor.source_digest !==
          (anchor.document === "requirements"
            ? proposal.requirements_digest
            : proposal.design_digest)
      )
        throw new Error("Assessment source differs");
  return record;
}

export function validateAssessmentReceipt(
  value: unknown,
  location: string | null,
  scope: FileScope,
  proposal: Specification,
  preview: ReadinessPreview,
  body: AssessmentBody,
): Assessment {
  const record = validateAssessment(value, scope, proposal);
  if (
    location !==
      readinessPath(scope, proposal.specification_id, "readiness-assessment") ||
    record.preview_digest !== preview.preview_digest ||
    record.reviewer.principal_id !== scope.principal
  )
    throw new Error("Assessment receipt differs");
  const {
    expected_revision: _revision,
    digest: _digest,
    preview_digest: _preview,
    ...submitted
  } = body;
  const expected = structuredClone(submitted);
  const enrich = (anchors: ReviewAnchor[]) =>
    anchors.map((anchor) => {
      const fact = previewFacts(preview).find((item) =>
        same(
          {
            document: item.anchor.document,
            start_byte: item.anchor.start_byte,
            end_byte: item.anchor.end_byte,
          },
          anchor,
        ),
      );
      if (!fact) throw new Error("Unrecognized submitted anchor");
      return fact.anchor;
    });
  const enriched = {
    dispositions: expected.dispositions,
    questions: expected.questions.map((item) => ({
      ...item,
      anchors: enrich(item.anchors),
      answer:
        item.answer === null
          ? null
          : { ...item.answer, anchors: enrich(item.answer.anchors) },
    })),
    external_normative_dependencies:
      expected.external_normative_dependencies.map((item) => ({
        ...item,
        anchors: enrich(item.anchors),
      })),
    review_statement: {
      ...expected.review_statement,
      anchors: enrich(expected.review_statement.anchors),
    },
  };
  if (!same(enriched, record.review))
    throw new Error("Assessment review differs from original command");
  return record;
}

export function acceptanceCommand(
  proposal: Specification,
  assessment: Assessment,
  head: AcceptBody["expected_accepted_head"],
): AcceptBody {
  if (
    proposal.state !== "ready" ||
    assessment.blocking_codes.length ||
    !same(assessment.proposal, proposalIdentity(proposal))
  )
    throw new Error("An exact clear current assessment is required");
  const body = validate("SpecificationAccept", {
    expected_revision: proposal.revision,
    digest: proposal.digest,
    expected_accepted_head: structuredClone(head),
    readiness_assessment_id: assessment.assessment_id,
    readiness_assessment_digest: assessment.digest,
  });
  strictScalars(body);
  return body;
}

export function validateAcceptanceReceipt(
  value: unknown,
  location: string | null,
  scope: FileScope,
  original: Specification,
): Specification {
  const row = checkedRecord(value, scope);
  if (
    location !== specificationsPath(scope) ||
    row.state !== "accepted" ||
    !immutableRecord(row, original)
  )
    throw new Error("Acceptance receipt differs");
  return row;
}
