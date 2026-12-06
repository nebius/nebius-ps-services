# Repository workspace research and design decision

Observed 2026-12-05. This report supports the selected
[repository workspace amendment](../behavior/repository-workspaces.md).
It is documentation evidence, not an AEP runtime qualification result.

## Executive summary

Repository selection, isolated task work and reviewable branch/PR output are
established patterns across coding-agent products. Worktrees are explicitly used
by Codex, Claude Code and Cursor local workflows. Cloud products also use fresh
clones, VMs or sandboxes; the evidence does not establish a universal worktree
default or universal safe multi-agent aggregation protocol.

AEP should retain its existing stronger private-copy/worktree design and make
the user journey and Run binding explicit. The default is one isolated writing
task, with dependency-based parallelism when justified and a single integrator.
Worktrees solve checkout separation; execution isolation, credentials, current
authority, independent verification and remote conflict control remain separate.

## Source coverage and provenance

Local evidence: current canonical REQ/FEAT-010/012/036/038; native Git,
distributed-run, WebUI and workspace contracts; `RunCreate`, `TaskAssignment`,
`RepositoryTaskResult`, `RepositoryIntegration`, repository OpenAPI routes;
native-profile application/API/frontend implementation. Native profile draft
authoring exists; that does not establish repository registration, cloning,
Run checkout execution or integration. `RunCreate` currently has no repository
selection. Existing repository result paths use a restricted ASCII grammar.

Official documentation below was retrieved directly. OpenAI documentation used
its documentation connector; other vendors and Git used Tavily against official
sites because matching vendor documentation connectors were not available.
Internal Slack/Confluence searches were skipped: no unresolved organizational
question could change this repository-local decision. No paid research job,
vendor installation, authentication repair or product runtime trial was needed.
Documentation is current at observation, not a claim about every historical
release. Cursor cleanup notes specifically describe version 3.5 and later.

