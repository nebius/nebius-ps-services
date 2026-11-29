---
name: sdlc-commit
description: "Use only as part of the Agentic SDLC workflow; after waves/evidence pass, seal integration changes, fast-forward the unchanged project branch to the exact tip, and non-force-clean the integration resource. Never push."
user-invocable: false
---

# SDLC Commit

## Help

For `$sdlc-commit --help` or `$sdlc-commit -h` (including native Claude forms), return concise help and stop before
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

## Agent Compatibility

Before workflow reads, load `../global-context-management/references/agent-hosts.md`
for the selected agent home, native identity and required runtime setup.

Use `$sdlc-commit` in Codex, `/sdlc-commit` in Claude Code, or
`/skills:sdlc-commit` in the Claude plugin. Dollar-prefixed skill examples
refer to the same named skill on either host; use the native invocation syntax.
Preserve the declared invocation policy, approvals and workflow ownership.
Use available native tools; an unavailable required capability is a blocker,
never permission to bypass a guard or claim unobserved behavior.

## Coordinator Invocation Boundary

This skill requires verified workflow context from the active Agentic SDLC
coordinator. Before acting, verify the selected project, active run, phase and
coordinator ownership through the workflow's existing state helpers. Without
that evidence, return without mutation; a skill mention or automatic selection
is not workflow authorization. In Claude Code this skill is hidden from the
public command menu but remains available to the verified coordinator.

## Purpose

Seal and promote one completed feature locally without pushing.

## When To Use

- A feature passed validation, tests, and evaluation.
- The SDLC loop needs a local commit checkpoint before UAT or PR creation.
- A follow-up feature fix has fresh evidence and needs its own local commit.

## When Not To Use

- Do not use for ordinary local commits outside Agentic SDLC; use `commit`.
- Do not use to push; use `commit-push` only when explicitly requested outside this SDLC local-commit path.
- Do not use to create or merge PRs.
- Do not use before evidence passes.

## Inputs

- Current feature ID.
- Validation, test, and evaluation evidence.
- Changed files.
- Current branch.
- Execution coordinator, integration branch/worktree, base SHA, recorded
  integration SHA, wave results, and cleanup inventory.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- `../worktree/references/workflow-contract.md` for execution lifecycle operations.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- Git status and current branch.
- Feature design and requirement IDs.
- Evidence files.
- PreToolUse policy expectations.
- The execution-plane reference owned by `sdlc-prepare-execution` and current Git
  worktree/ref/ancestry state.

## Writes

- One final integration commit when validation/docs/alignment left changes.
- Fast-forward-only promotion of the named project feature branch.
- Non-force removal of the verified integration worktree and branch.
- `evidence/<execution-id>/commit.md`.
- `permissions/commit-authorization.json`, immediately before the commit, with
  a short expiry and branch scope.
- State transition to `committed`.

## Process

- Use `assets/templates/commit.md.template` for commit evidence.

1. Verify every wave is canonically satisfied, including recorded supersession,
   worker commits and ordered merge commits are reachable where required, and
   cleanup is complete or explicitly permitted as protected historical retention.
   Verify validation, tests, evaluation,
   documentation, and spec-alignment evidence all refer to the current
   integration lineage.
   An earlier canonical authoring checkpoint is only a validation candidate;
   it does not satisfy this phase. Its fresh candidate validation must pass, and
   all applicable pre-commit repair gates must precede final sealing/promotion;
   the commit gate follows promotion and verified cleanup in step 6. Keep those
   checkpoints and the original wave receipts intact.
2. Verify the integration worktree identity and that its HEAD equals the
   coordinator's recorded tip. Verify private run state is outside the repo and
   no secret is staged.
3. Run the private helper `seal-feature` with final evidence and a concise
   `FEAT-*`/`REQ-*` message. It creates at most one final integration commit and
   records the new exact tip. Do not squash, amend, or rewrite worker/merge
   history.
   TDD and final seal owners use explicit Git whitespace cleanup and verify the
   full committed message against recorded intent before publication. Hooks
   remain enabled; a substantive message rewrite blocks publication while
   retaining the commit and intent for diagnosis. Do not amend or reset it.
   For factory execution, first use `composition-finalize` to freeze the candidate
   while it remains integrated, then `composition-prepare` and
   `composition-validate` against the captured aggregate HEAD. Seal only after
   these exact checks pass. Failed composition uses counted retirement and the
   existing corrective plan or counted retry; never reopen a sealed execution.
