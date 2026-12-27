---
name: maintain-project-specs
description: "Maintain canonical requirements and design when direct root-user intent or proven delivery changes project truth, across ordinary sessions and Implement. Hooks never gate tools, Stop, or workflow completion."
---

# Maintain Project Specs

## Help

For `$maintain-project-specs --help` or `$maintain-project-specs -h` (including native Claude forms), return
concise help and stop before any workflow step. State the purpose and
invocation policy. Show exact usage for every public action. Describe each
public action, positional argument, and flag in one concise line, including
`-h, --help`; say "No additional public flags" when there are no others. Use
only the documented public interface. For internal or coordinator-only skills,
state that boundary and that no standalone public workflow action exists.
After the selected `SKILL.md` is loaded, help is report-only: do not call any
additional tools, inspect project state, or modify files, private state, Git,
or external systems. Never expose private helper actions or flags or treat
help as workflow authorization.

## Agent Compatibility

Before workflow reads, load `../global-context-management/references/agent-hosts.md`
for selected-home paths, native identity and required runtime setup.

Use `$maintain-project-specs` in Codex, `/maintain-project-specs` in Claude Code, or
`/skills:maintain-project-specs` in the Claude plugin. Dollar-prefixed skill examples
refer to the same named skill on either host; use the native invocation syntax.
Preserve the declared invocation policy, approvals and workflow ownership.
Use available native tools; an unavailable required capability is a blocker,
never permission to bypass a guard or claim unobserved behavior.

## Purpose

Keep canonical `docs/requirements.md` and `docs/design.md` useful and current
for ordinary root-agent sessions and Implement. The root
agent classifies every direct user prompt at statement level, including steering
and clarification answers. Durable product
intent is reconciled into requirements and a ready design before
implementation; implementation and verification evidence are reconciled after
the work. Non-lifecycle requests leave both documents unchanged.

This skill is the only semantic owner of project-spec schemas, templates,
stable IDs, traceability, paired publication, and strict validation. Its hooks
observe document state and stage metadata-only intake; the active root agent,
not a hook, performs semantic classification and repository writes.

## Advisory Authority Boundary

- Spec status never denies a tool, injects a required continuation,
  returns `continue:false`, blocks Stop, or prevents session completion.
- Missing, stale, malformed, contended, locked, unsafe, or unavailable private
  lifecycle state produces at most a bounded advisory message.
- Ordinary Implement publishes selected-project specs from its isolated lead;
  authorized outside-project specs belong in the session’s recorded delivery
  checkout, including an independent task worktree, under Implement’s frozen
  project boundary. Existing Agentic SDLC bindings keep their
  own execution and recovery gates. Their lead agents use this
  owner contract for canonical spec parsing, paired publication, and receipts;
  those receipts describe project truth but never authorize workflow actions.
- Project-instruction creation or mutation is a separate explicit workflow. It
  is never automatically rendered, applied, verified, reloaded, or sealed by
  this skill or its hooks.
- Existing applicable `AGENTS.md` files remain authoritative instructions for
  the current session subject to higher-priority instructions and explicit
  user revisions of user-owned policy. This skill does not write instruction
  files; route an explicit repair request to `project-agent-instructions`.
  Do not require repeated approval for the same requested rule change, and
  never create `AGENTS.override.md`.
- Hooks are intake and observation guardrails only, never project
  authorization or repository writers.
- Personal global instructions are conflict context only and are never copied
  into committed project files.
- Historical lifecycle bundles may remain readable for diagnostics and bounded
  retention. They are not migrated into active authority.

## When To Use

- Requirements or design are missing or visibly stale.
- Accepted user intent or implementation changes the documented contract.
- A direct root-user prompt contains durable product behavior, constraints,
  non-goals, compatibility promises, architecture, interfaces, data ownership,
  security boundaries, rollout, or acceptance changes.
- A completed implementation supplies evidence needed to advance design
  delivery state or satisfy a requirement.
