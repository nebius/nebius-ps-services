# Completed candidate test revision

This private coordinator route corrects an inherited delivered check driver after
the incoming candidate's full composition fails with a proven, counted
`TEST_DEFECT`. It never reopens the delivered execution or replaces the ordinary
active-wave test revision owner.

A second typed preparation handles a failed incoming final check whose literal
dependency pin became stale after an already sealed completed TEST correction.
It is limited to the exact dependency union and literal digest spans described
below. Neither preparation grants generic frozen-test edit authority.

## Admission and ownership

First retain the exact composition failure, record its diagnosis and charge the
localized repair. Bind `evidence_digests.composition_failure` to
`workflow_state.digest` of the **entire** `workflow/composition-failure-v1` proof.
Its nested `failure_sha256` and compact JSON hashes are different identities.
Use `composition-retire` with that same dispatch before preparing an edit.
Incorrect prior events and attempts remain immutable counted history.

The incoming factory candidate must be integrated, unpromoted and clean on its
registered integration branch and HEAD. All waves must be satisfied. Validators,
runtime leases, live writers and author/material custody must be quiescent.
Candidates with authoring checkpoints are outside this narrow route: their
additional commit lineage needs a separately reviewed owner. A pending ordinary
revision also prevents admission.
Normal candidate factory admission must be open before preparation and each
pending effect boundary. A queued canonical input change blocks these effects
even when the selected epoch and execution basis have not changed.

The coordinator prepares a private declaration with schema
`workflow/completed-test-revision-declaration-v1` and these fields:

| Field | Required value |
| --- | --- |
| `composition_reference` | Exact retired composition intent digest |
| `files` | One to eight exact repository-relative driver paths |
| `causal_evidence` | Private evidence reference for the proven test defect |
| `helper_reviews` | Ordered helper-only basis review references, or `[]` |
| `reason` | Bounded test-only ownership and correction rationale |

Each `files` value has exactly `owner_execution`, `completion_sha256`,
`check_sha256` and `before`. The check digest covers the complete qualified
composition row, including execution, frozen basis, frozen plan and check.
`before` contains `mode` (`100644` or `100755`) and the file's byte `sha256`.
Each path must be an exact non-placeholder `argv` token from an incorporated
delivered execution's frozen check. Its candidate bytes and mode must equal the
file at that delivered result commit. Transitive dependencies, product files,
instructions, canonical specs and protected task harnesses are not edit targets.
Symlinks, hardlinks, mode changes, untracked and oversized files are rejected.

Evidence references have exactly `path` and `sha256`. Paths are canonical
run-relative JSON files below `evidence/`; digests use `workflow_state.digest`
of the decoded object. Files remain bounded, owner-private and symlink-free.

## Helper identity provenance

Installing this owner can advance helper identities before the test correction.
The existing event and retired composition remain unchanged. When the event and
current basis differ, supply at most eight contiguous helper review references.
Each review has schema `workflow/completed-test-helper-review-v1`,
`execution_id`, `from_basis_sha256`, `to_basis_sha256` and `files`.

Both endpoints must be immutable execution bases with their exact canonical
basis digests. The existing helper-delta reader requires every non-identity field
to remain equal and restricts changes to its allowed helper paths. Helpers cannot
be deleted. Review `files` must equal the independently observed delta. Reject
missing, extra, cyclic, reordered or mixed product/spec/plan changes. The final
endpoint must be the normally verified current basis and installed helper closure.

Only this typed bridge also admits changes to the existing paired-publication
implementation files `contracts.py`, `targets.py` and `transaction.py` under the
executing catalog's exact `maintain-project-specs/scripts/project_specs_lib/`
directory, plus the existing coordinator instruction at the exact
`sdlc-start/SKILL.md` path in that same catalog. Session recovery may also carry
the exact existing `implement/SKILL.md`,
`implement/references/implementation-loop.md`, and
`sdlc-start/references/state-schema.md` identities through this typed review.
Both prior and current identities must be valid hashes. This does not admit
product instructions or arbitrary coordinator files. Foreign catalogs, path aliases, additions and deletions
remain denied. The
ordinary and unresolved helper-revision routes retain their existing allowlists;
the ordinary route gains no coordinator allowance, and unresolved coordinator
handling is unchanged. Each admitted change must still appear in the
exact coordinator review and pass current identity verification before effects.

