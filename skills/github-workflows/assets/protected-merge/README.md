# Protected merge templates

The current helper protocol uses review/intent v2, with separate numeric
base/head repository identities and contribution/compatibility plus per-project
spec assessments. Eligible forks retain protected merge and result verification.
Deploy helper copies and workflow consumers together; drain old intents and
prove old runs quiescent before cutover. Bootstrap through protected maintainer
review with independently verified CI, as described in merge-pr's
[Actions protocol](../../../merge-pr/references/actions-protocol.md).

Install the workflow templates under `.github/workflows` and the policy as
`.github/merge-policy.json`. Copy `merge-pr/scripts/merge_gate.py`, `merge_completion.py` and
`merge_recovery.py` from the same skill installation into `.github/scripts`.
Keep these helpers aligned with the templates. No agent runtime runs on Actions.

Use `ci.yml.template` as the complete input/checkout/evidence example. Replace
`__CI_COMMAND__` with the repository's actual push-equivalent checks. For each
existing CI workflow, preserve ordinary PR/push/manual behavior, add the five
atomic post-merge inputs and trusted identity job. Every execution job first
checks out `github.sha` without credential persistence, then runs `ci-checkout`
from that trusted revision before setup, cache restoration or project commands.
Give these jobs Contents, Pull requests and Actions read permissions. The helper
revalidates the receipt and authoritative merged result immediately before
checkout, with process-local fetch authentication. Never pass a dispatch input
or job output directly to checkout. Assert HEAD in every required job and emit
the result artifact only after all
push-equivalent jobs succeed. Manual-only deployment/integration tasks must not
run on post-merge dispatch. Include the result SHA in concurrency groups; do not
cancel result verification when a newer main or manual run starts.

The shared helper resolves the actual result using identity-bound GraphQL
`mergeCommit.oid`. REST API `2026-03-10` removed the result field; do not add
an older API fallback or replace the result with the current default tip.
Missing result evidence stops recovery before dispatch or publication effects.

Candidate discovery logs sanitized helper failures and preserves their exit
status without publishing targets. If the helper produces no diagnostic, the
workflow still reports the failed exit status. Keep this handling aligned with
the deployed workflow; raw transport errors remain suppressed by the helper.

Customize the observer CI listener list and broker-only completion listener and the complete CI/path policy
inventory together. Retain at least one unfiltered PR CI workflow. The native
`Required CI` aggregate runs independently of merge dispatch and review
attestations. Expected workflow evidence, checks/statuses and fork association
must all be readable. Merge queues are unsupported by this built-in-token path.

Read merge-pr's `references/actions-protocol.md` for the authority and evidence
contract. Set the sole merge-specific variable `MERGE_OPERATOR_IDS` to a JSON
list of verified operator numeric IDs. Every new merge, including Dependabot
and Docker updates, requires explicit operator dispatch and a positive exact
head/base COMMENT review. Automatic PR/CI events and schedules only report CI;
completion recovery accepts previously authorized positive-review intents.
Broker completion filters use the workflow path, independently of dynamic run
titles; the helper validates the original receipt before dispatching result CI.
Keep the default token read-only and
allow Actions PR approvals. Only effect jobs request write permissions. There
are no App credentials or PAT fallbacks, and all write-enabled workflows share
the Actions identity. Changes to branch protection require explicit authority;
keep native required reviews, strict CI and conversation resolution.

Pages is disabled in this generic policy. Enable it only after confirming the
repository uses legacy default-branch/root publication and adapting that
contract when needed; remove the unused Pages-write permission if disabled.
Do not copy this publisher into an Actions-deployment Pages site unchanged.

Reconcile old broker effects and prove writers quiescent before retiring an
earlier admission path. Use a protected bootstrap, then a small ordinary PR and
a real locally reviewed Dependabot acceptance PR, including Docker when eligible. Workflow-file token denial stops for a maintainer.
The pre-effect journals and completion receipts are retained for 30 days;
unknown effects and expired evidence require reconciliation, not blind retries.
Stopping new broker runs must leave recovery for completed merges operational.
Local release skills retain tag ownership. Agentic SDLC is excluded.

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
skip global recovery enumeration. GitHub can still show skipped observer rows.

Validated result inputs produce an immutable `merge-result-route/v1` receipt
before tests. It binds repository, workflow/run/attempt, broker/PR/result and
correlation; a failed CI run can route recovery but cannot prove successful CI.
Latest-attempt exact-result success evidence remains mandatory. Recovery retains
bounded journal scans for uncertain effects. Target-specific malformed receipts
produce blocked matrix entries and failing run status while valid independent
targets proceed. Global API, authentication and incomplete-listing errors stop
all candidate effects and preserve sanitized diagnostics.

## Release qualification producers

For a repository with releases, use `release-ci.yml.template` in place of
`ci.yml.template` and copy `github-workflows/scripts/release_qualification.py`
and `publication.py` beside the matching merge helpers in `.github/scripts`.
Replace `__APP_DIR__` with the project path and `__APP_DIR_SLUG__` with that path
with slashes replaced by hyphens. Keep every required job and matrix name in the
profile. The generic policy leaves `release_profiles` empty until configured.
For example, a single CI contracts job and release publisher use:

```json
{"release_profiles":{"services/example":{"publisher":"example-release.yml","workflows":{"ci.yml":{"jobs":{"contracts":["contracts"]}}}}}}
```

Release CI must emit qualification for ordinary default pushes, broker results
and authorized qualification dispatches. Keep all three qualification inputs
paired and exclusive of the five broker inputs. The current provider allows up
to 25 workflow-dispatch inputs, as documented in [GitHub events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch).
Copy the optional producer only when its profile is configured. Tagged publishers
are read-only consumers of qualification and never dispatch missing tests.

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