4. Verify the original project checkout still has the recorded named base
   branch, exact base HEAD, and a clean status. In unmanaged mode, re-resolve
   the symbolic remote default and require its branch and HEAD to equal the
   recorded default identity. In managed-child mode, verify only the exact
   recorded local child identity; do not fetch or consult a remote default.
   For factory execution, the exact predecessor is the composition receipt's
   aggregate HEAD, which may include independent completed slices after the
   incoming candidate was allocated. Keep the candidate's original base intact.
5. Run the private helper `promote`. A common-Git-directory lock covers the
   exact branch/base precheck, `git merge --ff-only` to the sealed tip, and
   postcheck. It then unlocks and removes only the clean registered integration
   worktree before deleting its ref with
   `git update-ref -d <ref> <exact-promoted-tip>`.
6. Only after `promote` reports `done`, record the promoted SHA and verified
   cleanup result, distinguishing permitted protected history from active writers in structured commit evidence. Bind it to the clean project
   checkout HEAD on the recorded base branch and verified absence of the
   integration worktree and branch. Advance any repair revalidation cursor
   with that evidence, then move state to `committed`.

This phase promotes only the inner execution. For an automatic outer,
`sdlc-start` retains the lease through separate aggregate acceptance, exact
source promotion and cleanup using `automatic-projects.md`. For a manually
supplied outer, final alignment, UAT and documentation permit lease release;
`sdlc-start` then returns the primary path and `$worktree integrate <generated-name>`
for the existing explicit external integration owner. Never turn inner promotion
or lease release into unobserved source-integration proof.

For a document program with accepted `local-promoted` completion, return the
finished slice to `sdlc-start` for `admit-delivery` and `complete-local`. This
receipt permits the next local slice; it does not finish the whole program or
release the outer lease. Remote completion retains its protected delivery owner.

`permissions/commit-authorization.json` remains the guard for an explicitly
operator-visible raw `git commit`. Normal Agentic SDLC sealing and promotion use
the private transition helper and action-scoped execution state.

## Idempotency

- If the feature is already sealed or promoted at the recorded SHA, verify and
  resume without creating another commit or promotion.
- If Git committed before coordinator publication, recover only the exact
  journaled intent, full normalized message and direct-parent commit, retaining
  cleanliness and scope checks. Preserve indentation, Unicode and comment lines.
- If new fixes are required after sealing, route back to the responsible phase
  and require a new plan/execution decision; do not amend or widen the sealed tip.
- Do not amend previous commits.

## Failure Handling

- Dirty unrelated files map to a blocker.
- A default branch in unmanaged mode maps to `POLICY_BLOCK`.
- Missing evidence maps to workflow blocker.
- Hook denial maps to `POLICY_BLOCK`.
- For operator-visible raw `git commit` only, missing or expired
  `commit-authorization.json` maps to `POLICY_BLOCK`. Normal private sealing
  and promotion use their action-scoped transition authority, not this file.
- Moved/dirty project or integration state maps to `PROMOTION_BLOCKED`;
  non-fast-forward ancestry maps to `PROMOTION_FAILED`; unsafe retained
  resources map to `CLEANUP_BLOCKED` without force removal.

## Must Not

- Push.
- Create PRs.
- Merge.
- Commit local run state.
- Commit secrets.
- Commit from default branch.
- Commit incomplete features.
- Rebase, squash, amend, cherry-pick, force-delete, or promote a different SHA.

## Completion Criteria

- Final integration commit exists or a clean no-op is justified.
- Commit message references feature and requirement IDs.
- Commit evidence records worker, merge, final, and promoted hashes plus cleanup.
- Feature state is `committed`.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` is the sole semantic, schema, and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner.
- Keep run state, plans, evidence, steering, screenshots, and transcripts under `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- When an active run exists, select the exact execution through the phase owner and reload its latest
  checkpoint before changing phase or writing evidence; never swap global selection.
- Use execution-keyed state for independent factory candidates under the shared
  run policy; retain one aggregate writer and each slice's frozen wave barriers.
- Classify every failure before retrying or routing backward.
- Use MCP servers for browser, GitHub, internal docs, Slack, Confluence, Jira, and other external systems when they are available and appropriate.
- Treat hooks as invariant guardrails only; do not make hooks orchestrate the workflow.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

## Output Contract

Return a concise result with:

- Scope handled and current `REQ-*` or `FEAT-*` IDs.
- Files or local state written.
- Evidence created or checked.
- Failure classification and next recommended skill when blocked.
- Confirmation that private SDLC state was kept out of committed project files.

## References

- Use `assets/templates/commit.md.template` when creating the corresponding artifact.
