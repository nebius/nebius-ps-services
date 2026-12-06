# Worktree

Worktree manages explicitly requested full-repository linked Git worktrees.
Creation, integration and removal retain their exact branch, ownership,
permission, sensitive-content and cleanup checks.

```text
$worktree [add] [<task>] [--project <directory>] [--reuse <exact-name>]
$worktree integrate <exact-name> [--restart]
$worktree remove <exact-name>
$worktree --help
```

Read [SKILL.md](SKILL.md) for the manual preflight and lifecycle. Creation
requires a clean primary checkout and captures the current local feature-branch
SHA. Reusing a child does not refresh it implicitly. Manual integration uses an
isolated candidate and serial destination publication; cleanup is separate and
proof-gated. Never force-clean, reset, stash or switch unrelated user work.
Child branches are not publication destinations; use the owning Git/PR workflow
with its authorization for remote actions.

## Delivery skills

[Implement](../implement/SKILL.md) follows the
[lead workflow](../implement/references/lead-workflow.md). The lead delivers
bounded increments directly or through optional authorized native workers,
checks and reviews actual changes, aligns and integrates, then continues.
Implement requires no new runtime, SQLite database, registered engine or
background scheduler. Its invocation does not implicitly authorize the manual
Worktree API above. Direct implementation preserves unrelated dirty work and
staging; it does not require a clean checkout merely to perform a scoped edit.

## Retained workflow evidence

The [old local workflow](references/local-workflow.md),
[workflow contract](references/workflow-contract.md),
[automatic-project records](references/automatic-projects.md) and
[session recovery records](references/session-renewal.md) describe historical
producers and retained evidence. They are migration references, not fallback
execution instructions for new delivery.

Preserve candidates, delivered ancestry, original checks, failures, outstanding
obligations and remaining budgets. An authorized transition first reconciles
uncertain effects and verifies prior writers are quiescent. Do not rewrite old
databases, restart schedulers or count migration as acceptance. Existing
resources retain their recorded lifecycle owner; new delivery does not authorize
removal of an unrelated worktree.

After an authenticated completed migration, explicitly retire its old
specification-publication lease once:

```bash
python3 -B scripts/retire_spec_publication.py \
  --project /path/to/project \
  --expected-binding-sha256 <original-binding-digest> \
  --expected-migration-receipt-sha256 <complete-receipt-digest>
```

The owner verifies migration and any registered replacement's quiescence,
preserves the original binding/history, and writes an immutable adjacent
retirement receipt. Exact replay is idempotent. Subsequent ordinary paired
publication reads the local disposition without importing this engine or
SQLite, while preserving document/Git comparisons and historical worker
exclusions. Old registration/publication paths cannot reactivate that retired
binding. See the
[migration reference](references/local-workflow-migration.md) for this boundary;
a fresh CLI identity alone is not proof of a native root role.

Session reporting is report-only on actual host events. It does not reconnect
work, schedule timers, promise idle wakeups or show operating-system popups.
Source checks, installed parity and native execution remain separate evidence.

## Shared hooks after SDLC retirement

`assets/hooks` owns the retained local-workflow policy, session reporting,
Stop delegate and libraries previously carried by the deprecated SDLC entry.
They also support retained Implement contexts, so SDLC skill removal preserves
their installed files and registrations. Historical hook filenames remain
stable; they do not make the archived SDLC skills available. No old workflow
records are deleted or resumed by uninstalling skills.

Local shell classification reuses the bounded, AST-validated quoted Python
heredoc projection used by path screening. Multiline prose and Python comments
remain data; real trailing commands, scoped writes, dangerous operations and
inline Git/publication payloads retain their existing guards. Unsupported or
ambiguous forms still fail closed.
Python documents [shlex as a lexer rather than a full shell parser](https://docs.python.org/3.13/library/shlex.html)
and requires [valid Python before tokenization](https://docs.python.org/3.13/library/tokenize.html).

`scripts/test_lead_workflow_install.py` checks scoped installation using
disposable Codex and Claude homes. Historical preservation uses self-contained
fixtures; complete hook execution uses the current Worktree-owned bundle.
