import { createHash } from "node:crypto";
import { expect, it } from "vitest";
import type { FileScope, Revision } from "./workspace-files";
import {
  documentChoices,
  reviewSpecification,
  specificationsPath,
  validateSpecificationPage,
  validateSpecificationReceipt,
  acceptanceCommand,
  assessmentCommand,
  namedAnchors,
  readinessPath,
  validateAcceptanceReceipt,
  validateAssessment,
  validateAssessmentReceipt,
  validatePinnedDocuments,
  validateReadinessPreview,
} from "./workspace-specifications";
import type {
  Assessment,
  AssessmentBody,
  ReadinessPreview,
  Specification,
} from "./workspace-specifications";

function readinessFixture() {
  const revision = source();
  const original = reviewSpecification(
    revision,
    scope,
    "artifact-one",
    "artifact-two",
    ["AC-A"],
  );
  const proposal: Specification = {
    ...receipt().row,
    state: "draft",
    digest: original.digest,
    acceptance_ids: ["AC-A"],
  };
  const first = {
    document: "requirements" as const,
    start_byte: 0,
    end_byte: 10,
    source_digest: "a".repeat(64),
    sha256: "c".repeat(64),
  };
  const second = {
    document: "design" as const,
    start_byte: 0,
    end_byte: 20,
    source_digest: "b".repeat(64),
    sha256: "d".repeat(64),
  };
  const identity = {
    profile: "aep-markdown-review-v1" as const,
    proposal: {
      tenant_id: scope.tenant,
      application_project_id: scope.project,
      cloud_workspace_id: scope.workspace,
      specification_id: proposal.specification_id,
      revision: 1,
      digest: proposal.digest,
    },
    source: {
      tenant_id: scope.tenant,
      application_project_id: scope.project,
      cloud_workspace_id: scope.workspace,
      source_revision_id: revision.revision_id,
      source_manifest_digest: revision.manifest_digest,
      requirements: {
        file_id: "file-one",
        artifact_id: "artifact-one",
        sha256: "a".repeat(64),
      },
      design: {
        file_id: "file-two",
        artifact_id: "artifact-two",
        sha256: "b".repeat(64),
      },
      acceptance_ids: ["AC-A"],
    },
    inventory: {
      requirements: [
        {
          requirement_id: "REQ-A",
          attributes: { status: "active", priority: "P0", type: "feature" },
          anchor: first,
          acceptance_ids: ["AC-A"],
          sections: [
            {
              kind: "acceptance_criteria" as const,
              anchor: { ...first, start_byte: 1 },
              nonempty: true,
            },
          ],
        },
      ],
      features: [
        {
          feature_id: "FEAT-A",
          attributes: {
            status: "ready",
            delivery: "unassessed",
            priority: "P0",
            version: 1,
          },
          anchor: second,
          requirement_ids: ["REQ-A"],
          sections: [
            {
              kind: "selected_option" as const,
              anchor: { ...second, end_byte: 10 },
              nonempty: true,
            },
            {
              kind: "alternatives_considered" as const,
              anchor: { ...second, start_byte: 10 },
              nonempty: true,
            },
          ],
        },
      ],
      acceptance_criteria: [
        {
          acceptance_id: "AC-A",
          requirement_id: "REQ-A",
          anchor: { ...first, end_byte: 5 },
        },
      ],
    },
    machine_blocking_codes: [],
  };
  const preview: ReadinessPreview = {
    ...identity,
    preview_digest: hash(identity),
    excerpts: {
      requirements: [
        { requirement_id: "REQ-A", title_excerpt: "Requirements" },
      ],
      features: [{ feature_id: "FEAT-A", title_excerpt: "Design" }],
      acceptance_criteria: [{ acceptance_id: "AC-A", text_excerpt: "Result" }],
    },
  };
  const body: AssessmentBody = {
    expected_revision: 1,
    digest: proposal.digest,
    preview_digest: preview.preview_digest,
    dispositions: [
      {
        requirement_id: "REQ-A",
        disposition: "included",
        rationale: null,
        replacement_requirement_ids: [],
      },
    ],
    questions: [],
    external_normative_dependencies: [],
    review_statement: {
      text: "I reviewed completeness and decisions.",
      anchors: [{ document: "requirements", start_byte: 0, end_byte: 10 }],
    },
  };
  const semantic = {
    profile: identity.profile,
    assessment_id: "assessment-one",
    proposal: identity.proposal,
    preview_digest: preview.preview_digest,
    review: {
      dispositions: body.dispositions,
      questions: [],
      external_normative_dependencies: [],
      review_statement: { text: body.review_statement.text, anchors: [first] },
    },
    blocking_codes: [],
    reviewer: { tenant_id: scope.tenant, principal_id: scope.principal },
    created_at: "2026-12-04T00:00:00.000001Z",
  };
  const assessment: Assessment = { ...semantic, digest: hash(semantic) };
  return { proposal, revision, preview, body, assessment };
}

