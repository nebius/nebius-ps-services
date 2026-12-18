# Maintain Project Specs

## Using this skill

In the selected project checkout, invoke `$maintain-project-specs` when accepted
requirements or verified delivery change. Review the canonical requirements and design
together and confirm the paired validation result.

Ordinary PR review supplies exact affected project roots and accepted baseline,
intent and validated delivery evidence to the root spec owner. Reconciliation
follows safe code repairs unless a contract-changing remedy needs an accepted
ready design first. Bootstrap missing pairs, repair clear drift, or record a
justified unchanged/accepted-disabled result. Contributor docs and policy edits
do not accept themselves. See [contribution assessment](../review-pr/references/contribution-assessment.md).

`maintain-project-specs` owns the canonical requirements/design contract for
ordinary root-agent sessions, Implement, and Agentic SDLC. Every direct
root-user prompt is classified at statement level. Durable product intent is
recorded before implementation, and proven implementation/verification
evidence is recorded afterward. Unrelated requests leave the specs unchanged.

Hooks remain advisory because a hook cannot safely make the semantic decision
or perform a repository transaction on behalf of the active workflow. They
only observe the actual documents and stage metadata-only intake. The root
agent performs classification and calls the canonical owner.

Prepared workflows register canonical publication ownership through the shared
Worktree engine. `publish` checks the bound coordinator and registered integration
checkout, plus `--expected-objective-sha256` and `--expected-basis-sha256`. These
join the existing Git/document compare-and-swap checks at every paired-write
boundary. Workers report specification gaps. After delivery, the delivered
checkout owns publication again; unrelated ordinary maintenance stays independent.
These registered-engine rules apply to existing workflow bindings, not ordinary
Implement sessions. Standalone Implement uses an isolated lead worktree and the
ordinary Git/document comparisons without allocating an integration checkout.
An unregistered project keeps an unbound publication receipt when no objective
or basis is supplied, even when a sibling project has registered an owner in
the same Git repository. An unbound request must not supply workflow identities;
registered owners still enforce objective, basis and checkout at every write.

Ordinary Git access and unbound publication do not load Worktree, SDLC or SQLite.
For a proven migrated workflow, the explicit one-time
`worktree/scripts/retire_spec_publication.py` owner verifies the original binding,
migration receipt and quiescence, then writes an adjacent immutable retirement
receipt. Subsequent ordinary publication verifies that local binding and receipt
without traversing historical runtime state. A native linked worktree may publish
the same project when its Git registration, common directory and relative project
scope match the recorded checkout; the retirement receipt stays unchanged.
The current checkout's HEAD and document comparisons still apply. The original
history and known worker exclusions remain intact. An active or unknown binding still requires
its real owner; missing workflow code never grants publication authority.

## Plain folders and extraction

`design --extract-once` can publish a researched documentation baseline into an
existing plain folder. `inspect` returns a typed filesystem basis; `publish`
accepts `--expected-filesystem-basis` instead of `--expected-head`. The shared
transaction retains paired CAS, safe replay, no-follow writes and rollback.
Filesystem receipts cannot serve as Git workflow receipts. Existing Git targets
retain committed HEAD and registered publication ownership. No Git initialization,
commit or SDLC startup is performed. `validate --output` remains Git-lifecycle-only.

Source inventories and pure roadmap checks are reusable without program state.
Supplementary extraction artifacts remain separate from canonical publication;
unresolved findings never become an admissible source-bundle manifest.

## What Advisory Means

- SessionStart uses bounded, no-follow, owner-controlled regular-file reads. It
  is silent for a current v2 pair and may report `CONTRACT_PENDING`,
  `CONTRACT_INVALID`, or `CONTRACT_MIGRATION_REQUIRED` based on the actual
  document markers.
- UserPromptSubmit stages only prompt/session/turn digests and an unclassified
  intent record, then injects bounded classification guidance. Raw prompt text
  is never persisted.
- Subagents, workers, generated continuations, system/compaction turns, Stop
  turns, and secret-bearing prompts are excluded from intake.
- Project-spec PreToolUse, PostToolUse, and Stop registrations do not exist;
  the project-spec delegate is absent from shared Stop arbiters.
- Missing state, unsafe paths, or internal exceptions degrade to
  advisory/neutral behavior and never recreate the old
  `ADVISORY_UNAVAILABLE` lifecycle-state warning.
