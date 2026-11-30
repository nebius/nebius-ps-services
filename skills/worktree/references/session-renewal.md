# Fresh coordinator sessions

Context renewal continues one accepted SDLC run across distinct native sessions.
It is not a new objective, a retry, a scheduler or a second Git lifecycle.
The coordinator owns the decision; hooks never create sessions.

## When to renew

Use this path only when the root user has authorized fresh-session continuation
for the selected run and the host permits native task creation. Carry that
authorization reference into the handoff; do not ask again at each boundary.
An ordinary SDLC invocation alone does not authorize a tool whose contract
requires an explicit request for a new task.

For an opted-in long-running document program, assess renewal after each completed
delivery slice. Prefer one coherent, verified slice per coordinator context.
An explicit request or observed context pressure may trigger an earlier renewal
at a complete clean pre-execution checkpoint. There is no arbitrary wall-clock
restart timer or invented token-usage measurement. Keep upcoming slices bounded;
fresh task workers already limit implementation context within a slice.

Renew only between executions, with a complete checkpoint and clean registered
checkout. All earlier execution coordinators must be done and their integration
worktrees removed. Workers, evaluators, runtime leases, active repairs, human-input
gates, pauses, cancellation and uncertain external operations prevent renewal.
Finish or reconcile the current owner operation first. Do not interrupt healthy
work, erase failure evidence or reset time, retry or no-progress budgets to obtain
a fresh context. Native compaction can bridge a long current slice.
Retain fully resolved repair pointers and history. Validate them through the
repair owner and freeze their records and referenced gate evidence; do not
delete old repair evidence to qualify for renewal.

## Handoff contents and authority

Keep `session-handoffs/` under the existing private run. The immutable request
contains the accepted user-authorization digest, native host and predecessor,
objective identity, exact checkpoint/control/source digests and a bounded
sanitized continuation summary. Include decisions, verified results, remaining
work, important constraints and the next phase. Reference existing evidence and
private operational configuration; never copy transcripts, credentials or logs.

The successor reads authoritative objective/checkpoint/specification records,
then only the context and contracts needed for the next slice. The summary is a
navigation aid, not replacement product truth or expanded authorization. Retain
the original project, outer lease, plans, completed slices and repair evidence.
Do not reinitialize the run or copy it into another agent home.

## Private owner sequence

These are coordinator internals, not additional public skill commands. Use the
installed `worktree/scripts/workflow_intake.py --owner agentic-sdlc` owner with
the actual native identity. Never set a fabricated session environment variable.

1. Update the rolling task state and publish a coherent checkpoint. Finish owned
   background jobs and monitors or arrange explicit successor ownership; a new
   session does not inherit a terminal process handle. Confirm no unregistered
   operation can still write the project. Inspect native launch capability before
   releasing the current coordinator.
2. Supply `handoff-prepare --run-dir RUN --candidate FILE`. The candidate has
   exactly `authorization_sha256`, `reason` (`explicit-user-request`,
   `delivery-checkpoint` or `context-pressure`) and `context` (at most 12 KiB).
   Preparation saves an immutable request, sets the session-handoff fence and
   releases the current native coordinator. Its successful response is the
   boundary after which the predecessor performs only handoff administration and
   read-only observation. Ordinary owner mutations and continuation are denied.
3. Immediately before native creation, call `handoff-arm --run-dir RUN --adapter
   ADAPTER`. Only `LAUNCH_ONCE` permits one creation. A replay returns
   `LAUNCH_UNCERTAIN`: inspect the original native operation, never launch again
   merely because its acknowledgment is missing.
4. Create a genuinely fresh session in the original project with the inherited
   model and current authority ceiling. Use only available documented native
   controls. Supported adapter labels are `codex-create-thread`,
   `codex-thread-start` and `claude-new-session`; a label is not proof that a host
   capability exists. Do not resume, fork, replay history, override the model,
   weaken permissions or use a worker subagent as the root coordinator.
