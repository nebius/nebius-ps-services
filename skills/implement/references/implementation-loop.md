# Implement procedure

Implement is ordinary coding by the current lead agent in the current authorized
checkout. It does not use the shared SDLC loop or require an increment contract,
phase ledger, workflow engine, database, worktree or background scheduler.

1. Understand the accepted request, applicable instructions and relevant existing
   behavior. Inspect the scoped code, tests and documentation. Clarify only a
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
5. Continue remaining accepted work. Keep a concise checkpoint when useful for
   interruption or complexity. Preserve failed evidence and any explicit retry,
   time or resource limits; never invent a default retry budget. If blocked,
   state the concrete blocker and what remains.

The public continue/status/pause/cancel actions are current-session instructions.
Status is read-only; help stops before project inspection. Pause stops new work
and checkpoints owned work; cancel uses exact owned cleanup controls and preserves
changes and evidence. Neither implies rollback, deletion or authority over other
sessions. Reports do not start timers, reconnect services or promise idle wakeups.

Manual worktree actions remain separately explicit-only. Commits, publication,
deployment and remote changes use their existing authority and owning workflow.
SDLC skills are archived. Historical runtime records remain intact; this
procedure neither loads nor migrates them. Existing canonical specs are maintained when the actual
change requires it, not manufactured merely to use Implement.
