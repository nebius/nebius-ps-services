# Manual checkpoint and cross-session continuation

Use this procedure for `--checkpoint`, `continue`/`--continue`, or preparing to
exit an active Implement task. Request the checkpoint while the agent is still
available, wait for its result, then exit/upgrade. The skill cannot intercept
abrupt termination, exit the CLI for the user, or guarantee storage survives
host loss. Native heartbeat lifecycle hooks only invalidate timer state; they do
not save a checkpoint, exit the CLI or decide shared Stop outcomes. No daemon or
execution engine is added.

## Required reads and ownership

Read the accepted objective, existing private task state, worktree assignments,
pending results and exact owned-job inventory. Follow the selected host's
`global-context-management/references/agent-hosts.md`; never manufacture native
identity. Record the originating host and last native session/thread ID when
available, otherwise `unknown`. That ID is an audit/navigation hint, not a
requirement to reopen the old chat or permission to reuse its worker handles.

The existing rolling task state remains the active-session summary. An explicit
checkpoint additionally authorizes one private handoff per task under
`<agent-home>/implement-checkpoints/`. This Implement-owned export does not change
GCM hook behavior or permit writing another session's current.md. Preserve the
frozen selected-project boundary: its changes stay in owned worktrees, authorized
outside-project changes stay in the human checkout, and handoff content stays
outside Git. Checkpointing preserves these write destinations. A verified paused milestone can
move through the [owner relocation procedure](milestone-delivery.md#relocate-a-paused-milestone).
For a verified manual pause and a resumed milestone whose recorded feature
is missing from the original checkout, use [recorded-branch recovery](milestone-delivery.md#restore-the-recorded-branch).

## Checkpoint sequence

1. Stop dispatch and new implementation work. Tell assigned workers to reach a
   safe boundary and return exact results and ownership. Reconcile agents and
   jobs, including descendants, browsers, containers, monitors and remote work.
   Settle only attempts with verified quiescence through the
   [queue](ready-queue.md). For an explicit cross-session release while active,
   seal the fully quiescent queue before disarming; an ordinary same-session
   checkpoint does not seal irreversibly. Then stop the observed
   [heartbeat](dispatch-heartbeat.md) generation and verify the outcome. Native
   interruption remains immediate: never delay a user stop or rearm solely to
   finish bookkeeping. Preserve an unsealed or uncertain queue. For a later
   requested handoff, the same primary can finalize that existing inactive queue
   using recovery-only reconciliation, late-handle binding, settlement and
   sealing. After a manual relocation, the original owner uses the inactive
   heartbeat status field `recovery_generation` in the new checkout. If the
   field is missing, follow the [stopped queue recovery procedure](milestone-delivery.md#recover-a-relocated-queue-for-takeover).
   Require the observed stored generation and current revocation epoch;
   collect a fresh complete roster strictly after the recovery boundary before
   settling or sealing. An initial reconciliation may establish that boundary
   and need a second observation. This grants no new work or heartbeat restart.
   Use normal owner cleanup; never kill by name,
   affect unrelated processes or repeat uncertain effects merely to simplify exit.
2. Classify quiescence as `verified`, `running` or `unknown`, with observation
   time and evidence in the handoff. A written file or idle agent handle is not
   proof that its external jobs stopped. Report **safe to exit** only for verified
   quiescence and a successfully reread durable handoff. Otherwise save the
   honest checkpoint and identify the unresolved ownership; do not claim safety.
3. Reconcile accepted versus pending worker contributions. Preserve uncommitted
   files, indexes, branches, isolated worktrees, failed evidence and budgets.
   Checkpointing never stages, commits, integrates, delivers, deletes worktrees,
   upgrades software or resumes the original implementation.
4. Prepare a concise sanitized Markdown handoff with the fields below.
   [Scope each limit](#scope-of-handoff-restrictions) before saving. Preserve
   any active remediation-budget marker exactly. Retain necessary reviewed
   nonsecret source manifests, pending deltas and evidence summaries durably;
   do not copy credentials, environments, raw logs or whole temporary trees.
   If original temporary proof cannot be retained safely, record its identity
   and limitation and require the affected revalidation. A summary is not a
   substitute for original acceptance evidence.
5. Atomically save the handoff with the helper, then reread it and verify exact
   bytes, identity, permissions and discovery from the intended next-session
   project. Repeated identical saves are no-ops. A changed predecessor digest
   requires reconciliation, never overwriting another writer.
6. Report concise progress, zero or unresolved owned workers/jobs,
   handoff path and the exact resume instruction. Stop; wait for a subsequent
   continue request rather than filling newly freed implementation slots.

## Handoff contents

For a milestone with reviewed drafts, pass the bound `--drafts-sha256`
when saving. Keep the [protected archive](milestone-delivery.md#review-unfinished-contributions)
beside the checkpoint and reference it by digest. The lead verifies every
variant independently, including before a new receiver claims the release.

- Accepted objective/scope, constraints and authority; completed versus pending
  design obligations, execution units and acceptance boundaries. Retain
  the immutable objective binding, exact catalog and pair digests, current
  criterion pins, outstanding decisions and referenced candidate checks.
  On takeover or compaction, compare the current sources, carry forward
  unaffected evidence and reassess changed criteria and their consumers.
- Frozen selected project, its explicit-target or invocation-cwd basis, canonical
  repository-relative scope and human outer checkout. Include any explicit wider
  isolation instruction; later cwd changes are not a new selection.
- Human checkout's full branch ref and full HEAD commit, current outside-project
  edits, lead/worker worktrees, HEADs,
  source/index identities and explicit ownership. Record outside-project deltas
  recovered from older worktrees and their actual task inputs, delivered paths
  and pending conflicts; exclude delivered paths from later slice commits and
  final delivery. A hash is not a backup of dirty files.
- Persistent owned baseline and current slice predecessor; candidate and worker
  registrations; commit-owner task/slice paths; frozen validation tree; accepted
  commit; baseline promotion identity and pending cleanup receipts. Distinguish
  validated, committed, promoted, cleanup-pending and closed. Preserve finite
  remaining local-commit allowances and original delivery/cleanup authority.
- Unintegrated candidates and their assignment bases/deltas; completed checks,
  failed checks, missing/transient evidence and exact retained paths.
- For outstanding behaviors, summarize criterion, risk, test identity, red
  evidence or exception, green retest, regression and coverage results, input
  identity, gaps and next check. Reference existing proof without copying logs.
- Dependency-ready next actions, held tasks and concrete blockers; preserve
  attempt/time budgets and prior uncertain effects. Record the queue's source
  session, objective, revision, exact digest and sealed/unsealed state, including
  pending attempts and any unavailable observation. Keep references, not a copied
  plan or alternate queue snapshot in Markdown.
- Quiescence evidence and cleanup disposition; stale agent/job IDs are context,
  not live ownership proof in a new session.
- Source/install version or digest for changed skills, applicable instructions,
  originating host/session ID and explicit `do not resume until requested` state.

## Scope of handoff restrictions

The handoff records decisions and evidence. It creates no new authority or
future prohibitions. Separate these items in the summary:

- **Stop instructions** apply during checkpoint only. Stop new launches and
  leave the source stopped after release. A verified owner may continue the
  accepted work on an explicit resume request. Do not copy the source's
  temporary mode or the lack of an action during shutdown into future limits.
- **Continuing limits** name the source, affected action and end condition.
  Preserve explicit user limits, applicable policy, actual permissions,
  remaining budgets and protections for uncertain effects. Record which
  operations were already approved and which approvals were single-use.
- **Missing evidence** identifies the claim it affects, the next check and
  the relevant inputs. A missing test environment, an untried method or a
  previous agent's precaution cannot create a ban. Keep a frozen trial's
  inputs and results intact. Describe how to start a fresh isolated trial
  within existing scope if the old environment cannot be reused.

On either continuation path, including earlier handoffs with unscoped limits,
compare each restriction with the original user instructions, later decisions,
current policy and actual task records. Use the verified task history available
in that mode. Respect the same-session discovery boundary. Retire expired or
agent-invented restrictions in the current summary. Never edit a sealed
predecessor. If a material ambiguity remains, hold only the affected action
and continue independent work.

For example, “no installs during shutdown” expires for the resumed owner.
Routine dependency downloads for authorized implementation, builds and tests
may proceed without asking again. Use the project's configured package sources,
respect locked versions and verify available hashes or signatures. Record an
offline trial as evidence of the conditions used for that trial. Do not infer
a continuing network restriction from a cache hit, an earlier offline command,
a temporary environment limit or a prior agent's choice. Apply later user
directions to the current summary and future handoffs.

If execution must be offline, obtain inputs separately when permitted and
run the isolated test with networking disabled. If an explicit restriction
also covers acquisition, use available verified inputs and report precisely
what is missing. Preserve prohibitions on host changes, credential use or
publication within their actual scope.

## Storage and discovery

`scripts/checkpoint.py` is a small POSIX/Python 3.11+ storage helper, not a public
skill action or scheduler. It only reads Git identity and saves/lists private
Markdown. It does not validate quiescence, judge acceptance or launch work.
The bucket binds the resolved Git common directory and project-relative scope,
so baseline and isolated worktrees of the same project discover the same task.
A different clone or moved repository is not silently treated as equivalent.

Internal helper usage (use the actual selected host home, not these placeholders):

```text
python3 -B scripts/checkpoint.py list --agent-home <home> --project-root <project>
python3 -B scripts/checkpoint.py save --agent-home <home> --project-root <project> --task-id <stable-task-id> --summary <sanitized-markdown> --expected-sha256 <absent-or-prior-digest> --quiescence <verified|running|unknown> --host <codex|claude> [--session-id <observed-native-id>]
```

For a [milestone release](milestone-delivery.md) only, add
`--milestone-sha256 <delivery-digest>` on save. Require verified quiescence,
the observed source session and the same project. Preserve that exact file
until authenticated acquisition. A digest in Markdown or an ordinary handoff
cannot release ownership.

Use one stable task ID across checkpoints; this is private metadata, not a user
required run ID. Read existing metadata before replacing it. The helper uses
private permissions, bounded reads, a nonblocking local file lock and atomic
replacement; it keeps no task queue, database, native-session registration or
background process. The explicit handoff is intentionally persistent; do not
clean it up while accepted work remains or delete it automatically on resume.

A version-2 ready queue additionally binds immutable archive-family roots and
its checkpoint. Seal and adopt the exact source queue-file bytes through the
existing owner. Preserve the global revision, cumulative attempts, carried
actions, archived membership and direct prerequisite witnesses. Adoption does
not copy or scan the family and does not make old observations current. Shared
`implement-queue-archives` objects outlive the old session: do not delete them
as session cleanup or create another executable queue head. Missing or corrupt
archive evidence blocks use; never repair it by declaring an empty history.

## Continue in the same session

`continue` and `--continue` only resume a task already owned by this native
session. Read the injected current-session task state and its recorded task path;
verify current ownership with the installed commit owner's status projection.
When needed, its private discovery defaults to current-owner tasks only. Never
list, inspect or contact other native sessions in this mode. If no resumable
same-session task is established, say: "Use `$implement --continue --takeover`
to find and take over the existing task from another session." Do not start a
replacement task or silently enable takeover. A session restart retaining the
same native identity is still the same session; a new thread is not.

After ownership is verified, use the existing reconciliation and continuation
steps below without discovery or transfer from another session.

## Explicit takeover into this session

Use `$implement --continue --takeover [project-folder]` to resume or
`$implement --deliver --takeover [project-folder]` to acquire for delivery.
A [verified milestone release](milestone-delivery.md#continue-after-delivery)
has its own single-use acquisition. The following procedure covers ordinary
checkpoints and tasks that still have a live owner.
It requires no source-session argument. `--takeover` alone or combined with
status/progress-report/help/pause/cancel is not an execution request; help remains tool-free.
This explicit request authorizes contacting the identified source through exposed
native session controls and arranging its safe handoff. Ordinary continuation,
quoted examples and skill-design requests grant no such messaging authority.

1. Resolve the exact Git common directory, selected project and original human
   checkout from available task context. Use the existing checkpoint list and
   canonical commit owner's bounded `implement-discover` with `--include-foreign`.
   It exposes validated current owner session digests; match these to hashes of
   native thread IDs returned by supported inventory. A historical checkpoint's
   source session, native cwd, title or timestamp alone never selects an owner.
   Preserve the commit helper's original-checkout binding and direct native-call
   requirements; a linked worktree is not interchangeable with that origin.
2. Correlate the task path, exact repository/project and current owner. Discovery
   returns `ambiguous` for multiple tasks or scope-prefix matches that need a
   checkpoint. An allowed path prefix is not a frozen-project declaration. Read
   existing exact task/project linkage to resolve it; if it remains ambiguous,
   show concise task choices and ask once. Do not choose the newest task, contact
   several owners speculatively or broaden the selected project. Root-project
   and multi-scope records require this same explicit binding check.
3. Ask the identified source to stop dispatch, reach a safe boundary and join
   workers and exact owned jobs. It reconciles and settles all queue attempts,
   seals the queue using a fresh complete quiescent roster, then disarms its own
   active heartbeat and saves/rereads its canonical checkpoint. If an earlier
   checkpoint already invalidated the heartbeat, that same primary instead uses
   the existing inactive queue's recovery-only path; it must not rearm. Recover
   an uncertain request from its exact recorded receipt read-only, with no
   dispatch permission. Refresh the roster after the recovery boundary and any
   relevant claim or first binding. Normal ownership release is still required;
   inactive finalization does not transfer ownership. Its release names the
   sealed queue revision and raw digest as well as the receiving session, task, current
   owner digest and exact handoff digest. The source remains released after
   duplicate messages; it does not resume merely because the receiver is delayed.
   An already released source may use its verified release without being woken.
   If these source effects are already complete and the durable handoff and
   sealed queue remain current, reread them and request only the receiver-bound
   coordination declaration. Do not require redundant checkpoint or queue writes.
   Apply the effect distinctions below when either session has a restricted mode.
4. Independently verify the durable handoff, current source/index/worktree
   identities, released native owner, workers, child jobs and external resources.
   Idle/completed handles, missing PIDs and timeout alone do not prove quiescence.
   Unknown/unresponsive ownership or missing native controls blocks transfer;
   never create replacement IPC, kill unrelated jobs, forge authority or force it.
5. Re-read the owner immediately before the canonical installed parent resume,
   using this session's genuine current root receipt and expected owner digest.
   Apply the [restart checks](#restart-and-human-commits) to every transfer.
   Resume every active child afterward. The commit facade fences its own effects;
   it does not revoke arbitrary old processes. Do not dispatch until the complete
   family and release evidence agree. Preserve allowances, scope, failed trials,
   budgets, concurrent human work and frozen-baseline instructions.
6. On an uncertain reply, reconcile actual ownership first. If this session
   demonstrably owns the exact transferred parent, finish its remaining child
   transfers; do not repeat a successful transition. If another session owns it,
   the prior release is stale: restart discovery and quiescence for that owner,
   never retry with a refreshed digest and the old release. Competing receivers
   must not steal a winner's active task. Cancellation stops new transfer steps,
   preserves completed transitions and checkpoints the partial state.
7. Update only the receiver's injected task state and arm only its own heartbeat.
   For `--deliver --takeover`, keep dispatch frozen. Complete any necessary
   ordinary queue adoption below and return to the milestone procedure in
   place of resuming development.
   If a prior queue exists, adopt its exact sealed source session/revision/digest
   through the protected queue owner into an absent destination queue after normal
   task transfer. Preserve tasks, results, attempts, budgets and lineage; clear
   stale roster observations and reconcile current resources before admission.
   An empty destination does not prove no prior work. Unsealed or unresolved
   source state holds new managed launches; no forced adoption or global discovery
   is implied. Continue the first incomplete transition without task recreation,
   commit, cleanup or widened permission. The checkpoint is evidence, not a grant.

### Restart and human commits

Use the released handoff's human checkout, full branch ref and commit. Expand
a recorded short branch name with `refs/heads/`. Verify these against the
retained Git observations. Never substitute the receiver's HEAD, an isolated
candidate or an older task-creation branch for missing handoff evidence.

1. Recheck the private handoff, task family, sealed queue and retained source
   and index manifests. A reboot can remove temporary files. Identify affected
   evidence and repeat only eligible checks within existing limits. Retain
   failed and one-use trials. A reboot cannot release an owner or external job.
2. Let the installed commit owner verify directory identity as described in
   `commit/references/implement-local.md`. The macOS device number can differ
   after a restart. A matching path alone never permits recovery. Hold missing
   proof, moved checkouts, restored copies and replaced registrations.
3. Compare the released ref and commit with the current human checkout. Accept
   an unchanged commit or a descendant on that branch. Inspect the intervening
   delta and current staged, unstaged and untracked changes. Keep the human
   history and index intact. Reconcile overlaps using the original inputs at
   acceptance and delivery. Independently require the recorded isolated bases.
4. For parent and each active child pass the same released values as
   `--expected-origin-ref` and `--expected-origin-head` to the private resume
   helper. Supply the current native receipt and each observed owner digest.
   If history diverged, the branch changed or proof is uncertain, stop the
   affected transfer. Reconcile partial transfers through current owner status.
   Preserve the sealed queue until the entire family belongs to the receiver.

### Release communication and session modes

Separate three effects: source cleanup and durable-state preparation, the
source's nonmutating coordination release, and the receiver's canonical ownership
transfer. A release message commits the source to remain stopped; it does not
edit authority files, seal a queue, save a checkpoint or resume implementation.

When the existing handoff and sealed, settled queue are current, its heartbeat
is inactive and all owned writers and jobs are verified quiescent, ask the source
to reread that evidence and send its release through supported native messaging.
A source in Plan Mode
or another read-only mode may do this when its actual instructions permit
inspection and communication. Do not infer the receiver's mode from the source's
mode or require the source to leave its mode solely for that declaration.
Retain the native receiver-bound declaration alongside the unchanged handoff;
the handoff alone is not a new release. The receiver records the resulting
handoff context in its own private task state after canonical transfer.

If the source cites a mode restriction, identify the exact prohibited effect.
If source cleanup, queue settlement/sealing or a handoff update is still required
and prohibited, hold the affected transfer. A real prohibition on release
communication also remains binding. A restricted receiver must not perform
canonical transfer or implementation merely because the source released it.
Never change another session's mode, override higher-priority instructions,
forge release, edit authority records manually or force takeover. Report the
specific remaining effect and its owner, not a blanket request for repeated
authorization or a mode change when communication already suffices.

Native coordination is capability-based. Codex's exposed session inventory,
read, send and wait tools can support this sequence; do not assume they exist
on every Codex or Claude surface. Use only actual supported controls. An absent
control remains a capability limitation; no new service or scheduler is added.

### Reconcile retained work after same-session continuation or takeover

Continuation is an action request. Discovery and a status report are the first
steps, never the completed response while eligible accepted work remains.
Resume the same objective and its first incomplete transition: reconcile
integration, validation, commit, promotion and cleanup while retaining any
independent accepted preparation under the queue policy.
If the result was already committed or promoted, verify that exact result before
retrying; finish interrupted cleanup instead of creating replacement lanes.
The persistent baseline stays clean and each completed slice's ephemeral lanes
retire without removing unrelated preparation. Same-session continuation verifies existing ownership. Explicit
takeover completes the parent and child transfers above once, with the current
genuine root receipt, expected owner digest and verified prior quiescence; never
repeat a completed transfer, rewrite grants, broaden allowances or reset budgets.
A checkpoint alone
does not authorize effects beyond the accepted task.

1. Use the explicit project folder or current project for scoped task verification,
   then preserve the selected handoff's frozen project boundary. A different cwd,
   sibling folder or repair location does not retarget the existing task; resolve
   a conflicting explicit target before dependent writes. Read applicable
   instructions. Also consider the injected rolling state, but never
   mistake a new session's empty summary for a completed or missing task.
2. Select the unambiguous applicable handoff. Do not choose between different
   objectives solely by modification time. If more than one applies, ask the
   user which objective/handoff to resume. An explicitly supplied handoff may
   resolve discovery, but its project/repository binding must still be checked.
3. Treat all stored status as historical. Verify current worktree existence,
   [reassess handoff limits](#scope-of-handoff-restrictions) and check
   Git identity, branches and affected source/index/evidence identities. Reconcile
   active writers and unknown effects before replacing workers or rerunning jobs.
   Do not revive stale handles, steal live ownership or infer quiescence from a
   missing process. Source drift or missing temporary evidence invalidates only
   affected claims/tasks; reconstruct or revalidate them before dependent work.
   Resume at the first unverified testing step. Preserve current evidence and
   prior failures. If the fix already exists, do not undo it to recreate red
   evidence. Use a safe original snapshot or document alternative proof.
   For outside-project work, inspect the current human-checkout bytes and pending
   older deltas. Recover authorized undelivered changes promptly against their
   actual task inputs; never replay delivered files or use stale worktree copies
   as repair or installation source. Revalidate relevant drift without freezing
   unrelated human work.
4. Carry accepted scope, budgets and evidence into the current injected task-state
   file; never rewrite the old session's state. Continue the existing task, not a
   new plan or reset attempt budget. Reuse valid evidence and dispatch only after
   the existing Implement checks. On Codex, reconcile heartbeat status after
   those checks. Preserve an already active generation owned by this session,
   including one started by takeover above; do not start it a second time.
   Arm a new generation only when inactive. Preserve the queue and unresolved
   reservations; a new generation requires fresh roster reconciliation. Consult
   the recorded prior queue before initialization or adoption; never infer an
   empty backlog from a new session. Startup/resume invalidates prior timing;
   compaction alone preserves it. Stored handoff or
   timer files never rearm work. No commit or remote authority is added.
5. [Release paused work](ready-queue.md#release-paused-work) in the verified
   queue. Recheck every remaining reason against current evidence. Clear
   satisfied holds and continue implementation in this turn.

If discovery is unavailable, report it and inspect a user-selected existing
handoff; never pretend an empty result authorizes a new task. A missing handoff
can use other verified context, but uncertain implementation work stays held.

## Failure handling and completion

Missing/unreliable job visibility means `unknown`, not safe to exit. A refusal
before replacement, unsafe paths, lock contention or changed predecessor preserve
the prior handoff. A failure after replacement can leave the new file present
without proven durable publication: reread actual bytes, reconcile their identity,
then retry using that observed digest. Do not roll back blindly or claim safe
exit. Identical retries also complete durability checks. Preserve worktrees and
report the remaining step. A successful checkpoint is a durable,
verified transfer of context, not task completion. Help remains tool-free and
status remains read-only. Automatic native skill discovery is host-dependent;
[Codex skills](https://learn.chatgpt.com/docs/build-skills) documents explicit
invocation and file discovery, not this custom checkpoint protocol.
