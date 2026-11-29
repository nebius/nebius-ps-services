# Continuation and unresolved issues

This is the shared continuation policy for SDLC phase skills and nested
Troubleshoot. The executable constants live in `agent_runtime.py`; the classifier
owns repair dispatches, and `workflow_continuation.py` owns queueing, deferral,
adoption and final review. Hooks request coordinator continuation; they do not
dispatch repairs or grant authority.

## Repair accounting

Allow **10 repair attempts per distinct issue within a feature**. Localized,
design, validation, environment and nested Troubleshoot repairs share this one
allowance. There is no feature-wide repair ceiling, separate design/localized
allowance, phase retry ceiling or implicit one-hour diagnostic deadline.

A counted attempt is a dispatched hypothesis, scoped remediation and verification,
not a tool call, observation, permission denial or replay. Dispatch consumes the
attempt before effects; uncertain completion does not refund it. Pure diagnostic
experiments preserve active time and evidence without spending a repair attempt.
Every retry needs new decision-changing evidence and a falsifiable hypothesis.
Rebuild the causal model after low-information experiments; do not repeat blindly.

For SDLC helper recovery, a proven introduced regression before original-oracle
replay may finish the spent attempt as `failed_verification` through the
classifier and Worktree's exact qualification owner. Keep the original oracle
unresolved, all suspended parents and invalidations, and the lifetime count.
This outcome asserts neither recurrence nor success and grants no extra context
or allowance. Fresh diagnosis, evidence and a counted same-issue attempt are
required to correct and qualify the remedy. `failed_same_blocker` still requires
verification of the original blocker; standalone Troubleshoot results are unchanged.
Stopped failure intake may observe an exact helper-only delta after that completion
without approving or executing it. Preserve the same issue, old selected basis and
all parent obligations; normal reviewed adoption still precedes worker recovery.

Issue identity uses stable component, operation, error class and causal boundary.

When a proven validation cause recurs while its original repair is suspended,
the classifier's typed recurrence owner may interpose a temporary child under
that ancestor's exact canonical key. The actual observed operation stays fresh;
positive same-cause and immediate-parent independence evidence are both required.
All old pending attempts and invalidations remain. A new diagnosis and dispatch
consume the next lifetime ordinal; normal LIFO completion returns to the
immediate parent. A separate resource bound retains at most 16 suspended
contexts, with each newly written private repair record bounded to 4 MiB using
the exact serialized encoding. Capacity is checked before publishing a new
frame or event; reaching it grants no retry or false completion. Explicit time
ceilings and the ten-attempt issue allowance remain unchanged. Generic event capture cannot alias
or reactivate a suspended issue. Diagnostic intake of reviewed helper drift grants
no worker effect or selected-basis change.

A proven defect in test source authored inside a current worker's claims can
use the classifier's typed candidate-test intake and ordinary fresh-worker
recovery. Require exact stopped receipt/candidate/termination, current helpers,
and owner-verified changed or new test source outside frozen acceptance,
declared inputs, specifications, configuration and shared fixtures. The test
cause receives its own counted issue; pending product repairs stay suspended.
Baseline test revision remains separate. No test correction changes acceptance
criteria or authorizes additional production changes.

If the installed repair owner itself cannot admit a required repair, follow
GCM's source-first missing-owner procedure at a quiescent checkpoint. Preserve
the old denial, records, counts and candidate. Record source/install chronology
honestly; do not backdate a dispatch. After focused source verification and
reviewed scoped installation, the first repaired owner transition captures the
gap through exact reviewed stopped-helper intake, then classifies and charges it
before any native claim or product retry. Normal helper adoption and a real
preflight-only fresh worker can qualify that repair while retaining known test
and product blockers. Completion proves only the workflow boundary; a distinct
test repair still requires fresh current receipt, diagnosis and dispatch.

Changing wording, phases, sessions, workers or slice IDs cannot renew the budget.
Immutable dispatch receipts recover prior spend across recurrence and slices of
the same feature. A repair shared by a slice conservatively charges each mapped
feature once. Independent issues have independent allowances. A successful tenth
attempt proceeds to normal verification; a failed tenth attempt enters the queue.

## One disposition policy

| Condition | Coordinator action |
| --- | --- |
| Proven repair, fewer than ten attempts | Dispatch through the classifier, verify, continue |
| Ambiguous cause or repeated low-information evidence | Reassess automatically; collect bounded evidence |
| Ten unsuccessful repairs | Record the issue in Unresolved-queue and defer affected execution |
| Decisive evidence unavailable or diagnosis remains unresolved | Queue the evidenced gap without inventing ten repairs |
| Routine design review or implementation choice within accepted scope | Research and decide; preserve the accepted contract |
| Input correction allowance exhausted | Classify normally under the same issue budget |
| Source advances during aggregation | Reconcile and revalidate; this is not a new product repair |
| Temporary capacity or service availability | Wait with bounded backoff and reconcile uncertain effects |
| Retained candidates fill resource capacity | Preserve them and report an incomplete resource-limited review |
| Missing authority, unsafe effects, invalid ownership/evidence | Stop the affected operation; continue independent authorized work |
| Explicit user pause/stop or host memory floor | Honor the independent control and preserve progress |

