# Model configuration draft disablement

The existing `POST /v1/tenants/{tenant_id}/projects/{application_project_id}/model-configurations/{id}/disable`
accepts `ProjectModelConfigurationCommand`: the saved `expected_revision` and
`candidate_digest`. Current `project.models.manage` authority and the original
actor own admission, receipt replay and operation status. Current model approval,
connection usability and credential-management permission are not prerequisites
for this narrowing command.

Only a never-active candidate is supported. Any non-null active predecessor,
active state, disabled/revoked head or stale candidate returns conflict. An
active configuration needs a proven dispatch-time gateway observer before its
runtime disablement can be implemented; publishing a new head alone is insufficient.

## Atomic effects

HTTP 202 returns `ProjectModelOperation` with kind `disable`, state `succeeded`,
and a canonical operation-status Location. The application transaction locks and
rechecks the exact head and current authority, then commits the disabled head,
terminal operation, audit/outbox pair and idempotent receipt together. Session
expiry after a lock wait denies and rolls back the command. There is no provider
request, credential I/O or new candidate revision.

Migration 40 extends the operation kind constraint and creates forced-project-RLS,
append-only audit and outbox journals. Deferred integrity requires every committed
disable operation to have its matching disabled head and exact journal pair.
Runtime grants cannot rewrite or delete history. Head guards reject reset,
delete/recreation and late promotion. Immutable candidate settings, source pins,
digest, credential generation and earlier operations remain unchanged. Existing
probe reconciliation remains owned by its original operation; this does not
claim cancellation of a provider request already in flight.

A fresh duplicate conflicts. An exact original-key replay returns the saved
operation and Location without repeating effects, subject to current actor and
manage authority. Status reads apply the same authority. Disabled heads reject
revision saves, validation and probe admission; protected claim/publication paths
also honor the head fence.

## Reviewed UI and verification

The [model configuration editor](project-model-configuration-ui.md) reviews the
saved identity, revision/digest and impact before confirmation. Its status refresh
is read-only. Unknown results retain the shared session barrier across navigation;
pending payload/key remain only in the mounted editor, with no browser storage.
A confirmed operation fences older reads before refreshing the disabled head.

Native HTTP/PostgreSQL tests cover exact effects, replay and concurrency, both
revision/disable winner orders, real session expiry while waiting, permission and
scope denial, rollback, RLS and SQL immutability. Populated migration tests cover
DDL rollback, repeat application and unchanged prior history. Synthetic active
pointers only test refusal; they do not qualify active-runtime behavior.
Frontend tests cover reviewed commands, exact response/status binding, canonical
path encoding, stale-read fencing, uncertainty, retry and lifecycle behavior.
A frozen 1,496-file production-build browser trial also passes ordinary login,
explicit project selection, saved-candidate review and keyboard confirmation.
Exactly one UI POST returns the bound terminal operation and refreshes a disabled
head; operation status reads do not resend. Independent SQL proves one operation,
audit/outbox pair and receipt, unchanged candidate/history/credential hashes and
no effects after two fresh-command refusals. The 390px view has no horizontal
overflow, Web Storage or page errors. Owned browser, API, container and temporary
directories are independently closed. This is separate local persistence proof.
Provider qualification, active-runtime enforcement, recovery and deployment
acceptance remain open.