- A user explicitly requests reconciliation, validation, or legacy migration.
- A hook advisory says spec review may be useful.
- An ordinary PR coordinator supplies accepted baseline/intent and validated
  contribution evidence for root-owned reconciliation of affected projects.

## When Not To Use

- Do not mutate specs for explanations, brainstorming, status checks,
  read-only/report-only requests, execution control, one-off operational work,
  formatting-only edits, or implementation that restores already-documented
  behavior without changing the contract.
- Do not infer that an advisory hook message authorizes repository changes.
- Do not create a parallel objective-impact or plan owner inside Implement
  or Agentic SDLC.
- Honor committed `mode: disabled` policy by skipping lifecycle observation and
  automatic spec maintenance. In a PR handoff, the root must establish that
  policy is accepted; an unaccepted contributor policy edit cannot waive review.

## Inputs

- Exact selected-project and enclosing Git roots.
- Current canonical requirements and design when present.
- The complete direct root-user prompt, classified statement by statement,
  plus focused implementation, test, and documentation evidence needed to
  classify contract drift. Never treat generated continuation text or worker
  prompts as new user intent.
- Optional committed `.codex/project-specs.json` policy and passive historical
  private evidence when inspection or retention needs it.

## Required Reads

- Read `references/lifecycle.md` for the advisory hook and private-state model.
- For ordinary PR handoffs, read the contribution assessment reference
  from the installed review-pr skill.
  The root supplies exact project scope and accepted evidence; nested reviewers
  report gaps only. This owner never commits, pushes or calls a PR owner.
- Read `references/migration.md` before changing legacy managed regions.
- Read applicable repository instructions and both canonical specs when present.
- Read only the repository docs, source, tests, and accepted intent needed to
  establish the current contract.
- For missing specs, use the matching template under `assets/templates/` and
  replace every placeholder from evidence.

## Writes

- Canonical managed regions in `docs/requirements.md` and `docs/design.md` only
  when accepted durable intent or proven delivery evidence changes project
  truth. Publish the pair through the owner transaction even if only one
  managed region changes.
- Owner-only intake metadata, journals, and validation receipts under the
  exact private session root. Intake stores digests and classification state,
  never raw prompt text.
- Paired migration journals and recoverable backups only for explicit legacy
  migration or recovery.
- Never project instructions, lifecycle phases, workflow state, or
  `AGENTS.override.md`.

## Missing-Spec Bootstrap

When an active workflow needs a first paired publication and either canonical
document is absent, the coordinator invokes this owner before an authoring
adapter. Preserve an existing managed counterpart byte for byte. Route a
malformed or legacy specification through its repair or migration path.

For a supplied design, preserve its selected architecture, derive measurable
requirements from approved behavior, and map them in both directions. Use
`import-design` with reviewed managed bodies. It returns paired candidates and
publication preconditions. An unmanaged design keeps its original bytes
before the appended managed region. A managed design keeps its exact bytes.
Record unresolved decisions as draft and distinguish observed brownfield
behavior from user intent. Publish through the existing pair transaction.

Where design decisions are missing, use the owner templates and accepted
intent to allocate stable requirements and at least one mapped draft feature.
Use `status=draft` and `delivery=not-started` for that placeholder. Identify
the outstanding architecture, alternatives, implementation boundaries and
validation decisions. For an imported feature with approved decisions and
complete acceptance criteria, record the supported readiness and assess its
delivery separately.

Publish through the paired transaction with exact current HEAD and both prior
digests; use `absent` only for genuinely absent files. A draft pair remains
`pending` and grants no objective-impact, planning or execution authority. Return
to the requirements adapter, which changes only requirements; the design
adapter owns substantive design and readiness.

## Public Helper Surface

`scripts/project_specs.py` exposes:

```text
inspect  --project-root <path>
import-design --project-root <path> --requirements-body <path> [--design-body <path>]
validate --project-root <path> [--output <private-path>]
publish  --project-root <path> --requirements-candidate <path> \
  --design-candidate <path> \
  (--expected-head <sha> | --expected-filesystem-basis <sha>) \
  --expected-requirements-sha256 <sha-or-absent> \
  --expected-design-sha256 <sha-or-absent> --operation-id <id> \
  [--expected-objective-sha256 <sha>] [--expected-basis-sha256 <sha>]
migrate  --project-root <path>
recover  --project-root <path>
```

