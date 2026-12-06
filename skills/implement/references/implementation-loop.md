# Implement procedure

Implement is ordinary coding by the current lead agent in the current authorized
checkout. It does not use the shared SDLC loop or require an increment contract,
phase ledger, workflow engine, database, worktree or background scheduler.

1. Understand the accepted request, applicable instructions and relevant existing
   behavior. Recover the full objective and remaining scope from user intent,
   current files and available checkpoints before selecting a bounded work unit.
   Preserve the difference between that unit and the accepted objective.
   Inspect the scoped code, tests and documentation. Clarify only a
   material ambiguity; a small change does not need a formal plan or spec pair.
2. Make focused changes with the existing project tools. Preserve unrelated edits,
   branch history and staging. Use a short working plan when it helps; no new
   procedure artifact is an admission requirement.
3. Use optional native workers only when authorized and useful for independent
   work. Give each exact scope, files, expected behavior and checks. Default to a
   soft ceiling of eight active workers, subject to actual host and task limits.
   Serialize shared writes; the lead inspects results and owns their integration.
   Without workers, do the work directly.
4. Run checks appropriate to the change. Review the actual diff with `code-review`
   and use `align` for code, wiring, tests and affected documentation. Repair
   confirmed findings and rerun affected checks. Do not replace required tests
   with a worker's report or claim product proof from skill checks.
5. After verified integration, assess task-related worktrees through
   [safe cleanup](worktree-cleanup.md); remove only eligible authorized candidates
   through their owner and retain others with exact reasons. Recheck unfinished
   cleanup on resumption and before completion. Keep refs and recovery evidence;
   an unresolved cleanup candidate leaves independent work eligible.
6. Reassess the full accepted objective after each completed unit. Update completed
   and remaining work, dependencies and actual blockers; execute the next ready
   authorized unit by returning to step 2. A blocked unit leaves independent
   work eligible. Apply the entry skill's **Continuation and completion** check
   before sending a final response. Passing checks, review or alignment do not
   finish an objective with ready work remaining. Keep a concise checkpoint for
   interruption or compaction without asking the user to repeat `--continue`.
   Preserve failed evidence and explicit retry, time or resource limits; never
   invent a default retry budget. At a genuine stop, state the reason and remaining
   work without claiming the partial objective is complete.

The public --continue/status/pause/cancel actions are current-session instructions.
Status is read-only; help stops before project inspection. Pause stops new work
and checkpoints owned work; cancel uses exact owned cleanup controls and preserves
changes and evidence. Neither implies rollback, deletion or authority over other
sessions. Reports do not start timers, reconnect services or promise idle wakeups.

Manual worktree actions remain separately explicit-only. Commits, publication,
deployment and remote changes use their existing authority and owning workflow.
SDLC skills are archived. Historical runtime records remain intact; this
procedure neither loads nor migrates them. Existing canonical specs are maintained when the actual
change requires it, not manufactured merely to use Implement.
