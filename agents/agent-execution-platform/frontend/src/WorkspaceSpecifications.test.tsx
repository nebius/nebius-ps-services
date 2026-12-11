import { createHash } from "node:crypto";
import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceSpecifications } from "./WorkspaceSpecifications";
import { createSessionClient } from "./lib/session";
import type { FileScope, Revision } from "./lib/workspace-files";
import type {
  SpecificationBody,
  Specification,
  ReadinessPreview,
  Assessment,
  AssessmentBody,
  AcceptBody,
} from "./lib/workspace-specifications";
import type { CloudWorkspace } from "./lib/workspaces";
import { federationSession } from "./test/federation-fixtures";

function readinessData() {
  const s = source(),
    proposal = receipt({
      source_revision_id: s.revision_id,
      requirements_artifact_id: "artifact-one",
      design_artifact_id: "artifact-two",
      acceptance_ids: ["AC-A"],
    }) as Specification;
  const first = {
    document: "requirements" as const,
    start_byte: 0,
    end_byte: 10,
    source_digest: proposal.requirements_digest,
    sha256: "c".repeat(64),
  };
  const second = {
    document: "design" as const,
    start_byte: 0,
    end_byte: 20,
    source_digest: proposal.design_digest,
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
      source_revision_id: s.revision_id,
      source_manifest_digest: s.manifest_digest,
      requirements: {
        file_id: "file-one",
        artifact_id: "artifact-one",
        sha256: proposal.requirements_digest,
      },
      design: {
        file_id: "file-two",
        artifact_id: "artifact-two",
        sha256: proposal.design_digest,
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
              anchor: first,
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
    machine_blocking_codes: [] as string[],
  };
  const preview: ReadinessPreview = {
    ...identity,
    preview_digest: hash(identity),
    excerpts: {
      requirements: [
        { requirement_id: "REQ-A", title_excerpt: "Requirements title" },
      ],
      features: [{ feature_id: "FEAT-A", title_excerpt: "Design title" }],
      acceptance_criteria: [
        { acceptance_id: "AC-A", text_excerpt: "Observable acceptance" },
      ],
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
      text: "I reviewed completeness, decisions and assumptions.",
      anchors: [{ document: "requirements", start_byte: 0, end_byte: 10 }],
    },
  };
  function assessed(request = body): Assessment {
    const bind = (anchors: typeof body.review_statement.anchors) =>
      anchors.map((anchor) => ({
        ...anchor,
        source_digest:
          anchor.document === "requirements"
            ? first.source_digest
            : second.source_digest,
        sha256:
          anchor.document === "requirements" ? first.sha256 : second.sha256,
      }));
    const value = {
      profile: preview.profile,
      assessment_id: "assessment-one",
      proposal: preview.proposal,
      preview_digest: request.preview_digest,
      review: {
        dispositions: request.dispositions,
        questions: request.questions.map((item) => ({
          ...item,
          anchors: bind(item.anchors),
          answer:
            item.answer === null
              ? null
              : { ...item.answer, anchors: bind(item.answer.anchors) },
        })),
        external_normative_dependencies:
          request.external_normative_dependencies.map((item) => ({
            ...item,
            anchors: bind(item.anchors),
          })),
        review_statement: {
          text: request.review_statement.text,
          anchors: bind(request.review_statement.anchors),
        },
      },
      blocking_codes: [
        ...(request.questions.some((item) => item.answer === null)
          ? ["SPECIFICATION_QUESTION_UNRESOLVED"]
          : []),
        ...(request.external_normative_dependencies.length
          ? ["SPECIFICATION_EXTERNAL_NORMATIVE_DEPENDENCY"]
          : []),
      ].sort(),
      reviewer: { tenant_id: scope.tenant, principal_id: scope.principal },
      created_at: "2026-12-04T00:00:00.000001Z",
    };
    return { ...value, digest: hash(value) };
  }
  return { proposal, preview, body, assessed, source: s };
}

async function setupReadiness(
  options: {
    stored?: boolean;
    accept?: boolean;
    manage?: boolean;
    create?: boolean;
    source?: Revision;
    post?: (
      write: Write,
      count: number,
      perform: () => Response,
    ) => Response | Promise<Response>;
    get?: (url: URL, normal: () => Response) => Response | Promise<Response>;
  } = {},
) {
  const data = readinessData();
  const state: {
    proposal: Specification;
    assessment: Assessment | null;
    head: AcceptBody["expected_accepted_head"];
  } = {
    proposal: data.proposal,
    assessment: options.stored ? data.assessed() : null,
    head: null,
  };
  if (options.stored)
    state.proposal = { ...data.proposal, state: "ready", blocking_codes: [] };
  const receipts = new Map<string, { value: unknown; location: string }>();
  const metadata = vi.fn(async (): Promise<CloudWorkspace> => ({
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: scope.workspace,
    owner_principal_id: scope.principal,
    name: "Workspace",
    state: "active",
    visibility: "private",
    head_revision_id: "current-unrelated-files-head",
    accepted_specification_head: structuredClone(state.head),
    capability_selection_revision: 1,
    lifecycle_revision: 0,
    created_at: "2026-12-04T00:00:00Z",
  }));
  const t = await setup({
    accept: options.accept,
    create: options.create,
    source: options.source,
    refreshMetadata: metadata,
    get: (url) => {
      const normal = () => {
        if (url.pathname === base)
          return json({ items: [state.proposal], next_cursor: null });
        if (url.pathname === `${base}/spec-one/readiness-assessment`)
          return state.assessment ? json(state.assessment) : json({}, 404);
        if (url.pathname === `${base}/spec-one/readiness-preview`)
          return json(data.preview);
        if (
          url.pathname ===
          base.replace(/\/specifications$/, "/revisions/source-one")
        )
          return json(data.source);
        return json({}, 404);
      };
      return options.get ? options.get(url, normal) : normal();
    },
    post: (write, count) => {
      const perform = () => {
        let saved = receipts.get(write.key);
        if (!saved) {
          if (write.path.endsWith("/readiness-assessment")) {
            state.assessment = data.assessed(
              write.body as unknown as AssessmentBody,
            );
            state.proposal = {
              ...data.proposal,
              state: state.assessment.blocking_codes.length ? "draft" : "ready",
              blocking_codes: state.assessment.blocking_codes,
            };
            saved = {
              value: state.assessment,
              location: `${base}/spec-one/readiness-assessment`,
            };
          } else {
            state.proposal = {
              ...data.proposal,
              state: "accepted",
              blocking_codes: [],
            };
            state.head = {
              specification_id: state.proposal.specification_id,
              revision: 1,
              digest: state.proposal.digest,
            };
            saved = { value: state.proposal, location: base };
          }
          receipts.set(write.key, structuredClone(saved));
        }
        return json(saved.value, 201, {
          Location: saved.location,
          "Idempotency-Key-Expires-At": expiry(),
        });
      };
      return options.post ? options.post(write, count, perform) : perform();
    },
  });
  return { ...t, data, state, metadata };
}

async function selectReadiness(preview = true) {
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Select specification spec-one",
    }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Load exact readiness preview" }),
    ).toBeEnabled(),
  );
  if (preview) {
    fireEvent.click(
      screen.getByRole("button", { name: "Load exact readiness preview" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Download pinned requirements" }),
      ).toBeEnabled(),
    );
  }
}
function chooseReference(label: string) {
  const select = screen.getByLabelText(label) as HTMLSelectElement;
  fireEvent.change(select, { target: { value: select.options[1]!.value } });
  fireEvent.click(
    screen.getByRole("button", { name: `Add ${label.toLowerCase()}` }),
  );
}
function fillFinalReview() {
  fireEvent.change(screen.getByLabelText("Disposition for REQ-A"), {
    target: { value: "included" },
  });
  fireEvent.change(screen.getByLabelText("Human review statement"), {
    target: { value: "I reviewed completeness, decisions and assumptions." },
  });
  chooseReference("Review statement reference");
  fireEvent.click(
    screen.getByRole("checkbox", {
      name: "I understand this final assessment is immutable and corrections require a new proposal.",
    }),
  );
}

