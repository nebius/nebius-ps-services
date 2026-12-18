---
name: merge-pr
description: "Use only when explicitly asked to complete an ordinary GitHub PR via local review-pr and a protected GitHub Actions merge; verifies exact head, checks and result. Agentic SDLC is excluded."
disable-model-invocation: true
---

# Merge PR

## Help

For `$merge-pr --help` or `$merge-pr -h` (including native Claude forms), return concise help and stop before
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

Use `$merge-pr` in Codex, `/merge-pr` in Claude Code, or
`/skills:merge-pr` in the Claude plugin. Dollar-prefixed skill examples
refer to the same named skill on either host; use the native invocation syntax.
Preserve the declared invocation policy, approvals and workflow ownership.
Use available native tools; an unavailable required capability is a blocker,
never permission to bypass a guard or claim unobserved behavior.

## Purpose

Merge a GitHub pull request only after explicit merge intent and final
readiness verification. Report the merge outcome, remote destination proof, and
result-commit CI and configured Pages publication separately.

## Use This Skill For

- Merging a specific GitHub PR by number, URL, or current branch.
- Completing a release-prep flow after `create-pr` opens or reuses a PR.
- Verifying checks, review state, mergeability, base branch, and head SHA
  immediately before merge.
- Merging with a selected protected method: `squash`, `merge`, or `rebase`.
  Merge queues are unsupported by this built-in-token path.

A completed local SDLC run may release a verified final delivery checkout for
this ordinary workflow after a separate publication/merge request. This does
not authorize merging an active SDLC slice. Remote branch deletion after merge
does not authorize deleting or rewriting local branches or managed worktrees.

## Inputs Accepted

- PR number, PR URL, or current branch PR.
- Optional `--merge-method squash|merge|rebase`; default `squash`.
  A required merge queue stops for a maintainer.
- Optional `--wait-for-result` waits for exact-result CI and configured Pages.
  Default completion is confirmed merge plus destination containment.
- Optional `--delete-branch`; default is to keep the branch unless the user or
  calling skill explicitly asks to delete it.

Public usage: `$merge-pr [<PR-number|PR-URL|current-branch>]`
`[--merge-method squash|merge|rebase] [--delete-branch] [--wait-for-result]`.
`-h, --help` shows help only. No additional public flags.

## Required Reads

For workflow execution, read [completion verification](references/completion-verification.md)
before the merge attempt. Read create-pr's checkout-completion reference for
inherited checkout policy and outer-owner completion. Also read [Actions protocol](references/actions-protocol.md)
for local review evidence, trusted dispatch and setup prerequisites. It owns the GitHub queries, evidence rules, bounded
polling, CI conclusions, and branch cleanup. Help requests stop before this read.

## Issue closure

For an issue-linked PR, read `../worktree/references/issue-resolution.md` and
`review-pr/references/pr-lifecycle.md` from the installed sibling skill.
Before merge, verify the intended closing set against current issue scope and
current-head resolution evidence. Mere references are insufficient. Stale managed
references route through create-pr's existing preparation owner; preserve human
content and reconcile conflicting closing keywords or links. GitHub owns native
closure on default-branch merge. After confirmed merge, independently read the
intended issue states and report closed/open/unverified separately from result
CI. Under explicit lifecycle or enrolled policy authority, use the shared
contract's verified explicit closure fallback if native closure leaves a resolved
issue open. Preserve later human reopening/scope changes. Never reopen issues
after CI failure or infer publication/merge authority from a plan or receipt.

## Enrolled automation repositories

Before the workflow below, check live repository enrollment and read
[automation authority](references/automation-authority.md). An enrolled repository
uses its shared Actions controller for every merge request, including requests
from a laptop. The controller's standing policy is the merge intent for eligible
PR events. Local skills do not issue competing approvals or merge calls. The
ordinary un-enrolled protocol below does not run in that profile.

## Workflow

1. Confirm explicit merge intent, including delegated combined create/review-and-merge
   or complete publication intent. Plain create-pr/review-pr does not authorize
   this step. Exclude active Agentic SDLC and propagate publication preparation-only,
   help and report-only restrictions. A request to review and merge authorizes
   this full sequence without routine reconfirmation. Dependabot, including
   major updates and Docker, follows the same operator-initiated review and repair
   path. No scheduler starts local review. Freeze host/repository/default/PR identity.
2. If already merged, skip effects and verify that exact operation's result.
   Otherwise require a non-draft, live-default target with separately bound
   base/head repository identities, including eligible forks. Invoke
   local review-pr as a parent-owned coordinator for **every unmerged PR**, even
   with an existing passing attestation. It must not re-delegate merge-pr.
   Reuse code analysis only within this root operation at unchanged exact
   head/base; always refresh GitHub identity, checks, threads, human objections
   and mergeability. An already-merged observation never starts repair work.
   Begin the canonical create-pr grant before effects, including zero-repair
   remote-only merges; do not materialize a local PR branch without need.
   Delegate safe repairs to create-pr's private preparation handoff; do not
   mutate branch history here. Unsafe findings and human objections stop.