- `inspect` and `validate` are advisory and return structured observations.
  Validation findings do not create lifecycle authority.
- `publish` is the only normal repository-write path. It validates the complete
  candidate pair and compare-and-set checks the typed target identity plus both
  predecessor digests. Git targets retain HEAD and registered workflow checks.
  During prepared workflow execution, supply the current accepted objective and
  immutable basis digests. The paired transaction requires the bound native
  coordinator, quiescent writers and the registered integration checkout. It
  rechecks ownership at every write boundary. After delivery, publication belongs
  to the delivered checkout. Rejection affects this transaction only; unrelated
  tools and session completion remain independent.
  Implement's pre-plan `prepare-specs` checkout requires the accepted objective
  digest but no basis digest yet. Publish only after allocation is complete;
  failed allocation never grants publication authority on the source checkout.
  The execution owner commits the initial pair when it locks preparation.
- `migrate` and `recover` are explicit repository-mutating operations and keep
  their existing safety, ownership, and rollback checks.
- `start-prompt`, `plan`, `open`, `seal`, and `waive` are retired. Do not add
  no-op compatibility aliases.

## Standalone Filesystem Targets

Explicit documentation requests may select an existing plain folder. Inspection
returns `filesystem_basis`, bound to the real root identity and local policy;
use it with `publish --expected-filesystem-basis`. Publication reuses the pair
lock, journal/replay, predecessor checks, no-follow writes and safe rollback.
Filesystem receipts have distinct schemas and never grant Git/SDLC authority.
Do not initialize Git or make a commit to satisfy this path. Existing Git targets
still require a committed HEAD; failed, missing, corrupt or unborn Git never
falls back to filesystem mode. A subfolder inside Git remains a Git target.

Honor local disabled policy. Detect root/policy/Git classification changes at
write boundaries. Private state stays outside the target and any enclosing Git
repository. Inspection/validation apply canonical schema and traceability to
filesystem files without a Git tracking requirement. `validate --output` remains
Git-lifecycle-only; filesystem inspection/validation returns its receipt directly.
Legacy migration in a plain folder remains unsupported and is reported explicitly.

## Canonical Spec Contract

- Schema v2 requirements use `draft`, `active`, `blocked`, `satisfied`, or
  `superseded`; designs use readiness `draft`, `ready`, `blocked`, `stale`, or
  `superseded` independently from delivery `unassessed`, `not-started`,
  `implemented`, or `verified`.
- Preserve stable `REQ-*`, `FEAT-*`, `TI-REQ-*`, and `TI-DES-*` IDs. New
  records use canonical `REQ-*` and `FEAT-*`; legacy `TI-*` IDs remain stable
  only after explicit migration.
- Update accepted records in place; append genuinely new IDs; mark obsolete
  records `superseded` instead of silently deleting truth.
- Every active or satisfied requirement maps to at least one current design
  record. Each design record's marker mapping and body mapping agree.
- Preserve every byte outside canonical managed regions.
- Preserve the templates' next-line MD013 directives on long, indivisible
  metadata markers when expanding records. Apply any added line-length
  exception only to that marker; keep prose under the project's lint rules.
  Existing human-owned envelopes remain byte-preserved.
- Keep requirements focused on durable product truth and acceptance methods.
- Keep design focused on selected behavior, boundaries, state, alternatives,
  validation, evaluation, rollout, and separate implementation and
  verification evidence. A satisfied requirement requires verified delivery.
- Never store prompts, transcripts, secrets, customer data, private endpoints,
  repository file contents, or raw logs in lifecycle state or canonical specs.
- Interpret compatibility intent semantically even without `GA`, `backward
  compatibility`, or another prescribed phrase; record explicit supported-user
  promises in requirements and design before changing the contract.
