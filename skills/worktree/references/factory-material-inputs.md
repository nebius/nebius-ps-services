# Material source publication before execution

Use this route for an accepted, reviewed material source correction at an active
factory when the affected slice has not acquired a worker or execution. It is
the publication step of ordinary material steering. It does not invent a counted
worker repair, accept a new objective, or qualify changed product behavior.

## Prepare and publish

Keep the candidate in private run context. Retain the previous accepted source
manifest and create a distinct manifest for the complete prospective bundle.
Preserve source identifiers, coverage, source ownership and the program. Bind
every changed source, the complete requirements/design pair, and relevant
implementation-plan, README and changelog edits to exact preimages and reviewed
replacement bytes. A changed source body can require fresh acceptance even when
its identifiers remain unchanged.

The private `workflow/factory-material-proposal-v1` object contains:

- `objective_before`: the selected accepted objective digest.
- `objective_after`: the normalized prospective objective, preserving outcome,
  scope, constraints, acceptance, completion policy, UAT and program. Only source
  inputs, provenance and clarifications change through this publication step.
- `aggregate_head`: the exact clean managed aggregate predecessor.
- `files`: project-relative paths mapped to `before` (`sha256`, byte count and
  numeric mode, or null for the new manifest) and `after` (`mode: 420` and an
  artifact reference containing private `path` and raw-byte `sha256`). Files are
  regular non-executable source data; deletion is unsupported.
- `message`: one bounded commit subject.
- `review`: a private artifact reference binding the proposal without this field.

The `workflow/factory-material-review-v1` artifact contains `proposal_sha256`,
`disposition: approved`, `historical_evidence: retain`, and
`current_evidence: fresh-qualification-required`. The review records the agent's
assessment of already accepted user intent; it does not create new user authority.

Queue that exact proposal through `factory-queue-inputs`. After writers,
validators, resources and aggregate operations are quiescent, the authenticated
coordinator calls:

```text
workflow_transition.py factory-publish-inputs --run-dir <run> \
  --expected-epoch <epoch-digest> --proposal <private-proposal.json>
```

The owner validates the full prospective bundle before effects. It verifies the
managed lease and index flags, freezes an immutable intent, publishes exact source
preimages and the canonical pair through their existing primitives, journals the
commit tree, verifies its one direct child and records managed promotion. Replay
reconciles source, pair, pre-commit and post-commit interruptions. It does not replay
product work or rewrite peer execution records. A changed artifact, predecessor,
lease, index flag, unrelated dirty file or live writer fails closed.

## Continue through existing owners

`PUBLISHED_REPLAN_REQUIRED` leaves the input-change queue fenced. Continue with
the normal accepted-material-steering sequence: `coordinator-revise`, unchanged
program admission, refinement/impact settlement, epoch advance, candidate
rebinding and distinct normal replans where required, then `resume-replanned`.
Prepared and integrated peers retain their own repair and preservation rules.
Historical receipts remain historical; use fresh phase admission for current
criteria whose source basis changed. A registered slice without an execution
continues normal context/design/planning against the settled objective.

Never invoke a case-specific capture/adoption route with invented prerequisites.
Never use this publication receipt as execution, acceptance or evidence-carry
authority. The original factory queue, objective, phase and delivery owners
remain authoritative after every interruption.
