# Native dispatch heartbeat

Read this for explicit Implement start/continue on Codex, a delivered dispatch
reminder, or stopping/checkpointing active work. The heartbeat prompts the sole
lead to review the accepted plan; it never launches workers, changes authority
or substitutes for actual ownership and resource checks.

## Activation and host boundary

The default interval is ten minutes. Honor an explicit natural-language request
for an integer interval from 1–60 minutes; reject an invalid selection without
silently rounding or clamping it. No public command or flag is added.

Explicit Implement start/continue and standing root-user approval cover the
lead's review of the exact required Implement heartbeat definitions and their
trust/enable actions through supported native controls. Reuse that approval:
perform covered actions without asking for confirmation again or routinely
asking the operator to inspect hook status. This authority covers the required
Implement heartbeat only, not unrelated hooks or broader permissions.

Use the existing scoped installer for the Implement hook bundle, satisfy the
host's reload requirements, and review/trust the exact definitions through
native `/hooks` or another supported native control available to the agent.
Preserve exact-hash review. Never bypass trust, spoof a review or receipt,
manually edit trust/runtime files, or circumvent an inaccessible or denying
native control. Do not assume hot reload or infer activation from installation,
enablement, approval or an active state record; require observed native delivery.

If the required native control is unavailable to the agent, report the factual
capability boundary and continue ordinary coordination-point dispatch reviews.
Do not turn that limitation into repeated operator handoffs or confirmation
requests for actions already covered by approval. Keep installation, trust,
loading and delivery evidence separate. Shared skill guidance remains usable on
Claude, but its heartbeat is unregistered and unsupported: the selected immediate
interruption boundary has not been established there.

One native asynchronous PostToolUse waiter holds the session's timer lock. After
it exits, supported context is delivered at a safe model/tool boundary during
active work. Long operations can delay delivery; an idle conversation is not
woken. The next PostToolUse event can claim the next wait. One waiter consumes
one native async-hook slot, separate from delegated-worker capacity. Do not
promise a hard ten-minute dispatch deadline or unattended continuation.

## Private lead procedure

Resolve the selected native home, current primary-session identity and original
workspace through the existing GCM resolver. Never use a worker's identity or
relocate state to a candidate worktree. Use the exact installed
`implement/assets/hooks/implement_dispatch_heartbeat.py` inside the authenticated
native plugin directly with Python; do not wrap it in
another shell/script or write its state files manually. These are private helper
actions, not public Implement actions:

```text
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> status
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> start --expected-epoch <observed-epoch> --expected-generation <observed-generation> [--interval-minutes <integer>]
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> review-ack --generation <generation> --token <pending-token> --outcome <dispatched|none>
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> stop --generation <generation>
```

Substitute observed values and the actual installed path; omit bracketed optional
arguments when using the default. No-argument stdin mode belongs only to native
hook events: never invoke or simulate it through a tool. Native and helper gates
reject delegated, foreign-session, alternate-path and origin-mismatched callers.

1. **Start:** after explicit start/continue and ownership reconciliation, read
   `status`. Start with that exact epoch and generation; use literal `absent`
   only for observed absence. A new generation gets a fresh monotonic deadline.
   Reconcile an ambiguous reply with status before retrying; stale comparison
   must not reset an existing interval or resurrect interrupted work.
2. **Review:** when context arrives, reread status. Require active state and the
   current epoch, generation and pending token; discard stale context. Review
   live agents/jobs, accepted prerequisites, conflicting assignments and GCM
   resource admission. Reuse the accepted plan and existing checkpoint; copy no
   backlog into heartbeat state. Dispatch useful ready work within the current
   slice and the eight executing-delegate soft ceiling or stricter limits.
3. **Acknowledge:** only after that review and its dispatch decision, acknowledge
   the exact generation/token with `dispatched` or `none`. For `none`, identify
   why no ready task fits in the existing checkpoint or current task context.
   A token or acknowledgment proves no acceptance, resource reservation or actual
   worker launch. Reconcile an uncertain launch before considering another send.
4. **Stop:** before pause, cancel, checkpoint or completion, read current status
   and stop its observed active generation; already inactive/absent state needs
   no start or fabricated selector. Recheck the result; unavailable or uncertain
   invalidation is not verified cleanup. Do not wait behind the interval, kill
   unrelated processes or restart work to clear the state.

Keep one pending review. Missed periods coalesce; an unacknowledged token may be
notified again at most once per interval. Never acknowledge solely to silence a
reminder, dispatch twice for duplicate context or claim exactly-once delivery
across a crash. Acknowledgment does not accelerate the next notification.
Status counters record attempted notifications and acknowledgments; they are
not independent evidence of native delivery or an actual lead review.

## Lifecycle and custody

Pause/cancel/checkpoint/completion invalidate active state. Native Codex Interrupt,
Stop, SessionEnd and SessionStart startup/resume also replace the independent
revocation epoch without waiting for the ordinary state lock. They never save a
checkpoint, reject a user stop, decide shared Stop outcomes or reopen a turn.
Compaction leaves the existing generation and timer owner unchanged. Explicit
start/continue is required after startup/resume; stale files grant no activity.

State, epoch and stable state/timer locks are protected siblings of the existing
native session checkpoint. They contain bounded identities, timing and review
metadata, not prompts, plan text, credentials or authorization receipts. Do not
unlink live locks or infer timer death from elapsed time. A crashed waiter can
be reclaimed only after OS-lock release on a later native event. Clock changes,
suspend/resume and stalls produce at most one overdue review. Filesystem failure
or native timeout leaves invalidation unconfirmed; queued context still requires
the fresh status check above.

## Reporting and evidence

Keep the existing seven-field reports and fresh laptop/workstation timestamp at
about 30 minutes of active work and meaningful milestones. A heartbeat review
does not by itself require a full report. The report counts actual implementers,
including the implementing lead; dispatch capacity counts all executing delegates,
including reviewers and job supervisors, and excludes the lead.

Distinguish source checks, installed parity, native trust/loading, timer expiry,
context delivery, actual lead review and dispatch/no-dispatch. Native qualification
requires a declared harmless isolated backlog, at least 3,600 elapsed seconds and
six real default-interval expirations with correlated delivery and review evidence,
plus interruption and exact owner cleanup. Accelerated or manually invoked hook
tests do not establish that result. Preserve failed trials and name the hosts
actually exercised; no Claude native qualification follows from shared docs.

Official [Codex hooks](https://learn.chatgpt.com/docs/hooks#run-hooks-in-the-background)
define asynchronous delivery and native lifecycle limits. Its
[trust controls](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)
remain required. [Claude hooks](https://code.claude.com/docs/en/hooks#stop)
document the interruption difference behind the current exclusion.