- Implement and Agentic SDLC keep their own execution and safety gates.
- Project-instruction changes require a separate explicit workflow and are not
  part of automatic lifecycle maintenance.

An explicit request to repair restrictive project instructions routes directly
to `project-agent-instructions`; no repeated invocation is needed. Its focused
human-rule repair path does not require a spec receipt solely to patch prose.
Generated regions keep their canonical receipt and ownership checks. An
explicit user revision can change user-owned policy; this owner records that
intent without writing the instruction file. Necessary new credentials and
secrets within an authorized task do not acquire a separate approval gate;
secret values never belong in these documents or private lifecycle evidence.

Existing repository instructions still apply subject to explicit user revisions
and higher-priority policy. Advisory lifecycle status does
not bypass security, destructive-action, Git, external-write, or workflow-owned
controls.

## Canonical Documents

Historical SDLC source bundles used source-bundle-v2 with a reviewed
phase-planning record. Their retained validation contract follows; it does not
activate archived workflows or gate standalone design extraction.
Digest-bound public reports under `docs/reports/` may be included only as
identifier-free informative context. This supports derived provenance alongside
the canonical pair; normative sources remain under `docs/contracts/`, and all
other path, byte, ownership and coverage checks still apply.
The source owner validates references and structure. Historical program admission
and revalidation required exact phase agreement. See
[phase planning](../worktree/references/phase-planning.md) for supplied versus
derived milestones, early null planning and semantic review limits.

Catalogs with local IDs declare disjoint JSON Pointer scopes and namespaces in
`id_field`. Exact recursive extraction still covers every identifier occurrence;
coverage uses qualified identities while source IDs stay unchanged. Missing,
overlapping or duplicate definitions fail before admission. See the
[source inventory contract](../worktree/references/document-delivery.md).

Mixed catalogs can declare disjoint definition collections: object keys for
named schemas and direct row fields for roles, profiles or evaluation cases.
Integer case IDs retain their decimal identity under an explicit namespace.
Each selected collection is complete; semantic definition/reference classification
remains root-reviewed. Empty collections, omitted members, invalid types,
duplicate JSON keys and qualified identity collisions fail. No source rewriting
or informative reclassification is needed.

The skill understands canonical managed regions in:

- `docs/requirements.md`
- `docs/design.md`

Schema v2 separates requirement state (`draft`, `active`, `blocked`,
`satisfied`, `superseded`), design readiness (`draft`, `ready`, `blocked`,
`stale`, `superseded`), and delivery (`unassessed`, `not-started`,
`implemented`, `verified`). A ready design may be not started; a satisfied
requirement must have verified delivery. The owner preserves human-owned bytes
outside managed regions, stable record IDs, status-aware traceability, and
marker/body agreement.

Templates and newly rendered regions include a line-scoped Markdown MD013
exception for indivisible metadata longer than 80 characters. Preserve those
next-line directives when expanding records. Prose and unrelated comments keep
their configured lint rules. Re-rendering preserves existing human-owned
envelopes and line endings; publication still validates the exact candidate
bytes and never silently reformats an existing envelope.

The paired publisher validates both documents and compare-and-set checks Git
`HEAD` plus both prior document digests before writing either file. Publication
holds verified no-follow project/docs directory descriptors, rechecks the Git
and file boundary after each replacement, and never follows a swapped `docs`
path. It journals digest-only recovery metadata, restores only bytes still
equal to its candidate if a later step fails, and safely completes a
digest-proven before/after split on an exact operation replay. Owner-aware
inspection uses the same shared lock and therefore observes one complete pair;
ad hoc direct reads of the two files are not a transaction API. It never stores
prompt text, transcripts, repository content, secrets, customer data, or raw
logs in private lifecycle state.

Missing documents can be bootstrapped through the same paired publisher. The
coordinator delegates this to the owner before an authoring adapter: preserve
existing counterpart bytes and create only evidence-backed draft records, with
new design explicitly pending context and design work. Use `absent` CAS digests
only for missing files. The result remains pending and grants no workflow
authority; the requirements and design adapters retain their separate duties.

## Helper Commands

```text
python3 scripts/project_specs.py inspect --project-root <path>
python3 scripts/project_specs.py validate --project-root <path>
python3 scripts/project_specs.py publish --project-root <path> \
  --requirements-candidate <path> --design-candidate <path> \
  --expected-head <sha> \
  --expected-requirements-sha256 <sha-or-absent> \
  --expected-design-sha256 <sha-or-absent> --operation-id <id>
python3 scripts/project_specs.py migrate --project-root <path>
python3 scripts/project_specs.py recover --project-root <path>
```