it.each(["ready", "accepted", "superseded"] as const)(
  "accepts current %s projections while preserving historical creation receipt restrictions",
  (state) => {
    const t = receipt(),
      row = { ...t.row, state, blocking_codes: [] };
    expect(
      validateSpecificationPage({ items: [row], next_cursor: null }, scope)
        .items[0],
    ).toEqual(row);
    expect(() =>
      validateSpecificationReceipt(
        row,
        specificationsPath(scope),
        scope,
        t.review,
      ),
    ).toThrow();
  },
);
it.each([
  { state: "draft", blocking_codes: [] },
  { state: "ready", blocking_codes: ["blocked"] },
  { state: "accepted", blocking_codes: ["blocked"] },
  { state: "conflicted", blocking_codes: ["blocked"] },
])("rejects inconsistent current projection %j", (change) => {
  expect(() =>
    validateSpecificationPage(
      { items: [{ ...receipt().row, ...change }], next_cursor: null },
      scope,
    ),
  ).toThrow();
});
it("binds a complete preview and old pinned revision independently of current Files state", () => {
  const t = readinessFixture();
  expect(validateReadinessPreview(t.preview, scope, t.proposal)).toEqual(
    t.preview,
  );
  expect(validatePinnedDocuments(t.revision, scope, t.preview)).toEqual(
    t.revision,
  );
  expect(() =>
    validatePinnedDocuments(
      { ...t.revision, revision_id: "new-current-head" },
      scope,
      t.preview,
    ),
  ).toThrow();
  const changed = structuredClone(t.revision);
  changed.manifest.entries[0]!.file_id = "same-hash-wrong-file";
  changed.manifest_digest = hash(changed.manifest);
  expect(() => validatePinnedDocuments(changed, scope, t.preview)).toThrow();
});
it.each([
  "proposal",
  "scope",
  "source",
  "digest",
  "inventory",
  "anchor",
  "unicode",
  "float",
])("rejects preview %s substitution", (kind) => {
  const t = readinessFixture(),
    p = structuredClone(t.preview);
  if (kind === "proposal") p.proposal.specification_id = "other";
  if (kind === "scope") p.source.application_project_id = "other";
  if (kind === "source") p.source.requirements.file_id = "other";
  if (kind === "digest") p.preview_digest = "0".repeat(64);
  if (kind === "inventory") p.inventory.acceptance_criteria = [];
  if (kind === "anchor")
    p.inventory.requirements[0]!.anchor.source_digest = "0".repeat(64);
  if (kind === "unicode") p.excerpts.requirements[0]!.title_excerpt = "\ud800";
  if (kind === "float") p.inventory.requirements[0]!.anchor.start_byte = 0.5;
  expect(() => validateReadinessPreview(p, scope, t.proposal)).toThrow();
});
it("keeps duplicate named identities distinct by complete source spans", () => {
  const t = readinessFixture();
  t.preview.inventory.requirements.push({
    ...t.preview.inventory.requirements[0]!,
    anchor: {
      ...t.preview.inventory.requirements[0]!.anchor,
      start_byte: 1,
      end_byte: 9,
    },
    sections: [],
  });
  const options = namedAnchors(t.preview).filter((x) =>
    x.label.startsWith("Requirement REQ-A"),
  );
  expect(options).toHaveLength(2);
  expect(options[0]!.key).not.toBe(options[1]!.key);
  expect(options.map((x) => x.anchor)).toEqual([
    { document: "requirements", start_byte: 0, end_byte: 10 },
    { document: "requirements", start_byte: 1, end_byte: 9 },
  ]);
});
it("submits only user-authored review and selected server spans without authority fields", () => {
  const t = readinessFixture();
  const {
    expected_revision: _revision,
    digest: _digest,
    preview_digest: _preview,
    ...review
  } = t.body;
  expect(assessmentCommand(t.preview, review)).toEqual(t.body);
  expect(
    validateAssessmentReceipt(
      t.assessment,
      readinessPath(scope, t.proposal.specification_id, "readiness-assessment"),
      scope,
      t.proposal,
      t.preview,
      t.body,
    ),
  ).toEqual(t.assessment);
});
it.each([
  "empty-statement",
  "no-anchor",
  "fabricated-anchor",
  "missing-disposition",
  "duplicate-disposition",
  "overlong",
  "surrogate",
  "nul",
  "anchor-limit",
  "byte-limit",
])("rejects final review %s before dispatch", (kind) => {
  const t = readinessFixture(),
    body = structuredClone(t.body);
  if (kind === "empty-statement") body.review_statement.text = " \n";
  if (kind === "no-anchor") body.review_statement.anchors = [];
  if (kind === "fabricated-anchor")
    body.review_statement.anchors[0]!.end_byte = 8;
  if (kind === "missing-disposition") body.dispositions = [];
  if (kind === "duplicate-disposition")
    body.dispositions.push(body.dispositions[0]!);
  if (kind === "overlong") body.review_statement.text = "💡".repeat(2049);
  if (kind === "surrogate") body.review_statement.text = "\udfff";
  if (kind === "nul") body.review_statement.text = "x\0y";
  if (kind === "anchor-limit")
    body.review_statement.anchors = Array.from(
      { length: 65 },
      () => body.review_statement.anchors[0]!,
    );
  if (kind === "byte-limit")
    body.questions = Array.from({ length: 32 }, (_, index) => ({
      question_id: `Q${index}`,
      text: "💡".repeat(2048),
      anchors: body.review_statement.anchors,
      answer: null,
    }));
  const {
    expected_revision: _revision,
    digest: _digest,
    preview_digest: _preview,
    ...review
  } = body;
  expect(() => assessmentCommand(t.preview, review)).toThrow();
});
it.each([
  "wrong-location",
  "wrong-actor",
  "wrong-preview",
  "changed-review",
  "wrong-record-digest",
  "wrong-proposal",
  "changed-anchor",
])("rejects assessment receipt %s", (kind) => {
  const t = readinessFixture(),
    value = structuredClone(t.assessment);
  let location = readinessPath(
    scope,
    t.proposal.specification_id,
    "readiness-assessment",
  );
  if (kind === "wrong-location") location += "/other";
  if (kind === "wrong-actor") value.reviewer.principal_id = "other-reviewer";
  if (kind === "wrong-preview") value.preview_digest = "0".repeat(64);
  if (kind === "changed-review") value.review.review_statement.text = "Changed";
  if (kind === "wrong-proposal") value.proposal.specification_id = "other";
  if (kind === "changed-anchor")
    value.review.review_statement.anchors[0]!.sha256 = "0".repeat(64);
  const { digest: _digest, ...semantic } = value;
  value.digest =
    kind === "wrong-record-digest" ? "0".repeat(64) : hash(semantic);
  expect(() =>
    validateAssessmentReceipt(
      value,
      location,
      scope,
      t.proposal,
      t.preview,
      t.body,
    ),
  ).toThrow();
});
it("reads another authorized reviewer's stored assessment without claiming it acknowledges this user's command", () => {
  const t = readinessFixture();
  t.assessment.reviewer.principal_id = "another-reviewer";
  const { digest: _digest, ...semantic } = t.assessment;
  t.assessment.digest = hash(semantic);
  expect(validateAssessment(t.assessment, scope, t.proposal)).toEqual(
    t.assessment,
  );
  expect(() =>
    validateAssessmentReceipt(
      t.assessment,
      readinessPath(scope, t.proposal.specification_id, "readiness-assessment"),
      scope,
      t.proposal,
      t.preview,
      t.body,
    ),
  ).toThrow();
});
it("pins independent nullable accepted-head CAS and validates historical acceptance separately", () => {
  const t = readinessFixture(),
    proposal = { ...t.proposal, state: "ready" as const, blocking_codes: [] };
  const head = {
    specification_id: "older",
    revision: 1,
    digest: "f".repeat(64),
  };
  const command = acceptanceCommand(proposal, t.assessment, head);
  head.specification_id = "changed";
  expect(command.expected_accepted_head?.specification_id).toBe("older");
  expect(command.readiness_assessment_id).toBe(t.assessment.assessment_id);
  expect(
    acceptanceCommand(proposal, t.assessment, null).expected_accepted_head,
  ).toBeNull();
  expect(
    validateAcceptanceReceipt(
      { ...proposal, state: "accepted" },
      specificationsPath(scope),
      scope,
      proposal,
    ).state,
  ).toBe("accepted");
  expect(() =>
    validateAcceptanceReceipt(
      { ...proposal, state: "superseded" },
      specificationsPath(scope),
      scope,
      proposal,
    ),
  ).toThrow();
  expect(() =>
    acceptanceCommand({ ...proposal, state: "accepted" }, t.assessment, null),
  ).toThrow();
  expect(() =>
    acceptanceCommand(
      proposal,
      { ...t.assessment, blocking_codes: ["blocked"] },
      null,
    ),
  ).toThrow();
});