Operation timeouts, worker leases, diagnostic helper deadlines, host memory,
concurrency and storage limits remain resource controls. They neither replenish
attempts nor impose a second repair budget. Optional UAT remains nonblocking
unless explicitly accepted as required. Existing manual publication/integration
authority is not expanded by this policy.

## Durable queue and scheduling

The private run owns `unresolved-queue/issues/`, immutable control evidence,
`unresolved-queue/unresolved-features.md`, deferred execution receipts and final
reviews. These files are operational state, never repository documentation.
Queueing does not mean the feature passed or was delivered.

Before deferral, the coordinator proves workers, evaluators and runtime resources
quiescent. Retain the exact integration checkout and branch. Fingerprint authored
Git state, including staged and untracked changes; reject hidden tracked changes.
Ignored files remain physically retained but are not claimed as fingerprinted
candidate evidence. No failed code is promoted or merged into independent work.

Only the active integration slot is reusable. Deferred trees remain charged to
local retained-worktree and shared capacity inventories; no cleanup or absence is
invented. If retention fills capacity, do not wait forever for those deliberately
frozen resources: enter an incomplete review checkpoint. Cleanup or renewed repair
needs its owning transition and any necessary authority.

Schedule the earliest eligible independent slice from the accepted program.
Skip deferred slices and their actual transitive slice/phase dependents. Require
ordinary dependency deliveries and phase-exit proofs. Preserve every required
obligation; a skip is not a passing completion receipt.

Coordinator-only APIs in `workflow_intake.py`:

```text
adopt-continuation-policy --run-dir <private-run>
continuation-status --run-dir <private-run>
defer-execution --run-dir <private-run> --execution <FEAT-or-SLICE>
review-unresolved --run-dir <private-run> --candidate <private-review.json>
```

These are internal transitions, not new public skill commands. On exhaustion or
unresolved diagnosis, call status, settle owned writers, defer the returned
execution, then call status again. `CONTINUE` identifies eligible work;
`PHASE_EXIT_REQUIRED` identifies its remaining phase proof. Without an admitted
program, `FEATURE_SELECTION_REQUIRED` returns selection to the existing feature
coordinator for an evidence-backed independence review; it does not invent a
dependency graph. If no independent work
remains, review each issue with evidence analysis and a bounded reimplementation
plan. The final outcome remains incomplete while required issues remain.
Final review never grants another ten attempts or silently renews implementation.

For an incomplete final disposition, deliver the
[blocked operator handoff](../../troubleshoot/references/report-delivery.md#blocked-handoff)
for each unresolved issue. State whether the coordinator and implementation
workers are stopped, the observation time, completed work and why no independent
work is eligible. Include failed steps/safe errors, evidence and review targets,
actual repair attempts versus the ceiling, diagnostic effort separately, and any
needed operator request with a resume condition. If no human action can recover
the missing evidence, say so and name the supported next route or its exact gap.
Do not call a missing-evidence
stop budget exhaustion or present a proposed recovery-policy change as available.
Use existing review fields and retained evidence; this is a reporting contract,
not new queue state, execution permission or a requirement to consume ten attempts.

An authorized investigation of a retained issue uses Worktree's explicit
[deferred recovery owner](../../worktree/references/unresolved-recovery.md).
Resume diagnosis with a bound current context, evidence and helper review while
product execution stays frozen. Only a proven causal classification and ordinary
counted dispatch admit recovery. Keep the original deferral and every new episode;
repeat deferral and session handoff never reset lifetime spend. Resolve the issue
only after causal completion and original verification, separately from delivery.

## Existing runs and fresh sessions

Policy adoption requires the current bound coordinator, no fence or active repair,
and quiescent writers/resources. Archive the exact old control, preserve every
dispatch and factual count, derive issue spend, then replace the retired ceilings.
Never edit run JSON manually, reset a checkpoint, invent a worker lifecycle or
use a new session to bypass an exhausted issue. Initial prepared TDD drafts have
an explicit `prepared` lifecycle; lint repair does not pretend a worker exists.

Fresh-session handoff freezes queue records, deferred candidates and repair
history together with the existing checkpoint. The successor claims the same
objective and remaining allowances. Handoff itself does not require a new commit;
normal tested product sealing and delivery retain their existing commit owners.

## Research basis

Ten is an operator-selected ceiling, not a universal optimum. The design follows
bounded retries with one accounting owner, durable incremental progress and
independent completion evidence:

- [AWS: timeouts, retries and backoff with jitter](https://builder.aws.com/content/3EumjoZascWd1oZiEgL8ORlv3qE/timeouts-retries-and-backoff-with-jitter)
- [Anthropic: effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents)
- [OpenAI: long-running work](https://learn.chatgpt.com/docs/long-running-work)

Unattended continuation does not remove permissions or host/service limits.
Installation parity, hook activation and resumed execution are separate proofs.