Inspection and validation are advisory. `publish` is the normal paired
compare-and-set write path. Migration and recovery are explicit mutating
operations with journal/backup safety. Lifecycle state-transition commands
(`start-prompt`, `plan`, `open`, `seal`, and `waive`) are retired.

## Hook Sources

The optional source bundle lives under `assets/hooks/`:

- `project_specs_lifecycle.py`: document observer and metadata-only prompt
  intake for root-agent classification.
- `project_specs_maintenance.py`: private retention and pressure housekeeping.
- `stop_lifecycle_arbiter.py`: peer Stop arbitration without a project-spec
  delegate.

Source edits are not live activation proof. Validate source behavior, install
into a disposable Codex home, start a fresh process/session, and verify neutral
hook behavior separately.

## Retention

Private retention remains fail-safe and non-authoritative:

- current-session bytes count toward aggregate pressure but the current session
  cannot be deleted;
- valid terminal state is retained for 30 days;
- abandoned resumable state is retained for 90 days;
- pressure cleanup uses 1 GiB/768 MiB allocated-storage hysteresis only when
  registry and aggregate evidence are complete;
- SessionStart resolves only the exact source-sibling or canonical installed
  ownership classifier, validates the complete owner-controlled package path
  and source set, copies only snapshotted bytes into an owner-only temporary
  tree, verifies source identity and digests before and after an isolated
  bounded invocation, and accepts only its exact read-only result schema;
- incomplete, malformed, foreign, digest-mismatched, pending, or unsafe state
  disables pressure deletion, and any missing, spoofed, failed, timed-out, or
  malformed classifier result—or classifier tree changed during execution—is
  treated as `unsafe`;
- lock order, owner-only modes, rename journaling, and no-follow deletion remain
  strict.

## Workflow Independence

Ordinary root sessions and current Implement use the v2 parser, pair validator,
publisher and receipt. The root owns intent classification and canonical writes;
workers report typed `spec_gaps` without reclassifying intent or publishing specs.
Retained historical workflows keep their original objective-impact, plan,
dispatch, cleanup, recovery and Stop ownership. Their records never grant a
current caller authority to resume an archived workflow.

Historical SDLC verification fixtures used a sealed Git profile for specification
reads and paired publication. Retained fixture evidence keeps its original
profile, ownership, exact receipts and publication comparisons; it is not a
current invocation route.

## Validation

Focused tests cover:

- current, pending, invalid, migration-required, and failure-safe hook behavior;
- metadata-only/idempotent direct-prompt intake and worker/generated/secret
  exclusions, including serialized concurrent delivery of one turn;
- absence of project-spec PreToolUse, PostToolUse, and Stop registrations;
- absence of the project-spec Stop delegate;
- current-session allocated-byte accounting and retention protection;
- real SessionStart reachability of ownership-safe age cleanup and fail-safe
  classifier degradation, including writable ancestry, source replacement,
  and partial registry proof;
- foreign project-scope evidence isolation;
- canonical v2 pair validation, directory-swap-safe compare-and-set
  publication, owner-aware reader serialization, guarded rollback, and explicit
  v1/legacy migration recovery;
- Implement and Agentic SDLC adapter parity and workflow independence.

The read-only `project_specs.py check-candidates` action checks unpublished pairs.
Heading spacing/depth, unambiguous missing record terminators and literal HTTP
route code formatting receive narrow correction feedback only after the known
transformations yield a complete canonical pair. Missing acceptance content,
mismatched IDs, generic HTML and semantic edits have no exemption. The unchanged
rejected pair must reach the paired publisher to reserve the bounded correction
allowance before edits; the read-only check creates no allowance. Publication and
semantic validation remain owned by the paired transaction.

## Canonical document size bound

Each canonical requirements or design document may contain at most 2 MiB.
The owner rejects larger files before parsing and preserves its ownership, mode,
no-symlink and concurrent-change checks. This bound accommodates large managed
designs without allowing unbounded document reads.

SessionStart observation uses the same 2 MiB per-document bound as the canonical
reader. Missing documents are pending; oversized, unsafe, undecodable and I/O
failures have distinct bounded diagnostics and remain advisory.
