# Create Design

`sdlc-create-design` is an Agentic SDLC authoring adapter to
`maintain-project-specs`. It is authored in this repository and is
installed into a Codex runtime only when `install-skills.sh` is run.

## What It Does

Convert requirements and gathered context into evidence-backed architecture
and feature designs in the canonical managed region of `docs/design.md`. The adapter maps stable `REQ-*` blocks
to stable `FEAT-*` blocks, records selected and rejected design options, and
defines vertical end-to-end feature flow, layer boundaries, implementation,
validation, test, evaluation, rollout, and rollback boundaries before planning
starts.

Write source citations as descriptive Markdown links and check the complete
pair through the canonical candidate owner first. Eligible syntax rejection
must be submitted unchanged to the paired publisher to reserve the shared
two-submission/five-active-minute correction allowance before editing. Missing
record terminators and literal HTTP route formatting use that same allowance;
missing content and generic lint errors do not. After the read-only candidate
check returns valid, check Markdown before final paired publication.
Use the project's Markdown settings
even when the candidate is private. Without a configured checker, the private
`scripts/check_design_markdown.py` helper runs `markdownlint` from the selected
project and applies MD013 exceptions only to recognized schema-marker lines
in memory. It never edits candidate files or canonical ownership markers;
prose length and citation checks stay active. Its report binds the candidate
digest and maps diagnostics to original lines without exposing source excerpts.
Disable automatic fixes and configuration fallback. Preserve existing template
exceptions without adding ad hoc suppressions. Retain failed checks and return them to normal workflow
classification; the check does not authorize direct edits to canonical files
or bypass the shared publisher's semantic validation.

Failure-driven redesign is narrower than initial design work. It requires a
classifier-validated admission record proving a system-contract defect,
reproducibility at the recorded commit, valid evaluator/environment, stable
requirements, and `proven` or `high_confidence` causation. Internal-only
reconsideration may proceed automatically; changes to public contracts, data
lifecycle, security, permissions, deployment scope, or external behavior
require durable human approval. Inconclusive diagnosis stops instead of
becoming redesign.

A proven candidate formatting or schema failure before execution preparation
may return here as `phase_artifact_repair`. Verify the exact classifier route
and active counted localized dispatch, preserve the accepted decisions, and
rerun the original canonical publisher check. Keep the failed candidate and
record completion before advancing. This limited artifact repair does not
authorize architectural reconsideration; semantic changes return to the
classifier and its normal admission rules.

## Design Method

The classifier can route a private MD013-only draft correction during a clean
pending source revision as `revision_draft_repair`. Its exact counted proof
retains the old candidate and check; write a separate corrected draft with
unchanged prose and decisions. Complete that child and restore the original SPEC
dispatch before publication or source sealing. This route grants no semantic
redesign, helper adoption or source-write authority.

- Understand requirements, priorities, constraints, non-goals, and open
  questions before designing.
- Inspect the existing system, including README files, architecture docs,
  source files, tests, configs, interfaces, and nearby patterns.
- Use gathered context as the technology and vendor evidence source; route
  missing or unverifiable facts back to `sdlc-gather-context`.
- Compare the baseline/current approach, selected design, and a simpler or
  more conservative alternative when the decision is non-trivial or
  hard to reverse.
- For serial multi-layer application features, record the end-to-end feature
  flow, layer map, boundary contracts, and cross-layer validation path.

## Main Boundaries

- Do not create local execution plans.
- Do not implement code.
- Do not modify tests.
- Do not rewrite requirements.
- Publish through the owner-managed pair transaction; the exact requirements
  bytes are a compare-and-set input even though this adapter does not change
  them.
- Do not use for non-SDLC design docs, ADRs, or `/plan` handoffs.
- Do not delete feature blocks without explicit requirement removal.
- Do not accept a spec gap, probable diagnosis, large private implementation,
  or failure to find a code bug as design admission.

## Primary Inputs

- `docs/requirements.md`.
- Feature context packs.
- Existing `docs/design.md` when present.
- Current codebase shape.
- Validated design admission and approval for failure-driven reconsideration.

## Output

- `docs/design.md` exists.
- Every P0 requirement maps to at least one feature.
- Every ready feature has selected and rejected options, implementation
  boundaries, vertical flow or layer map when applicable, validation, test,
  evaluation, rollout, rollback, and done criteria.
- Ready pre-implementation features use delivery `not-started`; later root
  reconciliation records separate implementation and verification evidence.
- Open design questions are explicit.
- Initial owner-managed draft records carry no design decisions or readiness.
  This adapter owns their substantive design and ready transition. Before
  planning, the coordinator settles complete objective impact through
  `settle-objective`; requirements readiness alone is insufficient.
- An admitted design change preserves FEAT IDs and records a new fingerprint
  for immutable plan vN+1; reaffirmation records why and returns to
  classification without another design loop.

Fresh canonical documents are admitted to Git tracking before strict validation
and planning. Initial admission permits repo-root staging only when all dirty
paths belong to the selected requirements/design pair, verifies staged bytes,
and leaves HEAD unchanged. Execution preparation retains commit ownership.