- Treat an authorized task's necessary new credential or secret creation as
  covered for its identified target and intended access scope. Specs may
  describe that authority and secure storage, never secret values. Do not
  invent a separate credential-approval gate. Uncovered access expansion,
  credential replacement/revocation, destructive actions and disclosure retain
  their own authority boundaries; these receipts grant none of them.

## Process

`check-candidates --requirements-candidate PATH --design-candidate PATH` is a
read-only canonical pair check. Workflow-owned publication may return structured
`correction_pending` or `classification_required` before repository effects, after
authority and predecessor checks. Preserve the rejection and report its owner
without invoking an archived classifier. These results are not paired publication
receipts or spec authority.

1. Resolve the exact selected project and Git root. Explicit scope supplied by
   the current user or its root PR coordinator wins; otherwise use the startup cwd. If multiple plausible
   projects remain, ask before any spec write. Read applicable instructions
   and optional `.codex/project-specs.json` policy.
2. Inspect existing documents and ownership markers. If legacy ownership is
   detected, stop ordinary reconciliation and use the explicit migration
   contract.
3. Classify each statement in the direct root-user prompt as durable
   requirement intent or non-lifecycle. Redact sensitive content from all
   private/public lifecycle artifacts; if safe classification cannot be
   persisted, continue the user task and report the limitation.
4. Before implementation, reconcile durable requirements and a covering ready
   design. A ready design may legitimately have delivery `not-started`.
5. Publish the complete pair with compare-and-set checks over Git `HEAD` and
   both prior file digests. Preserve human-owned prefixes and suffixes exactly;
   roll back a split write from the private journal.
6. After implementation and focused verification, reconcile the same records
   with implementation and verification evidence. Advance a requirement to
   `satisfied` only when its covering delivery is `verified`.
7. Validate schema, stable IDs, independent readiness/delivery statuses,
   marker/body agreement, total traceability, and bounded content. Report
   current or pending findings plus exact files changed and focused proof.
8. If an explicit project-instruction mutation is separately requested, hand
   off to `project-agent-instructions`; it owns its own decision, provenance,
   conflict, apply, verify, and reload safety. A current request to repair
   restrictive instructions is sufficient routing authority; do not ask for
   another invocation. Its human-rule repair path does not require a receipt
   solely to edit prose; managed generation still requires the canonical pair.

## Hook Contract

- `SessionStart` reads the actual canonical document markers through bounded,
  no-follow, owner-controlled regular-file reads. It is silent for a current
  v2 pair and may emit one bounded `CONTRACT_PENDING`, `CONTRACT_INVALID`, or
  `CONTRACT_MIGRATION_REQUIRED` observation. It never derives project status
  from a missing private `lifecycle.json`.
- `UserPromptSubmit` stages only bounded owner-private intent metadata and
  injects root-agent classification guidance. It skips subagents, generated
  continuations, system/compaction turns, Stop turns, and secret-bearing input.
- Project-spec `PreToolUse`, `PostToolUse`, and `Stop` registrations do not
  exist. The project-spec delegate is absent from shared Stop arbiters.
- Peer delegates such as Agentic SDLC or troubleshooting retain their own
  authority.
- Hook exceptions and unsafe/private-state failures degrade to
  neutral/advisory behavior; they never fail closed on project lifecycle
  grounds.
- Hook source changes do not prove activation. Verify source, installed parity
  in disposable native homes for both hosts, fresh-process loading, and neutral hook behavior
  separately.

## Private Retention

Retention is housekeeping, not authority:

- Count current-session allocated bytes in aggregate pressure calculations but
  never delete the current session.
- Retain valid terminal state for 30 days and abandoned resumable state for 90
  days.
- Use 1 GiB/768 MiB allocated-storage hysteresis only with complete trustworthy
  aggregate and registry evidence.
- Incomplete, malformed, digest-mismatched, foreign, pending-publication, or
  unsafe evidence disables pressure deletion.
- Preserve stable workspace/session lock ordering, owner-only modes,
  same-device rename journals, directory-relative no-follow deletion, and
  exact current-session protection.