3. Require review-pr contribution/compatibility and per-project spec assessments.
   It calls maintain-project-specs after safe repairs; do not create a second
   spec writer or review loop here. Wait for applicable current-head CI, synchronize/review again when default
   advances, and freeze the exact head/base and COMMENT review ID. CI alone is
   insufficient. The broker authorizes configured numeric operator IDs only.
   PR readiness has a fixed 86,400-second (24-hour) budget. Reuse the publication caller's
   checkpoint deadline when present, even when shorter; repairs and refreshed
   gates never reset it. An explicit user continuation may start a new ordinary
   observation attempt; record the prior outcome and new deadline, retaining the
   original receipt, grant and targets. Release callers retain their own resume rules.
   Carry the original receipt, grant and targets through review/repair handoffs;
   only the completion owner closes the grant at its selected final boundary.
   If a publication caller already bound its head, return any refreshed head and
   review evidence to that owner for guarded checkpoint reconciliation before
   dispatch. Keep the caller's completion task active through this handoff.
4. Follow the Actions protocol to dispatch the trusted default-branch broker.
   A read-only job independently admits the exact review/base/CI and uploads its
   intent before effects. The write job validates that receipt, approves as
   github-actions, rechecks and requests direct protected async merge with
   `bypass_rules: false`. Required queues stop before approval. Unsupported
   workflow-file permissions stop for a maintainer; no App/PAT/bypass fallback.
5. Dispatch/HTTP acceptance is pending, not merged. Reconcile authoritative PR
   state after errors before any retry. Wait at most 86,400 seconds with 30-second
   polls; retain the caller grant on timeout and return the exact resume identity.
   Externally queued PRs may be observed read-only, never enqueued by this skill.
6. After actual merge, immediately record its authoritative result through the
   outer create-pr owner and verify containment in the live destination history.
   The default completion boundary is confirmed merge plus containment. Report
   result CI and Pages separately as pending, failed or verified; GitHub continues
   them independently. Do not wait for these jobs merely to return merge success.
7. Only with `--wait-for-result`, observe the read-only completion helper until
   exact-result CI and configured Pages settle, using the fixed 86,400-second
   deadline from first merge or an inherited caller deadline. No rerun resets it.
   Publish-release instead owns service-specific qualification and never passes
   this flag merely to wait for unrelated CI or Pages. Retained historical bindings do not
   authorize this ordinary merge path.
8. Return the recorded merge and containment evidence for guarded outer local
   completion. Ordinary completion refreshes an eligible default branch even
   when another clean linked worktree has it checked out. Report the local
   update, already-current SHA or skip reason separately from the merge.
   Pending asynchronous CI does not keep an ordinary merge grant open.
   If the user changed branches or added work, preserve it: report the remote
   merge success and a distinct local-completion blocker rather than switching,
   overwriting or falsely closing the grant. Nested calls never finalize alone.
   Delete branches only after valid closure and explicit deletion intent.

Additional live/cloud/UAT campaigns are opt-in for ordinary merge. A request to
merge does not waive required CI, code review, known failed trials, unresolved
objections or cleanup. Required deterministic/native CI remains mandatory.

## Guardrails

- This skill is separate from `sdlc-merge-pr`; do not write Agentic SDLC run
  state or SDLC authorization files.
- Do not merge without explicit merge intent from the user or a calling skill
  that already has explicit publish/complete authorization.
- Never fall back to direct CLI merge, PATs, bypasses or delayed auto-merge.
- Do not merge with failing, cancelled, timed-out, missing-required, or
  unknown required checks.
- Do not dismiss or ignore unresolved requested changes.
- Do not delete the branch unless `--delete-branch` was explicitly requested.
- Do not rerun or dispatch unrelated CI, requeue a removed PR, undo a merge, or expand
  credentials/permissions to repair verification. Report the exact limitation.
- Missing checks, empty API responses, or access errors never establish that
  post-merge CI is not configured. Unknown applicability remains unverified.
- Do not modify files, create commits, rebase branches, or push branch updates;
  use `review-pr` or `create-pr` for those jobs.

## Review Workspace Boundary

Every nested review preserves the caller checkout, index, files and local refs.
Read the `private-review` reference from the installed create-pr skill before
checkout-dependent review or repair. Carry the original grant and returned
execution manifest through repair/publication handoffs; never require local
adoption of a repaired PR head. Parent effects retain their separate authority.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

## Output Contract

Return:

- PR number, URL, host, base repository, and target branch.
- Merge method used, or queue-configured/unknown when not independently known.
- Head SHA guarded by the async merge API `sha`, review ID and broker run; for an already-merged observation,
  state that no guarded merge command was issued in this invocation.
- Checks/review/mergeability status verified.
- Merge outcome and timestamp, queue-entry evidence and observation time, or
  exact blocker; do not collapse these into one generic success claim.
- Resulting commit SHA; destination verified/failed/unverified/not applicable,
  observed target tip, observation time, and comparison evidence.
- Post-merge CI and configured Pages outcomes, exact checked SHA, applicable checks/run links and
  actual conclusions, skipped/neutral disclosures, outstanding checks, and
  observation start/deadline when waiting or timing out.
- Final checkout and each local branch update or explicit preserved-history skip.
- Whether the grant remains open and branch deletion was requested/performed.

For example, `merged; destination verified; CI failed` is a valid report.
`queued` is not a completed merge for release-publishing callers. Incomplete
verification is not permission to proceed as though every outcome passed.
