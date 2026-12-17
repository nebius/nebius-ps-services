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
outside Git. Checkpointing never changes these write destinations.

## Checkpoint sequence

1. Stop dispatch and new implementation work. Disarm the
   [dispatch heartbeat](dispatch-heartbeat.md) through its fenced stop action;
   report uncertain invalidation rather than assuming timer cleanup. Tell assigned
   workers to reach a safe boundary and return their exact results and job ownership. Reconcile
   actual agents and jobs, including children, browsers, containers, monitors
   and remote operations. Use normal owner cleanup; never kill by name, touch
   unrelated processes or repeat uncertain operations merely to simplify exit.
2. Classify quiescence as `verified`, `running` or `unknown`, with observation
   time and evidence in the handoff. A written file or idle agent handle is not
   proof that its external jobs stopped. Report **safe to exit** only for verified
   quiescence and a successfully reread durable handoff. Otherwise save the
   honest checkpoint and identify the unresolved ownership; do not claim safety.
3. Reconcile accepted versus pending worker contributions. Preserve uncommitted
   files, indexes, branches, isolated worktrees, failed evidence and budgets.
   Checkpointing never stages, commits, integrates, delivers, deletes worktrees,
   upgrades software or resumes the original implementation.
4. Prepare a concise sanitized Markdown handoff with the fields below. Preserve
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

- Accepted objective/scope, constraints and authority; completed versus pending
  plan units and the original denominator/proof boundaries.
- Frozen selected project, its explicit-target or invocation-cwd basis, canonical
  repository-relative scope and human outer checkout. Include any explicit wider
  isolation instruction; later cwd changes are not a new selection.
- Human branch and current outside-project edits, lead/worker worktrees, HEADs,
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
- Dependency-ready next actions, held tasks and concrete blockers; preserve
  attempt/time budgets and prior uncertain effects.
- Quiescence evidence and cleanup disposition; stale agent/job IDs are context,
  not live ownership proof in a new session.
- Source/install version or digest for changed skills, applicable instructions,
  originating host/session ID and explicit `do not resume until requested` state.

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

Use one stable task ID across checkpoints; this is private metadata, not a user
required run ID. Read existing metadata before replacing it. The helper uses
private permissions, bounded reads, a nonblocking local file lock and atomic
replacement; it keeps no task queue, database, native-session registration or
background process. The explicit handoff is intentionally persistent; do not
clean it up while accepted work remains or delete it automatically on resume.

## Continue in a new session

Continuation is an action request. Discovery and a status report are the first
steps, never the completed response while eligible accepted work remains.
Resume the same objective and its first incomplete transition: reconcile
integration, validate, commit, promote, clean up, then start the next slice.
If the result was already committed or promoted, verify that exact result before
retrying; finish interrupted cleanup instead of creating replacement lanes.
The persistent baseline stays clean and all ephemeral lanes retire at each
slice boundary. Transfer the commit owner's task with the current genuine root
receipt, expected owner digest and independently verified prior quiescence;
never rewrite grants, broaden allowances or reset budgets. A checkpoint alone
does not authorize effects beyond the accepted task.

1. Use the explicit project folder or current project for read-only discovery,
   then restore the selected handoff's frozen project boundary. A different cwd,
   sibling folder or repair location does not retarget the existing task; resolve
   a conflicting explicit target before dependent writes. Read applicable
   instructions. Also consider the injected rolling state, but never
   mistake a new session's empty summary for a completed or missing task.
2. Select the unambiguous applicable handoff. Do not choose between different
   objectives solely by modification time. If more than one applies, ask the
   user which objective/handoff to resume. An explicitly supplied handoff may
   resolve discovery, but its project/repository binding must still be checked.
3. Treat all stored status as historical. Verify current worktree existence,
   Git identity, branches and affected source/index/evidence identities. Reconcile
   active writers and unknown effects before replacing workers or rerunning jobs.
   Do not revive stale handles, steal live ownership or infer quiescence from a
   missing process. Source drift or missing temporary evidence invalidates only
   affected claims/tasks; reconstruct or revalidate them before dependent work.
   For outside-project work, inspect the current human-checkout bytes and pending
   older deltas. Recover authorized undelivered changes promptly against their
   actual task inputs; never replay delivered files or use stale worktree copies
   as repair or installation source. Revalidate relevant drift without freezing
   unrelated human work.
4. Carry accepted scope, budgets and evidence into the newly injected task-state
   file; never rewrite the old session's state. Continue the existing task, not a
   new plan or reset attempt budget. Reuse valid evidence and dispatch only after
   the existing Implement checks. On Codex, explicitly arm a new heartbeat
   generation through the private helper after those checks. Startup/resume
   invalidates prior timing; compaction alone preserves it. Stored handoff or
   timer files never rearm work. No commit or remote authority is added.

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
