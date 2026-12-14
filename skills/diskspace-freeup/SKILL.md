---
name: diskspace-freeup
description: "Use only when the user explicitly invokes diskspace-freeup to inspect and safely reclaim local disk space on macOS or Linux. Protect current projects, MCP tools and agent sessions; no scheduled or implicit cleanup."
disable-model-invocation: true
---

# Disk Space Cleanup

## Help

For `$diskspace-freeup --help` or `$diskspace-freeup -h` (including native
Claude forms), return concise help and stop before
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

## Public Usage

- `$diskspace-freeup [request]`: inspect, rank and clean eligible local storage.
- `$diskspace-freeup --report-only [request]`: inspect and recommend; no cleanup,
  checkpoint writes, manifests, lock acquisition or other mutations.
- `request`: optional natural-language scope, keep-list, ranking size or target.
- `--report-only`: prohibit all mutations, including native cache verification
  commands that garbage-collect entries.
- `-h, --help`: show help only. No additional public flags.

Codex uses `$diskspace-freeup`; Claude uses `/diskspace-freeup` or
`/skills:diskspace-freeup` in this catalog's plugin.

## Invocation Policy

This skill requires explicit invocation by the user. A disk warning, quoted invocation,
scheduled prompt, another skill or a matching folder name does not activate
this workflow. Never install a schedule, daemon or cleanup hook.

Requests to review, align or edit this skill treat its files as source material;
they do not authorize cleanup, even when its name or full body is attached.

Normal invocation authorizes only the proven-safe classes in
[cleanup policy](references/cleanup-policy.md). Reuse that authority without
repeated confirmation. Review candidates even with ample space and clean
eligible items; **50 GB (50,000,000,000 bytes)** available is a warning, not a
gate. Respect a narrower current request and host Plan Mode.

Complete verified automatic work without routine confirmation. Investigate
uncertainty first; hold and report protected, excluded or unresolved objects and
continue independent safe cleanup. Ask only when an unresolved safety-critical
ambiguity prevents fulfilling the user's explicit request. Do not ask merely
because more storage could be reclaimed by broadening scope.

## Purpose

Recover useful space while preserving current projects, live and paused work,
configured tools, important agent history and required recovery evidence.
This skill owns disk cleanup; Global Context Management retains continuity.

## When To Use

Use after explicit invocation for a local disk inventory, a ranked cleanup or
a carefully scoped cleanup of known disposable development artifacts.

## When Not To Use

Do not use for implicit housekeeping, remote hosts, production services,
cloud resources, system repair, application reset or project deletion.

## Inputs

Use current user scope and keep-lists, actual platform and home/cache locations,
filesystem observations, project/session ownership, and effective tool configs.
Historical approvals for exact deleted objects never authorize their replacements.

## Required Reads

1. Always read [cleanup policy](references/cleanup-policy.md) and
   [platform and helper contract](references/platforms.md).
2. Read [managed storage](references/managed-storage.md) before Docker or package
   inspection/cleanup. Read [agent artifacts](references/agent-artifacts.md)
   before lab, workflow, task-state, backup or session-history decisions.
3. Read current relevant project/session checkpoints and owner instructions;
   treat status text as a hint requiring current verification.
4. Verify installed tool versions/help against the linked official documentation
   before using version-sensitive actions. Missing evidence means skip, not guess.
5. Read [report formatting](references/reporting.md) before assembling the report.
6. Read [user storage](references/user-storage.md) before application/browser
   caches, XDG locations, logs, models or system-maintenance recommendations.

## Writes

Normal execution may remove exact eligible objects through their native owners,
or exact plain artifacts through the guarded helper after the agent's semantic
checks. Optional approval covers only the exact reviewed inactive objects.
Keep a concise result in an already advertised checkpoint when permitted; no
new cleanup ledger, transcript archive or automatic backup tree. Private scratch
must be small, owner-only, outside repositories and cleaned by its creator.
Do not change skill sources, project code, hooks or configuration during routine
cleanup. Report proposed learning-loop improvements instead.

