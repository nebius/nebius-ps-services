# Implement

Implement is an explicit coding skill for the active Codex or Claude session.
One lead implements the accepted request or plan in the current checkout using
existing project tools, focused checks, code review and alignment. It needs no
formal SDLC loop, increment contract, engine, database or worktree.

```text
$implement
$implement Add pagination and test it.
$implement continue [project-folder]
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

Follow the [implementation procedure](references/implementation-loop.md).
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
