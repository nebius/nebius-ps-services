# Mechanical Baseline Revision

This private route repairs a proven Python formatting defect in an admitted
baseline while an unmerged worker candidate remains unaccepted. It consumes
the classifier's counted localized `VALIDATION_DEFECT` dispatch through
`prepared_validation_authority`; it does not relabel the cause as a test defect
or broaden an existing worker's write claims. Validation stays check-only;
Worktree owns this guarded baseline transaction.

## Preparation

Require the current coordinator, exact objective/spec/plan/basis/HEAD bindings,
canonical blocked result, validator quiescence, every allocated native writer's
termination and released leases. Integration must be clean at its recorded tip.
Only an unmerged active wave is eligible.
Selected files must be outside every allocated assignment's exact or prefix
write claims in that wave. In-claim corrections use task recovery; this baseline
route rejects overlap before publishing preparation or superseding the wave.

Use `prepare-validation-revision --run-dir RUN --execution FEAT
--classification-id ID --dispatch-id ID --termination PATH --formatter PATH`.
Repeat termination for every allocated writer. The formatter declaration lives
under private `evidence/`, with these exact fields:

- `schema`: `workflow/validation-formatter-v1`.
- `files`: one to 32 exact repository-relative `.py` paths. Each value has
  `before` containing Git `mode` and `sha256`, and `formatted_sha256` for the
  observed formatter's expected changed output.
- `formatter`: `name`, observed `version`, `executable` with absolute `path`
  and SHA-256, nonempty `argv`, and `configs` mapping every effective project
  configuration path to its SHA-256. Configurations remain tracked, unchanged
  baseline files; an empty map requires a configuration-free invocation.
- `evidence`: absolute private evidence `path` and SHA-256 of a bounded JSON
  observation recording the actual baseline failure and formatted check.
- Optional `local_import_order`: exact selected test paths mapped to unique
  top-level `test_` function names, at most 64 functions in total. Only paths
  beneath `tests/` whose filenames begin `test_` qualify. Absence retains exact
  AST comparison.

Digests are unprefixed SHA-256. Files/configurations must be ordinary tracked
files in project scope. Reject symlinks, multiply linked files, instructions,
canonical specs and frozen independent acceptance harnesses. Files are at most
1 MiB; comparison also bounds token and AST-node counts. The coordinator verifies
the formatter version, effective configuration, arguments and actual result.
The transaction verifies their identities and never executes caller-supplied
commands. A declaration is review evidence, not an independent execution claim.

Preparation retains the failed wave and enters `validation_revision_pending`.
Original assignments, results, candidates, TDD and counts remain immutable.
New dispatch and replanning are blocked until sealing.

## Review And Seal

Author only the selected files in registered integration. Supply a private
`workflow/validation-revision-review-v1` JSON record with exact fields:

- `prepare_sha256`: preparation receipt digest.
- `formatter_sha256`: canonical digest of the frozen formatter declaration.
- `files`: every selected path with exact `before` and `after` objects, each
  containing Git `mode` and `sha256`.
- `criteria_unchanged`, `diff_reviewed`, `source_semantics_unchanged`: all `true`
  only after actual review.
- `reason`: bounded explanation of the mechanical correction and preserved
  behavior, including source-inspecting behavior and comment directives.

Use `seal-validation-revision --run-dir RUN --execution FEAT --revision-id ID
--review PATH --message SUBJECT`. The revision ID is the counted dispatch ID.
The owner compares Python ASTs with type comments, compiles without execution,
and checks ordinary comments plus statement/line attachment. This conservatively
rejects moved pragmas and semantic changes. Exact formatter output hashes, modes,
configuration, executable and evidence must still match. AST equality cannot
establish that source-inspecting code is unaffected; independent diff and behavior
review remains required.

### Explicit Local Import Ordering

An import-order correction requires the declared functions to begin with two to
32 consecutive, absolute `from ... import ...` statements. Only a permutation of
those unchanged statements is eligible. Relative/star imports, duplicate or
colliding bound names, commented blocks, nested/async functions and duplicate
function names are rejected. A docstring, call, assignment, `try` or `with` before
the imports prevents selection; imports never move across such a boundary.

The owner restores only each declared after-block's order to its original order
for comparison, then requires the complete remaining AST and ordinary comment
attachment to match. It never sorts the entire AST or exempts another block.
Imported modules, names and aliases, decorators, parametrization, assertions and
test inventory stay exact. A declared unchanged block is also rejected.

This structural proof cannot establish that module initialization or import
hooks are insensitive to order. The normal seal review therefore adds exactly
`local_import_order_review`, an absolute private evidence `path` and SHA-256.
That separate TDD-owned review must have these exact fields:

- `schema`: `workflow/local-import-order-review-v1`.
- `formatter_sha256`: the exact frozen formatter declaration digest.
- `files`: the same complete before/after mode and byte-hash map as the seal
  review, including every selected file.
- `functions`: the declaration's exact `local_import_order` mapping.
- `reviewer_role`: `sdlc-tdd`; `test_inventory_unchanged`: `true` after review.
- `import_effects`: each selected path mapped to every declared function. Each
  function has a bounded nonempty `reason` explaining import-effects safety and
  `evidence`, one to eight absolute private evidence path/SHA-256 references,
  at most 64 references for the complete review.

