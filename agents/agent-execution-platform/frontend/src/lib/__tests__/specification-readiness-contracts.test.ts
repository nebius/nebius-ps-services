// @vitest-environment node
/** Synthetic wire shapes only; current authority and semantic readiness are server-owned. */
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import type { components } from "../generated/api";
import schema from "../generated/runtime.schema.json";

const anchor = {
  document: "requirements",
  start_byte: 0,
  end_byte: 10,
} as const;
const sourceAnchor = {
  ...anchor,
  source_digest: "a".repeat(64),
  sha256: "b".repeat(64),
};
const proposal = {
  tenant_id: "tenant",
  application_project_id: "project",
  cloud_workspace_id: "workspace",
  specification_id: "specification",
  revision: 1,
  digest: "c".repeat(64),
};
const preview = {
  profile: "aep-markdown-review-v1",
  proposal,
  source: {
    tenant_id: "tenant",
    application_project_id: "project",
    cloud_workspace_id: "workspace",
    source_revision_id: "revision",
    source_manifest_digest: "d".repeat(64),
    requirements: {
      file_id: "requirements",
      artifact_id: "requirements-artifact",
      sha256: "a".repeat(64),
    },
    design: {
      file_id: "design",
      artifact_id: "design-artifact",
      sha256: "e".repeat(64),
    },
    acceptance_ids: ["AC-1"],
  },
  inventory: {
    requirements: [
      {
        requirement_id: "REQ-1",
        attributes: { status: "active", priority: "P0", type: "feature" },
        anchor: sourceAnchor,
        acceptance_ids: ["AC-1"],
        sections: [
          { kind: "acceptance_criteria", anchor: sourceAnchor, nonempty: true },
        ],
      },
    ],
    features: [
      {
        feature_id: "FEAT-1",
        requirement_ids: ["REQ-1"],
        attributes: {
          status: "ready",
          delivery: "implemented",
          priority: "P0",
          version: 1,
        },
        anchor: { ...sourceAnchor, document: "design" },
        sections: [
          {
            kind: "selected_option",
            anchor: { ...sourceAnchor, document: "design" },
            nonempty: true,
          },
          {
            kind: "alternatives_considered",
            anchor: { ...sourceAnchor, document: "design" },
            nonempty: true,
          },
        ],
      },
    ],
    acceptance_criteria: [
      { acceptance_id: "AC-1", requirement_id: "REQ-1", anchor: sourceAnchor },
    ],
  },
  machine_blocking_codes: [],
  preview_digest: "f".repeat(64),
  excerpts: {
    requirements: [{ requirement_id: "REQ-1", title_excerpt: "Requirement" }],
    features: [{ feature_id: "FEAT-1", title_excerpt: "Feature" }],
    acceptance_criteria: [
      { acceptance_id: "AC-1", text_excerpt: "Expected behavior" },
    ],
  },
} satisfies components["schemas"]["SpecificationReadinessPreview"];
const command = {
  expected_revision: 1,
  digest: proposal.digest,
  preview_digest: preview.preview_digest,
  dispositions: [
    {
      requirement_id: "REQ-1",
      disposition: "included",
      rationale: null,
      replacement_requirement_ids: [],
    },
  ],
  questions: [
    {
      question_id: "Q-1",
      text: "Is the boundary covered?",
      anchors: [anchor],
      answer: null,
    },
  ],
  external_normative_dependencies: [],
  review_statement: {
    text: "Explicit synthetic review statement.",
    anchors: [anchor],
  },
} satisfies components["schemas"]["SpecificationReadinessAssessmentCreate"];
const assessment = {
  profile: "aep-markdown-review-v1",
  assessment_id: "assessment",
  proposal,
  preview_digest: preview.preview_digest,
  review: {
    dispositions: command.dispositions,
    questions: [
      {
        ...command.questions[0],
        anchors: [sourceAnchor],
        answer: { text: "Boundary reviewed.", anchors: [sourceAnchor] },
      },
    ],
    external_normative_dependencies: [],
    review_statement: {
      text: command.review_statement.text,
      anchors: [sourceAnchor],
    },
  },
  blocking_codes: [],
  reviewer: { tenant_id: "tenant", principal_id: "reviewer" },
  created_at: "2026-12-04T00:00:00.000000Z",
  digest: "1".repeat(64),
} satisfies components["schemas"]["SpecificationReadinessAssessment"];
const accept = {
  expected_revision: 1,
  digest: proposal.digest,
  expected_accepted_head: null,
  readiness_assessment_id: assessment.assessment_id,
  readiness_assessment_digest: assessment.digest,
} satisfies components["schemas"]["SpecificationAccept"];
const fixtures = {
  SpecificationReadinessPreview: preview,
  SpecificationReadinessAssessmentCreate: command,
  SpecificationReadinessAssessment: assessment,
  SpecificationAccept: accept,
};
type Name = keyof typeof fixtures;
const roots = Object.keys(fixtures) as Name[];
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
function validator(name: Name) {
  return ajv.compile({ ...schema, $ref: `#/$defs/${name}` });
}

it.each(roots)("declares each readiness runtime root: %s", (name) => {
  expect(Object.hasOwn(schema.$defs, name)).toBe(true);
});

