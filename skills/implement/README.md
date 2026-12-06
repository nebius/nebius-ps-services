# Implement

Implement is an explicit coding skill for the active Codex or Claude session.
One lead implements the accepted request or plan in the current checkout using
existing project tools, focused checks, code review and alignment. It needs no
formal SDLC loop, increment contract, engine, database or worktree.

```text
$implement
$implement Add pagination and test it.
$implement --continue [project-folder]
$implement status [project-folder]
$implement pause [project-folder]
$implement cancel [project-folder]
$implement -h
$implement --help
```

Bare invocation uses the current unambiguous accepted plan. The optional folder
defaults to the current project. Claude uses `/implement` or `/skills:implement`.
These actions are instructions, not a runtime CLI. Status is read-only; help
stops before project inspection. Pause and cancel preserve changes and evidence
while using only exact owned controls.

`--continue` resumes the full remaining accepted objective. After each bounded
feature and its checks, reassess scope and execute the next ready authorized work
in the active session. A handoff, passing test or completed feature is not the
end of a broader request. A local blocker leaves independent work eligible.
End only at completion, an explicit user stop or scope limit, a binding host/task
boundary, or concrete blockers that leave no authorized work able to proceed.
Preserve unfinished scope across interruption or compaction; do not require a
new continuation prompt merely because one unit is finished.

Follow the [implementation procedure](references/implementation-loop.md).
When task-related worktrees remain, apply the
[safe cleanup procedure](references/worktree-cleanup.md) after verified integration,
on resumption and before completion. Inspect tracked, untracked and ignored content,
prove current ownership and quiescence, and retain uncertain candidates. Remove
only exact eligible authorized checkouts through their owner, without force;
keep branches and recovery evidence. This adds no new public command or scheduler.
The lead may use authorized independent workers when useful, with a default soft
ceiling of eight and stricter actual host/task limits. Workers are optional;
the lead inspects their changes and check results before integration.

Preserve unrelated work, existing safety boundaries and explicit limits. Do not
invent retry budgets. Manual `$worktree` actions remain separately explicit. SDLC skills are archived;
Implement neither invokes them nor modifies historical runtime records. Local changes do not authorize commits, publication or deployment.
Session reporting promises no timers, reconnects, idle wakeups or OS popups.

The default verifier in `implement-test/scripts/verify_implement.py` checks the
physical Implement instruction closure using disposable tests. It can compare
an explicitly supplied installed copy; it does not run SDLC/runtime suites,
launch native workers or issue native-trial preflight authority. Source checks,
installed parity and actual native behavior are separate evidence boundaries.
Read [SKILL.md](SKILL.md) for the full interface and safeguards.