- A foreign project scope is not pending evidence for the selected workspace.

## Idempotency

- Repeated inspection and validation of unchanged tracked specs return the same
  semantic receipt and do not modify repository files.
- Reconciliation preserves stable IDs and human-owned bytes; rerunning it on
  current documents is byte-identical.
- Replaying one publication operation returns the same receipt when both
  candidates are already present and completes only a digest-proven
  before/after split left by interruption; unknown bytes fail closed.
- Publication retains no-follow project/docs directory descriptors, rechecks
  Git and both document byte states at every replacement boundary, and rolls
  back only candidate bytes that remain unchanged. Canonical inspection takes
  the matching shared lock so it cannot observe an in-process split pair.
- Migration and recovery replay only their exact journaled transition and never
  create a second owner representation.
- Retention retries reclassify exact restored evidence and never treat a prior
  failed or ambiguous classification as deletion authority.

## Must Not

- Do not expose, recreate, or alias retired lifecycle transition commands or
  importable transition functions.
- Do not make receipts, private state, project instructions, or helper
  availability authorize ordinary work or workflow completion.
- Do not store prompts, transcripts, secrets, private endpoints, customer data,
  repository contents, raw logs, or absolute private paths in reusable output.
- Do not renumber stable records, hand-convert one legacy document, bypass
  migration journals, or mutate project instructions from this skill.

## Failure Handling

- Validation or inspection failure returns a sanitized advisory with the exact
  code and next manual action.
- Explicit migration/recovery failure remains blocked and preserves backups or
  journals for safe retry.
- Ambiguous project scope, unsafe managed markers, mixed ownership, or
  irreconcilable active records stop repository mutation but never stop the
  agent session.
- Do not bypass repository instructions, security policy, destructive-action
  rules, or another workflow's own gates.

## Completion Criteria

- Every direct root-user statement was classified, and canonical
  requirements/design accurately reflect durable intent plus proven delivery
  evidence, or the exact advisory limitation is reported without blocking the
  session.
- Stable IDs, ownership markers, traceability, and managed-region preservation
  validate.
- No automatic project-instruction mutation or reload occurred.
- Hook surfaces remain nonblocking, the manifest contains only `SessionStart`
  and `UserPromptSubmit`, and the project-spec Stop delegate remains absent.
- Focused tests cover advisory hooks, retention accounting, migration safety,
  and workflow independence.

## Output Contract

Return scope, observed spec status, changed files, validation performed,
advisory findings, and any explicit migration blocker. Never claim that a
lifecycle phase authorizes or prevents further work.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings in the
narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

## References

- `references/lifecycle.md`
- `references/migration.md`
- `assets/templates/requirements.md.template`
- `assets/templates/design.md.template`

## Source-Package Coverage

For standalone design extraction, own the pure source inventory and canonical mapping
validator in `scripts/project_specs_lib/source_bundle.py`. Read the shared
`../worktree/references/document-delivery.md` contract.
Source-bundle-v2 carries reviewed supplied/derived planning provenance and
normalized phases. Permit null during early inventory. Historical program
admission required a complete matching plan; standalone extraction does not
activate those runtime gates. This owner checks source references,
not the semantic correctness of phase extraction or derivation.
Portable normative snapshots live under target `docs/contracts`; requirements
and design stay concise. Preserve original IDs, explicit dispositions and exact
source digests. Distinguish reviewed prose inventory from mechanically extracted
catalog completeness, and source coverage from implementation/test completion.
Historical program/slice records retain their original ownership and are not
execution instructions. Canonical pair publication remains this skill's sole
responsibility.

Standalone `design --extract-once` may prepare immutable supplementary artifacts
and a reviewed roadmap without SDLC program state. Reuse the pure `roadmap.py`
checks. Worktree preserves historical program admission, UAT and execution
contracts; those are not prerequisites for standalone extraction.
Keep unresolved extraction inventories separate from source-bundle-v2, which
continues to require no unresolved normative conflicts. Design owns research and
semantic coverage; this owner remains the only canonical pair publisher.