This new declaration-bound bridge proves identity provenance only. It does not
approve helper bytes, qualify an installation, reuse a worker helper revision or
claim that a generic composition adoption receipt previously existed.

## Private owner calls

The existing `workflow_transition.py` entry point exposes coordinator-only calls:

```text
prepare-completed-test-revision --run-dir RUN --execution EXECUTION \
  --classification-id CLASSIFICATION --dispatch-id DISPATCH \
  --composition-reference COMPOSITION --declaration DECLARATION
observe-completed-test-revision --run-dir RUN --execution EXECUTION
seal-completed-test-revision --run-dir RUN --execution EXECUTION \
  --revision-id DISPATCH --review REVIEW --message SUBJECT
```

Prepare and seal authenticate the native coordinator and hold the existing
project-then-execution lock. Prepare writes immutable evidence before selecting
`test_revision_pending` with **only** `completed_test_revision_id`. An unpublished
prepare grants no edit authority. Its replay requires the exact original clean
candidate and coordinator. The normal active-wave owner cannot consume this
distinct receipt. The read-only observation command verifies selected pending
authority; it neither adopts a session nor grants a second writer.

After preparation, edit only the selected driver paths. The seal review has schema
`workflow/completed-test-revision-review-v1`, `prepare_sha256`, exact `files`
before/after mode and byte hashes, `original_checks_sha256`, `controls` evidence
references, and a bounded `reason`. These statements must all be true:

- `test_only`
- `criteria_unchanged`
- `assertions_preserved`
- `negative_controls_preserved`
- `full_original_aggregate_required`

The coordinator reviews these semantics against the exact diff and meaningful
positive and negative controls. Boolean attestations are not mechanically inferred
proof of semantic equivalence. Every selected file must change; all executable
modes and all other candidate bytes remain unchanged.

Seal stages the exact reviewed paths through the normal Git owner and records an
immutable parent/tree/review intent before committing on the existing integration
branch. It re-verifies the complete current execution basis before staging and
again before committing. Recovery accepts only that exact clean direct child;
only after authenticating its journal and review may current input verification
relax the expected HEAD for that already-completed commit. Closed replay still
requires the registered branch, integrated lifecycle and exclusive revision owner.
It appends the seal
to `completed_test_revisions`, restores integrated status and requires a distinct
locked plan through the existing replan fence. It changes no completed task,
attempt, repair counter, delivered history, validation result or gate credit.

## Required continuation

Use normal distinct-plan publication and `replan-future`. Preserve the full prior
validation dictionary and completed task/wave inventory. Introducing task work
needs its own authorized route. The revised candidate requires a fresh normal
current-head final validation receipt before candidate finalization.

Then prepare a new composition generation. Every original qualified check must
remain: inherited execution/basis/plan/check rows are exact; incoming check
dictionaries remain exact while its current plan and basis advance. New delivered
peers may add checks. Execute the full original aggregate validation on the new
tree before normal sealing, promotion, repair revalidation and delivery.

Earlier finalizations, failures, checks, reviews and PASS receipts remain
historical evidence. They cannot certify the revised HEAD. This owner never
completes remediation or advances acceptance on the coordinator's behalf.
Continuation matches selected history against all immutable sealed receipts and
each receipt's exact prior-history prefix. Removing, truncating or reordering
the coordinator list cannot disable these checks. An unpublished preparation
remains inert; a seal awaiting coordinator publication remains pending.

