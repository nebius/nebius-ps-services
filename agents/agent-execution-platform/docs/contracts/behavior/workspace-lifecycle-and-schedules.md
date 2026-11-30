# Workspace lifecycle, Run controls and schedules

Active design revision 2026-11-25, based on Edition 1.41. Design-only; all runtime qualification is not-run.

## Ownership and immutable inputs

`cloud_workspace_id` identifies the persistent user workspace;
`workspace_id` in runtime/storage records identifies execution-local storage.
`AgentStartRequest` uses `cloud_workspace_id`; no legacy alias is accepted.
A `WorkspaceManifest` is the complete successor file set. Logical paths are NFC
relative POSIX paths; reject absolute/drive/device names, dot segments, control
characters, duplicate separators, symlinks and case-fold collisions. Every
entry binds file/artifact identity, digest, bytes, classification and lineage.
The sum and per-file records must match verified immutable object content.

Trusted upload staging verifies finite file count/bytes and archive expansion
limits outside database transactions. Commit head CAS, revision, artifact
references and outbox together. A lost CAS leaves an unreachable staging object
for bounded reference-aware garbage collection. File removal changes only the
new manifest; historical revision access still requires current source rights.

Workspace sharing uses explicit project permission plus workspace-owner policy.
The recipient must be an enabled tenant user with project access. Viewer/editor/
owner membership grants no source or credential rights. Retain one owner;
revocation fences reads/exports/new dispatch immediately. Lifecycle states are
active, suspended, archived, deleting and deleted. Suspension/archive block new
starts and mutations. Delete is a tombstone and lineage purge process subject
to retention/legal holds, effect reconciliation and writer quiescence.

## Checkpoint, restore and adoption

`EnvironmentManifest` freezes release/runtime/storage/network/tool profiles,
inputs and finite resource/budget limits. A `WorkspaceCheckpoint` captures
workspace/spec/environment/release references, Run/task/epoch, command cursor,
graph revision and budget/effect ledgers only after independent quiescence.
It contains neither process memory nor credentials. Restoration creates a new
workspace revision; it does not restart a process or grant execution authority.
Unsupported release/environment, revoked lineage or uncertain predecessor fails
closed, preserving the checkpoint for investigation.

Run pause/resume reuse the ordered command and receipt owner. Pause acceptance
fences new dispatch; only reconciliation, checkpoint and proven whole-writer
quiescence permit `paused_by_user`. Unknown effects remain reconciliation-required.
Resume uses current original-user authority, expected objective/cancel/control
revision, finite WorkAuthorizationState and unchanged remaining budgets and
deadlines before one new epoch. `resume-authorization` remains the separate
identity-block transition; ordinary resume cannot refresh authorization.

Adopting a new workspace/specification binding is an explicitly reviewed ordered
steer command requiring `project.runs.steer` and workspace/admission rights.
Fence old dispatch, reconcile effects, quiesce predecessor, then advance exactly
one objective/epoch. Old snapshots remain immutable. Export separately requires
current content rights and destination disclosure approval; no public reusable
download link or secret/runtime-file export is allowed.

## Automation admission

`AutomationSettings` contains a complete immutable Run template: objective,
agent revision, workspace/spec/environment and resolved root/reviewer/verifier
model bindings with digests. Draft creation cannot set server identity, active
state or activation generation. Activation freezes defaults; later project or
agent default changes do not alter an active revision.

Temporal schedules supply clock candidates. The application database owns
activation generation, finite work authority, occurrence identity and Run
admission. One unique tenant/project/automation/nominal-slot key spans revisions;
duplicate events or retries cannot purchase another Run. Admission atomically
commits occurrence, existing Run intent/reservation and outbox. Remote schedule
updates use idempotent reconciliation, never a distributed transaction.

Calendar triggers use frozen IANA timezone and tzdata: skip spring gaps and use
the first fall fold. Intervals use an immutable UTC anchor. Supported overlap
policies are skip and buffer_one; missed policies are skip and latest_only within
a finite catch-up window. Manual trigger/backfill names one exact slot and uses
the same deduplication, authority and budgets. Pause/archive only fences future
occurrences; active Runs have separate controls. Revocation/expiry never renews
login identity, approval, credentials, cost or deadline.

### Schedule window and calendar grammar

`starts_at` and `ends_at` are required UTC instants with
`starts_at < ends_at <= expires_at <= WorkAuthorization.expires_at`.
A canonical nominal slot must lie in `[starts_at, ends_at)`; `once.at` must also
lie inside that window. Actual admission must precede `ends_at` and expiry.
At post-lock admission require `0 <= db_now - canonical_nominal_slot <=
catchup_seconds`. Future candidates wait or reject without a Run/effect, so
actual admission cannot precede `starts_at`. All trigger paths, including
manual/backfill, enforce this bound. There is no arbitrary-time or duplicate-slot rerun API.