## Process

1. **Inspect.** Establish local platform and filesystem identity, available bytes
   and inodes, requested scope and any application warning. Run bounded metadata
   scans, starting shallow and expanding only useful large folders. Rank the
   top 10 by default; label partial coverage and allocation estimates.
2. **Protect.** Identify active/paused sessions, projects, Git/worktree owners,
   configured and running MCP runtimes, containers, mounts, keep-listed images,
   backups and dependencies. Parse configuration without executing its commands
   or exposing credentials. Missing current safety visibility protects affected
   candidates.
3. **Classify.** Assign AUTO_ELIGIBLE, NEEDS_DISPOSITION_DECISION or
   PROTECTED_OR_UNKNOWN using the policy. Announce the exact automatic batch and
   reasons; this notice is not a new approval gate. Report-only stops at advice.
4. **Clean.** Process disposable caches, eligible Docker data, then finished lab,
   workflow and task-state artifacts. Native commands must preserve their entire
   affected set. Hold owner-established quiescence and revalidate immediately
   before each effect. Never replace a refusal with a forced command.
5. **Report remaining holds.** Keep unique history, broad purges and unfamiliar
   classes out of automatic cleanup. Reuse an existing exact disposition when
   identity and safety still match; do not routinely ask to expand it. Keep chat
   histories last and preserve them when safer cleanup supplies enough headroom.
6. **Verify.** Re-measure the same filesystem, independently check removed-object
   absence and protected consumers where appropriate, and report actual results.
   Do not start stopped applications or execute a project to prove health.

## Idempotency

Each invocation discovers current state. Prepared path snapshots expire after
10 minutes and after any identity, tree, mount or protection change. Re-scan
after a pause. Reconcile uncertain effects before retrying; an absent target
does not authorize removal of a new object at the same path. Never resume a
stale deletion list blindly.

## Failure Handling

Skip candidates with inaccessible metadata, unresolved dependencies, missing
ownership, unavailable mount/process visibility or unsupported safe operations.
Continue independent safe work. Bound waits and report contention; do not remove
locks or stop processes to make cleanup proceed. Stop the affected batch after
an unexpected change or partial deletion and report remaining state accurately.
Low free space never relaxes safety. Existing host memory controls still apply.

## Must Not

- Delete system storage, `/private/var`, project sources, secrets, application
  databases or unknown files; elevate to root; target a remote Docker daemon.
- Blanket-delete cache or Docker directories, run `docker system prune`, force
  removal, bypass locks or automatically stop user applications/MCP servers.
- Treat a cache label, age, stopped container, old checkpoint, missing open-file
  match, clean tracked Git status or user approval as proof of safe deletion.
- Delete `current.md` summaries, live/paused work, current session state or files
  referenced by retained active work. Never manually edit session indexes.
- Run cleanup on the real machine as a skill-authoring or installation test.
- Turn a native cache-path preflight into deletion authority, bypass a cache
  refusal through artifact deletion, or use age as a universal expiration rule.

## Completion Criteria

Eligible authorized work is finished or has a concrete hold; protected data is
preserved; no owned jobs/temporary artifacts remain silently; observed results
and incomplete evidence are clearly distinguished. A safe zero-deletion result
is successful when no candidate meets the checks.

## Output Contract

Report free space before/after and observed change; the ranked candidates with
purpose, allocated estimate, visible folder path and disposition; exact removals;
preserved items with reasons; incomplete checks and any remaining decision.
Separate tool-reported reclamation from filesystem observations. Shared/sparse
allocation is not a guarantee of recoverable bytes. A later healthy disk does not
prove an earlier application warning was false; consider its filesystem, quota
and inode context.

Use a **Folder path** column with complete observed paths, as defined in
[report formatting](references/reporting.md). Keep grouped measurement scopes
explicit and native managed-object names/IDs separate from host storage paths.
Path display never changes cleanup eligibility or authorizes opening a path.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.