Replaying an immutable earlier draft-repair event verifies its exact nonempty
prefix of the currently selected revision history. Every selected historical
seal, preparation, review and Git lineage is still authenticated. Later seals
are not retroactively added to that event, recursively qualified through their
own predecessor, or granted acceptance by the historical read. Current
continuation retains the complete sealed-inventory equality check, including
while an interrupted later seal awaits coordinator publication.

## Sealed dependency pin correction

`prepare-completed-test-pin-revision --run-dir RUN --execution EXECUTION
--classification-id CLASSIFICATION --dispatch-id DISPATCH --declaration DECLARATION`
uses the same private coordinator, pending marker, observation, seal and history
owners. It requires a proven, counted localized `TEST_DEFECT` in `test_repair`
mode at `waves_completed`, the exact producer-admitted failed final receipt,
and an authenticated immediate suspended parent. The failure event's
`evidence_digests.final_validation_receipt` is `sha256:` followed by
`workflow_state.digest` of that receipt. The receipt filename uses the validation
owner's distinct canonical digest. Neither identity can substitute for the other.

The declaration schema is `workflow/completed-test-pin-revision-declaration-v1`.
Its exact fields are `schema`, `failure`, `prior_seal`, `aggregate_head`,
`incoming_drivers`, `dependencies`, `pins`, `causal_evidence`, `helper_reviews`
and `reason`. `failure` is the exact run-relative final receipt path and semantic
`sha256`; `prior_seal` contains `revision_id` and sealed `sha256`.
The independently verified receipt's last failed outcome must identify the
selected incoming qualified check by exact check ID and the validation owner's
check digest. An unrelated earlier failure cannot authorize a pin correction,
even if stale literal pins are present in the candidate.
Each incoming driver row contains `check_sha256` of its current qualified check
and `before` mode/SHA. Each dependency row contains `prior_seal`,
`candidate_before`, `check_owner` and `correction_owner`:

- `check_owner`: `execution_id`, `completion_sha256`, `qualified_check_sha256`.
- `correction_owner`: `execution_id`, `completion_sha256`, `result_sha`,
  `correction_seal` (`revision_id`, `sha256`) and `after` (mode/SHA).

The original qualified check owner and the later incorporated correction owner
are distinct provenance. The latter must have its exact typed seal, successful
repair completion, direct-child Git commit and verified delivered result. Its
after blob must remain present at the selected aggregate HEAD. A matching blob
from an unrelated delivery is insufficient. All prior check rows, assertions,
negative controls and completed history remain binding.

Each pin has exactly `incoming_driver`, `encoding`, `key` and `dependency_path`.
Only `python-literal-frozen-inputs-v1` is supported: one module-level
`FROZEN_INPUTS` literal dictionary with unique canonical project-relative paths
and plain lowercase 64-hex string tokens. Computed maps, aliases, mutation,
duplicate keys, self-pins and unsupported encodings deny. Parse without execution;
replace only the recorded hexadecimal spans and preserve every other byte.
The selected-project scope resolves keys to repository-relative dependency paths.
There are at most eight changed existing regular driver paths and 32 pin edges,
with one-MiB file and record bounds. Hidden index flags are denied.

This causal encoding supports one unambiguous incoming driver and its declared
dependency edges. The retained causal object has exactly `observed_at`, `head`,
`driver_sha256`, `frozen_input_count`, `mismatches`, `diagnostic_source`,
`console_reconstruction`, `earliest_failure`, `snapshot_created`,
`substantive_checks_run`, `causal_owner` and `repair_status`.
Each mismatch is exactly `path`, `expected` and `actual`; the complete set must
equal the declared literal keys and independently derived direct-input mismatches
at the exact failed candidate HEAD. Every literal input is checked, including
undeclared keys: at most 256 entries, four MiB per read-only regular Git input,
and 32 MiB combined driver/input bytes. Editable Python drivers and dependency
payloads retain their separate one-MiB cap; observing larger JSON inputs grants
no edit authority over them. Missing or unsupported inputs deny; no transitive
maps are traversed. The transformed driver must also have no direct-input
mismatch against Q0 before its exact payload is admitted.
`console_reconstruction` has `bytes`, `sha256`, `serializer_source` and
`raw_stdout_recovered`; its stdout size/hash must equal the actual failed outcome.
The cause must identify `frozen-inputs/frozen-input-drift` before snapshot creation
or substantive checks. Head, driver hash and literal-map count are independently
checked. Missing, extra, ambiguous or unrelated evidence denies before the
derivation intent or Git object effects. Exposed bound methods are unsupported:
allowed dictionary methods must be immediate direct read-only calls, never aliases.

