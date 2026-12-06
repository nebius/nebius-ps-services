# Project integration identity intents

`IntegrationIdentityIntents` is the AEP project panel for declaring and reading
initial integration identity intent records. It receives the existing session
client, current session, explicitly selected project ID and access-refresh
callback. The product shell mounts it only for the explicitly selected active
AEP project. The Support view excludes it.

The user selects an environment before content requests or creation. List
requests carry that exact environment and project; pagination retains the
environment, snapshot and cursor binding. Detail responses must match the
selected tenant, project, environment and requested identity. Changing the
environment clears the displayed detail and prepared intent.

Read and list require `project.integrations.read` independently. Creation
requires both `project.integrations.manage` and `project.credentials.manage`.
A creator without read permission can inspect the confirmed creation response,
but the panel issues no collection or detail reads for them. Current scope and
permissions remain enforced by the API on every operation.

The form constructs the existing closed `IntegrationIdentityRequest`. It has no
credential, generated identity, generation or verification-state inputs. Entra
users/applications require an Entra reference; provider accounts require null.
Other principal kinds retain the contract's optional reference. Resource and
permission declarations are distinct bounded lists. References and RFC 3339
review dates are validated without normalizing the submitted intent.

The runtime schema adapter also validates scalar integrity, exact scope and the
SHA-256 digest of canonical declarative request fields. Create confirmation
requires generation one, project ownership, `unverified`, and the exact submitted
intent. A Location header is not required by this contract. Saving performs only
the existing tenant integration identity create operation: no provider account,
credential custody, connection, verification, enrollment or execution effects.

Creation uses the session client's project-scoped `integration-identity`
creation registry and a single idempotency key. Unknown outcomes retain the exact
body/key for an explicit retry only while the server-backed retry window remains
open. Lifecycle events invalidate that window. Matching list/detail rows do not
confirm a create or release the registry. Access refresh, project navigation and
remount preserve unresolved creation metadata; logout/disposal clear it.
Protected form, detail, receipt and retry payload state is cleared on session
teardown. Nothing is stored in browser persistent storage.

The three IntegrationIdentity schemas are emitted by the existing OpenAPI
generator into the runtime validator bundle. The shell and `CreationKind`
registration remain shared owners; this panel introduces no route, dependency,
backend, migration or authority mechanism.

Focused component and adapter tests cover the permission matrix, explicit
environment, conditional references, closed bodies, calendar/scalar bounds,
digest and scope mismatch, pagination, exact uncertain retries, current-rights
loss and teardown. These are component/contract checks; they do not qualify a
native API deployment, browser workflow or provider integration.

## Local browser evidence

A subsequent frozen local administration browser trial passes ordinary login,
identity creation and connection reservation through the mounted AEP UI, with
exactly two HTTP 201 writes followed by explicit reads and reload. Independent
SQL confirms the unverified identity, reserved connection and exact captured
identity generation/digest, with two receipts, audit events and outbox rows.
The 29 protected table families remain unchanged. A separate foreign-environment
request returns 404 with all 35 observed tables unchanged. All 18 cleanup checks
pass; source, dependencies and assets remain bound to the trial. The earlier
selector timeout is retained. Controlled issuer/static-asset setup limits this
proof to the local UI/API/storage journey; provider, activation, C-10 and complete
slice qualification remain open.
