# Suspended validation recurrence

Use this coordinator-only path when positive evidence shows the same original
validation issue at another observed boundary while its counted repair remains
suspended. A filename, package, worker or error wording change alone does not
establish a distinct issue. Generic failure capture continues to reject a key
already in the suspension chain.

The private owner is `capture-suspended-recurrence --run-dir <run> --execution
<execution> --wave <wave> --task <task> --receipt-sha256 <digest> --input
<diagnostic.json> --review <review.json>`. Its Python interface is
`capture_suspended_recurrence(run, execution, wave, task, receipt, payload, review)`.
This adds no public skill invocation or worker permission.

The initial capability requires one unique original suspended `VALIDATION_DEFECT`,
a different pending immediate parent, and room within the shared 16-level
suspension ceiling. The actual diagnostic operation stays truthful. The owner
derives its accounting key from the verified ancestor. It suspends the immediate
parent and opens a temporary recurrence child; it never selects or reorders the
ancestor, completes an old attempt, or clears inherited invalidations.

The review is a private `context/*.json` object with schema
`agentic-sdlc/suspended-recurrence-review-v1` and these exact fields:

- `execution_id`, `ancestor_suspension_id`, `ancestor_event_id`,
  `ancestor_dispatch_id`;
- `parent_event_id`, `parent_classification_id`, `parent_dispatch_id`;
- `worker_result_receipt_sha256`, `candidate_sha256`;
- `causal_evidence`: one to eight distinct `{reference, sha256}` objects naming
  private context/evidence JSON and its `workflow_state.digest` digest;
- `same_cause_evidence`, `independent_parent_evidence`: bounded positive causal
  explanations, distinguishing recurrence of the ancestor from the immediate
  parent's still-unresolved cause;
- `helper_review_reference`: null for unchanged helpers, otherwise the exact
  existing Worktree helper review under `context/`.

The owner verifies current coordinator, checkpoint, exclusive stopped task,
immutable blocked receipt and native termination, released leases/evaluators,
selected old assignment/basis, Git identity, claims, candidate and unchanged
non-helper contract. Helper drift requires the exact reviewed closure through
Worktree's read-only stopped-context reader. This intake neither adopts helpers
nor changes the selected assignment/basis. Ordinary reviewed support recovery
still owns those effects before a fresh worker may act.

An immutable `agentic-sdlc/suspended-recurrence-v1` proof binds the review,
original observation, ancestor/parent lineage and stopped context. The event's
`recurrence` reference and derived key participate in its identity. Historical
reads validate immutable provenance without making old writers current. New
classification and dispatch recheck the exact admitted stopped context. A changed
review, candidate, authority, helper closure, criterion, lease or evaluator denies
fresh authority. Exact capture/publication replay is idempotent, including an
interruption between proof, event, control and publication writes.
Input admits only known diagnostic fields, screens the complete retained object
and is bounded to 64 KiB before effects. The complete screened proof is bounded
to 4 MiB using the writer's actual serialized bytes. Interrupted replay reconciles
the event journal and derived failure log before publishing its receipt.

A fresh diagnosis, hypothesis and evidence are required before another attempt;
the original pending attempt is not treated as failed or successful. Immutable
dispatch receipts determine the next ordinal within the same ten attempts. The
child inherits diagnostic time and any explicit time ceiling. Successful child
completion resumes the immediate parent through normal LIFO restoration; later
restoring the ancestor refreshes lifetime count/time without changing its old
snapshot. Exhaustion queues the same issue with all open contexts retained.
No recurrence proof is product acceptance, task completion or delivery evidence.

## Prepared initial-TDD verification continuation

`capture-initial-tdd-continuation --run-dir <run> --execution <execution>
--input <diagnostic.json> --review <review.json>` is a separate coordinator-only
intake for unsealed initial-TDD drafts. Its Python interface is
`capture_initial_tdd_continuation(run, execution, payload, review_path)`.
It does not accept a worker identity or pretend that an initial test author is
a stopped worker. Generic event capture still cannot select a suspended key.

