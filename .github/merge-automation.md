# Protected merge setup

Review/intent v2 binds numeric base/head repository identities, head ref,
contribution/compatibility evidence and per-project spec outcomes. It admits
eligible forks while retaining trusted default-branch execution and protected
merge. Before deploying this revision, drain old grants/pushes/intents using
their old trusted owners, prove old runs quiescent, and coordinate helper,
workflow and operator installation updates through protected maintainer review
with independently verified CI. No old-schema compatibility or authority
translation is provided. See the [cutover contract](../skills/merge-pr/references/actions-protocol.md).

Every ordinary PR and configured Dependabot update, including majors and Docker,
uses the same operator-initiated review path. Plain create-pr performs complete
code-review before publication and stops at the reviewed PR. Plain review-pr
reviews/repairs without merging. Explicit combined merge intent or complete
publication delegates merge-pr, which always refreshes readiness through a
parent-owned review-pr call before protected merge. The trusted
GitHub Actions broker uses GITHUB_TOKEN for protected approval and merge.
Dependabot waits until a local operation is started. Agents run locally;
Agentic SDLC retains its separate authorization and workflow.

## Retired github-report workflows

`github-report` and its CI and release workflows are retired. The temporary
retirement validator and its transition test were removed after the updated
CI policy reached `main` in [PR #239](https://github.com/nebius/nebius-ps-services/pull/239).
Required CI continues to enforce the maintained workflow inventory without
changing branch protection.

## Existing Actions policy baseline

The deployment has three Actions event policies in
`nebius/nebius-ps-services`. They preserve the two reviewed uses of
`pull_request_target` and explicitly prohibit that event for every other
workflow path. GitHub's default restriction is scheduled for enforcement on
December 2, 2026; these explicit policies retain the selected behavior beyond
that change. See [GitHub's event policy guidance](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target).

Each policy has `enforcement: active`, one `restrict_action_events` rule and
no actor rule. Configure the rule's `parameters.allowed_events` as follows:

| Policy | ID | Allowed events |
| --- | --- | --- |
| Other workflow events | `10050` | The frozen inventory below |
| Reviewer routing events | `10051` | `pull_request_target` |
| CI status observer events | `10052` | `pull_request_target`, `workflow_run` |

The two exceptions use exact `conditions.workflow_path.include` entries:

- Reviewer routing: `.github/workflows/pr-reviewer-trimmer.yml`.
- CI status observation: `.github/workflows/ci-status-observer.yml`.

The merge broker `.github/workflows/skills-merge-pr.yml` is dispatch-only and
uses the remaining-workflows policy.

Both exceptions have an empty `exclude` array. Other workflow events uses
`include: ["~ALL"]` and excludes exactly those two paths. These scopes are
disjoint and exhaustive, including workflows added later. An exception grants
permission to start on the listed event; it does not grant token permissions,
approve a PR, or establish that future code at the same path is safe.
Inherited organization or enterprise restrictions still apply.

The remaining-workflows policy allows these 35 event types, frozen from the
official API's 36 supported types on 2026-10-30. Newly introduced event types
need an intentional policy update; `pull_request_target` remains excluded.

```json
[
  "branch_protection_rule", "check_run", "check_suite", "create", "delete",
  "deployment", "deployment_status", "discussion", "discussion_comment",
  "fork", "gollum", "image_version", "issue_comment", "issues", "label",
  "merge_group", "milestone", "page_build", "project", "project_card",
  "project_column", "public", "pull_request", "pull_request_review",
  "pull_request_review_comment", "push", "registry_package", "release",
  "repository_dispatch", "schedule", "status", "watch", "workflow_call",
  "workflow_dispatch", "workflow_run"
]
```

Manage these settings through **Settings → Actions → Policies** or the
[repository Actions policy API](https://docs.github.com/en/rest/actions/policies#create-a-repository-actions-policy).
Use API version `2026-03-10` and the recorded IDs for subsequent updates.
Enumerate effective policies with `has_parents=true` before changing one.
Capture its complete current body, compare it immediately before the update,
and stop on concurrent drift. Independently GET the result after every write.
If a create request has an uncertain outcome, reconcile the returned ID or
exact intended repository/name/body before another POST; do not create a
duplicate or delete a policy merely because its name matches.

### Ownership and maintenance

The repository administrators own configuration changes and their readback;
workflow maintainers review the privileged code and its helpers. Review this
configuration before the December 2 enforcement date and whenever a workflow
path, trigger, helper, permission, or applicable organization policy changes.
Before a rename, review the new exact path and its trusted code. Remove the
old path from the baseline exclusions and verify that both paths are covered
by the baseline. Move the exception to the new path and read it back, then
exclude only the new path from the baseline. Verify all three policies; the
old path must remain restricted throughout and after the rename.

Keep contributor tests under `pull_request`. Privileged PR metadata automation
must execute only trusted code, retain minimal job permissions, and never
execute contributor code. Preserve existing branch protection, token defaults,
fork approval requirements and the explicit operator-dispatch merge gate.
Do not replace this trigger with `pull_request` without redesigning and
validating the observer's checkout and default-ref trust boundary.

### Activation and verification evidence

All three policies were created on 2026-10-30, with activation complete at
17:03:36 UTC. Independent GET requests matched the intended names, IDs,
enforcement, path conditions and event lists. Effective-policy enumeration
returned exactly these three repository policies and no inherited policies.
Normalized before/after readbacks of branch protection, rulesets, Actions
permissions, default workflow token/PR permissions and fork-contributor
approval settings were identical.

Validation used trusted default commit
`644b5a17515d30786a226a069c68d2eba9e0ee40`. Five focused merge-admission tests
and two workflow-contract tests passed. Static inspection covered every
trusted checkout, job permissions, and both reviewer same-repository/draft
checks. All 16 deployed workflows matched exactly one policy and retained
every configured trigger. The 684 policy partition cases covered those
paths plus three hypothetical new paths across all 36 documented events;
unknown event types were also rejected by the configured allowlists.

Live-event acceptance remains pending: no new workflow run was observed after
activation during this change. Observe the next ordinary PR and fork PR/CI
events and record their run IDs, event, source revision, outcome and policy
insights when available. Reviewer routing should run only for eligible
same-repository nondraft PRs; CI-status updates must continue for ordinary
and fork PRs without initiating approval or merge. Historical runs and static
matching do not prove GitHub's live enforcement. Do not dispatch the merge
broker merely to test admission or approve a fork run as part of this check.

### Fail-closed rollback

1. Reread the effective policy list and the affected policies by their recorded
   IDs. Stop if ownership or bodies differ from the expected configuration.
2. Remove the affected workflow path from policy `10050`'s exclusions, then
   independently verify that it is now covered by the baseline restriction.
3. Disable the corresponding exception (`10051` or `10052`) and read it back.
   Keep the other exception and all unrelated settings unchanged.

The affected workflow's `pull_request_target` runs are intentionally blocked
after this rollback; other declared triggers remain permitted. Rollback does
not claim restored PR-event operation. Disabling or deleting an exception
without first extending baseline coverage is not the rollback procedure.

## Bootstrap and protection

1. Capture the repository settings and inspect old broker runs and retained
   intent/effect receipts. Before retiring an earlier admission path, prove its
   writers are quiescent and reconcile any outstanding effects. Do not replay
   obsolete receipts through the new admission contract.
2. Deploy through a feature PR under existing protection. The trusted broker
   must exist on default; a workflow-changing bootstrap may need a maintainer.
   Report the exact approval/merge action if token permissions reject it.
3. Keep the default workflow token read-only and Actions PR approvals enabled.
   Individual jobs request only needed permissions. Create no Environment or
   new secret and leave existing credentials untouched.
4. Set the sole merge-specific repository variable, MERGE_OPERATOR_IDS, to a
   JSON list of verified trusted operator numeric IDs, such as `[12345]`.
   Remove retired rollout variables; there is no replacement activation toggle.
5. Capture and review the protection payload before applying it, then read it
   back. For this accepted deployment remove the empty push-actor restriction
   and require strict `Required CI`, bound to the verified GitHub Actions
   publisher App ID `15368`. Retain one approval, stale dismissal, conversation
   resolution, force-push/deletion prohibitions and every other existing rule.
   Preserve repository merge-method settings; squash remains the skill default.
6. Verify ordinary and fork `Required CI` without a local review attestation.
   PR events, CI starts/completions and schedules report CI but produce no merge
   candidates. Only trusted explicit dispatch can initiate a new merge.
7. Keep `.github/merge-policy.json` aligned with all configured CI/path mappings, the
   unfiltered CI workflow, broker/completion filenames and Pages configuration.

All write-enabled workflows share github-actions[bot]. Removing the empty push
restriction is an explicitly accepted policy change; least-privilege jobs and
trusted default code remain essential. Queues, additional human/CODEOWNER
requirements and unsupported workflow-file permissions stop for a maintainer.
Never substitute credentials or bypass protection.

GitHub clears `block_creations` when push restrictions are removed, including
when an update explicitly requests `block_creations: true` with
`restrictions: null`. That field extends push-actor restrictions to branch
creation; it is not an independent prohibition. Record this normalization in
the settings readback and compare every independent protection field with the
captured configuration.

The reviewed broker bootstrap landed in
[PR #216](https://github.com/nebius/nebius-ps-services/pull/216).
Strict `Required CI` is bound to App ID `15368`, the numeric operator allowlist
is configured, and the empty push restriction is removed. The default token
remains read-only with Actions approvals enabled. Legacy main/root Pages built
the bootstrap result. These deployment observations do not establish a live
broker merge or live Dependabot acceptance; record those separately below.

## Review and acceptance

Review the complete diff, breaking changes, dependency/security information and
meaningful validation. Route Python, GitHub Actions and Docker changes to their
matching specialists. Safe fixes may change source files; synchronize and
re-review each changed head or base. Stop for unsafe findings, missing meaningful
validation or unresolved human objections. Plain review-pr never merges; a root
review-and-merge request delegates once to merge-pr without routine reconfirmation.
Its review-pr child returns to the parent and never re-delegates.

For a small ordinary PR and a real eligible Dependabot PR, record:

- local review and passing validation/CI on the exact head and base;
- a trusted positive COMMENT review ID independently fetched by the broker;
- immutable intent before exact-head Actions approval and protected merge;
- authoritative result and remote default-branch containment;
- explicit CI checkout and verification of that exact result;
- successful configured Pages publication containing the result.

There is no permanent trial mode. Test Python, Actions and Docker admission,
safe source repairs, stale/malformed/zero/forged reviews, unauthorized dispatch,
objections, missing/failed CI and automatic-event non-initiation offline. Cover
Docker live when an eligible update exists and workflow-file success or the
expected maintainer handoff separately. A simulated bot fixture is not live
Dependabot evidence. No scheduled local agent is introduced.

`.github/dependabot.yml` preserves schedules, groups, labels, limits, target
branch and ecosystems. There is no separate dependency approval/merge producer.
Bot identity, labels, metadata and green CI never substitute for local review.

Required CI excludes orchestration checks by GitHub Actions app, repository,
check-suite/run identity, configured merge/completion workflow and trusted event
provenance. Display names (including matrix suffixes) never authorize an exclusion.
Unknown or ambiguous producers remain gating checks; required validation workflows
are independently mandatory. A pull_request_target run needs its default-base
association: GitHub may omit that association for forks, in which case a pending
or failed orchestration check remains a blocker. Current PR state alone cannot
prove the historical event base. Workflow tests accept full immutable setup-uv
SHA updates while preserving tool-version, cache, condition and ordering checks.

## Completion and recovery

Candidate discovery failures display the helper's sanitized diagnostic and
preserve its nonzero exit status. Empty failure output still reports the exit
status. Global discovery failure publishes no targets, so downstream CI dispatch and
Pages jobs cannot proceed. Inspect the diagnostic before considering recovery;
a discovery failure alone does not invalidate an already verified merge.

The shared helper reads the authoritative result from GraphQL `mergeCommit.oid`
and verifies the merged PR number, head and target identity. REST API
`2026-03-10` removed the old result field. Missing result evidence stops before
CI or Pages effects; recovery keeps the original immutable intent.

Token-generated pushes do not start ordinary CI or legacy Pages builds. The
completion workflow dispatches the applicable push-equivalent CI explicitly,
with a frozen result SHA, stable correlation and pre-effect dispatch journal.
Each CI job loads its validator from `github.sha`, then independently validates
the complete input identity, operator-dispatched positive-review broker receipt and merged result before selecting
that commit. Checkout happens before setup or cache restoration, with read-only
job permissions and process-local fetch credentials. Every required job asserts
HEAD; the run uploads exact-result evidence. Manual-only integration/deployment
jobs are excluded. A newer workflow revision is distinct from the tested SHA.
For example, recovery may run the current validator while testing an earlier
merged result. Verify the result artifact and checkout identity instead of
requiring the Actions run's `head_sha` to equal that result.

After CI passes, a separate Pages-write job preserves legacy main/root hosting
and explicitly requests a build. It verifies a built commit containing the
result. Pre-effect journals make unknown dispatch/Pages outcomes stop for
inspection rather than repeat effects. Successful per-PR completion receipts
survive unrelated matrix failures. Scheduled reconciliation runs hourly at minute 17 UTC, subject to GitHub scheduling delays and the 30-day receipt window.
A timed-out local observer can resume read-only verification; it must not infer
that another merge or publication is needed. Local release skills still own
exact-result tags and downstream release verification.

To roll back, stop new broker runs, reconcile in-flight effects and restore
captured settings when necessary. Keep completion recovery for already-merged
changes. Never undo merges/releases automatically or revoke existing credentials.
Source, installed, CI and live acceptance evidence must be reported separately.

## Portability

The canonical helpers are `skills/merge-pr/scripts/merge_gate.py` and
`merge_completion.py` and `merge_recovery.py`. Other repositories install them together under
`.github/scripts` using the matching github-workflows templates. Adapt every CI
workflow with the input/checkout/evidence contract and explicit path policy.
Public examples use placeholders; repository-specific settings stay local.

Official contracts: [built-in token](https://docs.github.com/en/actions/concepts/security/github_token),
[branch protection](https://docs.github.com/en/rest/branches/branch-protection#update-branch-protection),
[async merge](https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request-asynchronously).

## Targeted events and hourly recovery

Protected merge is dispatch-only. CI status observer owns PR events and trusted
PR CI `in_progress` and
`completed` events update only affected current heads. Starts must remain wired
so a same-SHA rerun cannot leave stale green Required CI. Push and result-CI
runs do not enter that aggregate path.

Fork CI can omit both run-to-PR and commit-to-PR associations. In that case,
discovery queries only the producer fork owner/ref, requires one open match
before base filtering, and reloads that PR. Shared validation binds the producer
repository, fork, branch, exact head, creation time and repository-owned Actions
check suite. Closed, moved, deleted-fork or nondefault-base targets receive no
update; ambiguous or invalid evidence and API failures stop discovery without
status writes. Discovery emits sanitized `method=fork-head` diagnostics to stderr
while stdout remains the JSON target list. Hourly recovery is the safety net;
normal CI start/completion handlers should update the affected head directly.

Merge completion has the sole hourly recovery schedule (`17 * * * *`) and manual
recovery. A separate default-branch-only status-write job repairs Required CI
for all open default-base PRs. Completion event discovery reads the producer
run's artifacts. Completion listens only to the broker; the observer sends a
paired source run/attempt callback for verified result CI. Targeted callbacks
skip global recovery enumeration. The broker event filter matches its workflow
path, independently of the dynamic run title; receipt validation remains with
the completion helper. GitHub can still show skipped observer rows.

Validated result inputs produce an immutable `merge-result-route/v1` receipt
before tests. It binds repository, workflow/run/attempt, broker/PR/result and
correlation; a failed CI run can route recovery but cannot prove successful CI.
Latest-attempt exact-result success evidence remains mandatory. Recovery retains
bounded journal scans for uncertain effects. Target-specific malformed receipts
produce blocked matrix entries and failing run status while valid independent
targets proceed. Global API, authentication and incomplete-listing errors stop
all candidate effects and preserve sanitized diagnostics.

### Qualifying a fork CI discovery repair

After the helper reaches the default branch, use a dedicated unmerged PR from a
maintainer-owned fork with a harmless change that triggers the applicable CI.
Record the exact PR head, producer run and status-updater run. Its logs must show
`method=fork-head` selecting that PR when both association sources are empty.
Verify that the producer's completion handler publishes successful Required CI,
then rerun CI at the same head and observe pending followed by success.

Bind each transition to the event handler's status target URL. If hourly/manual
recovery supplies the transition, repeat the trial; that observation proves only
recovery. If the empty-association condition cannot be observed, report live
fallback qualification as incomplete. GitHub scheduling has no promised latency
here. Keep source tests, deployed behavior and downstream helper installation
parity separate. Roll back a defective helper through a reviewed revert while
preserving hourly recovery.

## Delivery and publication qualification

Ordinary protected merge returns after GitHub confirms the merge and the result
is contained in the destination branch. Required pre-merge CI and code review
still apply. Optional live/cloud UAT is opt-in; a known failure, active trial,
cleanup obligation or accepted requirement cannot be silently waived. Use
`$merge-pr --wait-for-result` to observe all result CI and configured Pages.
The separate Agentic SDLC delivery boundary remains in force.

Release profiles in `.github/merge-policy.json` select the exact service and
shared publisher checks. `release-qualification/v1` binds the commit/tree,
profile digest, numeric repository, workflow revision, run attempt, complete job
set and retained report digests. Missing producers can be explicitly dispatched
once; uncertain dispatches are reconciled before further effects. A failed,
expired or superseded proof blocks publication. Publishers independently verify
qualification and keep final tagged package/version/installation checks.
Historical routing receipts keep reruns visible during discovery; success still
requires current-attempt provenance. A trusted result producer without a usable
source route blocks fallback until its identity can be reconciled.

The four release phases each allow eight hours. Existing checkpoint deadlines
remain unchanged until explicit resume. Read-only observation releases the state
lock while accessing GitHub and discards stale updates. Exclusive effect locks
retain single-owner publication.

CI status observer owns PR metadata and CI start/completion events. Protected
merge accepts only explicit operator dispatch. Merge completion watches the
broker, accepts independently verified targeted result notifications, and keeps
manual/hourly recovery. CI start events invalidate stale green aggregate status;
ordinary CI completions no longer launch the protected merge workflow.

Image publication preserves a verified digest and intent before assigning any
alias. Retries fill only missing aliases from that digest; `latest` still needs
a current explicit request. Helm preserves the original compressed package and
registry destination before push, and retries reuse those exact bytes. Evidence
is retained for 90 days; missing original evidence requires reconciliation.
Every effectful recovery attempt retains its own receipt before publication,
including the restored chart bytes or reused image digest. Run/attempt history
detects deleted receipts; a proven attempt that skipped intent and effects is
the only historical receipt-free retry.

## Observer cutover and rollback

The source topology above requires coordinated deployment. The historical
activation evidence in this document does not prove this cutover is deployed.

1. Preserve current event policies and protection/token/fork settings. Resolve
   inherited policy and prove old dispatches and publication writers quiescent;
   retain receipts and existing recovery. Complete independent review and CI on
   the exact candidate before installing the trusted workflows on default.
2. Once the new observer code is reviewed and deployed, create an exact-path
   observer exception allowing only `pull_request_target` and `workflow_run`.
   Reconcile ambiguous create responses by identity and complete body before
   retry. Record the returned ID; never guess it from the existing three IDs.
3. Exclude `.github/workflows/ci-status-observer.yml` from baseline policy 10050
   only after the observer exception is verified. Narrow policy 10052 to
   `workflow_dispatch`; keep reviewer policy 10051 unchanged. Compare each
   captured body immediately before updating and independently read it back.
4. Verify all workflow paths match exactly one intended policy, all triggers are
   permitted, and protection/token/fork settings are unchanged. Exercise a
   reviewed ordinary PR, same-SHA rerun start, targeted result callback and hourly
   recovery. Qualify an exact default commit before a new release; keep the AI
   controller and its effect workflows disabled.
5. On failure, stop new operator dispatches while retaining completion recovery.
   Reapply only captured task-owned policy/workflow changes with drift checks.
   Restore baseline coverage before removing the new exception. Do not erase
   receipts, renew budgets, or repeat uncertain merge/publication effects.

Local source tests do not establish installed or deployed qualification. Record
those outcomes separately; this implementation does not itself activate AI.

## Repairing failed result CI

A failed result run remains a publication blocker. Repair its causal owner first;
rerunning an old workflow cannot pick up a workflow repair merged later. An
allowlisted operator may then request one replacement using the current default
workflow while testing the unchanged authoritative merged result:

```bash
gh workflow run merge-completion.yml --repo nebius/nebius-ps-services --ref main \
  -f retry_run_id=FAILED_RESULT_RUN_ID -f retry_run_attempt=CURRENT_FAILED_ATTEMPT
```

Use a fresh dispatch, not a rerun of the recovery job. Both inputs are required
and cannot be combined with source-notification inputs. The completion owner
binds the original broker and result through the failed run's routing receipt,
checks the current failed attempt and operator, and uploads a retry journal
before one replacement dispatch under the existing per-PR concurrency group.
Scheduled recovery never retries a failure. An uncertain dispatch without a
unique authenticated replacement stops for reconciliation; repeating the same
request cannot authorize another dispatch. Historical failures remain visible.

One explicitly approved historical exception applies to PR #270 result
`697efb50673654e5e93c7cf5483d96068a3a24fd`: it predates the repository CI partition
test suite. Only trusted post-merge verification of that exact result may omit
that newer suite. The condition uses the authenticated result SHA, never mutable
workspace file presence. Every other revision and event still runs the suite;
all original CI, qualification and Pages gates remain required. Report this
omission separately when reporting the historical result's verification.
All exact-result CI, release qualification and Pages gates must still pass.

The policy correction on 2026-11-30 was read back independently, with branch
protection, token defaults and fork approvals unchanged. GitHub rejected a rerun
of the observed startup failure. A fresh natural
[PR event run](https://github.com/nebius/nebius-ps-services/actions/runs/46528137092)
subsequently completed the trusted observer successfully.

## Historical recovery supersession

A repository may approve an exact historical merge for recovery supersession
when a verified successor contains its repairs. This is a distinct
`merge-recovery-superseded/v1` record with outcome `superseded`, never successful
CI, a completion receipt, or release qualification. Current CI, review,
protection, merge and publication gates remain required.

The optional `recovery_supersessions` policy freezes the repository ID, original
and successor PR/head/result/broker identities, failed attempts, uncertain
journal ID/digest, and successor completion artifact ID/digest. Generic policies
have no approved pairs. A maintainer must approve and land that exact policy
through normal review before issuing a fresh allowlisted default-branch manual
dispatch with only `supersede_pr`. Actor and triggering actor must both be
allowlisted; reruns and mixed inputs are rejected.

The read-only issuance job shares the original per-PR dispatch lock. It verifies
terminal prior producers and CI, authenticates successor exact-result CI and
Pages, and preserves the uncertain journal as **unknown**. It uploads a separate
30-day artifact and verifies the actual artifact ID, digest and expiry against
the original intent's remaining 30-day discovery window. The record becomes
usable only after the issuer job succeeds. Repeating issuance while a record
exists is rejected; missing, changed, conflicting, expired or prematurely
deleted evidence keeps that target blocked. Unrelated valid targets continue.

Hourly recovery and targeted callbacks report the original as superseded and
exclude it from dispatch/Pages matrices. Manual retry and a previously selected
stale dispatch plan are fenced before effects. The ordinary `verify` and release
paths still reject the failed original result. No CI cancellation, status write,
merge, release, Pages request or journal deletion is part of issuance. Historical
red runs remain visible. Policy reversal requires a separately accepted change;
do not delete evidence to resume recovery.

The approved repository pair is PR #270 at
`697efb50673654e5e93c7cf5483d96068a3a24fd`, superseded for recovery by verified
PR #296 at `5d11543f66deb31161136842a9ad9b38fcc930e8`. This does not qualify
PR #270's failed source download or chart acquisition checks. The earlier
exact-result partition-suite exception remains separate.

After the policy and helper are deployed, issue this operation once:

```bash
gh workflow run merge-completion.yml --repo nebius/nebius-ps-services --ref main \
  -f supersede_pr=270
```

Require successful `supersede-recovery`, then inspect the next scheduled
`completion-candidates` summary for superseded PR #270 and its absence from the
dispatch/Pages matrix. Check the unaffected current PR CI paths independently.
Do not describe this retirement of historical recovery as successful historical
CI or remove its failed evidence.