it("requires explicit dispositions, user statement, named references and immutable-review confirmation", async () => {
  const t = await setupReadiness({
    accept: true,
    source: source("later-current-head"),
  });
  await selectReadiness();
  expect(screen.getByLabelText("Disposition for REQ-A")).toHaveValue("");
  expect(screen.getByLabelText("Human review statement")).toHaveValue("");
  expect(
    screen.getByRole("button", { name: "Submit final assessment" }),
  ).toBeDisabled();
  expect(t.writes).toHaveLength(0);
  expect(t.reads.some((url) => url.includes("/revisions/source-one"))).toBe(
    true,
  );
  expect(t.reads.some((url) => url.includes("later-current-head"))).toBe(false);
  fillFinalReview();
  fireEvent.click(
    screen.getByRole("button", { name: "Submit final assessment" }),
  );
  await screen.findByRole("region", { name: "Stored final assessment" });
  await screen.findByRole("button", { name: "Accept specification" });
  expect(t.writes).toHaveLength(1);
  expect(t.writes[0]!.body).toEqual(t.data.body);
  expect(t.metadata).not.toHaveBeenCalled();
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
});
it("records explicit unanswered questions as a blocked immutable assessment and only offers explicit correction", async () => {
  const t = await setupReadiness({ accept: true });
  await selectReadiness();
  fillFinalReview();
  fireEvent.click(screen.getByRole("button", { name: "Add question" }));
  fireEvent.change(screen.getByLabelText("Question ID 1"), {
    target: { value: "Q-1" },
  });
  fireEvent.change(screen.getByLabelText("Question text 1"), {
    target: { value: "What remains undecided?" },
  });
  chooseReference("Question 1 reference");
  fireEvent.click(
    screen.getByRole("button", { name: "Submit final assessment" }),
  );
  await screen.findByText(/Blocked: SPECIFICATION_QUESTION_UNRESOLVED/);
  expect(
    screen.queryByRole("button", { name: "Accept specification" }),
  ).toBeNull();
  expect(
    screen.queryByRole("region", { name: "Final readiness review" }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", {
      name: "Create a new proposal for correction",
    }),
  );
  expect(t.writes).toHaveLength(1);
  expect(
    screen.getByRole("group", { name: "Prepare specification draft" }),
  ).toBeInTheDocument();
});
it("accepts with independent accept permission and freshly observed nullable head, without write permission", async () => {
  const t = await setupReadiness({ stored: true, accept: true, create: false });
  t.state.head = {
    specification_id: "older",
    revision: 2,
    digest: "f".repeat(64),
  };
  await selectReadiness(false);
  expect(
    screen.queryByRole("region", { name: "Final readiness review" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Accept specification" }));
  await screen.findByText(/Specification acceptance confirmed/);
  expect(t.writes).toHaveLength(1);
  expect(t.writes[0]!.path).toBe(`${base}/spec-one/accept`);
  expect(t.writes[0]!.body).toEqual({
    expected_revision: 1,
    digest: t.data.proposal.digest,
    expected_accepted_head: {
      specification_id: "older",
      revision: 2,
      digest: "f".repeat(64),
    },
    readiness_assessment_id: "assessment-one",
    readiness_assessment_digest: t.data.assessed().digest,
  });
  await waitFor(() => expect(t.metadata).toHaveBeenCalledTimes(2));
});
it("write permission does not grant acceptance and stored assessments cannot be submitted again", async () => {
  const t = await setupReadiness({ stored: true, accept: false });
  await selectReadiness();
  expect(
    screen.queryByRole("button", { name: "Accept specification" }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Submit final assessment" }),
  ).toBeNull();
  expect(t.writes).toHaveLength(0);
});
it.each([200, 202])(
  "assessment HTTP%s keeps the original command until explicit exact201 retry",
  async (status) => {
    const t = await setupReadiness({
      post: async (_write, count, perform) => {
        const response = perform();
        return count === 1
          ? json(await response.json(), status, {
              Location: `${base}/spec-one/readiness-assessment`,
              "Idempotency-Key-Expires-At": expiry(),
            })
          : response;
      },
    });
    await selectReadiness();
    fillFinalReview();
    fireEvent.click(
      screen.getByRole("button", { name: "Submit final assessment" }),
    );
    await screen.findByText(/Saving could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh specification drafts" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry same final assessment" }),
      ).toBeEnabled(),
    );
    expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry same final assessment" }),
    );
    await screen.findByText(/Final assessment saved/);
    expect(t.writes).toHaveLength(2);
    expect(t.writes[1]).toEqual(t.writes[0]);
    expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(
      false,
    );
  },
);
it.each([200, 202])(
  "acceptance HTTP%s retries only its original head/body/key and never rebases",
  async (status) => {
    const t = await setupReadiness({
      stored: true,
      accept: true,
      post: async (_write, count, perform) => {
        const response = perform();
        return count === 1
          ? json(await response.json(), status, {
              Location: base,
              "Idempotency-Key-Expires-At": expiry(),
            })
          : response;
      },
    });
    await selectReadiness(false);
    fireEvent.click(
      screen.getByRole("button", { name: "Accept specification" }),
    );
    await screen.findByText(/Saving could not be confirmed/);
    t.state.head = {
      specification_id: "later",
      revision: 3,
      digest: "e".repeat(64),
    };
    fireEvent.click(
      screen.getByRole("button", {
        name: "Retry same specification acceptance",
      }),
    );
    await screen.findByText(/Specification acceptance confirmed/);
    expect(t.writes[1]).toEqual(t.writes[0]);
    expect(
      (t.writes[1]!.body as unknown as AcceptBody).expected_accepted_head,
    ).toBeNull();
    await waitFor(() => expect(t.metadata).toHaveBeenCalledTimes(2));
  },
);
it.each([403, 404, 409, 422])(
  "retry denial%s and stored-assessment reads cannot clear earlier uncertainty",
  async (status) => {
    const t = await setupReadiness({
      post: (_write, count, perform) => {
        if (count === 1) {
          perform();
          return json({}, 201, {
            Location: `${base}/spec-one/readiness-assessment`,
            "Idempotency-Key-Expires-At": expiry(),
          });
        }
        return json({}, status);
      },
    });
    await selectReadiness();
    fillFinalReview();
    fireEvent.click(
      screen.getByRole("button", { name: "Submit final assessment" }),
    );
    await screen.findByText(/Saving could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry same final assessment" }),
    );
    await waitFor(() => expect(t.writes).toHaveLength(2));
    if (status === 403) {
      await screen.findByText(/Current access changed/);
      await act(async () => {
        await t.client.bootstrap(scope.project);
      });
    }
    expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
    t.rendered.unmount();
    render(t.component());
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Refresh specification drafts" }),
      ).toBeEnabled(),
    );
    expect(
      screen.queryByRole("button", { name: "Retry same final assessment" }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "New specification draft" }),
    ).toBeDisabled();
  },
);
it("a fresh accepted-head conflict causes a fresh read, no rebase or automatic second command", async () => {
  const t = await setupReadiness({
    stored: true,
    accept: true,
    post: () => json({}, 409),
  });
  await selectReadiness(false);
  fireEvent.click(screen.getByRole("button", { name: "Accept specification" }));
  await screen.findByText(/command conflicted/);
  await waitFor(() => expect(t.metadata).toHaveBeenCalledTimes(2));
  expect(t.writes).toHaveLength(1);
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  expect(
    screen.queryByRole("button", { name: "Accept specification" }),
  ).toBeNull();
});
it("ignores a preview that returns after workspace navigation", async () => {
  let finish: ((value: Response) => void) | null = null;
  const t = await setupReadiness({
    get: (url, normal) =>
      url.pathname.endsWith("/readiness-preview")
        ? new Promise<Response>((resolve) => {
            finish = resolve;
          })
        : normal(),
  });
  await selectReadiness(false);
  fireEvent.click(
    screen.getByRole("button", { name: "Load exact readiness preview" }),
  );
  await waitFor(() => expect(finish).not.toBeNull());
  t.rendered.unmount();
  await act(async () => {
    finish!(json(t.data.preview));
  });
  expect(screen.queryByText("Requirements title")).toBeNull();
  expect(t.writes).toHaveLength(0);
});
it("keeps a blocked preview without named anchors unsubmitable and never invents a reference", async () => {
  const t = await setupReadiness({
    get: (url, normal) => {
      if (!url.pathname.endsWith("/readiness-preview")) return normal();
      const {
        preview_digest: _digest,
        excerpts: _excerpts,
        ...value
      } = readinessData().preview;
      const identity = {
        ...value,
        inventory: { requirements: [], features: [], acceptance_criteria: [] },
        machine_blocking_codes: ["SPECIFICATION_STRUCTURE_INVALID"],
      };
      return json({
        ...identity,
        preview_digest: hash(identity),
        excerpts: { requirements: [], features: [], acceptance_criteria: [] },
      });
    },
  });
  await selectReadiness();
  expect(
    screen.getByText(/No named source anchors are available/),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Submit final assessment" }),
  ).toBeDisabled();
  expect(screen.getByLabelText("Review statement reference")).toBeDisabled();
  expect(t.writes).toHaveLength(0);
});
it("does not enable review when the exact historical source is unreadable", async () => {
  const t = await setupReadiness({
    get: (url, normal) =>
      url.pathname.includes("/revisions/") ? json({}, 404) : normal(),
  });
  await selectReadiness(false);
  fireEvent.click(
    screen.getByRole("button", { name: "Load exact readiness preview" }),
  );
  await screen.findByText(/exact preview or pinned source is unavailable/);
  expect(
    screen.getByRole("button", { name: "Submit final assessment" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Download pinned requirements" }),
  ).toBeDisabled();
  expect(t.writes).toHaveLength(0);
});
it("a positive stored-assessment read never settles the original unknown submission", async () => {
  const t = await setupReadiness({
    post: (_write, _count, perform) => {
      perform();
      return json({}, 201, {
        Location: `${base}/spec-one/readiness-assessment`,
        "Idempotency-Key-Expires-At": expiry(),
      });
    },
  });
  await selectReadiness();
  fillFinalReview();
  fireEvent.click(
    screen.getByRole("button", { name: "Submit final assessment" }),
  );
  await screen.findByText(/Saving could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh specification drafts" }),
  );
  await selectReadiness(false);
  await screen.findByRole("region", { name: "Stored final assessment" });
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  expect(
    screen.queryByRole("button", { name: "Submit final assessment" }),
  ).toBeNull();
  expect(t.writes).toHaveLength(1);
});
it("logout clears an in-flight human review and rejects its late acknowledgement", async () => {
  let finish: (() => void) | null = null;
  const t = await setupReadiness({
    post: (_write, _count, perform) =>
      new Promise<Response>((resolve) => {
        finish = () => resolve(perform());
      }),
  });
  await selectReadiness();
  fillFinalReview();
  fireEvent.click(
    screen.getByRole("button", { name: "Submit final assessment" }),
  );
  await waitFor(() => expect(finish).not.toBeNull());
  await act(async () => {
    await t.client.logout();
  });
  expect(screen.queryByLabelText("Human review statement")).toBeNull();
  await act(async () => {
    finish!();
  });
  expect(screen.queryByText(/Final assessment saved/)).toBeNull();
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  expect(t.writes).toHaveLength(1);
});
it("downloads only the historical pinned file and releases its object URL on unmount", async () => {
  const t = await setupReadiness({ source: source("later-head") });
  const download = vi
    .spyOn(t.client, "downloadWorkspaceFile")
    .mockResolvedValue({
      status: 200,
      value: new Blob(["proof"]),
      retryWindow: null,
      actions: { location: null },
    });
  const make = vi.fn(() => "blob:pinned-proof"),
    revoke = vi.fn();
  const RealURL = URL;
  vi.stubGlobal(
    "URL",
    class extends RealURL {
      static createObjectURL = make;
      static revokeObjectURL = revoke;
    },
  );
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  try {
    await selectReadiness();
    fireEvent.click(
      screen.getByRole("button", { name: "Download pinned requirements" }),
    );
    await waitFor(() => expect(make).toHaveBeenCalledTimes(1));
    expect(download.mock.calls[0]![0]).toBe(
      base.replace(/\/specifications$/, "/files/file-one/content"),
    );
    expect(download.mock.calls[0]![1]).toEqual({
      bytes: 10,
      sha256: "a".repeat(64),
    });
    t.rendered.unmount();
    expect(revoke).toHaveBeenCalledWith("blob:pinned-proof");
  } finally {
    vi.unstubAllGlobals();
  }
});

const scope: FileScope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
  workspace: "workspace-one",
};
const base =
  "/v1/tenants/tenant-one/projects/project-one/workspaces/workspace-one/specifications";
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
function source(id = "source-one"): Revision {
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
    revision_id: id,
    parent_revision_id: null,
    manifest_artifact_id: "manifest-one",
    manifest_digest: hash(manifest),
    manifest,
    created_at: "2026-12-04T00:00:00Z",
  };
}
function receipt(body: SpecificationBody, id = "spec-one") {
  const s = source(body.source_revision_id);
  const document = (artifact: string) => {
    const entry = s.manifest.entries.find(
      (item) => item.artifact_id === artifact,
    )!;
    return {
      file_id: entry.file_id,
      artifact_id: entry.artifact_id,
      sha256: entry.sha256,
    };
  };
  return {
    tenant_id: scope.tenant,
    application_project_id: scope.project,
    cloud_workspace_id: scope.workspace,
    specification_id: id,
    revision: 1,
    source_revision_id: s.revision_id,
    requirements_digest: document(body.requirements_artifact_id).sha256,
    design_digest: document(body.design_artifact_id).sha256,
    acceptance_ids: body.acceptance_ids,
    state: "draft",
    blocking_codes: ["SPECIFICATION_READINESS_UNASSESSED"],
    digest: hash({
      tenant_id: scope.tenant,
      application_project_id: scope.project,
      cloud_workspace_id: scope.workspace,
      source_revision_id: s.revision_id,
      source_manifest_digest: s.manifest_digest,
      requirements: document(body.requirements_artifact_id),
      design: document(body.design_artifact_id),
      acceptance_ids: body.acceptance_ids,
    }),
  };
}
const expiry = () => new Date(Date.now() + 120_000).toISOString();
function json(
  value: unknown,
  status = 200,
  headers: Record<string, string> = {},
) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...headers,
    },
  });
}
type Write = { body: SpecificationBody; key: string; path: string };
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
async function setup(
  options: {
    manage?: boolean;
    read?: boolean;
    create?: boolean;
    accept?: boolean;
    refreshMetadata?: (signal: AbortSignal) => Promise<CloudWorkspace>;
    source?: Revision | null;
    post?: (write: Write, count: number) => Promise<Response> | Response;
    get?: (url: URL) => Promise<Response> | Response;
  } = {},
) {
  const view = federationSession([]);
  view.project_permissions = {
    application_project_id: scope.project,
    authorization_revision: 1,
    permissions: [
      "project.workspaces.read",
      ...(options.manage ? ["project.workspaces.manage" as const] : []),
      ...(options.read === false
        ? []
        : ["project.specifications.read" as const]),
      ...(options.create === false
        ? []
        : ["project.specifications.write" as const]),
      ...(options.accept ? ["project.specifications.accept" as const] : []),
    ],
  };
  const writes: Write[] = [],
    reads: string[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return json(view);
    if (url.pathname === "/auth/logout")
      return new Response(null, { status: 204 });
    if (init?.method === "POST") {
      const write = {
        body: JSON.parse(String(init.body)) as SpecificationBody,
        key: new Headers(init.headers).get("Idempotency-Key")!,
        path: url.pathname,
      };
      writes.push(write);
      return options.post
        ? options.post(write, writes.length)
        : json(receipt(write.body), 201, { Location: base });
    }
    reads.push(url.pathname + url.search);
    return options.get
      ? options.get(url)
      : json({ items: [], next_cursor: null });
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap(scope.project);
  const props = {
    client,
    scope,
    source: options.source === undefined ? source() : options.source,
    canRead: options.read !== false,
    canCreate: options.create !== false,
    canAccept: options.accept === true,
    refreshMetadata:
      options.refreshMetadata ??
      (async () => ({
        tenant_id: scope.tenant,
        application_project_id: scope.project,
        owner_principal_id: scope.principal,
        cloud_workspace_id: scope.workspace,
        name: "Workspace",
        visibility: "private" as const,
        state: "active" as const,
        head_revision_id: "source-one",
        accepted_specification_head: null,
        capability_selection_revision: 1,
        lifecycle_revision: 0,
        created_at: "2026-12-04T00:00:00Z",
      })),
  };
  const component = (changes: Partial<typeof props> = {}) => (
    <WorkspaceSpecifications {...props} {...changes} />
  );
  const rendered = render(component());
  if (props.canRead)
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Refresh specification drafts" }),
      ).toBeEnabled(),
    );
  return { client, view, writes, reads, rendered, component };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.restoreAllMocks();
});

