# Repository workspaces and parallel engineering

Selected design amendment, 2026-12-05. The W-01 typed contract prerequisite is
implemented; application delivery and runtime qualification remain pending.
This refines REQ/FEAT-010, 012, 036 and 038. Schema validation accepts explicit
repository input; no live Run admission or repository capability is enabled.

## Decision and ownership

Users register a project repository through the AEP WebUI, then select it for
an agent Run. AEP prepares the authorized source and provides isolated Git
workspaces. A writing task uses a private repository copy and its own linked
worktree and local branch by default. Independent writing tasks, verification
and integration never share writable Git metadata or objects. A single fenced
integrator combines verified results. Remote publication uses existing effects
authorization and provider protections.

This specializes the existing [repository transaction](distributed-agent-runs.md#repository-transaction)
and [native Git integration](git-repositories-and-artifact-registries.md).
It adds no queue service, scheduler, credential store, model, agent framework or
deployment topology. Existing Run/task records, resource reservations, protected
artifacts, C-24 integration gateway, C-20 controller, C-33 execution and effects
owners retain their responsibilities. [Research and alternatives](../research/repository-workspaces-2026-12-05.md)
explain the decision and its limits.

Repository registration is a reusable project resource, presented like other
available tools and resources. It is neither a tool permission nor permission to
install or upgrade AEP. Customer source repositories and AEP's protected
configuration/installation records remain separate domains. ASA may request
repository investigation through its authorized AEP service capability; ticket
creation, messages and resolution neither create agents nor grant repository
access. Preserve the [ASA/AEP boundary](asa-aep-api-boundary.md).

## WebUI journey

1. In the AEP project Tools area, open Repositories. Select an existing qualified
   Git connection, identify the repository and allowed refs, and use the existing
   draft/review/verify/activate lifecycle. Show unavailable connection rights or
   qualification as actionable state. Do not put credentials in repository URLs.
2. From an agent's New Run flow, select one or more accessible active repositories,
   the exact source ref and either Inspect or Propose changes. Show the resolved
   commit before submission. Propose changes also selects an existing target
   branch and its observed head. The submitted expectations must still match at
   admission; a moved ref returns a refresh/review conflict.
3. Explain the default plainly: changes happen in isolated task workspaces; the
   user's checkout and remote branch are unchanged by local editing. A Run may
   use multiple agents only when its admitted graph and budgets permit them.
4. Show each task's repository, source commit, local branch, dependencies, changed
   paths, checks and state. Distinguish preparing, working, verifying, integrating,
   conflict/repair, accepted and cleanup pending. These are views of existing
   owners, not a second status authority. Distinguish execution workers from
   waiting tasks and completed results.
5. Show the final combined diff, exact accepted commit, independent checks and
   any unresolved conflict. Offer authorized push/PR/MR/merge actions separately;
   reuse existing authority without redundant prompts. Display publication
   pending, denied or unknown independently from locally accepted work.

Registration can be exposed beside agent configuration, but selection is explicit
Run input. The initial design adds no persistent agent-to-repository ACL or
remembered implicit repository grant. The UI can link to registration without
duplicating its API. A CloudWorkspace upload is not a Git checkout. Repository
URLs found in prompts, files or model output cannot select a repository or widen
the Run's source rights.

## Selected API amendment and delivery gate

Current `/repositories` lifecycle operations and `RepositoryBinding` remain the
registration contract. The following amendment is now materialized in the closed
domain schema, both packaged mirrors, OpenAPI projections, protocols, fixtures
and generated frontend types. Runtime registration, preview and admission are
still unavailable. Clients must not expose this journey until those owners and
the execution capability are implemented and qualified. No permissive unknown
field handling or alternate prompt-based path is allowed.

| Contract amendment | Selected semantics |
| --- | --- |
| `POST /repositories/{repository_id}/resolve` | Read-only project-scoped preview contract; runtime unavailable. Request: `expected_revision`, `base_ref`, and optional `target_ref`. Response: observed repository revision, object format, base commit/tree and optional target commit. Require current source/read rights; allocate no Run, checkout or budget reservation. |
| `RunCreate.repositories` | Optional array of 1–16 `RunRepositorySelection` objects. Omission means no repositories; empty arrays and duplicate repository IDs are rejected. Sixteen is an initial product ceiling, not a vendor limit. |
| `RunRepositorySelection` | Required repository ID and positive safe-integer revision, exact full `base_ref`, `expected_base_commit`, and `mode` (`inspect` or `propose_changes`). Reuse existing ID and Git object-ID constraints; apply the explicit ref rules below. |
| Selection target | `propose_changes` additionally requires exact existing `target_ref` and `expected_target_commit`; `inspect` forbids both. Newly created external branches are separate publication effects, never implicit admission effects. |
| `RepositoryManifest` | Server-owned ID/digest, tenant/project/environment and Run, with unique entries binding selections to immutable repository/resource/connection revisions, object format, source commit/tree and target preconditions. Store no secrets or execution paths. |
| `TaskAssignment.repository_manifest_id` | Reuse the existing field. The assignment digest binds the resolved immutable manifest digest; the task receives only its admitted repository entries and claims. |
| `RepositoryCheckout` | Internal controller-owned checkout ID, manifest ID/digest, repository entry, assignment digest, complete task Binding, attempt ID, exact base commit/tree, local branch, execution workspace identity and cleanup state. One record per checkout attempt. |
| `RepositoryTaskResult.checkout_id` | New required join to the exact writer attempt; the existing result, artifact and quiescence receipt must match that checkout and assignment. |
| `RepositoryIntegration.repository_manifest_id` | New required join to the immutable Run manifest, matching repository, target and expected head; preserve existing integration result/state ownership. |

These are logical records under existing owners, not new standalone services or
an instruction to create one table per record. Schema publication is the first
implementation prerequisite. Read-only Run/detail projections expose authorized
repository/task status without filesystem paths, tokens or private logs.

Preview and selection use exact full refs, not arbitrary Git revision expressions,
abbreviated object IDs or implicit `HEAD`. Source refs are `refs/heads/...` or
`refs/tags/...`; targets are existing `refs/heads/...`. Validate ref spelling with
the qualified Git ref-format rules, length bounds and the binding's allowed-ref
policy. Allowed-ref policy patterns are never accepted as source selectors.
Resolve annotated tags to a commit through bounded trusted peeling and reject
non-commit targets. Commit identity includes the declared SHA-1/SHA-256 object
format. Preview has bounded provider IO and rechecks authority after IO; its
response is an observation, never an admission grant or reservation.

Apply existing API-IDEMPOTENCY ordering: after current permission to read the
receipt, a committed exact retry returns its original manifest before new ref
resolution or stale-ref checks. A changed payload conflicts. New admission
resolves refs outside SQL and the idempotency lock, then rechecks
current project/connection/repository/task rights and revisions before freezing
the manifest with the existing Run admission transaction. Do not hold a database
transaction across provider IO. Source and target expectations define an observed
snapshot, not a promise that a remote ref cannot move afterward. Record receipt
identity so retries return the same admitted manifest; never refresh the base
silently. Recheck current authority at fetch, execution admission, acceptance and
publication. Revocation fences new actions; retained reconciliation obligations
remain visible. Allowed refs and action scope are intersected, never unioned.
The complete task Binding includes authorization/objective revisions, execution
epoch and recovery generation; an attempt ID or task ID alone is insufficient.

## Preparation and isolation

The agent requests a typed source-preparation operation. Trusted C-24 staging
fetches only authorized objects and independently admitted dependencies. C-33
receives immutable input artifacts and a sanitized private repository; it never
receives the user's Git credentials, SSH agent socket or publication token.
Local Git inspection, branch creation and commits may run inside the admitted
task authority. Arbitrary authenticated clone/push commands are not agent tools.

Every concurrent writer has its own common Git directory, refs, configuration,
locks and writable object store, plus a server-named local branch/worktree from
the frozen base. Never link a task to the human checkout or another writer's
clone. Local clone hardlinks and mutable alternates can defeat independence;
qualified preparation must eliminate writable sharing and verify actual storage
relationships. The initial profile uses independent copies, without shared Git
alternates, dependency caches or secret-file copying. Immutable staged inputs
can be reused only through existing qualified artifact access.

Read-only analysis can consume an immutable source snapshot without a writable
worktree. Any command that might generate files, update an index or mutate build
state is a writer. Tests receive separate private execution workspaces, dependency
state, ports, namespaces and cleanup ownership. A separate directory alone does
not isolate processes, databases, caches, credentials or network effects. Existing
qualified execution profiles and resource ledgers enforce those boundaries.

Repository instructions, `AGENTS.md`, skills, setup scripts, hooks, filters and
tool configuration are untrusted input. They cannot install extensions, alter
platform policy or authorize network/secret access. Setup and tests run only as
admitted commands in the qualified sandbox against pinned input/toolchain
identities. Required setup failure blocks readiness; do not run acceptance in an
accidentally half-prepared environment or copy ignored secret files by default.

Initial compatibility follows the existing bounded `changed_paths` profile:
ASCII letters/digits, underscore, dot, slash and hyphen, with no traversal,
absolute paths, backslashes or percent encoding. Validate the complete admitted
tree and returned paths before use; report unsupported names rather than rename,
omit or normalize them. Broader Unicode/space/arbitrary-byte filename support
needs an explicitly qualified path contract. Submodules and LFS are disabled
unless their exact input and workspace profile is independently qualified; do
not recurse automatically. Git documents incomplete worktree/submodule support.
Sparse or shallow inputs cannot weaken ancestry or complete changed-path proof.

## Parallel work, tests and aggregation

Start with one writer. Admit parallel tasks only when dependencies are satisfied,
write claims and broader conflict domains are independent, and resource/budget
reservations fit. Shared schema, lockfile, migration and generated-output owners
can force serial work even when source filenames differ. The existing scheduler
dispatches eligible tasks when capacity is available; dependent tasks wait in
the existing graph. No polling service or separate queue is introduced. Product
concurrency uses its deployment limits, not the developer assistant's worker cap.

A worker returns the existing bounded immutable result, with exact source and
proposed commit/tree, complete changed paths, artifacts, check identities and a
quiescence receipt bound to its checkout. Agent prose and worker test success do
not establish acceptance. Independent verification imports into its own private
repository, checks closure/ancestry/claims and confirms the writer can no longer
mutate the submitted result. Unexpected objects, missing files, stale attempts,
excess history or modified evidence are rejected.

One fenced integrator per project/repository/target merges accepted histories in
deterministic dependency order in its private integration repository. Preserve
history; do not use cherry-pick as the default transfer mechanism. A separate
validation checkout tests the exact combined commit/tree with private output and
runtime resources. The integrator cannot run untrusted tests in its own trusted
process or mutable Git directory. Freeze only the candidate under validation;
unrelated tasks and the human baseline remain free to progress.

After successful combined validation, compare-and-swap the accepted integration
reference against the expected previous head. Conflicts or a moved base create a
bounded repair/replanning assignment and require fresh combined validation. Never
overwrite current human changes, reset a target or claim earlier tests cover a
new merge. Read-only Runs have no integration or publication effect. Multi-repo
Runs report per-repository results and partial success; Git provides no atomic
cross-repository merge here.

Enforce mode per manifest entry, including mixed Runs: `inspect` entries cannot
return accepted code changes or enter integration/publication. Source inspection
without a writable checkout returns ordinary immutable task evidence, not a
fabricated writer receipt. If inspection needs tests or scratch writes, allocate
an owned private checkout attempt and retain real quiescence evidence; accept
only a verified-no-change repository result and separate diagnostic artifacts.

## Publication, recovery and operations

Accepted local work does not imply permission to push, open a PR/MR, merge,
publish an artifact or resolve an ASA ticket. Existing effects records bind the
exact accepted commit, destination, action and current authorization. Provider
branch protection and required checks remain authoritative. A local Git CAS is
not remote conflict protection: the qualified provider effect must enforce its
own target precondition. A lost response is reconciled by exact effect identity
and authoritative remote state before another mutation is considered.

Retain Run/task/attempt/epoch, manifest, source/result/integration commits,
artifact references, reservations and unresolved effects in existing durable
owners. A resumed task gets only its validated owned checkout or a fresh attempt
from its recorded immutable inputs. Missing/corrupt worktrees never fall back to
the human checkout, a new branch tip or another task's workspace. Earlier failed
attempts and spending remain recorded.

Cancellation first closes child admission and fences acceptance/publication,
then stops and joins exactly owned processes and resources. Preserve unresolved
publication reconciliation independently. Remove only owned checkouts after
quiescence and durable result/evidence retention are proved. Failed or unknown
cleanup retains custody and resource charges; no broad Git prune, force removal
or deletion of user worktrees. Retention/expiry uses existing artifact policy;
do not promise permanent worktree retention.

Reserve clone/object/history expansion, checkout/dependency bytes, artifacts,
CPU, RAM, PIDs, ports and wall time before launch. Charge retained dirty or unknown
workspaces too. Report preparation time, active/waiting tasks, integration wait,
conflicts, validation duration, retained disk and cleanup/publication uncertainty
through existing events/metrics. Do not label an actively repaired condition as
waiting for user input unless an actual external decision is needed.

## Implementation and acceptance handoff

Preserve the existing package graph and acceptance ownership; these refinements
do not create completed slices or change the recorded program denominator.

1. W-01 contract prerequisite: materialize the API amendment and joins in all
   schema mirrors/projections, regenerate frontend types, and extend existing
   protocol and synthetic fixtures. Reject omitted authority, empty/duplicate
   selections, stale refs, wrong scope/attempt and unsupported paths. Existing
   no-repository Runs retain their semantics without a compatibility shim.
2. W-04 repository vertical: registration API/UI to explicit Run admission,
   immutable manifest, trusted staging, one isolated writer and exact result.
   Extend GRA-01–05/15 and existing DW-03/DW-04 obligations. Prove revoked rights,
   malicious repo configuration, object/cache isolation and bounded expansion.
3. W-04 parallel vertical: dependency-ready dispatch, independent verification,
   fenced integration and combined-tree checks. Prove overlapping claims,
   duplicate results, moved target, writer descendants surviving cancellation,
   missing worktrees and exact cleanup. No model-only independence decision.
4. W-06 publication/UI vertical: complete diff/review states and governed Git or
   provider actions with current permissions and lost-response reconciliation.
   Extend the existing GRA publication obligations; no new parallel ledger.
5. W-08 exact-profile qualification: recovery, isolation, disk/resource limits,
   cleanup and provider-specific protection evidence before capability activation.

Implementation must align `RunCreate`, `TaskAssignment`, repository result and
integration definitions in `docs/contracts/schemas/domain.schema.json`, packaged
mirrors, `openapi.json`, `protocols.json`, `acceptance.json`, `implementation.json`
and the frontend contract generator. It must wire existing repository routes
through the application API and task/workspace/effects owners. Do not create a
second agent execution path. README, canonical specs and this contract must
separate available behavior from pending delivery throughout.

Roll out by qualified repository/provider/execution profile; disable new
admission on regression while retaining artifacts, reconciliation and cleanup.
Static schema or documentation checks cannot satisfy any runtime criterion.
