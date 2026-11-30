# Verification after a sealed test revision

A test-only baseline correction can supersede a blocked assignment while older
repairs still require their original operations and acceptance checks.
Those obligations survive replacement planning. A passed replacement cannot
retroactively complete the original task or erase its failed receipt.

The private `workflow_test_obligations.py` owner publishes an explicit reviewed
carry after normal replacement acceptance, finish and admission, before preparing
a later replacement wave. It grants no worker, runtime, commit,
integration, delivery or repair authority. It does not run validation commands.

## Publication

The coordinator calls the private Python operation
`publish_test_verification(run, execution, wave, task, review_path, session)`.
This is an owner API, not a public skill action or a new transition CLI flag.
It holds execution and repair locks and verifies the current coordinator and
dispatch authority before observing evidence.

Publication requires:

- An active counted `TEST_DEFECT` in `test_revision` mode and at least one
  unresolved suspended repair parent. Caller-only ancestry receives invalidation
  retention without worker-substitution proof. Receipt-bound environment parents
  in `existing_task_attempt` mode retain every original verification requirement.
- Exact immutable prepare, commit and seal receipts for every intervening test
  revision, including admitted history, Git parents, trees, file bytes and modes.
- Original blocked worker receipts and assignments, including any admitted
  helper assignment ancestry and proven termination of superseded writers.
- A fresh replacement assignment descending from the sealed correction, with
  normal producer acceptance, task finish, result admission and exact native
  termination evidence. Current writers and runtime leases must be quiescent.
- A private review mapping every original executable implementation criterion
  to a replacement criterion with the identical frozen check definition.
  Review the original environment operation and regression oracle explicitly;
  matching command definitions alone do not prove that semantic assessment.

The review is a bounded object under the run's `context/` directory. Its exact
top-level fields are `schema`, `revision_id`, `assignment_digest`,
`basis_upgrade_sha256`, `basis_followup_review` and `parents`.
Use schema `workflow/test-verification-review-v1`. The revision is the active
test dispatch; `parents` contains every receipt-bound inherited environment dispatch ID.
Use `basis_upgrade_sha256: null` when the assignment's basis remains current.
Use `basis_followup_review: null` when no explicit helper correction is involved.
For a normally integrated candidate without a phase migration, leave
`basis_upgrade_sha256: null` and supply a direct completed-helper review using
schema `workflow/test-completed-helper-review-v1`. Its exact fields are `schema`,
`execution_id`, `assignment_digest`, `from_basis_sha256`, `to_basis_sha256` and
`files`. Bind the accepted assignment's immutable basis to the normally settled
current basis and every changed allowed helper identity. Every non-helper field
must remain equal. Publication requires a drained integrated or done candidate,
current impact verification and global writer, validator and runtime quiescence.
The owner observes and retains this proof; it never settles a basis or renews the
assignment. Historical reads verify the immutable review, bases and original
completion without requiring the historical basis to become current again.

After an explicit completed phase upgrade and normal helper settlement, supply
that exact upgrade receipt digest. The phase-upgrade owner must prove the
reviewed helper-only basis transition at integrated or done quiescence, with
every non-helper field unchanged. Its proof is retained with the carry; original
acceptance, finish, admission and termination are still independently verified.
An absent or invalid upgrade proof never triggers an implicit fallback.
A follow-up review uses schema `workflow/completed-basis-followup-review-v1`
and exact fields `schema`, `execution_id`, `phase_upgrade_sha256`,
`assignment_digest`, `from_basis_sha256`, `to_basis_sha256` and `files`.
It binds the original reviewed phase target to the final normally settled basis
through the exact allowed helper delta. The immutable original phase transition,
finished assignment and all non-helper inputs remain unchanged. The read-only
owner retains this full review in its proof; it does not repeat phase adoption,
rewrite a basis or renew worker authority.
Each parent has these exact fields:

- `original_criteria`: each original check ID mapped to one replacement check ID.
- `operation_criteria`: a nonempty list of executed replacement check IDs.
- `reviews`: bounded, nonempty explanations under
  `original_environment_operation`, `original_oracle` and `criteria_preservation`.

The owner publishes immutable schema `workflow/test-verification-carry-v1` at
`execution/<execution>/test-obligations/<revision>/carry.json`. It preserves the
complete suspended lineage, original verification contracts, repair counters,
full invalidation union, review bytes and actual replacement completion. Exact
publication replay returns the same receipt. Changed replay is rejected.
The saved dispatch inventory binds the count to immutable charged dispatches;
changing the count alone cannot create a different valid proof.

The replacement is selected by its explicit wave identity. Publication may
observe its active wave or its last completed wave at integrated or done
quiescence. It never reopens that wave or changes its active-wave pointer.
With caller-only ancestry, a normally accepted final documentation task may
provide this completed frontier after its required implementation task has been
admitted. Earlier implementation acceptance remains independent evidence; this
does not manufacture an environment criterion or mark the test repair complete.

An environment event without a `worker_result` key is not a worker-substitution
obligation. It remains in the complete suspension, dispatch and invalidation
lineage and still needs its own original-operation completion. A present malformed
receipt is rejected. Neither filtering replacement parents nor a passed replacement
can complete a coordinator-caller repair or invent its worker provenance.

## Completion and historical replay

The classifier reads `observe_test_invalidation_continuation` to retain broader
inherited gates when restoring a suspended parent. It reads
`observe_replacement_verification` for successful environment completion using
the exact carry reference. Missing carry evidence cannot downgrade a revised
assignment's obligations to an untyped prose verification reference.

Replacement proof records `original_task_completed: false` and
`replacement_task_completed: true`. A successful repair still retains all
invalidated gates, their existing order and their independent owner evidence.
Publication does not mark those gates passed or change any attempt allowance.

An owner-published carry is already historical completion evidence, even before
an inherited environment repair records its first completion. A later normal test
revision or replan may advance the current execution basis. Observing the existing
carry revalidates its exact original acceptance, admission, native termination and
explicit helper proof; it does not require that old assignment to become current
again. First observation still requires the current run/observer authority and
validator, runtime and writer quiescence. Fresh carry publication retains its
current assignment/helper-basis checks, and missing or altered proof never falls
back to old acceptance or generic prose.

Historical observers recheck immutable records without recursively loading the
mutable repair control. Exact admitted proofs remain stable after restoration;
changed reviews, missing native admission, modified original criteria, omitted
parents, dropped gates and altered counters fail closed. Mixed test/source/design
revision chains require their appropriate owner; this test-only carry does not
invent a conversion or a compatibility path for them.

## Qualification boundary

`test_workflow_test_obligations.py` and `test_workflow_test_caller.py` exercise real Git revisions, replacement
planning, actual acceptance producers, finish/admission and nested environment
and caller-only restoration, including a final documentation wave and explicit
helper settlement. Native termination and changed helper identities in these
tests are explicitly synthetic. Source
checks are separate from scoped installation, native activation and actual
workflow continuation. Install through the existing repository installer; a
test catalog assembled from frozen peers is qualification evidence only.