The TDD owner must review actual initialization/order effects and retain the
supporting source and behavioral observations. The coordinator verifies that
review; a role string or boolean alone is not proof. The transaction validates
the exact scope and all evidence identities without executing imports or supplied
commands. Missing, stale or altered evidence prevents sealing. The original
acceptance remains mandatory after correction; a structural check or seal alone
does not establish product behavior.

The Git owner rejects unrelated staged/unstaged/untracked changes, stages from
the repository root, journals the exact tree and commits with normal hooks.
Interrupted sealing replays only the exact clean direct child. Append corrective
tasks through the plan owner, create a fresh basis and rerun invalidated gates.
Never import unadmitted candidate code. A formatting seal is not acceptance.
Mechanical seal history belongs to `baseline_validation_revisions`; the separate
`validation_revisions` collection remains owned by validation-plan reviews.
The [retirement owner](revision-retirement.md) archives safe candidates or verifies
protected retention and charges physical capacity. Historical native proof stays
bound to its exact sealed revision across coordinator renewal.

## Reviewed Helper Adoption

When a necessary installed helper fix makes the old basis stale, preparation
may take `--helper-review PATH`. This reuses `workflow/support-helper-review-v1`
under private `context/`, bound to actual old basis/assignment, blocked receipt,
unchanged candidate and exact helper delta. Only one exclusive blocked assignment
is supported. Require code/security reviews and executed passing checks; all
non-helper basis fields must match. Only reviewed Worktree/classifier helper
changes are eligible.

Record new helper identities without changing the selected old basis or assignment.
Observation and seal reverify that closure, original result and retained candidate.
Do not manufacture a replacement native worker or recovery claim merely to enter
revision. Ordinary post-seal replanning publishes the next basis. Another helper
or candidate change requires its owner; never silently update a frozen review or
renew the issue allowance.

## Same-Task Stopped Baseline Correction

`workflow_baseline_revision.py` owns a distinct route when existing task and
criterion identities must remain intact. Use `prepare-baseline-revision
--run-dir RUN --execution FEAT --classification-id ID --dispatch-id ID
--formatter PATH`, followed by `seal-baseline-revision --run-dir RUN
--execution FEAT --revision-id ID --review PATH --message SUBJECT`. The revision
ID is the exact counted validation dispatch ID. These commands consume the
formatter and TDD review contracts above; they do not supersede or replan tasks.

Every globally allocated worker must already be an authenticated, stopped,
published helper-cohort member. The selected execution must have one completely
unadmitted, unintegrated wave; all its workers remain uncommitted at the same
recorded baseline. Each worker index must match HEAD. Staged edits, hidden index
flags, unsupported dirty file types, outstanding native writers or validators,
and preexisting helper-peer coverage on a target receipt reject preparation.
Selected test paths must be outside every allocated claim and actual candidate
edit. Integration must be clean before preparation. This route never carries
committed or admitted peers and never stashes, resets or reapplies candidates.

The owner freezes current and suspended counted validation dispatches, original
blocked issuers and terminations, immediate helper-selected assignments, exact
candidate content/modes, nonbaseline index projection, global allocations and
the unchanged acceptance/helper input closure. Original TDD records, prepared
base meaning, policy, criteria, driver inputs and failed evidence remain intact.
The new typed proof binds the corrected test bytes and changed Git baseline even
when the execution-basis digest does not change.

Preparation publishes a global nondispatchable fence. Seal journals a normal
baseline-only direct-child commit before its effects, verifies exact parent,
tree, subject and reviewed files, and fast-forwards each worker without changing
its candidate edits. New immutable handoffs and assignments carry the same task
IDs, criteria and policy with the reviewed baseline. Publication is marker-last;
replay accepts only the exact old/new Git and owner projections. Changed bytes,
authority, review, formatter or allocation reject replay without manufacturing
another attempt. Historical observers authenticate bounded immutable publication
proof without invoking Git; live recovery independently validates current Git
identity and candidate content.

State is under `baseline-revisions/ID/` (`prepare.json`, `commit.json`,
`publication.json`, `published.json`) and per-execution `baseline-revisions/ID/`
(`assignment.json`, `handoff.json`, `receipt.json`, `published.json`). The typed
`workflow/current-assignment-v2` pointer names owner `baseline`. Receipt
`previous_assignment_path` is the immediate helper-selected parent;
`old_assignment_path` remains the ultimate native blocked issuer. The canonical
resolver follows these explicit owners; it never retries another owner after
verification fails.

Published tasks enter `baseline_revision_pending`. They retain their slots and
blocked receipts until individually classified recovery is authorized. Seal is
neither native recovery nor acceptance nor repair completion, and changes no
repair budget. Keep the baseline child's dispatch active through its original
acceptance and normal task finalization before completing it and restoring a
suspended helper dispatch. The restored helper still requires its original
operation qualification through the exact helper-cohort and baseline ancestry.

## Evidence Boundaries

A format check proves that check's result. It cannot identify an earlier
conformance subprocess's failure stage when its output is unavailable. Retain
the original failed receipt and uncertainty. Separate source tests, installed
parity, native revision use and full product acceptance.

References: [Ruff format suppression](https://docs.astral.sh/ruff/formatter/),
[Python AST](https://docs.python.org/3.11/library/ast.html),
[Python tokenization](https://docs.python.org/3.11/library/tokenize.html).
