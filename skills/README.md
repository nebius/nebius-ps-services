# Skills

Reusable engineering procedures for Codex and Claude Code. Install the complete
catalog as the Nebius Platform Services native plugin; no cloud service or background daemon is
required for local software delivery.

Implement measures delivery against the authorized design and checks the
integrated candidate before final release. A manually supplied design can gain
mapped requirements while retaining the author's original text. See the
[design-driven dispatch procedure](implement/references/task-dispatch-loop.md).

Use `$implement --continue --takeover` in a new session after an in-place
restart. The receiver verifies the released checkout and preserves later commits
on the same branch. See [handoff checks](implement/references/checkpoint-handoff.md#restart-and-human-commits).

Use `$implement --continue` to [release paused work](implement/references/ready-queue.md#release-paused-work)
and resume implementation. The lead clears resolved holds and pursues independent
work while remaining prerequisites are addressed.

Implement retains long-running queue history in private immutable segments
while its existing owner keeps a bounded current projection. Revisions, retry
budgets, planner obligations and takeover roots survive archival; no new service,
cap increase or dispatch authority is introduced. See the
[queue history contract](implement/references/ready-queue.md#immutable-history-and-bounded-current-projection).

## Develop a change

1. Choose one change that can be reviewed and shipped together. From its project
   folder, enter `$skills:create-branch` in Codex. From `services/vpngw`, for
   example, the generated branch looks like `vpngw-k7m2x9pq`. For an exact
   branch name, add `--branch fix/nebius-vpngw-343234`.
2. Open the printed worktree in a new terminal or editor. For a VPN task, start
   the agent in **`services/vpngw` inside that worktree**. For an accepted plan,
   enter `$skills:implement` with “Implement the accepted plan and deliver
   the completed changes to this feature branch.” Implement verifies the result
   in the recorded worktree. Use `$skills:implement status` to inspect delivery.
3. After the verified handoff, enter `$skills:create-pr` from that same worktree. Verify its base,
   head and PR number. One PR covers the complete branch diff.
4. Enter `$skills:review-pr 123` with that PR number. Resolve required findings
   and check CI on the current head. Once review passes, enter `$skills:merge-pr 123`.
5. Check the automatic local default refresh. If it was skipped, resolve the
   reported reason and run `$skills:update-branch` in the default checkout.
6. In the finished task worktree, enter `$skills:worktree --delete` to reclaim
   its disk space and delete its local branch. If cleanup lists local files,
   save or move them and retry. Start the next task from the printed surviving
   project folder. Two independent VPN and cxcli fixes each get a worktree and
   a PR. A VPN feature that needs a cxcli change and shared tests can ship in one PR.

Move between worktree directories or keep both open in separate terminals.
Enter the skill commands above in the agent prompt. In the Claude plugin use
`/skills:create-branch`, for example. Use `$skills:create-branch --no-worktree`
for an in-place switch in a clean primary checkout.

## Local software delivery

Use `$skills:implement --deliver [project-folder]` for a
[local milestone](implement/references/milestone-delivery.md). It finishes
started work, verifies integration on the recorded feature branch, retires
only verified task worktrees and pauses the remaining plan. Add `--takeover`
after `--deliver` to acquire a different active session's task cooperatively.
Resume after verified release with `--continue` in the same session or
`--continue --takeover` in a new one. A new feature branch after a squash
needs evidence of the delivered content. Publication remains separate.
Before the first milestone, a previously reconciled feature branch requires
the task's recorded merge of both histories and an independent clean baseline.
Delivery verifies older macOS worktree registrations against their original
grants and records the current directory identity for cleanup.

Unfinished drafts receive [reviewed handoff plans](implement/references/milestone-delivery.md#review-unfinished-contributions).
The lead verifies recovery before cleanup. Held proposals can accompany
verified delivery with concrete unblock steps. Continuation checks affected
inputs and reuses current plans.

Implement [investigates blocked work](implement/references/implementation-loop.md#resolve-blocked-work)
before parking it. It repairs in-scope prerequisites and verifies the original
behavior before resuming dependent work.
Necessary dependency downloads remain in scope across takeover. A previous
offline test does not impose an offline requirement on later work.

Use `$skills:implement --test-in-container` or add `--test-in-container` after
`--continue` or `--continue --takeover` for [disposable package or source
checks](implement/references/implementation-loop.md#optional-container-testing).
The option explicitly selects `test-software-in-container` and keeps live
deployment separate.

Before exiting an active Implement task, use `$implement --checkpoint` and wait
for its safe-to-exit report. In the same native session use `$implement --continue`.
A different session uses `$implement --continue --takeover` from the same project;
private handoffs retain native session identity, isolated
worktrees, evidence and limits. [Checkpoint pauses](implement/references/checkpoint-handoff.md#scope-of-handoff-restrictions)
expire for the verified owner on explicit resumption. Preserve applicable
constraints and recheck missing evidence. No commit or background service is introduced.

Use `$implement [request]` for ordinary brownfield changes. The selected project,
from an explicit folder or the invocation working directory, stays in isolated
Git worktrees. Authorized changes outside it go directly into the checkout
where the session started, including skills and sibling projects, while preserving concurrent
edits and staging. Its [coding guidance](implement/references/implementation-loop.md)
is self-contained. Load engineering guidance only when the task needs it.
All current skills and CI use retained owners. SDLC skill calls are rejected.
Worktree's [shared hooks](worktree/README.md#shared-hooks-after-sdlc-retirement)
still protect commit records and active work without resuming archived runs.
They recognize the exact current-branch query and
[bounded Implement source searches](worktree/assets/hooks/README.md#read-only-inspection)
alongside other reads. Run actual transactions separately through their owner.

The `sdlc-*` workflow is deprecated and removed from this catalog; complete
source folders are retained in an external backup. Historical contracts are
kept for reference, not as supported invocation instructions.

A pre-tool denial applies to the attempted call. The heartbeat state and
recorded lifecycle reason show whether the planning and implementation
pools have paused.

Implement's Codex queue targets ten genuinely ready queued coding tasks, including
prepared serial work. It admits up to four planning workers and sixteen
implementation workers, including reviewers: twenty managed workers plus one
lead, configured total twenty-one. Fresh native capacity and host resources may
impose lower limits; these are ceilings, not reserved shares. Scan beyond the
current slice and do or queue a concrete preparation/unblocking action for a real
shortfall instead of inventing tasks. A lightweight
Python standard-library module stores task references and attempts under the same
progress/dispatch heartbeat owner. The native lead supplies a fresh complete
roster and native open-handle inventory, then reserves before spawning or
reactivating a worker. Missing or stale native capacity blocks new claims; a
quiescent open handle still consumes a native slot. The queue does not
intercept all native calls. Independent preparation may overlap accepted slices
on frozen inputs, while integration and acceptance stay serial. See the
[ready-queue procedure](implement/references/ready-queue.md).
The lead can explicitly retire an obsolete settled coding or review proposal
with pinned decision evidence. Retirement preserves its original result,
attempts and budgets; it grants no acceptance or dependency credit. Genuine
revalidation uses a real new attempt, and planning keeps its existing decision
workflow.
Selected-project writing workers use separate worktrees. Outside-project workers
receive disjoint human-checkout paths; overlapping edits are serialized. Long
checks freeze only their validation candidate. Selected-project delivery retains
its existing authority; outside-project edits are visible as work proceeds.
No SQLite installation, background scheduler, cloud fleet or user configuration
is required. `continue` and `status` use the private lead checkpoint; they do not
restart a retired runner. Each accepted combined slice is locally committed
through the existing scoped commit owner, promoted to a clean persistent owned
baseline, then that slice's ephemeral worktrees/branches are safely retired.
Prepared work is reconciled against the current accepted base before integration;
unrelated isolated preparation need not stop. Final human delivery and retirement
of the task baseline remain separate. Unknown data or consumers hold cleanup; other-project work survives.

Implement progress starts with a fresh laptop/workstation date, local time, time
zone and UTC offset; unavailable clock data is explicit, and a remote clock is
never mislabeled as the laptop clock. Eight concise fields follow in order.
**Work this interval**, **Done**, **Number of active workers**,
**Current issues**, **Parked issues**, **Current Task**, **Next Task**, and
**Any help from you needed**. Lead with confirmed coding starts and accepted
coding results since the previous report, even after workers finish. Separate
planning, retries and review. Label missing evidence unknown. Done starts with
the accepted plan's named completion unit, current status counts and known
unfinished versus unassessed work. Include progress since the last report and the
current stage's next unmet condition. Unassessed does not mean no implementation;
partial components and historical rollups do not establish complete acceptance.
A percentage requires a current, fully assessed finite scope and measures units,
not effort or time. Field three shows planning active/charged/4, implementation
active/charged/16 including reviewers, lead 1 and total active/charged/21, plus
the effective native total ceiling and observed open-slot usage. Charged includes
unresolved reservations; active counts reflect current work. Label stale counts
unknown. A native total ceiling of seventeen admits at most sixteen workers
jointly, irrespective of unused pool headroom. Show queue depth only for explicit
queue diagnostics. Report a preparation gap only when available workers are
demonstrably waiting for eligible work to be prepared. Include the constraint
and next action. Listed task IDs carry `[parallel]`
or `[serial]`; planning and review helpers never fill the coding buffer.
Queue status also exposes bounded history-storage usage and cleanup headroom.
The existing owner deduplicates repeated cycle rows while preserving every
logical receipt and enforcing separate encoded and decoded byte limits.
The decoded limit is 32 MiB; the 4 MiB encoded limit, task and receipt caps,
and cleanup reserves remain independent bounds on continuation.
Storage pressure prevents dispatch while genuine readiness remains visible;
the lead preserves all history and reports the specific hold.
Report at substantial milestones and on request. Periodic reports use the combined
Codex heartbeat below, defaulting to 30 minutes; without supported delivery, use
ordinary execution opportunities about every 30 minutes. Omit routine proof
inventories and unrelated resource thresholds; add no reporting tracker, runtime or mandatory
audit. Queue readiness remains separate from
accepted product completion. See Implement's [progress rules](implement/references/implementation-loop.md#lightweight-progress).

Preserve dirty files, staging, branch changes, candidates, acceptance and consumed
budgets. A one-off handoff first stops the old owner, then records retained
evidence and outstanding work. Historical databases and journals remain evidence,
not an automatic fallback. Scoped local slice commits use accepted Implement
authority; remote publication remains separately authorized.
An already frozen history merge and its separately allocated necessary repair
can remain within one open logical slice. The preparatory history commit does
not count as accepted progress or authorize promotion; final candidate checks
and the existing delivery/cleanup barrier still apply.

A stale ordinary registration may preserve its exact contribution with a
normal-hook preparatory commit, followed by a distinct current-base integration
allocation. Keep the old registration immutable and qualify the combined result
before product acceptance. See the [stale-contribution procedure](implement/references/worktree-cleanup.md#stale-registered-contribution-followed-by-current-base-integration).

Reuse standing user permission for same-repository skill fixes and behavior
changes, local acceptance commits and scoped reinstallation without repeated
confirmation. Selected-project edits stay isolated; authorized outside-project
edits belong in the human checkout. Finite commit ownership, explicit limits and other
action scopes remain enforced.

The session reporting hook is report-only on supported events, with bounded safe text,
staleness checks and sixty-second per-session deduplication. It never reconnects
a workflow, dispatches work or sends desktop popups. An idle native session has
no guaranteed message or autonomous wake. The lead continues active work and
checkpoints interruptions honestly.

Explicit Implement start/continue on Codex arms one combined progress and dispatch
heartbeat at thirty minutes by default; a natural-language request may select an
integer from 1–60 minutes for both obligations. At an active safe boundary it prompts the lead to
review live capacity, prerequisites and resource admission, refill coding tasks
and dispatch eligible work or explain why none fits, issue one eight-field progress report from the same
observations, then acknowledge the current token. The hook never
launches workers or wakes an idle conversation. Pause, cancel, checkpoint,
completion and native interruption disarm it; compaction preserves its owner.
Claude heartbeat and queue support are unavailable; ordinary lead work remains
available without native queue-enforcement claims. See the
[private lead procedure](implement/references/dispatch-heartbeat.md) for native
trust, start/review/stop and proof boundaries. Keep no competing reporting clock;
discard consumed tokens and reconcile uncertain report/dispatch effects before
retrying. On every implementation start or continuation the lead reviews the
assigned project's nested design documents, binds the accepted criteria to
the queue and dispatches eligible work as soon as capacity is available. At
voluntary Stop the shared Codex arbiter asks for the next outstanding action
in the same generation. A reviewed resume can enroll the first criteria after
a preliminary scope review. Changes to an accepted prerequisite's criteria
hold dependent tasks for review. See the [task dispatch loop](implement/references/task-dispatch-loop.md).

See [Implement](implement/README.md) and
[historical runner contracts](docs/history/local-runner-contracts.md).

## Table of Contents

- [Skill Catalog](#skill-catalog)
- [Using Skills in Codex and Claude](#using-skills-in-codex-and-claude)
- [Skill Details](#skill-details)
- [Source Hook Catalog](#source-hook-catalog)
- [Plugin Installation](#plugin-installation)
- [Ordinary PR and publication completion](#ordinary-pr-and-publication-completion)

## Skill Catalog

The catalog contains 61 flat skill folders with shared execution instructions,
native invocation controls, and separate standard, host and distribution checks.
Stateful workflows use the selected host's private home, identity and hook
adapters. Read the [executing-agent contract](global-context-management/references/agent-hosts.md)
before stateful operations. Required tools and permissions remain prerequisites;
a missing capability is reported explicitly.
`config-codex` configures Codex; `config-claude` configures Claude using its
native instructions, settings and roles. Installing either skill does not apply
personal configuration.

Skills are engineering
guidance, not separate agents or execution owners. Optional workers receive
exact ownership and checks; the lead preserves candidate history, reviews
results and serializes integration.

The [catalog alignment report](docs/agent-portability-alignment.md) records each
skill's preservation inventory and static, installation and runtime evidence.
Skills-only copying does not register hooks or prove model activation.

The `Invocation` column reflects Codex `agents/openai.yaml`. Claude uses shared
frontmatter: explicit public skills disable model invocation.
Plugin invocation uses `/skills:skill-name`; local Claude skills use
`/skill-name`. Codex examples below use `$skill-name`:

- `Implicit allowed`: Codex may select the skill when the prompt matches.
- `Explicit only`: invoke the skill directly with `$skill-name`.

### Alignment and Authoring

| Skill | Invocation | Description |
| --- | --- | --- |
| `align` | Implicit allowed | Project-wide alignment and changed-scope quality gates across code, wiring, tests, CI, CLI/help, config, documentation, workflows, project skills, report-only child code review, lint/syntax, and security. |
| `align-skill` | Implicit allowed | Align existing or scaffolded Codex or Agent Skill folders with lean progressive disclosure, precise trigger boundaries, safety review, target-specific evals, and tiered evidence. |
| `brainstorm` | Implicit allowed | Explore ideas in chat with relevant source-ranked project, repo, skill, internal, vendor, bounded research for unresolved source conflicts, and advisory design-skill context before implementation. |
| `code-review` | Implicit allowed | Neutral findings-first review of local code; direct `$code-review` runs fix safe scoped findings and validate them with focused repository-native proof, while implicit and nested runs remain report-only. |
| `create-document` | Implicit allowed | Create documents, performance feedback reports, resumes, portfolios and presentations in PDF, portable HTML, DOCX, PPTX and Markdown, with exact page counts and render verification. |
| `create-learning-course` | Explicit only | Create public-safe HTML textbooks with linked topics, practical quizzes, collapsible answers, visible tips and optional lab guides. |
| `global-context-management` | Implicit allowed | Keep complex tasks focused with durable state, concise context, authorized read-only helpers, validation and risk review. Repair encountered repository-owned skill, hook or helper defects at source, install and continue authorized work, including small tasks. |
| `research` | Implicit allowed | Senior-engineer due diligence on one focal subject or disputed claim, with relevant internal context first, vendor verification, alternatives, and bounded findings for an owning decision. |

### Local Setup and Information

| Skill | Invocation | Description |
| --- | --- | --- |
| `agent-nebius-auth-diagnose` | Implicit allowed | Resolve an explicit or config-owned default-profile Nebius project and diagnose agent-auth or hook failures without mutation. |
| `agent-nebius-auth-setup` | Explicit only | Converge one service account, one exact-permit group, project-bound auth, or a bounded local-repair lease. |
| `attach-ubuntu` | Explicit only | Launch or reuse a disposable Ubuntu Docker container for the current project and best-effort open it through VS Code Dev Containers. |
| `code-info` | Explicit only | Produce read-only project descriptions and code statistics for local folders or GitHub repositories without changing files. |
| `jira-report` | Implicit allowed | Report one person's dated Jira involvement, including Participants additions, through an existing MCP connection; filter by user, start date and title text, with ticket number, title, latest involvement date and current status. |
| `config-claude` | Explicit only | Reconcile native Claude instructions, settings, roles, shared hooks and private task state; preserve personal configuration and offer selected MCP integrations, including Nebius Docs, and recovery. |
| `config-codex` | Explicit only | Configure a public-safe local Codex home setup, including global policy, selected MCP integrations such as Nebius Docs, hooks, task-state layout, custom read-only agents, owner-correct repo-guard recovery, and validation. |
| `install-plugins` | Implicit allowed | Install, inspect, update or remove native plugins from local or remote marketplaces, including packaged skills, hooks and MCP configurations. |
| `install-grafana-mcp-for-nebius` | Explicit only | Install Nebius Grafana MCP with a pinned human CLI profile, private identity binding, protected token cache, and enforced read-only tools. |
| `diskspace-freeup` | Explicit only | Inspect and reclaim proven disposable local storage on macOS and Linux; protect projects, MCP tools and agent history. |
| `nosleep4mac` | Explicit only | Converge one per-user macOS LaunchAgent that keeps the logged-in Mac awake on AC power, including while its screen is locked. |

### Git, Pull Requests, and Publishing

| Skill | Invocation | Description |
| --- | --- | --- |
| `github-report` | Implicit allowed | Report contributor activity and shared backlog, or rank merged-PR authors by LOC Modifications; support owner/repository scope, user filters and top K with explicit coverage limits. |
| `commit` | Implicit allowed | Create one local commit with task-scoped safe retries for the complete repository diff; reports receipt-capture failures, stages with repo-root `git add -A` inside the exact transaction and never pushes. |
| `commit-push` | Implicit allowed | Commit all current feature-branch changes with safe no-commit retries and push the branch to `origin` without opening a pull request. |
| `create-branch` | Explicit only | Create a task worktree from the fetched default. Use `--no-worktree` to switch the primary checkout. |
| `create-pr` | Explicit only | Create or reuse GitHub pull requests and continue validated repairs across frozen targets with recorded synchronization and explicit task closure. |
| `merge-pr` | Explicit only | Merge a ready GitHub PR without admin bypass; verify result ancestry, explicit result CI and configured Pages publication. |
| `publish-helm` | Explicit only | Publish an OCI Helm chart end to end: prepare release changes, PR/merge, tag, wait for workflow, verify the chart, and report the result. |
| `publish-image` | Explicit only | Publish a container image end to end: prepare release changes, PR/merge, tag, wait for workflow, verify image tags/digest, and report the result. |
| `withdraw-release` | Explicit only | Withdraw a selected GitHub release; remove mutable assets or warn that immutable downloads remain, preserving the page and tag. |
| `publish-release` | Explicit only | Publish a GitHub Release in one resumable invocation: commit current work, locally review/fix its PR, use protected Actions merge, tag and verify assets. |
| `github-issues` | Implicit or explicit | Assess/triage product issues; save requested plans or close justified issues within requested effect authority. |
| `review-pr` | Explicit only | Review a GitHub pull request, fixing safe issues in generic mode. |
| `update-branch` | Explicit only | Update the current clean checkout from origin’s default. Fast-forward the default branch or integrate the default into the feature branch. |
| `worktree` | Explicit only | Create full-repository children from the exact clean local feature branch, integrate and remove managed children, or use `--delete` inside a merged independent task worktree and return to the primary with the printed Codex `/cd` command. |

### Project Engineering

Python testing guidance now separates behavior layers from execution permissions.
`python-project` provides fast hermetic lanes and installed-wheel smoke;
`optimize-pytest` preserves test identities, guards and temporary artifacts while
measuring performance.

| Skill | Invocation | Description |
| --- | --- | --- |
| `ai-agent-design` | Implicit allowed | Classify AI behavior and design provider-neutral agent contracts for authorized context, derived-data lineage, tools, execution isolation, durable recovery, and independently verified outcomes; use `ai-stack` only when a model-backed capability remains. |
| `ai-stack` | Implicit allowed | Consume a frozen four-class AI behavior contract, or mark a stack-only classification provisional, then select bounded model, runtime, durability, interoperability, retrieval, evaluation, safety, and operations components with explicit evidence. |
| `app-stack` | Implicit allowed | Select the smallest justified application technology stack and emit schema-v2 logical component classes and exact technology decisions for approved scaffold handoffs. |
| `apply-security` | Implicit allowed | Advise on, review, and safely remediate security issues across design, implementation, infrastructure, deployment, Helm, Kubernetes, Terraform, CI/CD, shell, and application code. |
| `container` | Implicit allowed | Build, review, harden, troubleshoot, and validate OCI images, Docker/BuildKit workflows, Compose stacks, runtime contracts, multi-platform and GPU containers, and supply-chain evidence. |
| `design` | Implicit allowed | Research software/HTML designs and extract draft packages with `--extract-once`; plan against project docs/code with evidence-checked patterns and bounded decision search; include README hierarchy when relevant. Use `nebius`, `ai-agent-design`, `ai-stack` and `app-stack` for applicable decisions without duplicate selection; use official-first `research` fallback when a specialist is missing. Implement only on explicit request; canonical documents remain with `maintain-project-specs`. |
| `frontend-project` | Implicit allowed | Materialize exact React, TypeScript, and Vite frontend files from fixed decisions, including deterministic candidate manifests and public environment schemas. |
| `github-workflows` | Implicit allowed | Create, review, or standardize GitHub Actions for PR/merge CI, merge automation, reusable workflows, permissions, and release/image YAML. |
| `gitignore` | Implicit allowed | Create or update stack-aware `.gitignore` files with sensible macOS, VS Code, and detected language/tool defaults. |
| `helmchart` | Implicit allowed | Create, review, harden, refactor, lint, template, or standardize Helm charts and chart CI. |
| `linter` | Implicit allowed | Lint and conservatively auto-fix shell, Markdown, and Python files with tools such as `shellcheck`, `markdownlint`, and Ruff. |
| `maintain-project-specs` | Implicit allowed | Classify every direct root prompt, reconcile durable intent and delivery evidence through one canonical requirements/design pair, preserve prose lint while exempting indivisible metadata lines, and migrate or validate specs without gating tools, Stop, or workflow completion. |
| `nebius` | Implicit allowed | Advise on Nebius provider constraints using documentation MCP reads with official-page fallback; build and inspect compute, storage, networking, observability, IAM and API/SDK infrastructure with portable Python assets and bounded inspectors. |
| `nebius-capacity-planning` | Implicit or explicit; quota submission explicit only | Derive Nebius resources from conversation/design docs, compare tenant totals across all regions by default, and save a capacity report. |
| `nebius-audit-log` | Explicit only | Verify caller and tenant audit access, then query explicit resource, actor or tenant scope with bounded, sanitized results. |
| `nebius-grafana-query` | Implicit allowed | Query authorized metrics, logs, dashboards, and traces through human-authenticated Nebius Grafana, returning either ranked reports or bounded structured evidence facts. |
| `optimize-pytest` | Implicit allowed | Measure, review, and safely optimize pytest suite performance with phased evidence, cumulative-cost analysis, and like-for-like validation. |
| `test-live-on-nebius` | Implicit allowed; cloud effects task-scoped | Infer, provision, test and clean Nebius live environments using cxcli first and reviewed SDK adapters; human-console quota requests. |
| `test-software-in-container` | Explicit only | Test project source, optional native agents/skills/hooks with external models, and explicit software lifecycle operations in containers. |
| `project-agent-instructions` | Explicit only | Conditionally render and terminally seal concise selected-project rules from shared-owner specs, including explicit existing-user compatibility intent, with nearest-marker discovery, registry-backed managed-tail ownership, guarded retirement, and fail-closed recovery. |
| `python-project` | Implicit allowed | Scaffold or harden Python projects with one uv and `pyproject.toml`/`uv.lock` workflow, profile-selected dependencies, `src/` layout, tests, and locked CI. |
| `scaffold-project` | Implicit allowed | Own repository topology, exact technology-to-unit binding, per-path routing, candidate validation, digest integrity, validation, and guarded scaffold apply after architecture approval. |
| `shell-scripting` | Implicit allowed | Create, refactor, or review Bash automation with strict mode, safe argument parsing, idempotency, and readable CLI output. |
| `system-design-rules` | Implicit allowed | Evaluate system designs, ADRs, architecture options, APIs, data ownership, reliability, security, observability, scale, cost, and team boundaries with a practical design checklist. |
| `implement` | Explicit only | Deliver to the recorded checkout. Use `--restore-delivery-branch` to recover its recorded branch after a manual pause, or `--relocate-delivery` to move a manually checkpointed task or delivered milestone to a sibling. |
| `implement-test` | Explicit only | Check standalone Implement source and optional installed parity; clean only an existing historical fixture when explicitly requested. |
| `terraform` | Implicit allowed | Scaffold, standardize, or improve Terraform repositories and modules with state guidance, validation, security controls, examples, and CI. |
| `troubleshoot` | Implicit allowed | Trace failures with bounded evidence and causal proof; report blocked state, safe errors, reviewable evidence, actual budget use and concrete operator actions. |

## Using Skills in Codex and Claude

For deterministic explicit invocation, use the exact skill name with a leading
`$` in the Codex chat box, then add the task you want. For example, use
`$align` for this project, `$shell-scripting` to harden a Bash script, or
`$terraform` to scaffold or review Terraform code. Official Codex docs also
describe explicit invocation as including the skill directly in the prompt;
using `$skill-name` remains the clearest repo convention.

In Claude Code, use `/skill-name` for local skills or `/skills:skill-name`
when installed through this repository's native plugin. Dollar-prefixed examples
refer to the same named workflow on either host. Public explicit-only skills
disable model invocation; internal phases remain coordinator-only.

Append `--help` or `-h` to any repo-owned skill for concise, report-only help:

```text
$implement --help
```

Help reports the skill's purpose and invocation policy, shows exact usage for
every public action, and describes every public action, positional argument,
and flag in one concise line. It includes `-h, --help`, says when no additional
public flags exist, never exposes private helper actions or flags, and
identifies internal or coordinator-only skills as having no standalone public
workflow action. It stops after the host loads the selected `SKILL.md`, before
project inspection, additional tools, workflow execution, or mutation. A help
request is not authorization to run the skill's workflow.

OpenAI Codex treats `agents/openai.yaml` as optional skill metadata for UI,
invocation policy, and dependencies. In this repository, every source skill
must keep that file so invocation policy and useful interface metadata can be
reviewed and validated. Skills marked `Explicit only` in the catalog use
`allow_implicit_invocation: false` and should be started explicitly with
`$skill-name`. Skills marked `Implicit allowed` use
`allow_implicit_invocation: true` so Codex may select them when the task
matches their metadata.
`agent-nebius-auth-setup` is explicit-only. Direct invocation authorizes its
bounded canonical convergence, so it does not add a second confirmation prompt
or require a plan digest. Read-only implicit triage belongs to
`agent-nebius-auth-diagnose`.

For structure, the OpenAI portable minimum is a skill folder with `SKILL.md`
containing front matter `name` and `description`. This repository uses a
stricter source-owned standard: `agents/openai.yaml` for metadata and
invocation policy, standard `## Help` and `## Learning Loop` sections, and
optional `references/`, `scripts/`, `assets/`, and `evals/` only when they
serve the skill.

### Prompt Examples

```text
$commit Commit the complete repository diff across every changed project folder on this branch without pushing.

$commit-push Commit all current changes on this feature branch, generate a commit message, push it to origin, and tell me whether the worktree is clean.

$create-pr Create a PR for the current local work, using a new prep branch if I am still on the default branch.

$create-pr Resolve conflicts for the current branch against main, open or reuse its PR, and return the PR URL.

$worktree Create an isolated worktree from my current clean feature branch for the current monorepo project.

$worktree integrate project-fix-trigger-validation-a7c2f9 from the primary checkout; safely commit eligible ordinary child and source dirt before validating the combined result.

$worktree remove project-fix-trigger-validation-a7c2f9 after verifying its exact local integration proof.

$github-issues --issues 123,124 --repo example-org/example-repo

$review-pr Review PR #110 against the base branch, fix safe issues on the branch, and tell me whether it is ready to merge.

$review-pr Review https://github.com/example-org/example-repo/pull/42, resolve straightforward conflicts against main if the branch is writable, and report remaining blockers.

$merge-pr Merge PR #110 with squash after verifying checks, reviews, mergeability, and the head SHA without using admin bypass.

$publish-image --mode complete --tag 1.2.3 --image-name ghcr.io/example-org/example-app prep, PR, merge, tag, wait for CI, verify the image digest, and report the published artifact.

$align-skill Review and standardize skills/foo against the canonical skill structure and official vendor docs.

$align-skill Harden this scaffolded skill folder into a safe, secure, fast Codex skill, then validate it.

$brainstorm Explore this architecture idea, gather the relevant project docs, related skills, internal context, and official vendor docs, and challenge weak assumptions before we implement anything.

$troubleshoot --attempt-limit=10 --time-limit-minutes=180 Diagnose this persistent failure and repair it only after proving the cause.

$create-learning-course Create a public-safe course for engineers learning Kubernetes networking, with linked topics, practical quizzes, worked answers, visible tips, contextual diagrams, linked labs and publication review.

$research Research Kubernetes Gateway API, search internal Slack and Confluence context first if relevant, explain how it works internally, identify limitations and alternatives, and recommend when we should or should not use it.

$design Design this new feature before implementation: read the requirements, inspect the existing code and docs, research every requirement and design decision through $research, use $app-stack for undecided application layers, use $ai-stack for undecided AI layers, apply $system-design-rules to the non-trivial design decisions, compare options, and create a /plan handoff.

$app-stack Select the smallest justified stack for this application, mark optional components with their adoption triggers, and coordinate implementation through matching specialist skills.

$ai-stack Select an effective, efficient AI stack that satisfies these workload requirements, classify every component and evidence claim, and define validation and switch conditions.

$scaffold-project Plan a multi-component repository from this approved architecture, show every owner and brownfield merge, and do not apply it until I approve the exact digest.

$frontend-project Create a React, TypeScript, and Vite component with strict type checking and tests, but do not install dependencies.

$container Review this repository's image and runtime contract, harden the production path, validate what can be proven locally, and report untested platforms and sibling-skill handoffs.

$test-software-in-container
$test-software-in-container ./product --upgrade --past-releases 4 --platform linux/amd64

$code-review Review the current local branch, fix only safe in-scope findings, validate each fix with focused repository-native checks, and report the prioritized fixed and gated findings.

$system-design-rules Review this ADR against the system design checklist, compare the trade-offs, and identify missing reliability, data, security, observability, cost, and ownership decisions.

$implement

$implement Add bounded retries to the accepted project scope.

$implement continue services/example-app

$implement-test

$implement-test --destroy

$apply-security Scan this repository for infrastructure, CI/CD, shell, and application security issues, then produce a prioritized remediation plan with safe patch candidates.

$code-info Gather read-only project info from this folder or a GitHub repo with a concise description, documented features, three-level CLI hierarchy, LOC, packages, dependencies, size comparisons, repo size, tests, artifacts, and coverage.
```

You can also be more specific when needed:

```text
$create-pr Open or reuse the PR for this branch with title "Expose nccl-test 0.2.7 in the bundled catalog" and return the PR number and URL.

$create-pr Create conflict-free PRs for branches feature-a and feature-b against main, and tell me the merge order.

$review-pr Review this Helm chart PR, apply the relevant sibling skills, resolve straightforward conflicts if they exist, and rerun the focused validation.
```

These prompts should work when the skill is installed and the local environment
matches the task. For Git-backed flows such as `commit`, `commit-push`,
`create-pr`, `merge-pr`, `review-pr`, and `worktree`, that means the current
directory is inside a Git repository. For remote-backed flows such as
`commit-push`, `create-pr`, `merge-pr`, `review-pr`, `worktree`, and the
`publish-*` complete flows, that
also means:

- the repository has an `origin` remote
- the branch state allows the requested operation

For GitHub CLI backed flows such as `create-pr`, `merge-pr`, `review-pr`,
`worktree remove`, and the `publish-*` complete flows, that also means:

- `gh` is authenticated for the target repository

If those prerequisites are missing, the skill should stop and explain the
blocker instead of guessing.

Before running a bundled script, inspect its effects and confirm the request
covers them. A request to create a task worktree covers the branch and
directory creation it requires. Follow each skill's invocation restrictions
and preserve read-only requests.

## Skill Details

### Create a fresh branch

Use `$create-branch` for a new independent checkout at origin’s live default.
Run `$create-branch --branch <name>` for an exact name, or add `--no-worktree`
to switch in place. Open the task in the reported directory.
See [Create Branch](create-branch/README.md).

The catalog above is the complete live index. This section gives extra context
for the broader, commonly reused skills.

### `align`

`align` is the end-to-end repair, consistency, and post-change quality-gate
skill. Use it when a project needs code, module wiring, tests, CI, CLI
behavior, config, examples, help output, README/design docs, workflows, and
applicable project skills reviewed together as a cautious senior alignment
pass. It synthesizes the current thread, relevant Agent Memory, and durable
task-state context, separates active scope from unrelated dirty files, and
verifies that context against current repository or runtime evidence before
making safe fixes. Before completion, it runs mandatory changed-scope lanes for
cross-code validation, report-only `code-review`, `linter`,
`apply-security`, and focused repository-native tests or builds. `align` owns
safe remediation from its child review, reports risky blockers for explicit
approval, and resolves `apply-security/SKILL.md` directly when the mandatory
security lane is not visible in the initial skills list. Its final gate prefers
no-write/no-cache settings and removes exact task-created validation artifacts.

### `align-skill`

`align-skill` reviews and hardens one or more existing or newly scaffolded Codex
or Agent Skill folders. Use it for named skills, local skill folders,
multi-skill parent folders, GitHub skill repositories, or GitHub tree URLs when
`SKILL.md`, trigger metadata, references, assets, scripts, safety guardrails,
official vendor-doc verification, canonical structure, validation evidence, fast
authoring practices, optional stateful-workflow section profiles, and reusable
learning capture in local skill source materials need to be aligned. It adds or
repairs concise report-only Help for every created or aligned skill, covering
each public action, positional argument, and flag. Before it claims a target
skill is aligned, it applies `code-review` in review-only mode and
`apply-security` in advisory or scan mode to the target skill scope, and it
reports fixed, deferred, skipped, incomplete, or blocking findings. For a
significantly long or overloaded `SKILL.md`, it conditionally classifies blocks,
preserves safety-critical rationale, records comparable context cost, and
supports specific over-budget exceptions instead of mechanically summarizing.

### `brainstorm`

`brainstorm` supports evidence-first, chat-only ideation before implementation.
It restates the topic, builds a compact source plan with a relevance reason for
each source, gathers context from the current project folder first, then
sibling repo folders, related skills, internal Confluence/Slack/Jira sources
when available, and official vendor docs only when those sources can answer the
question, resolve the challenge, close a named gap, or change the
recommendation. It separates facts from hypotheses, challenges weak
assumptions, compares options, consults `design` and `system-design-rules` for
major decisions when those skills are installed and accessible, uses bounded
`research` only for unresolved recommendation-changing source conflicts, and
stops short of editing files, creating tickets, sending messages, or mutating
external systems. If the user pivots to execution, it should
summarize the brainstorm and hand off to the appropriate implementation,
alignment or communication skill.

### `create-document`

[`create-document`](create-document/SKILL.md) owns local document, report, resume,
portfolio and presentation creation without separately installed document skills. It supports
PDF, one-file offline HTML, editable DOCX/PPTX and Markdown, including multiple
exports with shared facts and a researched theme. Brand keywords guide visual
inspiration; logos require an explicit request. Visual switches independently
select automatic, emphasized or excluded diagrams, images, tables and charts.

```text
$create-document Explain this architecture --format html,pdf --theme "technical,professional" --diagrams --output ./architecture
$create-document Prepare a report --style report --format docx,pdf --color "blue,green" --tables --output ./report
$create-document Create my resume from the supplied experience --style resume --format docx,pdf --num-of-pages 2
$create-document Present these projects as a portfolio --style portfolio --format html,pdf --num-of-pages 6
$create-document --help
```

For a [performance feedback report](create-document/references/performance-feedback-report.md),
the default sources are Jira, Confluence and the current GitHub repository.
Run the skill from anywhere inside the checkout. It uses `origin` or, if
absent, a single unambiguous GitHub target. Use `--repo` to replace that
selection or `--sources jira,confluence` to skip GitHub. Outside a supported
checkout, GitHub requires `--repo`.

Live Jira collection uses the catalog's `jira-report`
skill. For your own report, omit `--user`. The skill looks up the authenticated
account on each selected service without asking for your email or account ID.
If it cannot verify the identity, it explains the access gap and stops.
Use `--user` to select a different person with your existing access.
The report searches that person's direct Jira activity and recorded roles.
It dates each ticket by their latest verified involvement in the period.
Current membership or another person's update alone cannot qualify a ticket.
Credit on tickets outside the scoped searches may be missed.

The default result is a brief, editable DOCX in `~/Documents/` covering
your last three calendar months. Below the full name and period, one box
shows selected merges by repository and role, distinct Jira tickets with
verified involvement and original Confluence pages created. Empty sources
are omitted. Each section opens with a boxed executive summary that uses
the verified first name naturally. GitHub highlights each project separately,
then lists important PRs newest first across repositories. Each PR bullet
shows the date, repository, linked number and **Author** or **Contributor**,
followed by the outcome on a new line. Jira summarizes the
problems handled in one box. Confluence summarizes the page topics in one box.
The report uses an inline title, consistent headings and thin section dividers.
It needs the Office rendering prerequisites
below. Replace example repositories and people with your own.

```text
$create-document Create my performance feedback report
$create-document Summarize my contributions --style performance-feedback-report --repo example/platform,example/tools --since "6 weeks ago"
$create-document Create a performance feedback report --user "Morgan Example" --since 2026-01-01 --sources jira,confluence --format docx,pdf --output ./review
```

The skill verifies access to each selected source and checks the site for each
Atlassian service before collection. It links significant merged work, all
qualifying Jira tickets and original Confluence pages. Empty categories are
omitted. The report checks identifiers and links exactly as supplied. Missing
access, conflicting item IDs, unresolved attribution, incomplete coverage or
failed reviews hold delivery.

For every style, `--no-cover-page` is the default. Request a cover in prose
or add `--cover-page` for an unnumbered opening included in the total.
Visible numbering starts at 1 afterward. See [cover layouts](create-document/references/covers.md).

For other profiles, remaining omitted preferences let the agent choose from the brief, audience and content;
HTML alone does not imply a presentation. Resume and portfolio are document
styles supporting PDF, HTML, DOCX and Markdown; PPTX remains presentation-only.
`--num-of-pages N` requires exactly N pages, including covers and references.
Omit the flag or leave it bare for content-driven length. `--length` controls
qualitative depth only (`auto`, `brief`, `standard`, `detailed`); numeric counts
use `--num-of-pages`. Markdown alone cannot promise a page count. The
[option contract](create-document/references/options.md) defines combinations,
templates and output preservation. [Tool guidance](create-document/references/tools.md)
declares isolated per-format dependencies and render limitations. HTML-only
preflight includes temporary print/PDF inspection dependencies. Office
structure checks, actual page/slide inspection, installation and fresh skill
activation remain distinct evidence. Source CI runs helper/browser regressions
and checks the bundled HTML contract; Office layout QA still needs LibreOffice.
Hosted publishing and canonical repository specification ownership are outside
this skill.

### `create-learning-course`

`create-learning-course` turns a learner mission, trusted source set, target
audience, and desired outcomes into a public-safe course workspace. It creates
or revises artifacts such as `MISSION.md`, `COURSE.md`, `SYLLABUS.md`,
`RESOURCES.md`, complete canonical Markdown, a self-contained HTML textbook,
seven-part practical guides, contextual SVGs, glossaries, optional next steps
and `PUBLICATION-REVIEW.md`. Its reusable light palette, wide responsive frame
and persistent desktop TOC provide the standard reading experience.
Invoke it explicitly with `$create-learning-course`; implicit invocation is
disabled because the workflow can create or revise many local files.
Each numbered lesson opens with a short Objective and links to named topics.
Match the title, objective and emphasis in the syllabus. Teach each topic
directly, then give a practical Quiz, a collapsed worked answer and visible
Tips. Link relevant labs before each quiz. Keep each seven-part guide once
in Practical work. Optional lesson References come last. Each course
has exactly one shared Where to Go Next and one Glossary, with no lesson or
guide copies. Glossary terms and abbreviations sort A–Z by displayed key,
ignoring case; repeated entries preserve distinct meanings. Onward options
relate to completed course competencies and add no completion gates. Next-step
options use bullets and Official references use numbers. Courses share typography
and heading roles. Mission and syllabus
remain authoring inputs; their unique learner context belongs in the orientation
or owning lesson, without published planning sections or navigation entries.
Keep familiar concepts concise and trace difficult mechanisms step by step.
Use examples and accessible diagrams where helpful. Preserve guided practice
and transfer tasks. Review subject accuracy and grammar separately.
Source parity, navigation, practical-work accuracy, visual accessibility and
publication safety are separate checks. Domain-specific languages, hardware
and runtime requirements remain course-profile choices. The source kit
includes research references, HTML/CSS/SVG templates, a read-only structural
and embedded-source checker, and technical/nontechnical evaluation cases.
Source updates do not install the skill or prove fresh-runtime activation.

The starter includes reusable build/check scripts, archive and size-budget
helpers, copied presentation assets and packaging tests. Configure its renderer
adapter; no installed skill is required for later course builds. Keep bulky
companion downloads external and reading content embedded.

### `research`

`research` performs senior-engineer technical due diligence on one focal
technology, framework, API, protocol, RFC, product, architecture pattern,
feature requirement, or disputed claim. For organization-tied questions, it
searches internal Slack and Confluence context through available connectors
first, uses MCP or app-tool
access for internal systems when connectors are unavailable, then verifies
technical claims against official vendor documentation and authoritative
external sources. The output cross-checks internal and external evidence and
labels organization-specific guidance, vendor-documented behavior, general
industry practice, and unverified claims. It may compare alternatives as
evidence but does not choose technology for an application or AI layer; those
decisions belong to `app-stack` or `ai-stack`. Use `brainstorm` for open-ended
ideation, `design` for solution design and `/plan` handoff, and
`system-design-rules` for checklist review of an existing proposal.

### `design`

`$design --extract-once <source-folder> [--project-root <target-folder>]` performs
unattended research-backed extraction into target `docs/`, defaulting to invocation
cwd. It preserves source provenance and phase dependencies, resolves supported
gaps, publishes canonical specs through their owner, and reports remaining
source-linked decisions together. Plain folders are supported without Git setup.
Every design reports measured elapsed time and longer work includes chat progress.
See [document extraction](design/references/document-extraction.md).

`design` turns requirements, existing-system evidence, and `research`-backed
topic, requirement, and technology due diligence into a concrete software
design before implementation. It follows a phased workflow: understand
requirements, understand the existing system or greenfield context, route
every requirement and decision through `research` at proportional depth, route undecided
application-stack or layer technology choices through `app-stack`, route
undecided agent-subsystem choices through `ai-agent-design` and its scoped
`ai-stack` handoff, design the solution, apply
`system-design-rules` to non-trivial solution decisions,
evaluate alternatives, define vertical end-to-end slices for serial multi-layer
applications, and create a handoff for the host’s native planning mode. Use it for new features,
major changes, APIs, data flows, integrations, and new applications when the
user wants a practical design and implementation-ready plan, not immediate
coding. Use `brainstorm` for open-ended ideation, `system-design-rules` for
checklist review of an existing proposal, `app-stack` directly for a
product-stack-only request, `ai-agent-design` directly for an agent-subsystem-
only request, and `ai-stack` directly for an AI-stack-only request. It also
accepts a proven causal handoff from `troubleshoot`
when the durable remediation changes a system contract such as a component
boundary, public interface, data owner, migration, or cross-component workflow.
Unknown causes and complex repairs inside one existing private boundary remain
in `troubleshoot`.

It reads the selected project's design documents and affected executable code
before proposing changes. Code wins when documentation conflicts with the
implementation, and the response reports the discrepancy with source references.
New proposals must resolve unintended conflicts with existing consumers and
contracts. Confirmed unused greenfield prototypes may receive a planned
anti-pattern refactor without compatibility shims unless requested. Missing
documentation or unknown usage does not establish that exception.

Planning is non-mutating by default. An explicit design-and-implement request
may continue through implementation skills after design when host mode permits;
actual Plan Mode remains binding. `maintain-project-specs` is the sole owner of
canonical requirements/design updates, with `design` returning decisions and
evidence rather than publishing project design documents itself.

For AI applications, `design` identifies the subsystem and delegates its
behavior, topology, policy, and contract design once to `ai-agent-design`.
That skill classifies deterministic code, direct model calls, deterministic AI
workflows, and agents; separates trusted control, model-directed execution, and
durable session state; defines the bounded loop, operator controls, and
independent outcome verification; freezes the subsystem contract; and uses
`ai-stack` for component selection only when a model-backed capability remains.
Deterministic-only results stop with an explicit no-AI decision. `design` then
integrates the result without recursive handoffs.

### `app-stack`

`app-stack` selects, reviews, simplifies, modernizes, and coordinates
implementation of application technology stacks. It starts from the product
journey, application archetype, quality attributes, team skills, deployment
constraints, data ownership, and operational capacity before choosing
products. Every component is classified as required, conditional, deferred, or
rejected, with a rationale and revisit trigger, so queues, caches, workflow
engines, event streams, Kubernetes, and service boundaries are added only for
concrete requirements.

The skill is universal in selection scope while keeping Python, FastAPI,
PostgreSQL, SQLAlchemy, and Alembic as one opinionated general-web profile. It
remains read-only for advisory requests. When implementation is requested, it
owns cross-layer sequencing and coordinates the narrow installed specialist
skills that match the selected stack instead of duplicating their workflows.
Use `research` for deep technology due diligence, `design` for a complete
solution design, `ai-stack` for undecided AI-specific layers, and stack-specific
skills directly when the stack is already fixed and no selection decision
remains. When `design` delegates a scoped stack decision, `app-stack` returns it
to the active design workflow instead of starting a recursive handoff.

For a complete scaffold, its schema-v2 handoff is logical only: closed
component class, component status, canonical technology name,
technology/profile/version decisions, selected capabilities, constraints,
validation expectations, and revisit triggers. It never assigns repository
paths, materialization units, runtime units, candidate sets, file owners, or
apply authority.

### `ai-stack`

`ai-stack` selects, reviews, simplifies, or modernizes the AI-specific
components of a system: model access, training and tuning, inference and
serving, agents and
durable execution, MCP/A2A and agent-facing UI, retrieval and RAG, evaluation,
safety, and operations. It freezes materially different workload contracts,
starts from the current or no-new-component baseline, applies hard gates before
scoring candidates, and assigns every component `Required`, `Conditional`,
`Deferred`, or `Rejected` plus every material claim `Measured`, `Officially
documented`, or `Assumed`.

Before selecting products, it consumes the four-class capability map frozen by
`ai-agent-design`. A direct stack-only request may make only a provisional
lower-bound classification and routes disputed behavior, topology, policy, or
contracts to `ai-agent-design`; it receives the frozen contract back and then
selects components once. Direct requests use a task API or qualified existing
adapter; deterministic workflows remain ordinary code. General agents prefer
OpenAI Agents SDK unless explicitly overridden or an accepted fixed project
stack applies. A failed hard gate requires a reported blocker and explicit
framework override. The preference neither forces OpenAI models nor triggers
migration of an existing fixed stack. Codex SDK remains a bounded specialist
option for coding-harness requirements.

The application retains canonical state, authority, tools, budgets, routing,
recovery, telemetry and evaluation. Qualify exact SDK/provider capabilities,
keep one history strategy, reconcile unknown effects, bound helper work and
concurrency, and configure trace export before execution. SDK state and hooks
do not supply distributed authority or independent outcome verification.
The facade stays in-process until an ownership or operational trigger warrants
a service. Graphs, durable engines, gateways and extra stores are conditional.

The dated technology baseline remains subject to current official evidence and
target measurement. Use `app-stack` for the
surrounding product stack,
`research` for deep due diligence on one choice, and `design` for cross-layer
synthesis and `/plan`. Its optional implementation handoff is logical-only and
does not assign repository paths, runtime units, candidate manifests, or file
owners.

### `scaffold-project`

`scaffold-project` is the implicit creation coordinator between an approved
design or stack and specialist-owned project artifacts. It separates logical
capabilities, physical materialization units, and runtime units; materializes
only required items; assigns one owner to every normalized path; and gathers
exact candidates that satisfy positive owner artifact contracts from Python,
frontend, container, Terraform, Helm, GitHub Actions, `.gitignore`, and shell
specialists.

Planning and candidate generation use a private bundle. A closed canonical JSON
manifest binds architecture inputs, target identity, before/after hashes, file
type and mode, payloads, candidate-set identity, normalized inputs and their
digests, manifest digests, validation binding, and deterministic operation
order. Each operation is bound to one candidate set and materialization unit;
every app-stack-backed capability must retain its approved kind and exact
technology; all of its assigned units retain the canonical technology and
language, and runtime units bind back to the capability so shared source roots
cannot mix runtime contracts. External services cannot substitute another
technology under the same ID. Frontend
candidates must additionally remain below a frontend-owned React/Vite root and
match the app-stack-approved package manager, versions, runtime, and declared
frontend capability selections. Unsupported required frontend profiles fail
closed. Brownfield merges are exact additive suffixes on approved integration
files only. The guarded executor is the only static scaffold target writer. Known conflicts
block all writes,
interrupted applies retain a private journal with created-directory identities,
and reruns classify each path as before, after, or conflict without automatic
rollback. Schema-v1 bundles are rejected rather than translated. Its static executor never
deletes files, runs native generators, installs dependencies, initializes Git,
provisions, deploys, publishes, commits, pushes, opens a PR, or starts Agentic
SDLC.

Python-only creation also uses this coordinator, followed by Python bootstrap
within the original task. Existing Python maintenance stays direct. See
[creation routing](scaffold-project/references/creation-routing.md).

### `frontend-project`

`frontend-project` owns React, TypeScript, and Vite package metadata,
configuration, entrypoint and route shells, tests, public environment schema,
explicitly assigned component-local lint/format tooling, and component
documentation. Its React/TypeScript/Vite producer validates a closed assigned
path set and emits exact deterministic candidates with input, file, and
validation provenance. `.env.example` contains names only and `src/env.ts`
enforces the allowlisted public `VITE_*` contract. Standalone maintenance owns the
existing frontend root; new creation routes through `scaffold-project` and
coordinated-candidate scope writes only to its private bundle. Root CI, ignore rules, Docker, infrastructure,
deployment, and agent instructions remain with their specialist owners.
The deterministic renderer accepts only npm, pnpm, Yarn, or Bun and rejects
secret-like public names, including compact API-key and access-key markers.

### `container`

`container` owns container engineering from repository source through a
validated OCI image and documented runtime contract. It covers Dockerfile and
Containerfile design, build contexts, BuildKit/buildx, local Docker execution,
Compose development/test and approved single-host production profiles,
non-root and read-only hardening, signals, health, storage, networking,
multi-platform evidence, GPU requirements, and supply-chain policy. The
retained typed Python and React/Vite renderer blocks instruction injection and
keeps its local Compose schema fail-closed; broader Compose review uses a
separate audit path. Builds, pulls, runs, and networked scans remain explicit
local opt-ins. `github-workflows` owns CI YAML, `publish-image` owns registry
publication and signing actions, and `helmchart` owns Kubernetes resources
derived from the container runtime handoff.

### `test-software-in-container`

Test the current project's source live in disposable containers. Bare invocation
means `--test --test-target source --suite auto`, with project-local profile and
suite discovery. `--list-suites` is static. Use `--test-target installed --image`
for preinstalled software, or explicit `--install`, `--upgrade`, `--patch` and
`--migration` modes. Source and lifecycle campaigns stay separate; `--all-tests`
covers applicable lifecycle operations and explicitly declared installed targets.

The public, product-neutral skill reuses the project's harness, authentic release
baselines and fresh writable state. Neutral suite receipts account for separately
collected IDs, setup/call/teardown outcomes, skipped coverage and actual process
completion. An optional pytest reporter observes hooks; offline helpers do not
execute tests or authenticate claims. Containers do not qualify VM boot, another
kernel/hardware or production behavior.

Optional `--harness codex|claude` runs declared agent, skill and managed hook
scenarios with an external model. See the
[native harness guide](test-software-in-container/references/native-harness.md).

See the [complete flag/default and suite guide](test-software-in-container/README.md),
[skill](test-software-in-container/SKILL.md) and
[profile contract](test-software-in-container/references/profile.md).
Skills CI runs focused helper and pytest-adapter regressions plus Ruff.

### `code-review`

`code-review` performs a neutral, evidence-based review of the current local
branch, local diff, changed files, module, repository area, or provided patch.
The [review workflow](code-review/README.md#how-review-works) starts with
accepted intent, traces unchanged callers and downstream projects and checks
the actual interface. Each validation result names its tested version.
A checkout correction cannot clear a staged regression. The reviewer checks
counterevidence, compares alternatives and uses read-only research for
significant technical decisions within existing permissions.
Use it when the user wants findings-first feedback on bugs, regressions, test
gaps, reliability risks, security-adjacent issues, maintainability,
abstraction quality, modularity, type boundaries, file-size growth, spaghetti
branches, and missed structural simplifications. A direct standalone
`$code-review` invocation completes the review first, fixes only safe in-scope
findings, validates each fix with declared red-before/green-after focused proof
plus the narrowest affected repository-native checks, reviews only its touched
diff, and returns the prioritized fixed and gated ledger. An already-green or
unrelated check cannot authorize remediation. The skill itself never resolves,
loads, or invokes `align`, and it does not suppress a separate
outer-orchestrator policy requiring alignment after changes. Implicit
selection, nested use, and explicit no-write requests such as review-only,
audit-only, or report-only remain non-mutating and must not leave validation
artifacts behind. Priority is independent of auto-fix safety: P0 is Critical
and highest, followed by P1 High, P2 Medium, P3 Low, and Nit. `review-pr`
remains the GitHub PR review, readiness, and branch-update workflow, while
`align` remains the separate project consistency and repair workflow with a
report-only child review lane. Use
`apply-security` for security-specific scans, threat modeling, and remediation,
and `system-design-rules` for design-phase architecture decisions.

### `system-design-rules`

`system-design-rules` applies a refined 100-rule software system design
checklist to architecture proposals, ADRs, design docs, API and data model
choices, reliability plans, security posture, observability, performance,
cost, migration, and team-ownership decisions before implementation. It scales
review depth to risk, separates facts from assumptions, compares options by
trade-offs and reversibility, and returns concrete design guidance, validation
needs, and open questions instead of treating principles as universal laws.

### `implement`

Use `$implement [request]` to start and `$implement continue [project-folder]`
to resume. Use `$implement progress-report [project-folder]` for development
progress and `$implement status [project-folder]` for local delivery and the
next PR step. The lead inspects existing code, selects
a bounded change, implements directly or delegates independent scope, verifies,
reviews and integrates selected-project changes into the owned lead worktree.
Authorized outside-project changes go directly into the session's recorded
delivery checkout. When starting in a task worktree, open the selected project
there. Preserve concurrent edits and staging. Use separate worktrees for
selected-project workers and disjoint paths for outside-project workers.
See the [entry](implement/SKILL.md)
and [standalone procedure](implement/references/implementation-loop.md).
The [embedded testing loop](implement/references/implementation-loop.md#testing-each-behavior)
selects affected tests before coding, checks regressions and applies coverage
floors to comparable measurements. The lead verifies combined work. Pytest
performance analysis remains an independent, on-demand task.
Existing requirements and acceptance remain authoritative; an ordinary brownfield
fix needs no manufactured lifecycle program or new runtime.

### `implement-test`

The default check validates standalone Implement instructions and their exact
local source closure with Python's standard library. Optional helper arguments
select an installed copy for parity or a fresh private JSON report. No SDLC,
Worktree, SQLite, native agent, Docker or background service is required; no
ambient installed fallback or native-preflight authority is created.

Source checks and installed parity are separate from actual native/product
behavior. Old runner-based `--create` and `--keep` trials no longer qualify
Implement and are rejected. Historical helpers and evidence remain for diagnosis
and exact owner-checked `$implement-test --destroy` cleanup. Cleanup never adopts
an unrelated project or rewrites a frozen trial to make it pass. See the
[verification contract](implement-test/SKILL.md).

### `agent-nebius-auth-diagnose` and `agent-nebius-auth-setup`

`agent-nebius-auth-diagnose` is the implicit, read-only runtime entry point. It
discovers the project from current-session evidence and treats persistent
memory only as a corroborated hint. When no explicit task project exists, the
runtime hook clears ambient Nebius auth state, resolves the config-owned
default with `nebius profile current`, and reads only that profile's configured
`parent-id`. It never infers authority from ambient profiles, credential
filenames, cwd, legacy default selectors, or unrelated task state.

Project selection is task execution context, not a typed skill argument.
Implicit skill selection and hook feedback do not persist the project ID. Once
an explicit task project is selected, the agent carries it for the current task
into every Nebius-sensitive Bash payload. Without one, the hook repeats its
sanitized default-profile lookup. A later explicit project replaces that
fallback, while unresolved conflicting task evidence must ask rather than
guess.

Correctable command-policy denials are fixed and retried by the agent without
running setup: add exactly one explicit task selector as the first raw token of
the entire outer Bash payload, repair a missing default-profile `parent-id`,
remove a conflicting explicit profile or managed-auth assignment, or replace a
token-printing command with the normal operation or redirected verification
form. Raw-token helpers always require the explicit outer selector.
Mixed local/Nebius payloads are split into separate Bash calls so local-only
commands remain unprefixed and receive no injected credential context. When
the project is already authoritative, the agent retries the corrected payload
once without rediscovery or `verify`.
Hook feedback follows this same recovery path. A denied mixed payload has not
run either segment, so execute local preparation separately before retrying the
selected operation. Resolve absent or conflicting task project evidence through
read-only diagnosis; a formatting denial alone does not imply broken auth.

`agent-nebius-auth-setup` is explicit-only. Invoking it directly authorizes one
bounded convergence, without a second prompt or confirmation digest. It locks
first, validates the current non-agent administrative profile by minting a
human-user token to discarded stdout, resolves authoritative project metadata
once, and performs one convergence pass. Human-profile authentication owns IAM
bootstrap and authorized-key creation until the agent account is ready; the
token is never printed or persisted. `--dry-run` remains available for an
explicitly requested read-only preview.

The selected project owns the `codex-agent-sa` service account. One
deterministic group is parented by the authoritative tenant and contains
exactly two permits: `admin` on the selected project and `viewer` on that
tenant. Its name depends only on the project ID hash, so project renames cannot
create another canonical group. A tenant-created group can hold both scopes, so
setup no longer creates a separate quota-specific group. Tenant `viewer` enables read-only quota
allowance listing but is broader than quota access alone. Setup rejects extra
or duplicate permits on its managed group, rejects extra or duplicate members,
never grants tenant write access, and does not automatically delete old groups
or external grants.

Existing credentials normally must resolve to the expected account and project
before mutation. If the credential's service-account ID instead returns the
provider-classified RPC/API `NotFound`, explicit setup may bootstrap or reuse a
distinct fixed account through the human profile, reconcile the exact IAM shape,
generate one checked authorized-key credential, create one mode-`0600` backup,
atomically replace the stale file, and rebind the profile. Permission,
authentication, transient, parse, generic "not found", and unclassified lookup
failures remain non-recoverable. If a matching current credential cannot mint a
token, setup backs it up and replaces it at most once in the same explicit
invocation only after a classified credential-authentication failure. Profile
write errors and transient or unclassified token failures do not rotate keys. A
second failure stops without another key, revocation, or prompt. Runtime
verification also binds the profile-reported service-account identity and the
project lookup for the fixed `codex-agent-sa` to the canonical credential.

When explicitly requested after setup and basic project-access verification
succeed, a 12-hour repair lease (24-hour maximum) may authorize only fd-safe
mode-`0600` correction of the exact fingerprinted credential and rebuilding
its exact local profile. No extra confirmation digest is required. The
lease is private same-user workflow state, not an unforgeable security token.
It never authorizes key generation/rotation, IAM, identity, or hook changes and
fails closed on path, owner, schema, fingerprint, identity, action, or expiry
drift.

At runtime, every Nebius-sensitive Bash command starts with
`CODEX_NEBIUS_PROJECT_ID=<project-id> <command>`. The hook strips and validates
that one leading selector and injects the matching renewable profile,
project, credential-file, and token-helper context for any selected executable.
It never falls back to inherited auth, a global default file, or a single
credential filename, and it clears ambient bearer variables instead of
injecting a universal expiring token. Install or refresh it only when the user
explicitly requests that separate action. Use
`$install-plugins --local` from a checkout.
Normal CLI/profile and supported SDK credential paths own renewal. Raw Bash,
Python, or API children use
`python3 "$CODEX_NEBIUS_TOKEN_HELPER" exec-token -- <command>`; an explicitly
idempotent adapter may use `retry-idempotent` for one refresh and retry only
after a real 401/`UNAUTHENTICATED` mapped to status `77`. Already-running
processes need provider-native renewal, bounded helper calls, or restart.

Read-only runtime diagnosis uses `agent-nebius-auth-setup.sh verify` and never
requires a human/admin profile. It verifies token mint, project access,
authoritative project-to-tenant ancestry, and one tenant quota-allowance list
call. Explicit live setup allows bounded browser sign-in for its human profile
and suppresses raw authentication diagnostics; it does not hand an expired
login back as a manual terminal task before attempting that authorized flow.
Preview and repair-lease checks remain non-browser. Setup rejects unexpected
members before adding missing group permissions. A failed human sign-in is
`blocked-admin-auth`, separate from agent runtime credential failure.

### `apply-security`

`apply-security` reviews infrastructure, deployment, Helm, Kubernetes,
Terraform, CI/CD, Bash, Python, Java, JavaScript, TypeScript, and Rust code for
security issues. It can be selected implicitly during design, implementation,
review, and validation sessions as a security adviser. It ranks findings by
severity, confidence, exploitability, and blast radius, plans safe
remediations, and applies minimal patches only when the current task allows
edits and the change preserves intended behavior or has explicit approval.

### `attach-ubuntu`

`attach-ubuntu` launches or reuses a per-project `ubuntu:24.04` Docker
container, mounts the project at `/workdir`, prepares attached-container VS
Code defaults, and helps create a disposable Ubuntu environment for local
testing on macOS with Docker Desktop and the Dev Containers extension.

### `commit`

`commit` creates a fast local Git commit on the current branch without pushing.
One semantically explicit request binds a private authorization through the
current root-turn receipt, previews the complete
monorepo tree through a temporary index, then lets one digest-pinned helper run
repo-root `git add -A`, lightweight staged validation, normal hooks, and exact
direct-child/tree verification under the shared repository lock. Project
lifecycle status is advisory and never gates direct mode; explicit current-turn
authorization plus the transaction's Git, branch, Worktree, secret, and
workflow-conflict checks remain authoritative.
Repository-shaping Git environment is rejected before discovery or mutation;
only the transaction-owned preview may select a private index.
Implement supplies exact worker ownership. The skill stops after the local
commit; pushing and pull requests retain their own owners and authorization.

### `commit-push`

Both commit skills allow semantic selection. Requests such as "commit and push
using $commit-push" or "please commit and push" need no repeated leading
invocation. Selection and root-turn metadata alone never grant Git authority;
the agent must identify an actual authorized action before binding the receipt.

`commit-push` commits all current local changes on the active non-default
feature branch and pushes that branch to `origin`. It reuses the claim-bound
commit transaction for complete monorepo staging and validation, then performs
exact remote queries, a constrained tracking-ref refresh, and one non-force
same-branch push. It stops on active pre-push or reference-transaction hooks
instead of bypassing hidden project effects, and never pulls, rebases, merges,
force-pushes, or opens a PR.

### `create-pr`

The [description check](create-pr/references/pr-description.md) uses the task,
project documentation, reviewed diff and test results to explain each change
and its purpose. It covers every affected project, reports validation gaps,
preserves author text and verifies the final title and body. See the
[examples](create-pr/references/pr-examples.md).

An authorized unmanaged PR task can call the shared `commit` transaction for
successive reviewed repairs until checks finish, without renewed commit prompts.
Its private continuation grant binds the session, branch, origin and base; each
commit retains exact-tree review and normal hooks. Ordinary standalone commits
remain single-use.

`create-pr` turns local work or named branches into GitHub pull requests
without leaving new work on the default branch. It can prepare conflict-free
PRs, repair safe branch-owned validation or GitHub check failures before
presenting the PR as handled, avoid duplicate PRs for the same head branch,
preserve one PR per branch, stage complete monorepo local work with
`git add -A` only after safe formatting, whitespace, lint, build, and focused
test checks finish, validate the staged diff, merge `origin/<base>` into the PR
branch before PR creation without rewriting history, reuse the current
non-default branch without creating another branch, push with explicit
refspecs, wait for available GitHub checks before calling the PR ready, and
run complete nested code-review before publication, then local review-pr and
safe repairs. Default completion stops at the reviewed PR; explicit merge intent
delegates protected Actions merge to merge-pr.

### `worktree`

Standalone manual Worktree operations retain explicit invocation and Git
safeguards. They are optional tools, not the execution owner for new delivery.
A worktree does not authorize publication, branch reset or acceptance claims.
Retained runner code is for inspection and supported one-off handoff only;
see its [historical reference](worktree/references/local-workflow.md).

### `merge-pr`

`merge-pr` verifies and merges a GitHub pull request. It checks PR metadata, checks, review state, mergeability, base
branch, and the exact head SHA, waits for pending checks when useful, then
requires local review-pr attestation for that exact head/base, and dispatches the
trusted default-branch Actions broker. The built-in token approves and requests
an exact-head protected async merge; required queues stop for a maintainer. No PAT,
direct CLI merge or bypass fallback is used. Unsafe findings, human objections,
missing permissions and failing CI remain blockers.

Completion records the method-specific resulting commit, proves ancestry in the
remote target, and observes applicable exact-commit CI for up to three hours. A
separate completion workflow dispatches exact-result CI and configured Pages
builds with durable receipts. Merge success, destination proof, CI and Pages
outcomes remain separate; see the
[skill README](merge-pr/README.md) for result and evaluation details.

### `update-branch`

Run `$skills:update-branch` in the checkout you want to update. On the default
branch it fast-forwards to the verified remote tip. On a feature branch it
integrates that tip and checks any conflict resolutions. If the default checkout
has local edits, preserve them on the intended feature branch before retrying
from a clean default. The skill reports local-ahead or divergent history.
Worktree eligibility uses exact current-branch registrations: unrelated worktrees,
container folders and metadata alone do not block. Applicable active workflow
restrictions remain binding.
See the [skill README](update-branch/README.md) for boundaries
and `$update-branch --help` for side-effect-free usage.

### `code-info`

`code-info` summarizes a local project folder or GitHub repository with a
read-only, copy/paste-friendly Markdown report. It includes a concise project
description, documented feature count, CLI command paths through three levels,
comparable and per-language LOC, project packages, declared and statically
selected/resolved dependencies, approximate pinned Redis/SQLite size
comparisons, repo size and link, tests, artifacts, and already-available
coverage. For not-yet-cloned
GitHub repositories, it reads a temporary archive using `GH_TOKEN`,
`GITHUB_TOKEN`, or `gh auth token` when needed. It never executes project code,
manifests, package managers, builds, tests, or generators and does not change
project files.

### `config-claude`

`config-claude` provides Claude-native personal setup and reconciliation from
either invoking agent. It patches existing `CLAUDE.md` and `settings.json`,
creates missing settings exclusively, and adds three restricted native roles.
Shared hooks retain their existing installer/plugin owner. Trusted-local full
access, delegation policy, Implement storage and MCP integrations remain
explicit options. See [Config Claude](config-claude/README.md) for native scope,
recovery, checker options and evidence boundaries.

Both setup skills also maintain a compact host memory policy: warn and continue
at <=4 GiB while above 2 GiB, and safely stop owned work at <=2 GiB with a user
notification. A selected memory-only update preserves partial native setups.
The shared [memory guide](global-context-management/references/host-memory.md)
provides sampling, explicit foreground supervision and cleanup boundaries.

Both setup skills support optional pinned Tavily OAuth bridges with separate
private per-host credential stores, ordinary client launch and compact global research
routing: vendor documentation MCP tools available in the current session first,
then Tavily against official sources, then disclosed official-web fallback.
Small documentation lookups follow the same order; builtin search remains
available for unrelated quick facts. Substantial work uses adaptive evidence
checkpoints. The research skill optionally uses Tavily Research with public
briefs, supported completion handling and independent source verification;
job counts do not guarantee internal work or cost limits. Selected removals preserve other servers
and credentials; ordinary setup never deletes unselected integrations.
Registration, native OAuth, fresh tool discovery and output quality are separate
verification lanes. Payload-only skill updates do not register runtime hooks.

### `config-codex`

`config-codex` bootstraps, recovers, or aligns a user's local Codex runtime
setup from public-safe templates. Use it for `$CODEX_HOME` layout, global
`AGENTS.md` policy, recovery of a missing `config.toml`, features and MCP
servers, hooks, task-state directories, custom read-only agents, and validation
without copying personal paths, private state, or secrets into a public
repository. The create-only config recovery baseline keeps documented portable
preferences and placeholders while excluding personal project lists, private
or plugin-managed integrations, desktop/generated state, and secret-bearing
values. Existing laptop `AGENTS.md` and `config.toml` files are merge targets,
not template replacement targets.
When a proven repo-owned guard falsely denies an authorized patch,
`config-codex` repairs its canonical source, validates and installs it through
the documented provenance path, reports restart/trust state, and retries the
identical edit. Alternate writers, shell redirection, installed-only edits,
guard disabling, and cwd escapes remain prohibited; manual action is reserved
for external or unrepairable controls.
Its compact global live-product policy freezes each trial declaration and
permits authorized recovery without weakening production or high-impact action
approval. Observation is classified by effect, and environment intervention
cannot become product proof: owner-correct repair and a clean replay from a
proven known-good point before the earliest product divergence or contamination
are required for a verified product-fix claim.
Private execution-state access is opt-in: it can create a `0700`
`$CODEX_HOME/implement` root and add only that exact root to an existing
`workspace-write` configuration without changing sandbox or approval policy.
Its read-only preflight validates this contract with
`--require-implement-state`; when persistent access is unavailable,
it reports the per-session `codex --add-dir` remediation.

### `github-workflows`

`github-workflows` is the repository workflow skill for creating, reviewing,
and standardizing GitHub Actions. Use it for PR and merge CI, release
automation, container publication, merge-bot safety, permissions hardening, and
monorepo-friendly workflow structure.

### `global-context-management`

For confirmed repository-owned skill, hook or helper defects encountered during
any authorized task, including small tasks, `global-context-management` owns
the [source-first repair procedure](global-context-management/SKILL.md#repair-skill-and-hook-defects-and-continue).
It covers blocking and non-blocking defects, scoped installation and verified
continuation while preserving permissions, read-only limits and repair budgets.

`global-context-management` keeps complex agent sessions focused and
recoverable by using durable task-state files, limiting noisy parent-thread
exploration, delegating bounded read-only investigation when the current prompt
or a user-enabled local hook policy request authorizes delegation and the
runtime permits it, choosing targeted helper roles after authorization instead
of requiring the prompt to name them or asking for another user prompt, closing
every spawned subagent handle that is completed or no longer needed before
finalizing when close controls are available, reporting any unavailable or
failed cleanup,
and reviewing risk before final answers. Its public skill files stay generic;
local hooks, custom agent config, and task-state files belong under
`<agent-home>`. See the selected-host installation paths below. Normal startup advertises session-scoped task-state paths
without creating missing state files; compaction and the first complex prompt
create only an empty private scaffold. Prompt hooks may suggest bounded same-workspace
prior task-state candidate paths for complex prompts without injecting their
contents; an existing file is meant to be read at task start, resume, or after
compaction when prior context may matter, then updated with concise decisions,
validation status, and next action. Global context owns its `SessionStart`
and `UserPromptSubmit` registrations. Worktree retains shared workflow policy
hooks, and the Stop arbiter preserves independent troubleshooting checks;
Nebius authentication and `troubleshoot` own separate peer registrations listed
in the [Source Hook Catalog](#source-hook-catalog).

### `gitignore`

`gitignore` creates or updates a project `.gitignore` with sensible macOS and
VS Code defaults, then extends it for the detected stack.

### `helmchart`

`helmchart` applies Helm chart best practices across metadata, values,
templates, schema, and validation.

### `install-grafana-mcp-for-nebius`

`install-grafana-mcp-for-nebius` installs and configures the official Grafana
MCP server for Codex. It pins and validates one human Nebius CLI profile,
stores a private profile/user binding and protected token cache per server/profile,
retrieves older cache state before MCP launch under a bounded Codex timeout,
reports sanitized startup phases and always enforces read-only MCP arguments.
Scheduled retrieval requires restart; file age does not prove token expiry.
External Grafana
service-account/static-key setup remains separate. Routine observability
questions are handed to `nebius-grafana-query`; the installer retains no second
query path.

### `diskspace-freeup`

Use `$diskspace-freeup` for an on-demand ranked review and safe cleanup on macOS
or Linux. It always reviews candidates; 50 GB free is a warning rather than a
cleanup gate. Proven unused caches and disposable finished-work artifacts can
be cleaned automatically without routine confirmation, including exact eligible
completed artifacts inside agent/state storage. Hold and report unique inactive
backups and excluded broad purges; ask only for an unresolved safety-critical
ambiguity necessary to fulfill an explicit request. Unknown safety, active projects,
MCP dependencies and task summaries stay protected.
Chat histories are last-resort, explicitly approved native operations.

Ranked reports include a visible folder path alongside size and disposition.
Grouped entries identify their measured locations, and native Docker object
names/IDs remain distinct from shared host storage paths.

Protection checks cover default and custom credential/XDG locations, path aliases
and changed snapshot contexts. Native cache-path checks are read-only preconditions,
not deletion authority. Selective pip wheels need full unused/reproduction evidence;
whole-cache pip/Go purges and Homebrew installed-version cleanup are not automatic.
Browser and system-maintenance guidance preserves credentials, sessions and settings;
no sudo, system cleanup or automatic application stops are introduced.

Use `$diskspace-freeup --report-only` for inspection without mutations, or
`$diskspace-freeup --help` for tool-free usage. No background cleanup or changes
to Global Context Management are installed. Reviewing or editing the skill never
authorizes cleanup, even when its body is attached. See the
[skill contract](diskspace-freeup/SKILL.md) and its conditional references.

### `nosleep4mac`

`nosleep4mac` is an explicit-only, no-argument setup workflow for one per-user
macOS LaunchAgent running `/usr/bin/caffeinate -s`. Its canonical helper
creates missing state, repairs stopped or safely drifted managed state, and
leaves a healthy plist, PID, and launchd job exactly unchanged on repeated
runs. The assertion is effective only on AC power, continues through screen
lock while the user remains logged in, preserves normal display and battery
sleep, and does not change `pmset` or install a system daemon. The helper's
`--check` mode is reserved for internal verification and tests.

### `linter`

`linter` runs a fix-first linting workflow for shell scripts, Markdown, and
Python. Use it when you want syntax checks, `shellcheck`, `markdownlint`, or
`ruff` cleanup applied conservatively.

### `nebius`

`nebius` covers compute, storage, networking, observability, IAM and API/SDK
infrastructure through official-doc guides, portable Python request builders
and six read-only inspectors. Shared helpers bound pagination and operations,
verify identity and retain reconciliation IDs. Terraform, Helm, cxcli, vpngw
and Grafana query workflows stay with their owners; AI services have selection
and integration guidance. See [the skill guide](nebius/README.md).

### `nebius-audit-log`

`nebius-audit-log` is an explicit-only read-only workflow for Nebius Control
Plane Audit Logs investigations. It verifies the configured CLI caller and
effective tenant audit-read access, requires explicit resource/subject/current-
subject/tenant-wide selection, and resolves the origin region without guessing.
Offline previews make no CLI calls. Queries have time, output and page bounds;
sanitized summary/JSON reports distinguish complete, empty, denied and partial
results. See the [skill guide](nebius-audit-log/README.md) for changed flags and
continuation rules.

### `nebius-grafana-query`

`nebius-grafana-query` is the implicitly selectable, read-only operational
workflow for an already-configured `grafana-nebius` MCP server. It discovers
datasource UIDs and scope dimensions, resolves one absolute query window, and
proves federation before running bounded PromQL, LogQL, or Tempo queries as the
pinned human user. Requests can name one or many tenants, projects, and
resources; absent scope dimensions fail closed, and bare “any” does not grant
fleet-wide enumeration.

Results use a ranked, signal-aware Markdown report: explicit user grouping and
ordering win, otherwise the requested field is sorted problem-first with
stable scope attribution. The default table displays up to 20 rows with total,
omitted, and global-completeness notes. Gauges use per-group window minimum,
average, and maximum; counters use increase or rate; logs use counts and
exact first/last occurrence when a supported bounded method provides it;
traces use count/error, exact full-window duration minimum/average/maximum only
when supported, and supported full-window quantiles with approximation
disclosed. Coverage/access is separate from query and tool health.

Traces prefer proxied Tempo tools and use only a fixed GET-only
datasource-proxy fallback when those tools are unavailable. Missing server,
configuration, or authentication routes back to the explicit installer skill.

The same skill is the structured evidence provider for `troubleshoot` and
the current task lead. Those callers decide whether telemetry can change a named
hypothesis or operational criterion and supply explicit authority, deployed
selectors, absolute windows, one evidenced matching signal, and a query budget.
Evaluation also supplies one exact criterion fit with candidate/control
attribution and predefined pass, fail, and inconclusive rules. Invalid or
missing fits cause zero calls; datasource readiness is never signal discovery.
One lazy datasource listing is reused as readiness for the workflow run;
failure disables observability without installer handoff or retry. Each
embedded provider call attempts at most one admitted query, then returns for a
caller ledger update; the cumulative six-query fast and four-query deep
allowances are ceilings, not batch targets. The provider returns redacted facts
and data gaps without claiming root cause or an evaluation grade. Every
response returns updated connectivity and total, fast, and deep remaining
budgets;
pre-query validation gaps return `rejected` with zero calls and unchanged
state.

### `optimize-pytest`

`optimize-pytest` measures and improves pytest feedback time without weakening
test selection, outcomes, isolation, or the complete correctness gate. It
separates startup, collection, setup, call, and teardown costs, then ranks
cumulative contributors across fixtures, imports, parametrization, plugins,
coverage, reporting, and test boundaries.

Use the [optional comparison helpers](optimize-pytest/references/comparison.md)
to check per-test outcomes, coverage and equivalent timing samples. Supply
existing evidence or record missing results in a separate serial diagnostic.
Routine Implement and Align checks remain independent.

The skill keeps review and diagnosis report-only, permits focused changes only
for explicit optimization requests, and evidence-gates xdist, testmon,
duration-balanced sharding, persistent artifacts, dependency changes, and
build-system escalation.

### `publish-helm`

`publish-helm` publishes an OCI Helm chart end to end from the current project
folder. It requires an explicit release tag and a publish destination from the
caller or project workflow configuration, can create setup assets when missing
or explicitly requested, preps chart release changes on a feature branch
including the `Chart.yaml` version bump, hands off to `create-pr` and
`merge-pr`, tags from the default branch, waits for the tag-triggered workflow,
verifies the pushed chart with `helm pull`, and returns a publish report.

### `publish-image`

`publish-image` publishes a container image end to end from the current project
folder. It collects image and registry inputs without storing secret values,
can create setup assets when missing or explicitly requested, preps changelog
release changes on a feature branch, hands off to `create-pr` and `merge-pr`,
tags from the default branch, waits for the tag-triggered workflow, verifies
the image with `docker buildx imagetools inspect`, and returns a publish
report.

### `withdraw-release`

Use `$withdraw-release --release <version-or-exact-tag>` to withdraw a published
GitHub release. Optional `--repo`, `--project-dir`, `--reason` and read-only
`--dry-run` select scope and notice text. Mutable assets are removed; immutable
releases receive a WITHDRAWN title and explicit downloads-remain warning. Both
retain the page/tag and are excluded from latest. Repeat to resume or verify.
See [Withdraw Release](withdraw-release/SKILL.md).

### `publish-release`

`publish-release` publishes a package or application release with one resumable
invocation. It reviews and commits current repository work through `create-pr`,
reuses the feature branch or creates a release branch from default, and merges
through `merge-pr`. GitHub approval waits are visible and bounded to ten minutes;
`--resume` continues after timeout. An isolated clone tags the exact verified
merge result, and the skill verifies the matching workflow and downloaded assets
before reporting the release URL. See its [README](publish-release/README.md).

### `python-project`

`python-project` scaffolds and hardens Python repositories with one uv-first
dependency workflow for new projects, generated and reviewed `uv.lock`,
profile-selected dependencies, `src/` layout, Ruff, pytest, and locked CI. It
preserves an existing package manager unless migration is explicitly requested.

### `github-report`

`github-report` groups completed GitHub activity by repository and human
contributor, with Worked PRs and Worked Issues per user followed by one shared
Open Backlog. Defaults are all eligible users and the last 90 days; use
`--user TEXT` for a case-insensitive login/profile-name substring. The shared
open inventory includes every author and age and is unchanged by that filter.
Use `--date YYYY-MM-DD`, comma-separated `--repo`, and `--project FOLDER` as
needed. Folder inference remains evidence-backed with inline uncertainty.
Shared work repeats with each contributor's role; repository totals count
unique GitHub items. The header contains only User/Repository/optional Folder
and Date. Reporting is read-only and does not save files or publish. See
[usage and evidence boundaries](github-report/README.md).

Use `--loc-modifications-report --owner example-org --top 3` for one aggregate
LOC Modifications ranking across all visible owned repositories. The total is
whole-PR additions plus deletions for merges in the interval, attributed to PR
authors, including non-code files. `--owner` also works for normal reporting;
`--top` is LOC-only and `--project` is activity-only. `--date` is the start date.

### `jira-report`

`jira-report` reports dated Jira involvement through the connected MCP, using
the authenticated user and last 90 days by default. Use `--user EMAIL_OR_ID`,
`--date YYYY-MM-DD`, and `--title TEXT` to select a person, start date and literal
case-insensitive title substring. Assignments, Participants membership, reporting,
any authored comments and explicit credited contributions require dated evidence
in the interval. Participants qualifies through recorded additions or proven
initial membership; current membership alone does not qualify.
The four columns are Ticket #, Title, Date and Status. Date is latest qualifying
recorded involvement; Status is Jira's current exact value. Missing comments,
history or pagination remain explicit coverage limits. The skill is company-neutral,
read-only and does not configure connectors or save reports automatically. See
[usage and evidence boundaries](jira-report/README.md).

### `github-issues`

Describe a concrete GitHub issue task or run `$github-issues` from a product
folder to research its owned and proven-affected issues. Natural requests map
to the same actions/selectors; assessment alone stays read-only, while comments,
labels, saved plans and closure follow the requested effect authority. Named
standalone invocations retain the effects below. Use `--project vpngw` or an exact recognized root to
select one product; ambiguous multi-product roots ask for a choice. Explicit
`--project .` selects all projects. Use --filter "bug,reviewed" for
issues carrying every listed label. Numbers and filters intersect project scope.
All matching open issues are selected unless --issue-batch explicitly caps them;
project priorities change processing order only.

Default review investigates discussion, contracts, source/tests/docs and relevant
external evidence, distinguishes bug/gap/new-feature/enhancement claims, and
publishes concise findings with independent reviewed status, supported types,
optional whole-issue findings and related-group labels. Reviewed is green and
means assessed, with no design or delivery commitment; bug stays red. Use
feature-request for new capabilities and enhancement for existing improvements.
Scoped missing labels may be created; issue state stays unchanged. Related
labels and direct links do not imply duplicate status or shared-plan membership.

An explicit `being-fixed` request may create/reuse that progress label only when
separately authorized implementation is underway. It grants no repair or closure
authority; its lifecycle owner removes it after verified merged closure or when
the repair ends, preserving unrelated labels.

Only `--action create-plan` invokes design and saves eligible compatible batch plans
and a verified project overview for separate implementation approval. Default
review creates no artifacts or implementation proposal. Detailed plans remain
file-only; every member retains its own criteria and actual owning project.
Natural approval of the exact proposal uses ordinary local implementation;
explicit `$implement` selects that workflow. Neither review nor planning grants
publication or closure authority. Only --action close permits fresh, fully
justified closure with a verified explanation and independent state/reason
readback. Deferred, unresolved and uncertain issues remain open. Read-only PR
callers retain their outer owner; no standalone effects flow into that adviser.

See [usage and boundaries](github-issues/README.md).

### `review-pr`

The [shared assessment](review-pr/references/contribution-assessment.md)
separates intent, solution trade-offs and implementation evidence. Research
significant decisions and preserve equally suitable designs. Use one verified
[contributor summary](review-pr/assets/review-template.md) with separate
advice, validation and blockers. Strict report-only excludes hosted dispatch.

Use `$review-pr --pr 42` for an explicit single target (number, URL or branch).
`--pr` requires a value and overrides valid `--label` and `--pr-batch` options
with a notice. Review still considers the PR's actual labels and state and may
update status labels under existing authority; ignored options never set labels.
Existing positional/current-branch and label-only batch selection remain supported.

`review-pr` preserves your working branch, index and files throughout every
standalone or nested review. Checkout-dependent work uses an independent private
repository. Safe fixes may advance the remote PR; your local branch stays unchanged.
Unused global LFS settings are tolerated without executing LFS; actual LFS-managed
content remains unsupported and stops private review explicitly.

`review-pr` is the merge-readiness skill for pull requests. Use it to review a
PR by number, URL, or current branch against its base branch, inspect GitHub
checks and review state, fix safe issues when the branch can be updated safely,
resolve straightforward conflicts when possible, and report remaining blockers.
Retained historical workflow bindings continue to protect their exact candidate
and publication authority; retirement does not resolve those bindings.

Explicit review-and-close requests include independently resolved directly
closing-linked issues unless the user excludes issue changes. Selecting only
one PR does not exclude its issues. When replacement work is already merged,
verify current-default coverage and each issue's criteria, then comment, close
as completed and verify each effect before returning. Report concrete gaps for
issues left open; plain review, audit-only and enrolled ownership limits remain.

### `shell-scripting`

`shell-scripting` is the Bash engineering skill for creating, reviewing, and
hardening `.sh` automation.

### `terraform`

`terraform` generates and improves Terraform modules and infrastructure
repositories with reusable structure, state guidance, validation, security
controls, examples, and CI expectations.

### `troubleshoot`

`troubleshoot` uses layered, evidence-driven failing-path coverage and causally investigates difficult code, shell, CI, installed
software, service, container, network, storage, and infrastructure failures.
It preserves evidence, maintains competing hypotheses, runs discriminating
experiments, proves the earliest causal divergence, applies the smallest
durable repair, and verifies the original failure plus affected boundaries.
Live mutations are bounded to confirmed non-production unless the user
authorizes an exact production action; destructive and high-impact changes
always require action-specific approval.

Seven phases preserve the canonical states and initially route code,
infrastructure, mixed or undetermined failures. Scoped hypothesis exclusions reopen
on contradictory evidence or relevant changes. One coordinator may assign independent
questions to normally two enforceably read-only native investigators (ceiling three),
under five-minute deadlines and one shared budget. Host authorization remains binding;
active diagnostics and repair stay with the coordinator, with serial fallback.
Technology guides include exact version/resource boundaries, NVIDIA, AMD, Kubernetes
and provider proof limits. Aggregate evaluation includes every investigator and
separate coordination overhead; missing child traces or usage cannot qualify gains.

Discovery starts with the implicated component, effective configuration and immediate
dependencies. Evidence determines expansion. Record examined and material unexamined
boundaries, window, clock uncertainty and evidence validity; unexamined stays unknown.
There is no mandatory global inventory or eight-row log ledger. Versions and official
documentation are checked when commands or interpretations depend on them.

Technology procedures load only for implicated Slurm, Soperator, Kubernetes, Nebius,
Linux, network, storage, GPU or code boundaries. Each guide separates competing
explanations using the cheapest distinguishing evidence. ActiveChecks remain distinct
from passive or workload-coupled checks. Experiments have predictions, bounds, effects
and next decisions. Three consecutive low-information observations trigger a model
revision without resetting remediation budgets.

The concise canonical report states cause, repair, verified scope, material gaps and
next action. Detailed ledgers remain internal. Hooks validate structural coordination
and selected boundaries, not causal proof or semantic hypothesis novelty. The collector
and trial runner use schema 2; see the target README for selective bounds and counts.

For live product validation, `troubleshoot` records causal ownership, target
recovery state, and evidence lineage separately and freezes each trial's
declared workflow. Authorized stabilization may restore a degraded target, but
an out-of-band mutation that performs, bypasses, or pre-satisfies a
product-owned step intervenes in the affected trial; so does nominally
read-only observation when it changes criterion-relevant state or execution. A
verified product fix requires an implemented owner-correct repair, a declared
or independently proven known-good checkpoint before the earliest product
divergence or contamination, quiescent prior writers, observed product-owned
transitions, and independent postconditions. Checkpoint replay proves only the
affected segment unless the full workflow is rerun.

Runtime observability is a gated experiment rather than a default discovery
step. When a deployed-runtime hypothesis needs scoped facts,
`troubleshoot` invokes `nebius-grafana-query` in evidence-provider mode after
one matching signal has non-Grafana provenance and authority, deployed
selector, and absolute window are proven. It reuses one readiness result,
admits one cheapest decision-changing query per provider call, enters deep
queries only when fast evidence leaves named hypotheses indistinguishable, and
retains all causal interpretation. Unavailable optional telemetry is skipped;
decisive missing telemetry becomes `BLOCKED_MISSING_EVIDENCE`.

After causal proof, `troubleshoot` keeps localized invariant-restoring repairs
inside its own workflow. A durable remedy that changes
architecture topology, component or service responsibilities or boundaries, a
public interface, data ownership or lifecycle, a migration, or a
cross-component workflow is routed through `design` before implementation.
Implementation size, algorithmic complexity, concurrency difficulty, or a
large rewrite inside one existing private boundary does not trigger `design`.
That handoff receives the proven causal chain, violated invariant,
requirements, constraints, non-goals, fixed technologies, and regression
oracle. `design` owns solution design and the `/plan` handoff;
`troubleshoot` retains post-implementation verification and final causal
reporting. Local Implement tasks retain the failed candidate, frozen
checks and diagnostics. A root-owned investigation identifies the causal owner;
a retry consumes the existing task budget. Authentication, policy and unknown
writer failures are not blindly retried. Historical repair-control records are
retained during migration, with consumed and remaining budgets explicitly
mapped instead of reset. No classifier or phase-coordinator callback is part of
the lead delivery path.

After one remediation fails against the same blocker, `troubleshoot` starts a
bounded tranche before another repair. Each session defaults to five attempts
and 120 active minutes, with optional `$troubleshoot --attempt-limit=N` and
`--time-limit-minutes=N` flags capped at 10/180. A task-specific
earlier stop remains workflow guidance in prose and cannot be represented as a
free-text numeric override; it leaves the canonical marker active with a null
stop trigger and returns a normal structured report. Every retry requires newly acquired logs,
stack traces, code inspection, runtime-state evidence, or an equivalent
observation plus a genuinely new falsifiable hypothesis. If that gate cannot be
satisfied, no retry runs and a structured investigation report identifies the
missing evidence and next action. Each non-terminal failure is reported as
progress; after the exact private state update records exhaustion, other tool use
stops and a concise user-visible report is returned. An ordinary incomplete,
malformed, partial, `FAIL`, or `UNKNOWN` report is advisory: the Stop hook
records it without requesting another turn, denying later tools, or emitting a
generated fallback. Exact remediation-budget exhaustion retains one bounded
correction and a redacted concise fallback. When
the hook supplies an exhausted-budget report, the assistant returns it verbatim
instead of rewriting its exact marker-derived fields. Historical exhausted v1 data
markers remain report-only without requiring invented evidence or authored
attempt IDs. Previous v2 and v3 state fails closed for exact marker repair rather
than continuing under a dual-limits compatibility path, while all newly authored
state uses the canonical v4 data schema. A new user instruction is required for
fresh state; an exhausted tranche cannot be reopened. The optional
`troubleshoot/assets/hooks` bundle enforces the
recorded private task-state budget at supported `UserPromptSubmit`, `PreToolUse`,
and `Stop` boundaries. Its v3 report obligation records one terminal status
without a correction counter. Ordinary sensitive or unsafe reports stop with a
generic warning and no automatic replacement; Stop does not retract output
already rendered by the host. Local report evidence prefers repository-relative
labels and admits relative, native absolute, home-relative, or strict local
`file:` targets only when canonical resolution keeps them inside the full Git
repository root. Without a proven Git root, absolute, home-relative, and local
`file:` forms remain unsafe. Contained format defects remain advisory;
outside-root, escaping, ambiguous or renderer-active, sensitive, or unsafe-URI
targets remain terminal. Every canonical
attempt is bound to the marker's exact blocker key,
so an old ledger copied onto an independent issue is rejected as invalid rather
than exhausting that issue. The hook does not infer causal identity or attempts
from raw command failures. Attempt entries are appended only after remediation
and verification complete; planned or in-progress work remains in prose with
an empty ledger. A malformed partial entry receives one atomic remove-or-
complete repair instruction listing all missing canonical fields.

## Source Hook Catalog

Native manifests are generated from every classified source hook template.
Worktree and Troubleshoot share one completion arbiter. Codex additionally
registers the Implement dispatch heartbeat and its lifecycle cleanup. Shared
hooks remain available after SDLC retirement.

| Registration | Source entrypoint | Description |
| --- | --- | --- |
| `SessionStart` matching `startup\|resume\|clear\|compact` | `global-context-management` [`session_start_context.py.template`](global-context-management/assets/session_start_context.py.template), installed from its byte-identical `config-codex` mirror | Resolves the workspace root and advertises the session-scoped private `current.md` path. It secures existing task-state permissions and creates an empty `0700`/`0600` scaffold only after compaction. Missing session information or unsafe initialization degrades to unavailable context instead of blocking the session. |
| `SessionStart` matching `startup\|resume\|clear\|compact` | `maintain-project-specs` [`project_specs_lifecycle.py`](maintain-project-specs/assets/hooks/project_specs_lifecycle.py) | Reads the actual canonical markers, stays silent for a current v2 pair, and otherwise emits bounded `CONTRACT_PENDING`, `CONTRACT_INVALID`, or `CONTRACT_MIGRATION_REQUIRED` context. It never derives status from a missing private `lifecycle.json` and never authors repository files. |
| `UserPromptSubmit` for all prompts | `global-context-management` [`user_prompt_context.py.template`](global-context-management/assets/user_prompt_context.py.template), installed from its byte-identical `config-codex` mirror | Emits nothing for a simple prompt. For a complex prompt, it creates or secures the empty task-state scaffold, suggests a bounded set of related same-workspace state-file paths without injecting their contents, and adds context-management guidance. A local opt-in policy may also request bounded read-only subagents. |
| `UserPromptSubmit` for all prompts | `commit` [`commit_intent.py`](commit/assets/hooks/commit_intent.py) | Records a separate nonauthorizing receipt containing current repository/session/turn/prompt digests for eligible root turns. The root agent interprets action intent semantically, including natural language and skill mentions anywhere, and binds the exact receipt plus a typed action during canonical preparation. Receipt replay, generated origins, raw staging and raw commits remain denied. The hook never stages, commits, pushes, or overwrites active authorization. |
| `UserPromptSubmit` for all prompts | `troubleshoot` [`remediation_attempt_guard.py`](troubleshoot/assets/hooks/remediation_attempt_guard.py) | Parses only an exact leading `$troubleshoot`, authorizes default or explicitly bounded attempt/time limits, records the private authorization sidecar, and establishes a separate same-session terminal-report obligation without storing the prompt. It supplies bounded profile or repair context and blocks invalid authorization transitions. A resolved marker remains completed evidence: a later bare invocation admits discovery without preemptive next-tranche state, while explicit profile flags preserve the marker through the profile-only handshake. |
| `UserPromptSubmit` for all prompts | `maintain-project-specs` [`project_specs_lifecycle.py`](maintain-project-specs/assets/hooks/project_specs_lifecycle.py) | For direct root-user turns, stages only prompt/session/turn digests plus unclassified intent metadata and injects statement-level classification guidance. It skips workers, generated/Stop/system/compaction turns, and secret-bearing input; raw prompt text is never persisted. Root agents own semantic classification and paired spec publication. |
| `SessionStart`, `UserPromptSubmit`, and `PreToolUse` | `worktree` [`session_start_local_workflow.py`](worktree/assets/hooks/session_start_local_workflow.py) | Reports bounded shared workflow status at real host events. It does not launch, reconnect or resume work. Retained Implement contexts still use this hook. |
| `PreToolUse` matching `^Bash$` | `agent-nebius-auth-setup` [`pre_tool_use_nebius_auth.py`](agent-nebius-auth-setup/assets/hooks/pre_tool_use_nebius_auth.py) | Activates only for Nebius-sensitive Bash commands. It resolves the explicit task project or sanitized default profile, validates the canonical owned mode-`0600` credential, rejects token or environment disclosure and conflicting auth state, and rewrites an allowed command with renewable project/profile/credential context. Unrelated Bash commands pass unchanged; relevant unsafe or internally failing cases are denied. |
| `PreToolUse` matching `Bash\|apply_patch\|Edit\|Write\|mcp__.*\|Skill` | `worktree` [`pre_tool_use_sdlc_policy.py`](worktree/assets/hooks/pre_tool_use_sdlc_policy.py) | Checks commit records, Implement helper calls and retired skill requests even with no active run. Retained workflows add their own write, secret, Git, publication and MCP checks. Invalid state or an internal error denies the call. |
| `PreToolUse` matching `*` | `troubleshoot` [`remediation_attempt_guard.py`](troubleshoot/assets/hooks/remediation_attempt_guard.py) | Validates the parent-authored remediation marker and its authorization handshake. A normally missing or resolved marker passes. Pending, invalid, exhausted, or terminally locked state blocks tool use except for one exact `apply_patch` targeting the advertised `current.md`: update when it exists or add only when absent. Delete, delete/add replacement, shell rewrites, and other tools remain denied. Ordinary report-quality and sensitive-detection dispositions never deny later tools; incompatible report state remains a trusted-state boundary requiring a fresh session. |
| `Stop` for all stops | shared [`stop_lifecycle_arbiter.py`](maintain-project-specs/assets/hooks/stop_lifecycle_arbiter.py), carried byte-identically by `maintain-project-specs`, `worktree`, and `troubleshoot` | Evaluates troubleshooting and retained workflow obligations. An active Codex Implement generation also contributes its whole-scope assessment before report finalization. A terminal decision takes precedence over requests to continue. |

Matching event handlers must not rely on ordering. Both hosts can execute
matching registrations concurrently. One Stop arbiter runs its delegates in
order; `continue: false` takes precedence over a continuation request. Claude
continuation is capped at eight attempts per native prompt and leaves unfinished
workflow state resumable.

Owner manifests remain in `assets/hooks.json.template`. The shared host adapter
binds commands, private homes, native prompt/session IDs, and Claude Bash worker
identities. The authentication adapter owns Claude command rewrites so auth and
worker bindings cannot overwrite each other. `Edit` and `Write` receive the same
shared workflow write checks as patches. Troubleshooting permits only one
exact state edit (or initial write) at its advertised safe path. Ordinary
Implement has no SDLC hook prerequisite. Shared ownership guards remain
installed for their other consumers and do not restart retired workflows.
Passive reporting ignores retained SDLC project registrations, so archived
watcher snapshots do not generate current-session warnings. Current Implement
reporting still checks freshness and reports unavailable observations.

Global context policy can be overridden in the selected home's
`hooks/global_context_policy.json`; reinstalls preserve this operator-owned
policy, including an explicit opt-out. Native plugins otherwise read their bundled
policy. Claude offers validated native user-role candidates when recursive
definitions have no duplicate names or discoverable project shadows, alongside
the available built-in Explore helper. Effective CLI and managed overrides
still need inspection. Codex retains its configured read-only roles. Hooks do
not create cloud credentials, configure
models, or perform `config-codex` reconciliation. Restart the selected agent
after changing installed hooks.

## Plugin Installation

The **Nebius Platform Services** plugin packages all 61 skills, their reviewed
native hooks and any declared MCP configurations. The technical selector is
`skills@nebius-ps-services`. Both Git-root marketplaces point to `./skills`;
skill folders stay in place. This bundle currently declares no MCP servers.
Future MCP definitions belong in the native manifest/configuration, with secrets
kept in the host's protected runtime storage.

Trusted application coordinators can join a single local Codex install
through the [private handover contract](install-plugins/references/native-lifecycle.md#application-handover).
Routine installation grants no worker control.

Use the `install-plugins` skill for lifecycle operations. These are agent skill
invocations, not a shell executable named `install-plugins`:

```text
$install-plugins --local
$install-plugins --local /path/to/nebius-ps-services
$install-plugins --local --trust-and-enable-hooks
$install-plugins --local --agent codex --pause-mcp
$install-plugins --remote nebius/nebius-ps-services --plugin skills
$install-plugins --remote owner/marketplace --all --ref main
$install-plugins --update skills@nebius-ps-services
$install-plugins --check skills@nebius-ps-services
$install-plugins --remove skills@nebius-ps-services
```

Local mode discovers the Git root from the current directory (including
`skills/`) and installs every installable marketplace entry from the current
working tree, including uncommitted edits. Remote entries are listed and
skipped. Approved Codex applications can verify running builds and tool
definitions even on an unchanged install. Confirmed drift triggers one
shared refresh and a recheck. Follow the
[MCP results](install-plugins/README.md#verify-the-running-mcp-after-a-local-install)
for any session restart. The caller's repository is independent of the installed skill's
location. `--local` selects the source; the helper installs at user scope, not
only for the current project. Remote mode requires repeated `--plugin NAME` selections or
explicit `--all`; `--ref` selects the remote revision. Add `--agent claude` or
`--agent codex` to choose a host; the default is the executing agent.
Claude's packaged skill invocation is `/skills:install-plugins`.

Add `--trust-and-enable-hooks` to install/update to authorize selected installed
hook trust and enablement without a second confirmation, including unchanged
packages. Changing one skill can invalidate approval of all hooks in its plugin.
Include the flag on the authorized reinstall so Codex refreshes discovery before
approval. Check the next hook event in the affected session after reload.
Omission preserves native review. Managed policy and global disabling
remain effective. Hook failures retain successful installation and return nonzero;
Claude effective hook policy remains unverified by this adapter. See the
[hook activation contract](install-plugins/references/hook-activation.md).

For approved local upgrades blocked by a bundled MCP server, use
[`--pause-mcp`](install-plugins/README.md#upgrade-a-busy-application-while-keeping-codex-running)
with or without `--local`. Participating applications coordinate backup,
upgrade and service restoration, including a graceful stop of the verified
idle server if needed. Codex stays running. The MCP
refresh may reach all loaded conversations. This opt-in never implies force.

Active tasks do not automatically delay installation. The installer skill's
[consumer assessment](install-plugins/references/native-lifecycle.md#active-consumer-assessment)
checks actual replacement/reload effects against pinned inputs and later reads.
Use its direct PID-only lookup for Codex heartbeat consumers. Searching for the
protected filename in inline Python can trigger the execution guard.
Independent work may continue; real migration quiescence and ownership gates remain.

### First installation

Install the selected host's CLI first. The native commands below were checked
with Codex 0.174.0 and Claude Code 2.1.332. The source migration helper also
requires Python 3.11+ and Git. No Node.js dependency or preinstalled
`install-plugins` skill is required for the native path.

### Use the installed installer with any repository

Once this catalog is installed, use the namespaced skill in Codex chat:

```text
$skills:install-plugins
```

The default is `--local`: install from the caller's current Git repository on
the executing host. Explicit actions override this default; `--force` remains
opt-in and requires explicit `--local --agent codex`. To select another checkout:

```text
$skills:install-plugins --local /path/to/repository --agent codex
```

The helper belongs to the installed skill, while `--local` selects the target
Git checkout. The target does not need a copy of this catalog's Python helper.
For raw skills without plugin metadata, prepare the repository first:

```text
$skills:align-skill /path/to/repository
$skills:install-plugins --local /path/to/repository --agent codex
```

Repository-wide alignment prepares missing metadata for both hosts, preserving
existing package boundaries. Nonstandard layouts receive a relocation proposal
before files move. Single-skill and report-only requests remain narrow.
Host-specific components and differing skill discovery require an explicit
mapping before adding missing host metadata.
See [plugin preparation](align-skill/references/plugin-packaging.md).

### Bootstrap or refresh this catalog

The commands below apply to this catalog checkout. They are separate from using
the installed skill to target another repository.

Choose the appropriate starting point:

| Existing setup | Installation path |
| --- | --- |
| No copied skills/hooks from this catalog | Native commands below |
| This catalog's copied skills or direct hooks exist | [Migrate copied installations](#migrate-copied-installations) |
| Native plugin already installed from this source | `$install-plugins --local` to refresh local changes |

For a clean installation from a local checkout, run the commands for your host
from the Git root or any descendant. The one plugin contains all 61 skills,
including `install-plugins`, and the host's declared hooks.

Codex:

```bash
repo_root="$(git rev-parse --show-toplevel)"
codex plugin marketplace add "$repo_root"
codex plugin add skills@nebius-ps-services
```

Claude Code:

```bash
repo_root="$(git rev-parse --show-toplevel)"
claude plugin marketplace add "$repo_root"
claude plugin install skills@nebius-ps-services --scope user
```

For a clean installation from GitHub, the selected published revision must
contain the plugin manifests and marketplaces. Choose one host:

```bash
codex plugin marketplace add https://github.com/nebius/nebius-ps-services
codex plugin add skills@nebius-ps-services
```

```bash
claude plugin marketplace add https://github.com/nebius/nebius-ps-services
claude plugin install skills@nebius-ps-services --scope user
```

These commands install the revision published to Git. Unpublished local changes
are available only through local installation. For a specific remote revision,
Codex accepts `marketplace add <source> --ref <ref>`; Claude accepts
`marketplace add <source>#<ref>`. A marketplace name already registered to a
different source must be reconciled before switching between local and remote:
inspect `codex plugin marketplace list` or `claude plugin marketplace list`.
Do not register a competing source under the same name.

Start a fresh Codex session and review new hooks with `/hooks`. For Claude,
start a fresh session or run `/reload-plugins`. Native installation does not
prove hook trust, MCP authentication or successful runtime execution. See
[Codex hooks](https://learn.chatgpt.com/docs/hooks) and
[Claude plugin installation](https://code.claude.com/docs/en/discover-plugins).

### Migrate copied installations

If this catalog was previously installed as copied skills or direct hooks,
close the matching host sessions and run the checkout helper from an external
terminal. For Codex, from the Git root or any descendant:

```bash
repo_root="$(git rev-parse --show-toplevel)"
python3 -B "$repo_root/skills/install-plugins/scripts/install_plugins.py" \
  --local "$repo_root" --agent codex
```

For Claude Code:

```bash
repo_root="$(git rev-parse --show-toplevel)"
python3 -B "$repo_root/skills/install-plugins/scripts/install_plugins.py" \
  --local "$repo_root" --agent claude
```

For Codex, explicitly opt into stopping active sessions and jobs before installing
by adding `--force` to the source helper command in an external terminal:

```bash
repo_root="$(git rev-parse --show-toplevel)"
python3 -B "$repo_root/skills/install-plugins/scripts/install_plugins.py" \
  --local "$repo_root" --agent codex --force
```

This can interrupt your Codex work across repositories. It validates the source
and ownership, refuses pending recovery, stops the selected-home managed daemon,
then sends TERM and, after a bounded wait, KILL to remaining identified Codex
processes and their child jobs. It rechecks identities before signals and normal
quiescence before installation. It refuses to stop its own Codex host, unrelated
processes, other users' processes or unproven copied-runtime jobs. Restarted hosts
remain blockers; close the reconnecting client before retrying. The option
requires explicit `--agent codex` and local packages on macOS/Linux. Shutdown
results are reported separately if installation fails; nothing is automatically
restarted and hook trust still requires review.

Keep the original `HOME` and any custom `CODEX_HOME` or `CLAUDE_CONFIG_DIR`.
The helper works before the skill is installed and performs migration only
when ownership is proven. Do not use direct native installation to skip it.

`QUIESCENCE_REQUIRED` reports bounded process IDs and match reasons, plus an
exact `details.continuation.command` when a safe checkout helper is available.
Copy that command into an external terminal after the matching sessions exit;
closing a chat tab may leave the host process running. The check is conservative
and can match other sessions of the selected host. It does not claim that each
process is actually using the copied runtime. Waiting inside a blocking session
or installing the installer again cannot resolve that condition.

Finish or cancel background jobs through their owning sessions, exit terminal
Codex sessions with `/quit`, and quit desktop/IDE clients. A managed background
server may remain after those windows close. Once its work is finished, stop it
from the external terminal, then rerun the source migration command:

```bash
codex app-server daemon stop
```

Stopping the daemon disconnects its sessions; it does not exit independent CLI
sessions. After successful migration, users of the managed daemon can restart
it with `codex app-server daemon start`, then reconnect and review new hooks.
Do not terminate every process matching a name. The installer reports any
remaining matches for inspection. See the
[migration and recovery guide](install-plugins/references/migration.md).

### Standalone skills with npx

With Node.js/npm available, `npx skills` can install standalone skill folders.
From this checkout's Git root, install all skills into the current project:

```bash
npx skills add ./skills --skill '*' --agent codex
```

Add `--global` for the user skill directory; use `--agent claude-code` for
Claude. `--skill install-plugins` selects only that skill. Use `--skill '*'`
with an explicit agent to keep the target scoped; `--all` selects all agents.
See the [Skills CLI reference](https://github.com/vercel-labs/skills/blob/main/docs/commands.md).

This is a skills-only distribution option. It does not register this native
plugin, its bundled hooks or MCP configuration, or migrate existing copied
registrations. Some workflow helpers require the authenticated native runtime.
Use native plugin installation for the complete bundle; adding just the
installer with npx still leaves the same migration preflight to complete.

### Hooks, migration and activation

Native manifests are the sole hook registration route. Do not copy plugin
hooks into global settings. The installer archives this repository's proven
legacy skill copies and hook payloads, removes only exact owned registrations,
and preserves unrelated settings and private workflow state. It refuses foreign
or modified hook ownership, mixed registrations and active consumers. Close
sessions using copied runtime code and run the source helper from a terminal
for that one-time migration. See [migration and recovery](install-plugins/references/migration.md).
Codex's existing `[hooks.state]` trust and enablement records are preserved;
inline event registrations still require reconciliation. Local preflight reports
ownership or active-session blockers before calling native inventory.
The former Bash installer is retired; no compatibility wrapper is provided.

Versioned Claude local packages may require a scoped native uninstall with
`--keep-data` and reinstall to refresh unchanged versions; the helper performs
this and checks source parity. A failed refresh may require reinstalling that
plugin. Codex uses a native cache copy. Claude can read local relative-source packages
directly from their checkout. Re-run local installation after source changes
and follow the reported component checks. The helper reports
installation, declared hooks/MCPs, dependencies, trust, authentication and
observed activation separately. New/changed Codex hooks still require native
review through `/hooks` or the desktop controls. Installing MCP configuration
does not complete sign-in or install external executables automatically.

Structured installer JSON remains on stdout; concise completion summaries go to
stderr and explicitly distinguish package success from unverified runtime
activation. Incomplete requested hook setup preserves the package and returns
nonzero. For [approved local application upgrades](install-plugins/README.md#local-application-state),
the installer checks explicit Codex checkout trust and delegates state handling
to the application. A blocked preflight prevents package replacement. State
verification, package delivery and runtime activation have separate results.
Resolve blocked, skipped or incomplete state checks before reloading the host.

The Codex Implement heartbeat retains native asynchronous scheduling, streaming
output and its 3660-second timeout through a direct exec launcher. Interrupt,
SessionEnd and startup/resume cleanup retain three-second timeouts. A single
synchronous Stop arbiter combines Implement and peer decisions. It preserves
the generation for approved continuation. Claude receives its supported
workflow hooks and uses ordinary lead coordination for Implement.

Removal preserves plugin data and shared private state. Failed migration keeps
private backups and a recovery journal. Repeated installs compare source and
installed bytes; interrupted effects and native timeouts require reconciliation.
Single-plugin updates refuse native operations that would update other plugins.
Local updates validate source declarations before replacing the installed package
and verify source stability and installed payload parity before reporting success.
Selected operations scope native inventory to their marketplace so an unrelated
global catalog cannot delay local installation. An unqualified `--check` still
lists all native inventory and can require access to that catalog.

Inspection follows each host's component defaults and manifest precedence,
including Codex's Claude-format fallback and portable MCP-only packages. Remote
reinstalls check copied/native conflicts even when source bytes are unchanged.
Migration rollback preserves destinations recreated by concurrent writers using
atomic no-replace restoration; unsupported filesystems retain recovery backups.

### Skills-only tools and verification

`npx skills` can discover/copy individual portable skills, but it does not install
this plugin's hooks or MCP configuration. It is not the installation route for
protected workflows that need sibling owners and authenticated native ownership.
Use the native plugin for the full catalog.

```bash
python3 -B global-context-management/scripts/check-plugin-manifests.py --catalogs
python3 -B install-plugins/scripts/test_install_plugins.py
python3 -B install-plugins/scripts/test_plugin_pause.py
python3 -B config-codex/scripts/test-plugin-hooks.py
python3 -B global-context-management/scripts/test-agent-installation.py
python3 -B worktree/scripts/test_lead_workflow_install.py
```

The source generator (`check-plugin-manifests.py --write --catalogs`) detects
unclassified hook templates and regenerates both host declarations. Installation
smokes use disposable native homes; static checks do not prove native hook trust,
fresh-session delivery or MCP authentication.
See [OpenAI plugins](https://developers.openai.com/plugins/build/plugins),
[Codex hooks](https://learn.chatgpt.com/docs/hooks) and
[Claude marketplace management](https://code.claude.com/docs/en/plugin-marketplaces).

## Ordinary PR and publication completion

Failed result CI stays blocking. After an authorized causal repair, the existing
completion owner supports a fresh allowlisted operator request for one exact
failed run. It tests the original merged result with the current trusted workflow,
journals before effects and preserves failures; scheduled recovery never retries.
See [the protected Actions protocol](merge-pr/references/actions-protocol.md).

`create-pr` defaults to complete code-review before publication, safe fixes and
a reviewed PR. Only explicit merge intent continues to merge-pr. `merge-pr` is the only ordinary merge
owner used by create-pr and all three publish skills. Review agents run locally;
Actions performs deterministic checks and protected Actions effects. Unsafe findings
and unresolved human objections stop.
See [Actions protocol](merge-pr/references/actions-protocol.md) and
[repository setup](../.github/merge-automation.md). Helm/image prep is content-only;
canonical whole-repository commits are followed by tagging the exact merge result.
Dependabot updates, including Docker, use the same local review path and wait for
an explicit operator dispatch. Plain review never merges; an explicit root
review-and-merge request delegates once to merge-pr, whose parent-owned review-pr
call returns without recursion. Every unmerged PR refreshes GitHub readiness;
only exact-head/base analysis from the same root operation may be reused. No
scheduled local agent initiates work. Automatic events
only report CI or recover authorized completion. Skill installation and workflow
deployment are separate from protection setup and live acceptance evidence.

GitHub Release publication continues through protected merge, exact-result CI,
tagging and asset verification in one invocation. Additional approvals share the
fixed three-hour phase deadline; there is no separate ten-minute approval cutoff.
PR readiness, merge settlement, post-merge verification and release execution have
independent budgets. Verification retains its deadline in the release checkpoint.
Only explicit resume renews waiting budgets, and a pending direct async merge
does not require queue membership.

Ordinary PR workflows use transaction-owned [checkout completion](create-pr/references/checkout-completion.md):
review always uses private execution without changing the caller checkout;
confirmed parent-owned merged results refresh only
eligible local refs; publication callers preserve their prepared checkout.

Publication YAML templates and deterministic evidence utilities are owned by
`github-workflows`. The `publish-release`, `publish-image` and `publish-helm`
skills retain their local preparation, protected merge, exact-result tagging
and verification responsibilities. Existing artifacts require original evidence;
existence alone is not success.

The Nebius skill includes an [SDK-first Kubernetes workload identity workflow](nebius/references/kubernetes-workload-identity.md)
for direct SecretStash and other IAM APIs, with optional ESO synchronization.

### Delivery profiles and continuation

The [Implement coding guidance](implement/references/implementation-loop.md)
owns ordinary brownfield work. One lead owns scope, optional delegation, checks,
review, integration and the next increment.

Session reporting is advisory and separate from the Codex dispatch heartbeat.
Neither promises idle wakeup or desktop notifications. Sleep or a closed session
interrupts work;
continue from the private checkpoint and actual job state. Explicit
[`nosleep4mac`](nosleep4mac/README.md) remains separate host policy.

Preserve old candidates and evidence during quiescent handoff. A mode change
never completes unfinished work or resets budgets. Old engine contracts and
verification remain historical only.

### Planning and implementation cycle evidence

Implement maintains one accepted backlog, one bounded queue and one thirty-minute
heartbeat. Planner batches and lead decisions enter the existing receipt journal;
cycle closure carries unresolved actions and stable acceptance-unit deltas.
Compact orchestration acknowledgments avoid repeating those ledgers in tool
output; canonical receipts retain the complete evidence and claims retain their
actual reservation and dispatch decision.
Useful work launches before the ten-ready target is reached. Managed admission
remains 4 planning / 16 implementation / 1 lead, independently of the Codex
30-spawned-thread configuration and lower observed runtime capacity.
