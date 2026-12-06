# Native integration profile draft disablement

The existing project-scoped `POST /native-integration-profiles/{id}/disable`
accepts `NativeResourceCommand` with the exact saved `expected_revision`.
Both current `project.integrations.manage` and `project.credentials.manage`
authority are required. Only never-active drafts with null qualification and
configuration-review evidence are supported. Enrollment, runtime activation,
dispatch cancellation and provider qualification remain separate work.

## Persistence and authority

HTTP 202 returns a terminal `AdminOperation`: kind `disable_native_resource`,
native kind `native_integration_profile`, state `succeeded`, and the saved
resource, revision, environment, tenant and project. Its canonical Location is
the existing tenant administration-operation status route. That route resolves
only this implemented operation kind and rechecks the originating actor and both
current project permissions before reading the operation under forced project RLS.
The route's empty static permission list does not make it permissionless.

Migration 41 validates all immutable predecessor revisions under exclusive locks
using the checked table owner; any unknown or non-draft predecessor aborts the
transaction. Forced RLS is restored before commit. The new immutable fence binds
the exact head, revision, actor, terminal operation and existing audit/outbox pair.
Deferred reverse integrity prevents partial journal commits; insert equality and
update/delete guards protect the journal pair. A fence blocks revision saves,
head deletion/recreation and later SQL reset. Current reads overlay `disabled`
without changing configuration bytes, digest, revision, connection or history.

The command locks the head and rechecks current authority after waiting. Session
expiry denies and rolls back. Fence, audit, outbox and idempotent receipt commit
atomically. A fresh duplicate conflicts; exact original-key retry returns the
immutable operation without another effect, subject to current actor authority.
No credential or provider I/O is performed.

## UI and proof boundaries

The native draft editor reviews saved identity, revision, configuration digest
and impact. Unsaved form edits are excluded. Confirmation validates the exact
terminal operation and canonical status URL before installing a disabled
projection and refreshing current state. Status refresh never resends a command.
Old read responses and query deduplication cannot reopen the disabled editor.

Create, revise and disable share a memory-only uncertainty barrier across SPA
navigation. Complete body and key stay only in the mounted editor. Exact retry
uses the original server deadline and is invalidated by lifecycle events. A
later denial or matching current row cannot settle an earlier unknown command.
There is no durable reload recovery or original-key lookup claim.

Local HTTP/PostgreSQL tests cover atomic effects, permission and actor checks,
exact replay, concurrency, both revision/disable winner orders, real session
expiry while waiting, partial journal refusal, SQL immutability and outbox
rollback. Populated migration tests cover transactional DDL rollback, repeat
application, forced RLS, foreign-project invisibility and hidden noninert input.
UI tests cover canonical encoding, bound responses, uncertainty and stale reads.
A frozen 1,504-file production-build browser trial passes ordinary login, explicit
project selection, saved review and keyboard confirmation. One UI POST returns
202, current detail shows disabled, and status GET preserves the bound operation
without resend. Independent SQL verifies exactly one fence/audit/outbox/receipt,
unchanged history, and no effects after two fresh-command refusals. Unsaved form
limits are excluded; the 390px viewport has no horizontal overflow, Web Storage or
page errors. Exact owned resources are independently closed and absent. These
local checks do not close active-runtime, deployment, real-provider or full feature
acceptance.
