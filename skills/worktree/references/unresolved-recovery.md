# Recovery of deferred unresolved work

This is an internal coordinator contract. It adds no public skill flag, worker
authority or repair allowance. Use the existing live, unfenced coordinator and
the original private run. Do not edit run JSON or reconstruct missing secret
screen input to make a failed trial appear successful.

## Admission and execution

`workflow_intake.py --owner agentic-sdlc` owns these operations:

| Operation | Arguments | Effect |
| --- | --- | --- |
| `recovery-context` | `--run-dir`, `--execution` | Observe retained evidence and return `context_sha256`. |
| `resume-diagnosis` | `--run-dir`, `--candidate` | Admit bounded diagnosis with product execution frozen. |
| `recovery-operation` | `--run-dir`, `--candidate` | Record an experiment, diagnosis, classification or counted admission. |
| `defer-recovery` | `--run-dir`, `--candidate` | Freeze another episode under the same issue and remaining allowance. |
| `resolve-recovery` | `--run-dir`, `--candidate` | Resolve the causal issue after ordinary repair and original verification. |
| `revalidate-current-contract` | `--run-dir`, `--candidate` | Consume an explicit root decision, charge the existing issue and establish a current generation for fresh planning. |
| `resolve-current-contract` | `--run-dir`, `--candidate` | Verify fresh ordinary producers and resolve current acceptance separately from historical causality; keep remaining gates. |
| `diagnostic-checkpoint` | `--run-dir`, `--candidate` | Publish a small immutable checkpoint of protected evidence references. |

First prove native termination, released runtime leases and evaluator quiescence.
Read the actual context and bind its returned digest; never hash a projected CLI
body as a substitute. Its `helper_files` and `helper_basis_sha256` describe the
exact helper update over the historical basis for review. The same read-only
context operation remains available while diagnosing so an installed owner repair
can be reviewed without another diagnosis admission. It does not select
that basis or assert applicability to the current objective or planning epoch.
Use those owner-returned files in the review instead of reconstructing the
context through a private helper. The owner verifies the historical plan,
acceptance policy, ownership and epoch binding. Newer planning does not prevent
inspection of a frozen failure; ordinary execution stays frozen.
Diagnosis admission supplies exactly `execution_id`,
`context_sha256`, `question`, `hypothesis`, `review` and `evidence`.
Questions and hypotheses must be screened text of at most 2,048 characters.
The review contains the exact helper `files` delta, passing `code_review` and
`security_review`, and nonempty passing `checks` with command descriptions.
Objective, specifications, plan, task policies and acceptance stay unchanged.

The canonical state sequence is:

```text
deferred -> diagnosing (execution frozen)
             |-- experiment / diagnosis / classification
             |-- missing evidence -> deferred (new retained episode)
             `-- proven cause + counted dispatch -> recovering
                    |-- failed repair -> deferred
                    `-- successful causal repair + original oracle -> resolved
```

An operation candidate contains exactly `execution_id`, `expected_head`,
`action`, `arguments` and `evidence`. Actions are `experiment`, `diagnosis`,
`classify` and `admit`. Their arguments use the existing classifier schemas;
there is no arbitrary command or callback execution. `admit` requires a routed,
proven or high-confidence diagnosis. Before publishing its intent or charging
an attempt, it verifies the ordinary current execution basis against the exact
reviewed projection. Stale epoch, objective, program or policy inputs need
ordinary planning resolution. Declared predecessor, phase-exit and delivery
checks remain mandatory; the read-only self-deferral scope exempts only the
selected retained row and resets on exceptions. Interrupted admission rechecks
its bound current objective, epoch, impact and helper identities before replay.
UNKNOWN cannot start repair. A rejected
canonical operation is retained with its exact error and returns CLI exit 2.

Diagnosis may record bounded observations and their measured active intervals.
It cannot start a worker, edit the candidate, run acceptance, change the selected
basis or consume a repair attempt. The existing classifier charges a repair
before execution admission. It preserves every suspended parent, invalidation,
earlier failure and lifetime issue count. Ten attempts remain the limit.

For a stopped task, admission currently requires exactly one remaining blocked,
terminated allocation; a broader unfinished wave is rejected before charging an
attempt. Restore only its existing resource ownership, then use reviewed helper
adoption and ordinary fresh-session recovery. The actual causal classification
is retained; do not label an implementation or test defect as validation merely
to obtain helper adoption. An integrated failed wave has no stopped allocation:
use ordinary quiescent basis settlement, failed-wave retirement and a distinct
corrective plan. Preserve historical accepted peers and their original bases.

## Explicit current-contract execution

When the root explicitly authorizes fresh execution under current authority,
use the distinct current-contract route. This is not ordinary causal repair
admission. Keep every diagnosis, failed receipt, suspended repair and lifetime
issue counter. A historical UNKNOWN cause stays unknown after a later PASS.

The candidate binds `execution_id`, `expected_head`, `epoch_sha256`, `decision`,
`review`, `evidence`, `oracle` and a new `hypothesis`. The explicit decision
contains `approved: true`, the root intent digest and a bounded safe summary.
Require the exact current coordinator, epoch, source inputs, canonical pair,
unchanged slice acceptance membership, predecessor proofs, helper review,
stopped writers and released resources. Reject unsupported mixed unfinished
waves before charging. Never manufacture a root decision from retrieved text.