| Product | Documented pattern | Implication and limit |
| --- | --- | --- |
| Codex | Independent chats use worktrees; each checkout has its own files while sharing Git metadata. Local and worktree handoff is supported. [Worktrees](https://learn.chatgpt.com/docs/environments/git-worktrees) | Supports keeping user foreground work separate. Sharing metadata is not an isolation boundary for mutually independent writers. |
| Claude Code | Sessions/subagents can use worktrees, with setup, retention and cleanup behavior. [Worktrees](https://code.claude.com/docs/en/worktrees) | Supports task-local worktrees. AEP must not copy a missing-worktree fallback into a human checkout or automatically execute repository setup. |
| Cursor | Local parallel candidates get separate worktrees; cloud agents clone into isolated VMs and use branches. [Worktrees](https://cursor.com/docs/configuration/worktrees), [cloud agents](https://cursor.com/docs/cloud-agent) | Candidate selection is distinct from merging. Local worktrees and cloud isolation are different mechanisms. |
| Devin | GitHub integration selects repositories; sessions start from fresh environment copies. Dynamic Workflows default to separate VMs/clones and exchange branches, with an explicit shared-VM alternative. [GitHub](https://docs.devin.ai/integrations/gh), [environment](https://docs.devin.ai/onboard-devin/environment), [workflows](https://docs.devin.ai/work-with-devin/dynamic-workflows) | Strong example of clone/branch fan-out and aggregation. Integration permissions do not prove each initiating user's entitlement. Shared working trees would violate AEP's independent-writer policy. |
| GitHub Copilot cloud agent | Repository/base selection and ephemeral execution; branch-limited writes and human-controlled PR review/merge. [Use](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/use-cloud-agent-on-github), [security](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/risks-and-mitigations), [environments](https://docs.github.com/enterprise-cloud@latest/copilot/tutorials/cloud-agent/build-guardrails) | Supports governed publication, not a claim that Copilot uses linked worktrees. Its GitHub Actions execution option is not selected for AEP. |
| OpenHands | Repository/branch onboarding, clone-and-attach sandboxes and configurable execution workspaces. [Onboarding](https://docs.openhands.dev/openhands/usage/cloud/github-installation), [clone and attach](https://docs.openhands.dev/cookbook/clone-and-attach), [workspace](https://docs.openhands.dev/openhands/usage/agent-canvas/overview) | Supports explicit repository resources. Its SDK excludes same-file mutations from parallel tool execution; this does not prove a general exclusive-branch integrator. [Parallel execution](https://docs.openhands.dev/sdk/guides/parallel-tool-execution) |

## Core concepts and internal mechanics

Git worktrees provide separate checkouts, HEADs and indexes, while ordinary refs
and repository configuration remain shared. Branch checkout ownership prevents
normal simultaneous checkout of one branch; it does not prevent another task
from changing shared metadata. Git also documents incomplete submodule support
for multiple worktrees. These are reasons to use a private repository per AEP
writer, not to treat a linked checkout as a security sandbox.
[Git worktree](https://git-scm.com/docs/git-worktree)

Local clones can hardlink objects; shared/reference clones may rely on alternates
whose source can change or disappear. Separate pathnames alone therefore do not
prove independent storage. AEP's qualified preparation must eliminate writable
sharing and bound the imported object/history closure.
[Git clone](https://git-scm.com/docs/git-clone)

Git's old-value check can protect a local ref update from a moved head. This is
only one part of AEP integration: it cannot establish current remote permissions,
provider branch protection or remote publication preconditions.
[Git update-ref](https://git-scm.com/docs/git-update-ref)

## Architecture and design principles

Use one path: repository registration → explicit Run selection → trusted staging
→ isolated tasks → independent verification → fenced integration → exact combined
validation → authorized publication. Reuse the existing AEP API, controller,
workflow/task graph, sandbox, artifacts, resource ledger and effects adapter.
Keep ASA ticket lifecycle and AEP execution separate.

Deterministic code owns identities, admission, permissions, budgets, claims,
fencing, acceptance and publication. The workflow orders these transitions.
Bounded agents explore code, propose task decomposition, edit and diagnose
failures; model claims cannot authorize work or prove task independence. Optional
model summaries are presentation only. This was reviewed through
`ai-agent-design` and applicable `system-design-rules` categories: interfaces and
ownership, isolation, effects, durable recovery, resource accounting and evidence.

The existing application and AI stack are fixed; no `app-stack` or `ai-stack`
selection is needed. No Nebius service, route, storage product or deployment
topology changes are selected; provider infrastructure redesign is out of scope.
Exact existing sandbox/storage profiles still require their own qualification.

## Requirement and decision coverage

| Item | Assessment | Evidence and acceptance gap |
| --- | --- | --- |
| R1 WebUI repository registration and selection | Supported; reuse project binding, explicit Run selection | Six products show repository/workspace selection; existing AEP routes are designed but not demonstrated end to end. |
| R2 Private checkout and branch default | Supported with private Git metadata per independent writer | Git, Codex, Claude and Cursor; prove object/config/ref separation in AEP. |
| R3 Credentials and remote effects | Keep outside model/writer; intersect current rights | AEP existing authority plus vendor permission boundaries; test revocation and lost responses. |
| R4 Parallelism and aggregation | Existing dependency graph and fenced integrator | Devin demonstrates branch handoff; Git supports local CAS. No vendor claim substitutes for AEP concurrency proof. |
| R5 Frozen checks and runtime isolation | Separate exact-source validation and private runtime resources | Worktrees do not isolate processes or credentials; sandbox/setup patterns support the distinction. |
| R6 Recovery, retention and capacity | Existing durable attempts, reservations and cleanup owner | Vendors have lifecycle policies; AEP must independently prove quiescence, artifact retention and no unknown-outcome replay. |
| R7 Multi-repo and compatibility | Explicit per-repo results; qualified path/submodule/LFS profiles | Git limitations and current AEP schemas; no atomic multi-repo publication claim. |
| R8 Simplicity and product boundary | No new queue/service or agent framework | Current architecture and direct product intent; ASA remains a bounded service caller. |

All decision groups have sufficient evidence for the selected design. Unresolved
items are implementation/qualification evidence, not an unrecorded architecture
choice. The initial 16-repository request ceiling and restricted path profile are
AEP product limits, not community recommendations; revisit through explicit
contract changes and measured workload needs.

## Use cases, advantages and disadvantages

Use the workflow for code changes, independent component tasks, regression
investigation and separately validated merge candidates. Read-only analysis can
use immutable snapshots without allocating a writable checkout. Avoid parallel
writers when shared claims or global build state make independence unprovable.

Benefits are protecting human work, explicit source identity, reviewable history,
bounded concurrency and reproducible combined validation. Costs include extra
clone/object/dependency storage, setup time, evidence retention and integration
conflicts. Worktrees alone are cheaper; that saving does not justify shared
mutable authority in independent AEP tasks. Optimize only after correctness and
measured capacity, using qualified immutable input reuse.

## Operational considerations and limitations

Repository setup can run executable code and consume resources. Cursor documents
setup commands and dependency-isolation concerns; OpenHands documents repository
setup scripts. Those conveniences are not authority for AEP to trust source
hooks or copy secrets. [Cursor setup](https://cursor.com/docs/configuration/worktrees),
[OpenHands setup](https://docs.openhands.dev/openhands/usage/customization/repository)

Codex and Claude document worktree retention/cleanup. Devin workflows document
durable replay and sessions can sleep/resume. These establish lifecycle needs,
not AEP cleanup correctness. AEP retains unknown resource/effect charges and
reconciles lost publication replies rather than repeating a remote write.
[Codex lifecycle](https://learn.chatgpt.com/docs/environments/git-worktrees),
[Claude lifecycle](https://code.claude.com/docs/en/worktrees),
[Devin recovery](https://docs.devin.ai/work-with-devin/dynamic-workflows)

This research did not benchmark clone speed, disk multiplication, throughput,
provider conflict semantics or AEP sandbox behavior. It does not prove universal
vendor exclusive-writer, clean-merge or no-data-loss guarantees. Current AEP path
constraints exclude spaces and Unicode; unsupported repositories must be refused
clearly until a broader byte-safe contract is designed and qualified.

## Alternatives and recommendations

| Option | Benefit | Cost/risk and decision |
| --- | --- | --- |
| Keep the existing implicit narrative only | No contract work | Run selection is absent from the closed wire schema; insufficient user/API journey. Reject. |
| One shared clone with linked task worktrees | Lower object-storage cost; familiar local workflow | Shared refs/config/objects undermine independent writer boundaries. Reject for concurrent AEP writers. |
| Private clone and task worktree, existing integrator | Meets current authority/isolation design; reuses owners | Higher storage/setup costs; selected default. |
| Private single checkout, serial execution | Simplest conservative execution | Valid read-only/special-profile alternative; cannot silently replace selected worktree or parallel qualification. |
| New orchestration/queue service | Independent scheduling machinery | Duplicates the existing task graph and durable ownership. Reject. |

Select the private-clone/worktree design. Implement its typed admission contract
first, then one complete repository vertical, parallel integration, governed
publication and recovery qualification. Do not expose a UI whose payload the
current API rejects. The [implementation handoff](../behavior/repository-workspaces.md#implementation-and-acceptance-handoff)
identifies owners, ordering, regression cases and rollout/rollback.

## References and proof boundary

Original official links are placed with each claim above. No community anecdotes
were needed to settle the decision; community prevalence is inferred only to the
extent demonstrated by these representative products. AEP's normative behavior
is the selected contract, not the behavior of any one vendor. Documentation and
static checks establish design consistency only; runtime gates remain open.
