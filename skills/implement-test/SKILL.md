---
name: implement-test
description: "Use only when explicitly asked to check standalone Implement instructions and optional installed parity, or to destroy an existing verifier-owned historical fixture. No workflow engine or live trial is required."
disable-model-invocation: true
---

# Implement Test

## Help

For `$implement-test --help` or `$implement-test -h` (including native Claude forms), return concise help and stop before
any workflow step. State the purpose and invocation policy. Show exact usage
for every public action. Describe each public action, positional
argument, and flag in one concise line, including `-h, --help`; say "No
additional public flags" when there are no others. Use only the documented
public interface. For internal or coordinator-only skills, state that boundary
and that no standalone public workflow action exists. After the selected
`SKILL.md` is loaded, help is report-only: do not call any additional tools,
inspect project state, or modify files, private state, Git, or external systems.
Never expose private helper actions or flags or treat help as workflow
authorization.

## Public Interface

```text
$implement-test
$implement-test --destroy
$implement-test -h
$implement-test --help
```

Use the native equivalent in Claude. Help explains these forms and stops before
project reads, tools, or mutations. No additional public flags. Bare invocation
checks the standalone Implement source contract. `--destroy` is only cleanup of
an existing verifier-owned historical fixture; it never creates a replacement.
Reject unknown flags, positional arguments and repeated or mixed modes before
mutation. In particular, `--create` and `--keep` no longer start a trial: the
retained runner-based trial does not qualify the current standalone skill.

## Source checks

Read `implement/SKILL.md`, its self-contained implementation procedure, and
[the verification checklist](references/verification-checklist.md). Inspect
`scripts/verify_implement.py` before executing or changing it.

Run the physical catalog's verifier:

```bash
python3 -B implement-test/scripts/verify_implement.py
```

This checks explicit invocation, public session actions, the exact local source
closure, instruction tests and checkpoint storage tests in disposable Git fixtures. It uses Python's standard library and does
not load Worktree, SDLC, SQLite, a native runner, Docker, or a background service.
It does not modify a real project or generate native-trial authority.

To check installation, pass the helper's explicit `--installed-root` path to
the selected host's installed `implement` folder. The complete declared source
closure must match; there is no ambient installed fallback. The helper's optional
`--report` creates a fresh private JSON file and refuses existing or unsafe
paths. Without it, output is JSON on stdout and no report file is written.
These are helper options, not additional skill invocation forms.

Report source status, optional installed parity and actual test counts. Native
behavior remains `NOT_RUN`; source success alone is not live qualification.
The source report never satisfies the retained native catalog or preflight
schema. A skipped, missing, empty or failing required check is not a pass.

The installed comparison includes the canonical parser, catalog producer, Stop
delegate, shared loader and local release consumer. The opt-in native Codex
trial `TEST_CODEX_DISPATCH_LOOP=1 python3 -B implement/scripts/test_native_dispatch_loop.py`
installs the current package in a disposable home and observes real Stop events.
Its scripted model qualifies the host path. Evaluate semantic discovery
separately using a fresh agent, a partial plan and a withheld design obligation.
Report native Claude behavior only after a Claude trial.

## Historical fixture cleanup

For explicit `--destroy` only, read `references/live-app-test.md` and inspect the
retained lifecycle helper's help and exact current ownership before invoking its
`destroy` action. Keep the recorded host, generation, catalog and hook binding.
The helper may require its original historical support to authenticate cleanup;
that support is not a dependency of ordinary Implement or source verification.

Preserve reports and archive evidence. Remove only the exact owned disposable
resources through their existing cleanup owners. Never fabricate an ownership
receipt, update a frozen catalog, delete a user's project, broadly prune Git or
Docker, signal an unrelated process, or infer successful cleanup from absence of
one file. An unresolved old trial remains preserved with a concrete blocker.
Repeated verified cleanup may return `ALREADY_DESTROYED`.

The retained lifecycle, application fixture and native-evidence helpers are for
historical diagnosis and exact cleanup. Do not run their SQLite scheduling or
native-supervisor checks as a prerequisite for using the redesigned skill.
They are not a compatibility mode or an alternative Implement engine.

## Safety and output

Keep task secrets, raw native transcripts, private endpoints and unbounded logs
out of reports. Preserve explicit resource, retry and validation limits. Do not
install skills, create agents or launch applications merely to run source checks.
Return actual checks, installed scope if selected, evidence limits, and the
precise cleanup result when requested. Ordinary coding uses `$implement`.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.