it("pauses specification controls for another workspace's unknown suspension and recovers on settlement", async () => {
  const t = await setup({ manage: true });
  prepare();
  let attempt!: ReturnType<typeof t.client.beginWorkspaceLifecycle>;
  act(() => {
    attempt = t.client.beginWorkspaceLifecycle(
      "another-workspace",
      crypto.randomUUID(),
    );
  });
  expect(
    screen.queryByRole("button", { name: "Review specification draft" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByText(/Specification changes are paused/),
  ).toBeInTheDocument();
  expect(() => t.client.beginCreate("workspace-specification")).toThrow();
  expect(t.writes).toHaveLength(0);
  act(() => t.client.settleWorkspaceLifecycle(attempt.operation, false));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "New specification draft" }),
    ).toBeEnabled(),
  );
});

it("invalid declarations never dispatch or retain a creation marker", async () => {
  const t = await setup();
  prepare();
  fireEvent.change(screen.getByLabelText("Acceptance ID 1"), {
    target: { value: "" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review specification draft" }),
  );
  expect(
    screen.queryByRole("button", { name: "Save specification draft" }),
  ).toBeNull();
  expect(t.writes).toEqual([]);
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
});

it("a mismatched successful receipt retains uncertainty and never installs a list row", async () => {
  const t = await setup({
    post: (write) =>
      json(receipt(write.body), 201, { Location: base + "/foreign" }),
  });
  prepare();
  save();
  await screen.findByText(/Saving could not be confirmed/);
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  expect(t.reads).toHaveLength(1);
  expect(screen.queryByText("Draft spec-one")).toBeNull();
});

it.each([200, 202])(
  "a matching body at HTTP %s cannot confirm the exact 201 creation receipt",
  async (status) => {
    const t = await setup({
      post: (write, count) =>
        json(receipt(write.body), count === 1 ? status : 201, {
          Location: base,
          "Idempotency-Key-Expires-At": expiry(),
        }),
    });
    prepare();
    save();
    await screen.findByText(/Saving could not be confirmed/);
    expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
    expect(t.reads).toHaveLength(1);
    expect(screen.queryByText(/Specification draft spec-one saved/)).toBeNull();
    expect(t.writes).toHaveLength(1);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry same specification save" }),
    );
    await screen.findByText(/Specification draft spec-one saved/);
    expect(t.writes).toHaveLength(2);
    expect(t.writes[1]).toEqual(t.writes[0]);
    expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(
      false,
    );
  },
);

it("an initial input rejection releases only this new attempt for another review", async () => {
  const t = await setup({ post: () => json({}, 422) });
  prepare();
  save();
  await screen.findByText(/The specification was not saved/);
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  expect(
    screen.getByRole("button", { name: "New specification draft" }),
  ).toBeEnabled();
  expect(
    screen.queryByRole("button", { name: "Retry same specification save" }),
  ).toBeNull();
});

it("a browser lifecycle change invalidates the advertised retry window without clearing uncertainty", async () => {
  const t = await setup({
    post: () => json({}, 503, { "Idempotency-Key-Expires-At": expiry() }),
  });
  prepare();
  save();
  await screen.findByText(/Saving could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry same specification save" }),
  ).toBeEnabled();
  fireEvent(window, new Event("pagehide"));
  expect(
    screen.getByRole("button", { name: "Retry same specification save" }),
  ).toBeDisabled();
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
});

it("a missing or expired advertised window cannot grant a retry", async () => {
  const t = await setup({
    post: () =>
      json({}, 503, { "Idempotency-Key-Expires-At": "2000-01-01T00:00:00Z" }),
  });
  prepare();
  save();
  await screen.findByText(/Saving could not be confirmed/);
  expect(
    screen.getByRole("button", { name: "Retry same specification save" }),
  ).toBeDisabled();
  expect(t.writes).toHaveLength(1);
});

it("permission loss removes protected editor values and creation controls", async () => {
  const t = await setup();
  prepare();
  t.rendered.rerender(t.component({ canRead: false, canCreate: false }));
  expect(screen.queryByLabelText("Acceptance ID 1")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Save specification draft" }),
  ).toBeNull();
  expect(t.writes).toEqual([]);
});
function prepare() {
  fireEvent.click(
    screen.getByRole("button", { name: "New specification draft" }),
  );
  fireEvent.change(screen.getByLabelText("Requirements document"), {
    target: { value: "artifact-one" },
  });
  fireEvent.change(screen.getByLabelText("Design document"), {
    target: { value: "artifact-two" },
  });
  fireEvent.change(screen.getByLabelText("Acceptance ID 1"), {
    target: { value: "AC-1" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review specification draft" }),
  );
}
function save() {
  fireEvent.click(
    screen.getByRole("button", { name: "Save specification draft" }),
  );
}
it("creates an immutable proposal from a reviewed source and leaves its source and heads untouched", async () => {
  const original = source(),
    before = structuredClone(original);
  const { writes, reads, client } = await setup({ source: original });
  prepare();
  expect(writes).toHaveLength(0);
  save();
  await screen.findByText(/Specification draft spec-one saved/);
  expect(writes[0]?.body).toEqual({
    source_revision_id: "source-one",
    requirements_artifact_id: "artifact-one",
    design_artifact_id: "artifact-two",
    acceptance_ids: ["AC-1"],
  });
  expect(writes[0]?.key).toMatch(/^[A-Za-z0-9_-]{16,128}$/);
  expect(original).toEqual(before);
  expect(reads.every((path) => path.startsWith(base + "?"))).toBe(true);
  expect(client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
});
it("keeps a historical pinned source when the Files head moves before save", async () => {
  const t = await setup();
  prepare();
  t.rendered.rerender(t.component({ source: source("source-two") }));
  expect(
    screen.getByText(/This draft still uses its original saved files/),
  ).toBeInTheDocument();
  save();
  await screen.findByText(/Specification draft spec-one saved/);
  expect(t.writes[0]?.body.source_revision_id).toBe("source-one");
});
it("does not request a list for write-only permission", async () => {
  const t = await setup({ read: false });
  prepare();
  save();
  await screen.findByText(/Specification draft spec-one saved/);
  expect(t.reads).toEqual([]);
  expect(
    screen.queryByRole("button", { name: "Refresh specification drafts" }),
  ).toBeNull();
});
it("does not offer or send creates for read-only permission", async () => {
  const t = await setup({ create: false });
  expect(
    screen.queryByRole("button", { name: "New specification draft" }),
  ).toBeNull();
  expect(t.writes).toEqual([]);
});
it("does not request protected data with neither permission", async () => {
  const t = await setup({ read: false, create: false });
  expect(t.reads).toEqual([]);
  expect(t.writes).toEqual([]);
});
it("can list without a committed source but cannot create from staged files", async () => {
  const t = await setup({ source: null });
  expect(t.reads).toHaveLength(1);
  expect(
    screen.getByRole("button", { name: "New specification draft" }),
  ).toBeDisabled();
});
it("keeps explicit field changes out of a prior review", async () => {
  await setup();
  prepare();
  fireEvent.change(screen.getByLabelText("Acceptance ID 1"), {
    target: { value: "AC-2" },
  });
  expect(
    screen.queryByRole("button", { name: "Save specification draft" }),
  ).toBeNull();
});
it("preserves ordered acceptance declarations and permits identical document selections", async () => {
  const t = await setup();
  prepare();
  fireEvent.change(screen.getByLabelText("Design document"), {
    target: { value: "artifact-one" },
  });
  fireEvent.change(screen.getByLabelText("Acceptance ID 1"), {
    target: { value: " AC-2 " },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add acceptance ID" }));
  fireEvent.change(screen.getByLabelText("Acceptance ID 2"), {
    target: { value: "AC-1" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review specification draft" }),
  );
  save();
  await screen.findByText(/Specification draft spec-one saved/);
  expect(t.writes[0]?.body.acceptance_ids).toEqual([" AC-2 ", "AC-1"]);
  expect(t.writes[0]?.body.design_artifact_id).toBe("artifact-one");
});
it("recovers a lost successful body only through explicit exact-key retry, retaining the historical source", async () => {
  const t = await setup({
    post: (write, count) =>
      count === 1
        ? new Response("{", {
            status: 201,
            headers: {
              "Content-Type": "application/json",
              Date: new Date().toUTCString(),
              "Idempotency-Key-Expires-At": expiry(),
              Location: base,
            },
          })
        : json(receipt(write.body), 201, { Location: base }),
  });
  prepare();
  save();
  await screen.findByText(/Saving could not be confirmed/);
  t.rendered.rerender(t.component({ source: source("source-two") }));
  expect(t.writes).toHaveLength(1);
  expect(
    screen.getByRole("button", { name: "New specification draft" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Retry same specification save" }),
  );
  await screen.findByText(/Specification draft spec-one saved/);
  expect(t.writes).toHaveLength(2);
  expect(t.writes[1]).toEqual(t.writes[0]);
});
it.each(["absent", "similar"])(
  "a %s list cannot resolve an unknown save",
  async (kind) => {
    let saved: ReturnType<typeof receipt> | null = null;
    const t = await setup({
      post: (write) => {
        saved = receipt(write.body);
        throw new TypeError("response lost");
      },
      get: () =>
        json({
          items: kind === "similar" && saved ? [saved] : [],
          next_cursor: null,
        }),
    });
    prepare();
    save();
    await screen.findByText(/Saving could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh specification drafts" }),
    );
    await waitFor(() => expect(t.reads).toHaveLength(2));
    expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
    expect(
      screen.getByRole("button", { name: "Retry same specification save" }),
    ).toBeDisabled();
    expect(t.writes).toHaveLength(1);
  },
);
it.each([403, 409, 422])(
  "a denied %s retry never resolves the original uncertainty",
  async (status) => {
    const t = await setup({
      post: (_, count) =>
        json(
          {},
          count === 1 ? 503 : status,
          count === 1 ? { "Idempotency-Key-Expires-At": expiry() } : {},
        ),
    });
    prepare();
    save();
    await screen.findByText(/Saving could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry same specification save" }),
    );
    await waitFor(() => expect(t.writes).toHaveLength(2));
    if (status === 403) {
      await screen.findByText(/Current access changed/);
      await act(async () => {
        await t.client.bootstrap(scope.project);
      });
    }
    expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  },
);
it("remounting another workspace retains the project barrier without reconstructing retry intent", async () => {
  const t = await setup({
    post: () => {
      throw new TypeError("lost");
    },
  });
  prepare();
  save();
  await screen.findByText(/Saving could not be confirmed/);
  t.rendered.unmount();
  render(
    t.component({
      scope: { ...scope, workspace: "workspace-two" },
      source: null,
    }),
  );
  await screen.findByText(/An earlier specification save/);
  expect(
    screen.queryByRole("button", { name: "Retry same specification save" }),
  ).toBeNull();
  expect(t.writes).toHaveLength(1);
});
it("tears down protected state on access refresh while retaining unknown outcome", async () => {
  const t = await setup({
    post: () => {
      throw new TypeError("lost");
    },
  });
  prepare();
  save();
  await screen.findByText(/Saving could not be confirmed/);
  await act(async () => {
    await t.client.bootstrap(scope.project);
  });
  expect(screen.queryByLabelText("Acceptance ID 1")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Retry same specification save" }),
  ).toBeNull();
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
});
it("logout clears unknown markers and protected draft fields", async () => {
  const t = await setup({
    post: () => {
      throw new TypeError("lost");
    },
  });
  prepare();
  save();
  await screen.findByText(/Saving could not be confirmed/);
  await act(async () => {
    await t.client.logout();
  });
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
  expect(screen.queryByLabelText("Acceptance ID 1")).toBeNull();
});
it("does not repaint or resolve from a late response after authority teardown", async () => {
  let finish!: (value: Response) => void;
  const t = await setup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  prepare();
  save();
  await waitFor(() => expect(t.writes).toHaveLength(1));
  await act(async () => {
    await t.client.bootstrap(scope.project);
    finish(json(receipt(t.writes[0]!.body), 201, { Location: base }));
  });
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(true);
  expect(screen.queryByText(/Specification draft spec-one saved/)).toBeNull();
});
it("clears a failed continuation page and rejects cursor cycles", async () => {
  const t = await setup({
    get: () => json({ items: [], next_cursor: "again" }),
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Next specification drafts" }),
  );
  await screen.findByText(/Saved specification drafts are unavailable/);
  expect(
    screen.queryByRole("button", { name: "Next specification drafts" }),
  ).toBeNull();
  expect(t.reads[1]).toContain("cursor=again");
});
it("keeps successful immutable receipt confirmation when list refresh fails", async () => {
  let count = 0;
  const t = await setup({
    get: () =>
      ++count > 1 ? json({}, 503) : json({ items: [], next_cursor: null }),
  });
  prepare();
  save();
  await screen.findByText(/Specification draft saved. Refresh saved drafts/);
  expect(t.client.hasUnconfirmedCreate("workspace-specification")).toBe(false);
});
