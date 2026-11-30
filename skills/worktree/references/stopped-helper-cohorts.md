# Stopped helper cohorts

A shared helper repair may affect several independently allocated tasks or
executions. `adopt-helper-cohort` changes their helper basis only after every
current allocation has an exact blocked result, an observed native termination,
released runtime resources and an unchanged candidate. It preserves task IDs,
criteria, plans, wave membership, attempts, session histories and failed evidence.
It neither resolves a failure nor authorizes a replacement worker.

The coordinator supplies a private `workflow/stopped-helper-cohort-v1` manifest
through `workflow_transition.py adopt-helper-cohort --run-dir RUN --manifest
RUN/context/cohort.json`. The manifest has `executions` and `terminations` arrays.
Each execution entry names `execution_id`, `wave_id`, `classification_id`,
`dispatch_id` and `review_path`. Each termination entry names `execution_id`,
`wave_id`, `task_id` and `termination_path`. Paths are absolute and belong to the
selected run. Every active allocation must appear exactly once; an omitted,
unknown or still-running peer rejects adoption. Inputs remain bounded to 32
executions, 64 workers and the private record size limit.

Each execution needs its own current counted localized validation repair and an
exact passing helper review. Only helper identities may change. Objective,
canonical specifications, frozen plan, acceptance policy, candidate source and
integration authority remain exact. An anchor repair does not cover an unrelated
blocked result merely because both workers consumed the same helper version.

The owner publishes an immutable cohort intent before changing projections.
An incomplete intent fences ordinary dispatch; only the exact cohort producer
can finish its interrupted publication. It stages immutable bases and assignment
successors, marks the existing task rows pending, updates their selected pointers,
and publishes the cohort marker last. Replay rejects foreign allocations or
candidate, authority and helper drift. Completed replay reads historical proof
and cannot overwrite workers that have subsequently recovered.

After adoption, ordinary blocked-result handling still applies. Diagnostic and
recovery readers may use the cohort's exact original assignment and termination
proof; successful-result and admission readers keep their strict current binding.
Each task requires its own classified blocked receipt and either exact active
counted repair authority or the reviewed peer coverage described below. Ordinary
recovery authorization and a fresh native identity remain mandatory before its
attempt can increment. Unclassified causes remain blocked. No synthetic heartbeat,
result admission, repair completion, native reservation or capacity release occurs
as part of helper adoption. Original acceptance must still execute and pass.

## Exact peer coverage after helper success

A blocked sibling may share a repaired helper operation without needing a new
repair experiment. Adoption alone does not establish that causal coverage. First
recover the original repair anchor under its existing counted dispatch. Observe
the repaired operation through the normal installed owner, then use
`repair_control.py qualify-helper-operations --run-dir RUN --execution EXECUTION
--dispatch DISPATCH --review RUN/context/helper-operations.json`. Each declared
operation has its own retained native observation and canonical postcondition:
worker start, worker heartbeat, or task acceptance intake. A successful start does
not qualify heartbeat, and acceptance intake does not assert product checks pass.
The coordinator attests the native call reference and exact owner command; the
helper independently checks its canonical postcondition. This record does not
authenticate a native transcript. Peer causal coverage remains an explicit review
of the retained failure evidence and the repaired operation.

Complete the original dispatch through the existing `complete` owner using the
qualified verification reference. Its required revalidation and all product
acceptance remain open. Then `publish-helper-peer-coverage --run-dir RUN --review
RUN/context/helper-peers.json` may publish exact, reviewed peer coverage against
that succeeded dispatch. The review binds each original blocked receipt,
independently classified validation failure, failed operation, current candidate,
termination, cohort membership and helper delta to matching qualified operations.
A shared blocker key alone is insufficient.

Peer coverage is a distinct authority record that retains each source execution
and dispatch identity. It never rewrites the anchor's control, charges another
repair, marks a peer result successful, or creates a worker session. Ordinary
recovery still verifies current ownership, unchanged candidate, exact termination
and fresh native identity, and increments only that task's attempt when claimed.
An unrelated failure requires its own diagnosis and repair. Every recovered peer
must run its original acceptance criteria; source helper success cannot satisfy
those criteria on its behalf.