The declaration's `causal_evidence.sha256` is the semantic JSON object digest.
The authenticated failure event must separately name
`evidence_digests.causal_binding` as `sha256:<raw-file-digest>`. The pin owner
derives both identities from one bounded, owner-private, no-follow stable file
read, including on historical replay. Copy original context evidence into the
declared `evidence/` path without reserializing it. Whitespace changes alter the
raw event binding even when the semantic object is unchanged. No alternate
encoding, arbitrary event-key search or semantic-only event fallback is accepted;
ordinary completed-test evidence contracts remain unchanged.

Under the project/execution locks, immutable derivation intent precedes the
composition owner's actual `merge-tree` operation. Structured output must prove
every selected driver path is clean. A selected-path conflict or unsupported
structural conflict denies. Unrelated regular-file content conflicts remain
recorded with the actual failed whole-merge status and unresolved paths; they do
not prevent deriving clean driver blobs, and never grant aggregate acceptance.
The selected clean blobs in Q0 determine dependency payloads; callers supply no
guessed replacement digest. Each exact binding uses a content-addressed private
projection journal. Earlier failed derivations remain unchanged, including across
reviewed helper-basis updates. Preparation retains bounded private payloads, exact expected
files and pin spans. The pin review uses
`workflow/completed-test-pin-revision-review-v1`, the ordinary review fields,
`projection_sha256` and the additional true attestation
`all_authorized_dependency_corrections_preserved`. Seal accepts only the derived
bytes. After its exact direct-child commit, Q1 must differ from Q0 only in the
incoming pin spans and unresolved conflict-marker labels. The unresolved path set
must remain exact and disjoint from selected drivers. Normal composition still
requires a clean full merge and all original checks; later resolution at the same
aggregate may change only those unresolved paths beyond the frozen projection.
Publication cuts retain immutable intents and resume the same
commit, never a second candidate write or a reset repair budget.

Normal replan and fresh original candidate-final validation still follow seal.
Only then may normal remediation completion authenticate the exact
`workflow/completed-test-pin-qualification-v1` proof. Its verification reference
is the canonical run-relative fresh final receipt path. The repair owner derives
and stores the sealed derivation, receipt, HEAD/tree/basis/plan, original checks,
parent edge and remaining full-aggregate obligation before success or resumption.
The immutable completion and resumption both retain
`completed_test_pin_qualification`. Replay authenticates that saved proof;
missing proof cannot be supplied later. Normal completion restores the suspended
parent with its existing count and invalidations; it does not grant aggregate PASS.
Applicability comes from the authenticated existing pin preparation/projection
intent and coordinator marker/history, rather than the shared final-receipt
evidence key. Incomplete pin intent and missing selected records remain fenced.
A saved pin qualification always requires historical verification even if owner
records disappear; a generic completion cannot later acquire pin evidence.
An ordinary final TEST repair with no pin owner remains on its existing route.

Ordinary composition then requires Q1 equality while the aggregate HEAD is
unchanged. A later ordinary source advance uses a fresh normal composition and
current delivery checks, preserving sealed dependency mode/blob/SHA and incoming
literal-map values and modes. Unrelated advances do not charge a repair attempt. Changed
dependency closure stops effects and requires separately justified candidate
authority; it never silently repins, invents an issue or resets a budget.
