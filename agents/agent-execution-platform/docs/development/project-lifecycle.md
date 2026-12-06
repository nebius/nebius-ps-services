# Local project suspension

The lifecycle POST at `/v1/tenants/{tenant}/projects/{project}/lifecycle` supports
`suspend` using the existing `AccessProjectLifecycleCommand`. The request supplies
`expected_revision`, `expected_authorization_revision`, `operation` and `reason`.
It requires current `project.lifecycle.manage` or `tenant.projects.manage`, plus
the ordinary session, Origin/CSRF, contract-identity and idempotency headers.
Both revisions must be exact integers; floating-point equivalents are rejected
before admission or replay.

The synchronous transaction runs in the existing thread pool. It acquires the
tenant authorization write lock before resolving current authority, then locks
the stored project. New commands compare both revisions. A successful suspend
from `provisioning`, `active` or `provisioning_failed` advances project and
authorization revisions, sets `suspended`, appends the tenant/project fences and
denial/audit/outbox records, and stores the receipt and retry identity atomically.
The HTTP `202` response is returned after commit. SQL failure rolls back all of
these effects. No namespace/readiness work is scheduled.

The terminal receipt has `operation=suspend`, `state=suspended`, resulting
revisions and an empty `bootstrap_assignment_ids`. A stale command commits a
`fenced` receipt with `revision_conflict`. A fresh key with current revisions
against an already suspended project commits a `failed` receipt with
`project_already_suspended`. Those two unsuccessful receipts bind the supplied
revisions and leave project state, fences and journals unchanged. Matching
same-key retries return the original receipt after current authority checks;
a changed body conflicts. Grants are never recreated by retry.

Polling the receipt's `Location` requires current `project.view` or
`tenant.projects.manage` on the stored tenant/project. It can include a receipt
initiated by another principal, as required by the canonical metadata policy.
This permission grants no project content. Suspension retains authorized status
and membership administration while blocking content, configuration probing,
models, tools and effects. Current user/tenant suspension and removed grants
still override these permissions.

Suspension preserves the execution-binding identity, blocking codes, grants,
project slots, namespace reservations and spending allowance. Missing resource
ownership or reconciliation evidence never becomes permission to release them.
`enable` and `retry_provisioning` return unavailable without creating a receipt
or scheduling work until the real readiness owner exists.

## Project lifecycle Settings

Select a project and open **Settings · Project lifecycle** with current
`project.lifecycle.manage` or `tenant.projects.manage`. The page loads current
metadata, requires a bounded reason and reviews the impact before confirmation.
It sends one command using both revisions and one operation key. The runtime
validator inventory adds only `AccessProjectLifecycleCommand`, preserving the
existing 172 definitions.

A `202` response confirms nothing by itself. The client binds the terminal
receipt to tenant, project, requester, command digest, operation and expected
revision transition, with the exact relative receipt location. Failed or fenced
receipts are refusals and require current access to be refreshed before another
review. Suspension removes the reason/editor and refreshes the shared session
owner, aborting prior reads and clearing cached content. An unrelated in-flight
project creation cannot skip this teardown. The shell uses the same route
matching as the router, including case-variant content URLs, while permitted
membership and lifecycle Settings remain available.

An unconfirmed command retains only frozen scope, key, digest, revisions and an
optional validated receipt identity in the session's outcome registry. The
reason and exact retry body remain in the editor only. Navigation discards that
body; a remounted page cannot reconstruct or resend it. A retained body can be
retried explicitly with its original key only while the server's retry window
remains valid. Page lifecycle events invalidate that window, including replies
that arrive after the event. A denied retry does not erase earlier uncertainty.
Only a matching terminal receipt resolves its own marker. Explicit logout or
full browser reload ends the in-memory registry without proving the old outcome;
there is no persistence or automatic recovery.

## Local verification boundary

`tests/integration/test_project_lifecycle.py` uses actual local HTTPS and
PostgreSQL with independent read-only SQL observations. The product performs
the suspension. Selected active/failed starting states, alternate actors and
failure triggers are declared fixtures before each trial; they do not prove
activation, grant administration or infrastructure recovery.

The UI's 67 focused checks cover receipt/Unicode/revision binding, both authority
branches, review, refusal, exact retries, remount, permission loss, late replies,
concurrent shell work and suspended content routes. The full frontend run passed
2,417 tests and identified one stale generated-inventory assertion; after its
additive update, all 192 tests in that oracle passed. This establishes coverage
across those runs, not a single all-passing full-suite run.

A frozen production build also passes ordinary browser login, project creation,
keyboard review and one real suspension against a controlled HTTPS issuer/API
and PostgreSQL. Independent SQL verifies exact project/tenant fences and one
matching receipt, audit, denial and outbox entry. The browser verifies content
denial, retained Settings, reload, 390px layout, empty web storage and no page
errors. Static hosting and synthetic issuer transport are fixture-owned; product
handlers perform login, creation and suspension. Earlier fixture hosting and
assertion failures are retained separately. Exact API/container/directory
cleanup and browser-context closure are verified.

Run focused UI checks from `frontend`:

```sh
npm test -- src/ProjectLifecycle.test.tsx src/lib/project-lifecycle.test.ts \
  src/lib/session.outcomes.test.ts src/FoundationPage.lifecycle.test.tsx \
  src/FoundationPage.test.tsx --maxWorkers=1
npm run typecheck
npm run build
```

These checks cover the local suspension transaction and metadata policy. They
do not establish namespace provisioning, distributed outbox delivery, running
task termination, re-enable readiness, aggregate quota enforcement, Kubernetes,
gVisor, production readiness or full W-02-C7 acceptance. The broader
[tenancy contract](../contracts/behavior/tenancy-and-projects.md) remains open.
