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

## Local verification boundary

`tests/integration/test_project_lifecycle.py` uses actual local HTTPS and
PostgreSQL with independent read-only SQL observations. The product performs
the suspension. Selected active/failed starting states, alternate actors and
failure triggers are declared fixtures before each trial; they do not prove
activation, grant administration or infrastructure recovery.

These checks cover the local suspension transaction and metadata policy. They
do not establish namespace provisioning, distributed outbox delivery, running
task termination, re-enable readiness, aggregate quota enforcement, Kubernetes,
gVisor, production readiness or full W-02-C7 acceptance. The broader
[tenancy contract](../contracts/behavior/tenancy-and-projects.md) remains open.