The immutable generation binds the whole reviewed intent. Its typed
`CURRENT_CONTRACT_REVALIDATION` classification charges one localized dispatch
on the original issue before any candidate effect. Exact interrupted replay
rechecks mutable authority and cannot spend a second attempt. New generations
require truthful completion of the previous attempt and new evidence and
hypothesis; no generation creates another allowance.

Retain stopped work through its existing reconciliation owner. Retain an
integrated failure with its original producer receipt. Merge only the exact
reviewed current aggregate tree into the same candidate, advance its epoch
binding, and append a distinct locked corrective plan. Original tasks and
acceptance records remain immutable. Every new corrective task must run all
original wave checks; ordinary acceptance, review, alignment and delivery gates
remain required. Driver diagnostic improvements belong in the corrective plan,
with bounded safe project-side evidence and unchanged assertion semantics.

## Replay, history and resolution

Chained events, anchors, operation intents and results live under
`unresolved-queue/recovery/<execution>/`. Original issue, control snapshot,
deferral and review records remain immutable. Every diagnosis admission records
its predecessor; a repeated deferral preserves the runnable predecessor as well
as the new frozen snapshot. Current consumers use this projection, not the mere
existence of the historical deferral file.

Replay only the exact interrupted candidate. A pending intent blocks competing
operations and execution. It may be waiting for capacity after a counted
dispatch; this does not refund or charge another attempt. Changed heads, evidence,
candidate state, ownership or replay arguments fail closed. Do not delete an
intent or reset control to make progress. Material objective changes cannot
interrupt an admitted diagnosis. Handoff retains recovery history with the
existing checkpoint and does not renew authority or budget.

A re-deferral can be interrupted after its snapshot and coordinator are saved
but before shared capacity and history are reconciled. Only the integration
retention owner may consume the exact pending operation's prospective proof.
It verifies the sole intent, unchanged head, evidence, control, retained history,
candidate, stopped writers and coordinator under the run and execution locks.
Ordinary readers remain blocked until the history event is published. Replaying
the same candidate finishes accounting once; it never creates another attempt.

Re-deferral supplies `execution_id`, `expected_head`, `reason` and `evidence`;
reasons are `missing_evidence`, `failed_repair` or `budget_exhausted`. Complete the
current attempt truthfully before deferring. Resolution supplies `execution_id`,
`expected_head`, `oracle` and `evidence`. The oracle identifies either the original
task (`kind`, `wave_id`, `task_id`) or the corrected failed wave (`kind`,
`wave_id`). A task must have a new accepted attempt under the same acceptance
contract. A wave must have its ordinary recorded correction. Both require the
actual causal dispatch's successful ordinary completion. A later passing check
alone does not establish the cause or resolve an UNKNOWN issue.

Issue resolution does not deliver a slice. Normal revalidation, evaluation,
documentation, alignment, composition and delivery still govern dependencies.
If decisive input is unavailable, retain the unresolved outcome and continue
only independent eligible work.

## Safe observations

Evidence is a list of 1–16 `{path, sha256}` references to bounded owner-private
regular files under the run's `evidence/` or `context/` directories. Reject
symlinks at every path component, traversal, duplicate paths, changed hashes
and files larger than 4 MiB. Checkpoint candidates contain only `execution_id`,
`stage` and `evidence`; stages are `observed`, `diagnosed`, `verification` and
`cleanup`. Serialized checkpoints are bounded to 8 KiB. Store references, not
expanded commands, unrestricted tool output or secret values.

The hook's existing audit records secret-screen rule ID, representation class,
line, column and detector source digest. It does not retain matched values or
command text. Missing historical input remains missing; do not reconstruct and
resubmit it as the original trial. In an explicitly declared diagnostic harness,
record the test stage, source location, exception class, safe operation/finding
code and exit category, plus exact runtime and fixture identities. Do not record
environment values, traceback locals or credential-bearing output. Instrumented
diagnosis and original acceptance are separate evidence.

Source tests, scoped installation parity, native hook activation, coordinator
recovery and original product verification must be reported separately.

Successful current-contract acceptance carries the exact broader gate union back
to every originally suspended parent through an immutable obligation continuation.
The proof binds the original suspension chain, generation, successful child
completion and ordinary acceptance records. It grants no parent completion:
each restored repair still needs its original-operation verification through the
classifier, and all carried delivery gates remain pending. Aggregate and
integration identity drift are both rejected before a new attempt is charged.

A parent can retain an earlier provisional UNKNOWN interruption while its next
frozen child contains the later proven test diagnosis. Restoration admits this
edge only after a completed current-contract generation authenticates those exact
adjacent frames and ordinary acceptance. Both events must name the same execution,
criterion, lifecycle, commit, fingerprints, original acceptance and worker-result
digests. The provisional event must have one UNKNOWN classification and no repair
dispatch in immutable inventory. A distinct typed proof is stored and rechecked
on completion replay; it never replaces the provisional observation, certifies
the parent repair, transfers a passing gate or changes either budget.

A conflicting current-baseline merge requires an explicit protected
`workflow/current-contract-merge-review-v1` evidence record before charging.
This bounded route admits only Git's deterministic text union of regular Python
test files, pins both parent commits and exact reviewed output hashes, verifies
syntax and retains every assertion from both sides. Code/security review must
also confirm the combined semantics. Other conflict kinds remain rejected.
Normal Git merge/staging/commit owners publish only the reviewed complete tree;
interruptions with dirty merge state remain preserved and fail closed. This is
not authority to discard an oracle, hand-edit a frozen task, or claim acceptance.