5. Give the new session the exact handoff request path and original project.
   Its initial instruction is to read this contract and the handoff, wait for its
   target binding, then run `$sdlc-start continue PROJECT`. It must not initialize
   a run or write product files before ownership is admitted. A short initial
   `HANDOFF_NOT_BOUND` is a launch/binding race, not a product failure or retry.
6. Record the native creation response with `handoff-bind --run-dir RUN
   --target-session NATIVE_ID`. Use the observed identity, never a guessed value.
   The source may replay the identical binding; a different target is denied.
7. Explicit continuation admits only that successor, rechecks the frozen facts
   and source, restores run ownership and records completion. The old session
   cannot reacquire the run through ordinary continuation. Read
   `handoff-status --run-dir RUN` to distinguish prepared, launch-uncertain,
   bound, claim-pending and claimed. Verify successful continuation and a
   subsequent authorized owner operation before reporting native renewal as
   working. Then the old
   coordinator ends its turn; it does not keep implementing in parallel.

The protocol is recoverable across interruption of request, release, binding,
completion and binding publication. Retain partial records. A missing or ambiguous
native launch cannot be retried automatically. Recover its exact identity through
the native owner; if it cannot be established, retain the handoff and report the
blocker. Do not remove a handoff fence or restore the old owner by editing JSON.
User pause/cancellation during transfer takes precedence over continuation;
forward that instruction to the selected successor before any product work.

## Host behavior and evidence

Codex CLI `/new` starts a new chat. `/compact` summarizes within the existing
chat; resume restores history and fork copies it. These are client controls,
not shell commands. In an app surface with an authorized create-task tool, use
that tool instead of typing a slash command into a shell. The App Server's
`thread/start` is the programmatic new-thread operation. Keep native approval,
tool and runtime settings effective in the successor; unavailable controls
remain a limitation, not permission to bypass them.

Claude Code similarly distinguishes new sessions from resume/fork and compaction.
A standalone CLI adapter must use the shared runtime's fresh-session environment
handling so the predecessor identity is not inherited. Never claim native
qualification on one host from tests or activation on the other.

Durable progress plus incremental fresh sessions is preferred to carrying the
whole conversation for weeks. This is a workflow design choice supported by
vendor observations, not a guaranteed optimal reset interval. Context renewal
does not keep a laptop executing during shutdown, restore internet access, extend
service quotas or grant new credentials. Preserve checkpoints for those cases;
use existing retry/recovery owners and ceilings. Sleep prevention, when already
configured, is a separate owner and must remain unchanged.

Deterministic real-Git tests prove ownership, digest, replay and preservation
rules. Exercise the installed private CLI in independent processes too: an
in-process fixture can mask missing sibling import setup. Installed parity proves
shipped bytes. A native trial must independently
observe a distinct fresh session, exact successful ownership claim, unchanged
durable state, denied predecessor operations and resumed workflow progress.
None of these alone certifies weeks of uninterrupted operation.

## Sources checked

- [OpenAI Codex App Server](https://learn.chatgpt.com/docs/app-server#api-overview):
  new threads, resume, history-copying fork and compaction.
- [OpenAI Codex client commands](https://learn.chatgpt.com/docs/developer-commands#built-in-slash-commands):
  `/new`, `/compact`, `/resume` and `/fork`.
- [Anthropic long-running agent harnesses](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents):
  incremental work, structured progress and fresh context; compaction alone is
  insufficient for reliable completion of a large application.
- [Claude Code sessions](https://code.claude.com/docs/en/sessions) and
  [agent loop and context](https://code.claude.com/docs/en/how-claude-code-works):
  independent sessions and history restoration.

Reviewed against current official documentation and local Codex CLI 0.172.0.
Local source and documented APIs supplied the relevant evidence; no internal
organizational lookup was needed. Native availability still needs observation.