Use this path when a proven current validation cause blocks the unchanged
original verification of a suspended initial-TDD repair. The historical cause
may remain unproven: newly observed diagnostic bytes never become evidence of
what an earlier invocation saw. Both the selected child and the unique original
ancestor must retain pending localized `VALIDATION_DEFECT` dispatches routed to
`sdlc-tdd` / `initial_tdd_draft_repair`. Their original expectation, regression
oracle and required regression test remain exact immutable obligations.

The private `agentic-sdlc/initial-tdd-continuation-review-v1` binds:

- Exact ancestor suspension/event/dispatch and immediate parent
  event/classification/dispatch identities.
- `original_obligation`, copied verbatim from the ancestor event and diagnosis;
  `contract`, an owner-private artifact whose raw SHA-256 is already bound by
  that event; and one to eight exact current `causal_evidence` artifacts.
- `verification_dependency_evidence` and `independent_parent_evidence`, which
  distinguish the current verification blocker from the unresolved child.
- Original `native_session`, `archive`, bounded `records`, and exactly two
  `operations`, ordered `verification`, then `diagnostic`. Each operation binds
  its reviewed native exec/poll `chain`, actual selected terminal `exit_code`,
  original `invocation`, `qualification`, `outcome`, source/launch `artifacts`
  and a bounded `closure` explanation. The diagnostic chain must follow the
  distinct verification chain in the same original coordinator archive.
- Each operation's `binding` names the exact invocation `argv` and `cwd`,
  `native_chain_sha256`, retained `entrypoint` path/artifact, `launch` artifact
  and original `launch_path`,
  `source_pins` mapping authored paths to launch pin names, original
  `contract_sha256`, and `candidate` containing HEAD, index SHA-256 and the
  digest of the complete authored file identity map. The candidate file map uses
  repository-relative names and `{sha256, mode, bytes}` values. Capture derives
  it from current safe candidate bytes; historical proof retains it unchanged.
  Launch source pins must match the actual candidate path, size and digest;
  outcome launch identity must match the retained launch artifact. Launch scope
  and observation count must equal the ancestor-bound original contract.
  Both operations use the single canonical owner ABI: pinned Python path,
  `-I -B`, exact owner path, original launch path and raw launch SHA-256.
  The retained entrypoint bytes must match the launch's `root_owner` pin.
  A diagnostic wrapper that forwards arguments internally is only causal
  evidence; it cannot replace either selected canonical owner invocation.
- A semantic `review` binding the whole subject digest, rationale and exact
  limits: `historical-cause-unproven`, `no-acceptance-credit`,
  `no-worker-authority`, `original-verification-unchanged`, and
  `immediate-parent-unresolved`, plus `opaque-wrapper-mapping-reviewed`.

Artifact references are `{reference, sha256}` with raw-byte hashes and canonical
regular files beneath the run's `context/` or `evidence/`. The review itself must
be under `context/`. The existing safe artifact and native terminal-chain
readers authenticate bytes and original host facts without executing old code.
The coordinator's semantic review owns the opaque wrapper-to-command mapping
and descendant/descriptor cleanup interpretation. A terminal exit alone proves
neither descendant quiescence nor acceptance. Both source-owned qualification
exports and outcomes must retain failed, quiescent harness-only dispositions;
unknown observer custody or a claimed passing campaign rejects intake.

Capture, classification and fresh dispatch recheck coordinator authority,
phase, exact prepared plan/basis/helper closure, registered checkout identity,
authored candidate, pristine unallocated task/wave records and released native,
resource, evaluator and author custody. A partial publication can reconcile only
the same immutable review and inputs. Historical replay grants no fresh effects.

Intake suspends the current child without completing it and opens a temporary
continuation under the ancestor's existing issue key. Fresh diagnosis and a new
hypothesis/evidence are mandatory before ordinary dispatch charges the next
lifetime ordinal. Counts, explicit time ceilings, depth limits, invalidations
and failed trials survive. Successful continuation completion restores the
immediate child through ordinary LIFO restoration; that child and the original
ancestor still require their own full original verification. Partial campaigns,
diagnostics and continuation records never waive acceptance or delivery gates.