const scope: FileScope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
  workspace: "workspace-one",
};
function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  return value && typeof value === "object"
    ? Object.fromEntries(
        Object.entries(value)
          .sort()
          .map(([key, item]) => [key, canonical(item)]),
      )
    : value;
}
const hash = (value: unknown) =>
  createHash("sha256")
    .update(JSON.stringify(canonical(value)))
    .digest("hex");
function source(): Revision {
  const manifest: Revision["manifest"] = {
    schema_version: 1,
    path_policy: "nfc-posix-relative-no-links-v1",
    entries: [
      {
        logical_path: "requirements.md",
        file_id: "file-one",
        artifact_id: "artifact-one",
        sha256: "a".repeat(64),
        bytes: 10,
        classification: "private",
        lineage_id: "lineage-one",
      },
      {
        logical_path: "design.md",
        file_id: "file-two",
        artifact_id: "artifact-two",
        sha256: "b".repeat(64),
        bytes: 20,
        classification: "private",
        lineage_id: "lineage-two",
      },
    ],
    total_bytes: 30,
  };
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: scope.workspace,
    revision_id: "source-one",
    parent_revision_id: null,
    manifest_artifact_id: "manifest-one",
    manifest_digest: hash(manifest),
    manifest,
    created_at: "2026-12-04T00:00:00Z",
  };
}
function receipt() {
  const s = source();
  const review = reviewSpecification(s, scope, "artifact-one", "artifact-two", [
    "AC-2",
    " AC-1 ",
  ]);
  const expected = hash({
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: scope.workspace,
    source_revision_id: s.revision_id,
    source_manifest_digest: s.manifest_digest,
    requirements: {
      file_id: "file-one",
      artifact_id: "artifact-one",
      sha256: "a".repeat(64),
    },
    design: {
      file_id: "file-two",
      artifact_id: "artifact-two",
      sha256: "b".repeat(64),
    },
    acceptance_ids: ["AC-2", " AC-1 "],
  });
  return {
    review,
    expected,
    row: {
      tenant_id: scope.tenant,
      application_project_id: scope.project,
      cloud_workspace_id: scope.workspace,
      specification_id: "spec-one",
      revision: 1,
      source_revision_id: s.revision_id,
      requirements_digest: "a".repeat(64),
      design_digest: "b".repeat(64),
      acceptance_ids: ["AC-2", " AC-1 "],
      state: "draft",
      digest: expected,
      blocking_codes: ["SPECIFICATION_READINESS_UNASSESSED"],
    },
  };
}
it("pins exact trusted source metadata and ordered literal acceptance IDs using the independent digest", () => {
  const { review, row, expected } = receipt();
  expect(review.digest).toBe(expected);
  expect(Object.keys(review.body).sort()).toEqual([
    "acceptance_ids",
    "design_artifact_id",
    "requirements_artifact_id",
    "source_revision_id",
  ]);
  expect(
    validateSpecificationReceipt(row, specificationsPath(scope), scope, review),
  ).toEqual(row);
});
it("detaches the review from later source and acceptance mutations", () => {
  const s = source(),
    ids = ["AC-one"];
  const review = reviewSpecification(
    s,
    scope,
    "artifact-one",
    "artifact-two",
    ids,
  );
  s.manifest.entries[0]!.logical_path = "changed.md";
  ids[0] = "different";
  expect(review.source.manifest.entries[0]!.logical_path).toBe(
    "requirements.md",
  );
  expect(review.body.acceptance_ids).toEqual(["AC-one"]);
});
it("deduplicates named aliases and allows the same artifact in both roles", () => {
  const s = source();
  s.manifest.entries.push({
    ...s.manifest.entries[0]!,
    logical_path: "alias.md",
  });
  s.manifest.total_bytes += s.manifest.entries[0]!.bytes;
  s.manifest_digest = hash(s.manifest);
  expect(documentChoices(s, scope)).toHaveLength(2);
  expect(documentChoices(s, scope)[0]!.paths).toEqual([
    "requirements.md",
    "alias.md",
  ]);
  expect(
    reviewSpecification(s, scope, "artifact-one", "artifact-one", ["AC-1"]).body
      .design_artifact_id,
  ).toBe("artifact-one");
});
it.each([
  "foreign-tenant",
  "foreign-project",
  "foreign-workspace",
  "manifest-hash",
  "unpublished-artifact",
  "inconsistent-alias",
])("rejects %s", (kind) => {
  const s = source();
  let requirements = "artifact-one";
  if (kind === "foreign-tenant") s.tenant_id = "elsewhere";
  if (kind === "foreign-project") s.application_project_id = "elsewhere";
  if (kind === "foreign-workspace") s.cloud_workspace_id = "elsewhere";
  if (kind === "manifest-hash") s.manifest_digest = "0".repeat(64);
  if (kind === "unpublished-artifact") requirements = "staging-only";
  if (kind === "inconsistent-alias") {
    s.manifest.entries[1]!.artifact_id = "artifact-one";
    s.manifest_digest = hash(s.manifest);
  }
  expect(() =>
    reviewSpecification(s, scope, requirements, "artifact-two", ["AC-1"]),
  ).toThrow();
});
it.each(
  [
    [],
    [""],
    ["one", "one"],
    ["x".repeat(513)],
    ["a\0b"],
    ["\ud800"],
    Array.from({ length: 101 }, (_, i) => `AC-${i}`),
  ].map((ids) => ({ ids })),
)("rejects invalid acceptance declarations %#", ({ ids }) => {
  expect(() =>
    reviewSpecification(source(), scope, "artifact-one", "artifact-two", ids),
  ).toThrow();
});
it("accepts 100 distinct declarations and 512 supplementary scalar values", () => {
  const ids = [
    "😀".repeat(512),
    ...Array.from({ length: 99 }, (_, i) => `AC-${i}`),
  ];
  expect(
    reviewSpecification(source(), scope, "artifact-one", "artifact-two", ids)
      .body.acceptance_ids,
  ).toEqual(ids);
});
it.each([
  { tenant_id: "foreign" },
  { application_project_id: "foreign" },
  { cloud_workspace_id: "foreign" },
  { source_revision_id: "new-head" },
  { revision: 2 },
  { revision: 1.5 },
  { state: "ready" },
  { specification_id: "" },
  { specification_id: "bad\0id" },
  { digest: "f".repeat(64) },
  { requirements_digest: "f".repeat(64) },
  { design_digest: "f".repeat(64) },
  { blocking_codes: [] },
  { blocking_codes: ["SPECIFICATION_READINESS_UNASSESSED", "extra"] },
  { acceptance_ids: [" AC-1 ", "AC-2"] },
  { unexpected: true },
])("rejects mismatched receipt %#", (change) => {
  const { review, row } = receipt();
  expect(() =>
    validateSpecificationReceipt(
      { ...row, ...change },
      specificationsPath(scope),
      scope,
      review,
    ),
  ).toThrow();
});
it.each([
  null,
  "https://foreign.invalid/specifications",
  specificationsPath(scope) + "/spec-one",
  specificationsPath(scope) + "?x=1",
  specificationsPath(scope) + "#x",
  specificationsPath({ ...scope, workspace: "foreign" }),
])("rejects noncanonical receipt Location %#", (location) => {
  const { review, row } = receipt();
  expect(() =>
    validateSpecificationReceipt(row, location, scope, review),
  ).toThrow();
});
it("quotes all path components exactly like the canonical collection Location", () => {
  expect(
    specificationsPath({
      ...scope,
      tenant: "a!'()*",
      project: "p/%",
      workspace: "文 件",
    }),
  ).toBe(
    "/v1/tenants/a%21%27%28%29%2A/projects/p%2F%25/workspaces/%E6%96%87%20%E4%BB%B6/specifications",
  );
});
it("lists immutable summaries without inventing original artifact selections", () => {
  const { row } = receipt();
  expect(
    validateSpecificationPage({ items: [row], next_cursor: "next" }, scope)
      .items[0],
  ).toEqual(row);
  expect(row).not.toHaveProperty("requirements_artifact_id");
});
it.each(["duplicate", "foreign", "cursor", "too-many", "extra"])(
  "rejects invalid page %s",
  (kind) => {
    const { row } = receipt();
    const value = { items: [row], next_cursor: null as string | null };
    if (kind === "duplicate") value.items.push(row);
    if (kind === "foreign")
      value.items[0] = { ...row, cloud_workspace_id: "foreign" };
    if (kind === "cursor") value.next_cursor = "bad\0cursor";
    if (kind === "too-many")
      value.items = Array.from({ length: 101 }, (_, i) => ({
        ...row,
        specification_id: `spec-${i}`,
      }));
    const candidate = kind === "extra" ? { ...value, extra: 1 } : value;
    expect(() => validateSpecificationPage(candidate, scope)).toThrow();
  },
);
