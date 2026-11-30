# Correcting a captured worker basis

New blocked-worker capture requires the canonical `basis` fingerprint to match
both the current selected assignment and its immutable result. Missing or wrong
values fail before event publication. Alternate key names are never authority.
The same-receipt binding guard remains unchanged.

An older immutable TEST event with only this key missing needs the counted
correction below. This is a coordinator-only classifier operation, not a public
skill action. It cannot correct a wrong existing basis, a different plan, spec,
commit, worker result, or arbitrary checkpoint metadata.

## Required sequence

1. Preserve the original failed test-preparation output and malformed event.
   Record and dispatch the distinct caller `VALIDATION_DEFECT` using the
   unchanged original fingerprint map and authentic blocked receipt. Its evidence
   includes `binding_event: sha256:<original-test-event-id>` and
   `binding_refusal: sha256:<raw-original-refusal-file-digest>`.
   Do this before upgrading a producer that now rejects incomplete captures.
   The existing classifier unions inherited invalidations normally; a child
   adds its own rows without deleting or coalescing its parent's rows.
2. After source qualification and a coordinated scoped installation, review the
   exact Worktree/classifier helper delta against the original selected basis,
   assignment, blocked receipt and unchanged integration/worker candidates. Use
   the existing `workflow/support-helper-review-v1` review under `context/`.
   This grants no worker or product effects and changes no selected basis.
3. Create a private review under `evidence/` with schema
   `agentic-sdlc/worker-binding-correction-review-v1`, the original `event_id`,
   current caller `dispatch_id`, `refusal: {path, sha256}`, a nonempty `reason`,
   and `code_review` and `security_review` both `passed`. The refusal path is
   run-relative and its digest hashes the retained raw bytes. Invoke the private
   classifier `publish-worker-binding-correction` with `--run-dir`, `--execution`,
   `--dispatch`, `--review` and `--helper-review`.
4. The owner validates coordinator authority, the immediate suspended TEST
   parent, exact stopped result and termination, clean integration, unchanged
   canonical specs and plan, released runtimes/evaluators, peer quiescence and
   reviewed helpers. It derives the missing key from the original assignment
   and result and publishes one immutable correction receipt. Every other key,
   original event, assignment, basis and repair-control byte remains unchanged.
5. Publish the returned fingerprint map through the normal adjacent phase
   checkpoint owner. Complete only the caller repair, citing the exact
   `repairs/<execution>/binding-corrections/<caller-dispatch>.json` receipt.
   This verifies corrected metadata; it does not claim that test preparation or
   product acceptance ran. Ordinary restoration returns to the TEST repair.
6. Run the original test-preparation operation with the same TEST authority and
   an explicit current helper review. The TEST authority reads only a published
   correction whose caller completion and ordinary restoration are verified.
   Test authoring, seal, distinct plan, fresh worker, acceptance and all later
   gates remain separate ordinary operations. Any older caller still needs its
   own original-operation proof; sealed-test invalidation retention grants no
   worker-substitution evidence to caller-only ancestry.

## Immutable history and replay

Correction publication writes one atomic receipt and no repair-control or phase
state. An interrupted return replays that exact receipt; changed reviews deny.
A published receipt cannot activate before its caller completes normally.
Historical reads verify retained assignment/result/termination, original event,
parent suspension, review, complete dispatch inventory and invalidation union;
they do not require a historical task to match a later mutable assignment or
phase. No original failure or checkpoint is rewritten, no alias is supported,
and no repair allowance or gate is reset. The ordinary final TEST-to-caller
continuation preserves the complete inherited row set after actual replacement
acceptance, finish and admission.

Source fixtures distinguish synthetic native exits and predecessor capture
behavior from live qualification. Source checks, scoped installation, original
native test preparation and final product acceptance are separate proof stages.