it.each(roots)(
  "matches canonical schema and preserves closed %s inputs",
  (name) => {
    const canonical = JSON.parse(
      readFileSync(
        new URL(
          "../../../../docs/contracts/schemas/domain.schema.json",
          import.meta.url,
        ),
        "utf8",
      ),
    );
    expect(Reflect.get(schema.$defs, name)).toStrictEqual(
      canonical.$defs[name],
    );
    const validate = validator(name);
    const value = structuredClone(fixtures[name]);
    expect(validate(value), JSON.stringify(validate.errors)).toBe(true);
    expect(value).toStrictEqual(fixtures[name]);
    expect(validate({ ...value, ready: true })).toBe(false);
    const missing = { ...value };
    Reflect.deleteProperty(missing, Object.keys(value)[0]!);
    expect(validate(missing)).toBe(false);
  },
);

it("preserves duplicate parsed identities as blocked preview facts", () => {
  const value = structuredClone(preview);
  value.inventory.requirements.push(
    structuredClone(value.inventory.requirements[0]!),
  );
  value.inventory.requirements[0]!.acceptance_ids.push("AC-1");
  value.inventory.acceptance_criteria.push(
    structuredClone(value.inventory.acceptance_criteria[0]!),
  );
  const blocked = {
    ...value,
    machine_blocking_codes: ["SPECIFICATION_ID_DUPLICATE"],
  };
  expect(validator("SpecificationReadinessPreview")(blocked)).toBe(true);
});

it.each([
  ["deferred", "Defer this scope.", []],
  ["rejected", "Reject this scope.", []],
  ["superseded", "Use the replacement.", ["REQ-2"]],
  ["included", null, []],
] as const)(
  "preserves explicit %s disposition",
  (disposition, rationale, replacements) => {
    expect(
      validator("SpecificationReadinessAssessmentCreate")({
        ...command,
        dispositions: [
          {
            requirement_id: "REQ-1",
            disposition,
            rationale,
            replacement_requirement_ids: replacements,
          },
        ],
      }),
    ).toBe(true);
  },
);

it.each([
  ["included", "Invented rationale", []],
  ["included", null, ["REQ-2"]],
  ["deferred", null, []],
  ["rejected", "Reason", ["REQ-2"]],
  ["superseded", "Reason", []],
  ["superseded", "Reason", ["REQ-2", "REQ-2"]],
] as const)(
  "rejects contradictory disposition %s/%s/%j",
  (disposition, rationale, replacements) => {
    expect(
      validator("SpecificationReadinessAssessmentCreate")({
        ...command,
        dispositions: [
          {
            requirement_id: "REQ-1",
            disposition,
            rationale,
            replacement_requirement_ids: replacements,
          },
        ],
      }),
    ).toBe(false);
  },
);

it.each([true, "1", 0, 1.5, 9007199254740992])(
  "rejects unsafe or coerced revision %j",
  (expected_revision) => {
    expect(
      validator("SpecificationReadinessAssessmentCreate")({
        ...command,
        expected_revision,
      }),
    ).toBe(false);
  },
);

it.each([
  { ...anchor, start_byte: -1 },
  { ...anchor, end_byte: 0 },
  { ...anchor, start_byte: 0.5 },
  { ...anchor, end_byte: "10" },
  { ...anchor, document: "other" },
  { ...anchor, start_byte: 9007199254740992 },
  sourceAnchor,
])("rejects invalid or server-enriched submitted anchor %j", (invalid) => {
  expect(
    validator("SpecificationReadinessAssessmentCreate")({
      ...command,
      review_statement: { text: "Reviewed.", anchors: [invalid] },
    }),
  ).toBe(false);
});

it("keeps nullable answer required and bounds narratives and anchor arrays", () => {
  const validate = validator("SpecificationReadinessAssessmentCreate");
  expect(
    validate({
      ...command,
      questions: [
        {
          ...command.questions[0],
          answer: { text: "Answered.", anchors: [anchor] },
        },
      ],
    }),
  ).toBe(true);
  expect(
    validate({
      ...command,
      questions: [{ question_id: "Q-1", text: "Question?", anchors: [anchor] }],
    }),
  ).toBe(false);
  for (const statement of [
    { text: "Reviewed.", anchors: [] },
    { text: "x".repeat(2049), anchors: [anchor] },
    { text: "Reviewed.", anchors: Array.from({ length: 65 }, () => anchor) },
  ])
    expect(validate({ ...command, review_statement: statement })).toBe(false);
});

it("keeps stored assessment anchors distinct from submitted anchors", () => {
  expect(
    validator("SpecificationReadinessAssessment")({
      ...assessment,
      review: {
        ...assessment.review,
        review_statement: { text: "Reviewed.", anchors: [anchor] },
      },
    }),
  ).toBe(false);
});

it("requires exact assessment reference and nullable accepted-head CAS", () => {
  const validate = validator("SpecificationAccept");
  expect(
    validate({
      ...accept,
      expected_accepted_head: {
        specification_id: "previous",
        revision: 2,
        digest: "2".repeat(64),
      },
    }),
  ).toBe(true);
  for (const field of [
    "expected_accepted_head",
    "readiness_assessment_id",
    "readiness_assessment_digest",
  ]) {
    const missing = { ...accept };
    Reflect.deleteProperty(missing, field);
    expect(validate(missing)).toBe(false);
  }
  expect(validate({ ...accept, readiness_assessment_digest: "wrong" })).toBe(
    false,
  );
});