The application accepts exactly five single-space-separated numeric fields:
minute (0–59), hour (0–23), day of month (1–31), month (1–12), day of week (0–6,
Sunday=0). Each field accepts `*`, comma-separated values, ascending inclusive
ranges and `/positive-step` on a wildcard or range. A step on a single number is
rejected. Steps start at the wildcard's minimum or range's first value and may
not exceed that field's cardinality. No leading zeroes, names, macros, seconds,
year, wraparound range or provider-specific extensions are accepted. Day-of-month
and day-of-week conditions both must match; seconds are always zero.

Normalization expands fields to sorted unique numeric sets (all values become
`*`); the persisted expression uses those sets and single ASCII spaces. Resolve
against the exact available IANA timezone/tzdata and preview upcoming canonical
UTC instants before activation. Reject a schedule with no eligible instant in
its finite window. For example `0 9 * * 1-5` normalizes to
`0 9 * * 1,2,3,4,5`. Translate the sets to explicit Temporal calendar fields;
never let a provider's cron parser, timezone default or broader manual-backfill
behavior define application semantics. [Temporal Schedule](https://docs.temporal.io/schedule)
documents its broader representations and policies; these narrower rules are
AEP's selected contract, not a claim about provider defaults.

### Finite accounting and state

`budget_period_seconds` is a finite UTC duration (60–31,536,000 seconds) and
`budget_period_anchor_at` is its UTC origin. Windows are half-open intervals
`[anchor + n * period, anchor + (n + 1) * period)` for integer `n`; the database's
reservation time chooses the window, never the backfilled slot's time. Anchor
and length cannot change after first activation. Counters use automation identity
and window, excluding revision and activation generation.

Before Run admission, reserve its bounded maximum cost under both the existing
root envelope and `max_period_cost_microunits`. Model/effect charges consume the
same reservation, without double charging. Every unresolved reservation from
an older window also reduces current availability, once, until settlement or
proven non-submission. Late settlement remains attributed to its original window;
period rollover cannot release unknown spend. Enclosing WorkAuthorization,
Run, project and provider limits remain independently binding.

`max_period_actions` counts uniquely admitted external active-read or mutation
effects, including automated notifications. The existing Effects owner checks
current authority and the automation window atomically with its action/quota
reservation. Retries reuse the same semantic action identity; unknown submission
retains the hold across windows. Release only on proven non-submission. Email
message/byte quotas additionally constrain that same reservation. Zero cost or
action caps forbid that resource use; they are not unlimited values.

`max_occurrences` counts admitted Runs across all revisions/generations, including
failed/canceled Runs. Buffered candidates do not count until admitted. Editing,
pausing or replacing a grant cannot reset consumed or held amounts. Lowering a
cap below consumed/held totals blocks new work until eligible; a higher cap still
requires current matching authority and cannot expand an existing Run's budget.

The six automation states are draft, active, paused, authorization-needed, expired
and archived. Archive remains terminal. For an activated revision, reaching
`ends_at` or `expires_at` projects expired; otherwise explicit pause remains paused,
and loss/exhaustion of current authority projects authorization-needed. An
unactivated revision remains draft until explicit activation or archive. No clock
event clears a block. Explicit activation can clear a non-expired authorization
block only after current authority/remaining limits pass; expired work requires
a new reviewed revision, preserving all cumulative counters. Pause/archive and
expiry fence future occurrences; already admitted Runs retain their own finite
control/authority and reconciliation rules.

Completion/failure/attention notification is a separate typed email effect
under finite standing authority, not a side effect of writing Run status.
Notification failure does not change Run outcome. User interfaces show draft,
active, paused, skipped, failed and unknown states distinctly, with current
reason codes and receipt links. No optimistic success from an accepted command.

## Contract and qualification mapping

The [domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), [protocols](../protocols.json), [data ownership](../data-model.json) and [permissions](../human-access.json) define the machine-readable boundary.

### Workspace lifecycle and immutable state

First implementation owner: `W-04`; authoritative component: `api`.

- **WSL-01 — Manifest path confinement:** Reject absolute, dot-segment, drive/device, NUL/control, slash-duplicate, symlink, Unicode-normalization and case-fold collision paths, archive traversal and decompression bombs; valid relative NFC files retain digest/size and lineage.
- **WSL-02 — Concurrent head commit:** Two complete manifests race on one expected head: exactly one commits; loser conflicts, prior head/revisions unchanged. Object staging crash/orphan GC never deletes a referenced object; no remote I/O under database transaction.
- **WSL-03 — Membership revocation:** Cross-tenant/disabled/ungranted project users cannot be added; last owner cannot be removed. Revoke between listing and export/read/task admission denies content and cancels undispatched work without inventing source grants.
- **WSL-04 — Suspend archive delete:** Active workspace lifecycle rejects or uses authorized cancel-and-drain. Archive/suspend fences new mutations and starts. Unknown effects/writers block purge; retention/legal holds and lineage deletion remain authoritative.
- **WSL-05 — Checkpoint and restore:** Checkpoint captures exact immutable workspace/spec/environment/release, cursor/epoch/graph/effect/budget refs after independent quiescence. Restore creates a new revision without process memory, credentials, reset budgets or automatic execution; stale/unsupported/unauthorized checkpoint rejects.
- **WSL-06 — Steered adoption:** Race adoption with cancel, revision update, grant revocation and late predecessor writes: one ordered objective transition, old dispatch fenced, effects reconciled, quiescence proved; immutable old snapshot and remaining budgets preserved. Two Runs share the same workspace revision/objective/epoch: explicit run_id and execution-binding digest checkpoint only the selected Run graph; missing/foreign/stale selector rejects before any fence.
- **WSL-07 — Export disclosure:** Exact revision export validates all current file/source rights and approved destination, bounded size, no secret/runtime files; no anonymous reusable URL, and revoked access denies later download even after generation.
- **WSL-08 — Run pause and resume:** A 202 pause receipt is not paused. Fence, reconcile, drain, checkpoint and prove no writer before paused_by_user. Resume conflicts on stale control revision; new epoch requires current original-user authority and remaining deadline/budget. Authorization-blocked and terminal work cannot use ordinary resume.

### Scheduled work

First implementation owner: `W-05`; authoritative component: `workers`.

- **AUTO-01 — DST and calendar boundaries:** Freeze tzdata version. Spring gap skips; repeated local time admits first fold only; actual UTC slot recorded. Leap/day/timezone change creates new revision and never reinterprets recorded slots. Validate the selected five-field numeric calendar grammar and canonical normalization; reject unsupported tokens, wrong bounds/descending ranges/zero steps, unknown timezone or unavailable tzdata. Test [starts_at, ends_at) edges, once.at and ends_at <= expires_at <= work authorization expiry. Future clock/manual candidates cannot start early: require nonnegative slot age at post-lock database time as well as the finite catch-up bound.
- **AUTO-02 — Duplicate and overlapping ticks:** Repeated Temporal events, worker restart and activation revision race admit at most one Run per automation canonical nominal slot; overlap skip or buffer_one bounds queue to one, same ledger and no duplicate budgets. Exercise admit_automation_occurrence with duplicate clock events, stale trigger/revision/generation, wrong worker role, paused automation and expired original authority. API alone commits the canonical slot, Run, reservation and outbox.
- **AUTO-03 — Missed interval and backfill:** After outage, skip or latest_only within finite catchup window admits at most one missed slot. Manual/backfill requires one exact slot, current work authority and same uniqueness/budget rules; no unbounded catch-up. Trigger/backfill still requires an eligible exact slot within the application catch-up bound; neither a second fold nor an already admitted slot can be forced. Charge the current accounting window, never the historical nominal slot window.
- **AUTO-04 — Pause and revocation races:** Pause/archive CAS fences future admissions and leaves active Runs explicit. Revoke identity, agent/model/source grant or WorkAuthorizationState between tick and admission: no Run/effect starts; existing work uses normal cancellation/reconciliation. Exercise authorization-needed and expired projections, paused/archive precedence and explicit reactivation; a tick never clears a block or revives an expired revision.
- **AUTO-05 — Finite automation authority:** Activation binds exact agent/workspace/spec revision, allowed scope, occurrence/cost/deadline caps and expiry. Expiry/revision drift stops future work. Schedules never renew login identity, external credentials, approval or budgets. Freeze UTC period anchor/length after first activation. Race concurrent Run/effect reservations and period rollover; consumed totals span revisions, all unresolved older-window reservations reduce current availability, zero action/cost caps deny that work, and retries reuse the same reservation. Max occurrences counts admitted failed/canceled Runs and cannot reset through edit, pause or grant replacement.
- **AUTO-06 — Notification separation:** Completion/failure/attention notifications are separate typed email effects with finite standing authority and bounded template/recipient/classification. Notification failure does not rewrite Run success; delivery unknown is not retried blindly. Exercise explicit subordinate grant consent/revoke and exact automation binding; API preparation of an immutable notification intent cannot create effects-owner state or reserve quotas. Existing effects ensure reserves once after current-authority recheck; same committed RunEvent sequence cannot produce duplicate effects.

All cases are specified in [acceptance](../acceptance.json), assigned exactly once in [implementation](../implementation.json), and remain **not-run**. Current primary-source evidence and alternatives are in the [research register](../research/design-closure-2026-11-25.md).

## Admission wiring

Checkpoint requests name the exact Run and current execution-binding digest. The server resolves its root task and fences the entire descendant graph; sharing a workspace never selects or pauses another Run. Workers submit bounded clock candidates through `admit_automation_occurrence`; C-13 alone resolves original authority and commits occurrence/Run/reservation/outbox atomically.
