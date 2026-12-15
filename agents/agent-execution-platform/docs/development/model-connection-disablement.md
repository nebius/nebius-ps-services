# Project model connection disablement

`POST /v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/{id}/disable`
accepts `ModelConnectionCommand`: the saved positive integer `expected_revision`
and `candidate_digest`. Current `project.models.manage` authority and the
original actor own admission, exact retry and operation status. Credential
management is independent; disablement does not require it.

Only a project draft with `provider_not_qualified`, no active revision and no
promoted credential generation is supported. Tenant, active, promoted and
unknown histories are not supported by this command. A stale candidate or fresh
command against an already disabled connection returns conflict.

## Atomic local effects

HTTP 202 returns `ModelConnectionOperation` with kind `disable`, state `succeeded`
and a canonical operation Location. The transaction locks the current connection,
compares the immutable revision and digest, rechecks current authority after
waiting, then commits an immutable fence, operation, audit/outbox pair, disabled
head and retry receipt together. The head retains its revision, settings,
candidate digest, credential reference and earlier credential history. It has
`state=disabled` and `blocking_codes=[connection_disabled]`.

Application migration 43 validates all existing project heads under an exclusive
lock, including rows hidden by project RLS. Unsupported predecessors abort the
migration. Tenant heads remain unchanged. The new fence is forced-project-RLS
and immutable. Deferred checks require the exact journal pair and disabled head;
partial journals cannot commit. Head guards prohibit disabled initialization
without a fence, restoration and deletion. Revision inserts serialize with the
head, and disabled connections refuse new revisions and credential admission.
Generated owner keys are excluded from BEFORE-trigger row comparisons because
PostgreSQL computes them after those triggers, as specified in the
[PostgreSQL generated-column documentation](https://www.postgresql.org/docs/18/ddl-generated-columns.html).

Exact original-key retries return the original operation and Location subject to
current actor and authority. Project operation GET dispatches by persisted kind:
disable status requires model management; credential status retains credential
management and its original actor. Disabled sources also reject configuration
create/revise, validation and probe admission. Existing protected publication
and dispatch paths continue to check the source head.

## Credential custody boundary

Disablement does not alter earlier credential attempts or call a provider. The
head state participates in each credential attempt's captured runtime context.
An accepted attempt that has not claimed dispatch fails with `no_send` after
disablement. An already dispatched request may finish; invalidated completion
fails while retaining any material and custody. An already staged terminal
receipt remains unchanged. Original credential status and reconciliation remain
available with current credential authority and never resend the secret.

SQL guards reject new credential rows and post-disable dispatch/staging while
allowing failed outcomes and proven `no_send` or `no_create` releases. Normal
service paths lock the head before credential rows. Adversarial direct SQL can
reverse that order and encounter a PostgreSQL deadlock; a transaction aborts
without bypassing the fence. This is not a claim of deadlock-free arbitrary SQL.
Provider cancellation, revocation, custody deletion, active connection cleanup
and model readiness are outside this local transition.

## Reviewed UI and verification

The project model panel reviews the saved revision/digest and environment,
excluding unsaved edits. Create, revise and disable share a scoped in-memory
uncertainty barrier. A detail read, newer revision or denied retry cannot resolve
an unknown command. Exact valid acknowledgements settle only their own marker;
a historical revision receipt retains any newer current head. Confirmed
disablement fences older reads before refreshing the disabled projection.
If current detail arrives first, the pending disablement still belongs to its
original connection and revision. A later receipt fences edits and credential
staging. An explicit retry keeps its original identity and cannot extend the
earliest server deadline.

Credential custody uses its separate retained outcome metadata. Metadata
uncertainty blocks credential submission and reconciliation, including after an
awaited detail read, while original status remains readable. Unsent secret input
is cleared when staging becomes unavailable. Disablement may narrow metadata
while earlier credential custody remains uncertain; neither action claims the
other operation succeeded or released custody. Nothing is saved to Web Storage.

Native HTTP/PostgreSQL tests cover CAS, exact replay, both revision/disable winner
orders through API and runtime SQL, session expiry during a lock wait, current
permissions and original actor, immutable journals, rollback and migration retry.
Credential trials cover staged, accepted, dispatched and unknown outcomes.
Component tests cover bound responses, retry lifecycle, stale reads, navigation,
secret clearing and separate metadata/custody barriers. These local checks do
not qualify provider execution, cloud deployment or the broader W-06 workflow.

A production-build browser trial against the local HTTPS API and disposable
PostgreSQL observed one reviewed 202 response, a disabled revision-1 head and
immutable status. Independent SQL snapshots found one exact fence/audit/outbox/
receipt set and unchanged revision, credential, configuration and access setup
history. Fresh duplicate and revision commands returned 409 without effects.
The 390-pixel view had no horizontal overflow, Web Storage entries or page errors;
unsent material was cleared and staging remained unavailable. All source/build
inputs stayed frozen through the trial, and fixture resources were independently
confirmed closed. The synthetic issuer, project/grants and source draft were
fixture setup; no provider, cloud or active-consumer qualification was performed.
