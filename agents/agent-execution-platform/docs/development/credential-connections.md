# Connection reservation metadata

The tenant connection create, list and detail routes persist project-owned,
immutable proposals. Creation returns `reserved`, generation 1, authorization generation
1 and `configuration_review_required`. Current reads include the local disconnected
projection described below. They do not enroll or verify credentials,
contact a provider, activate configuration, or grant capability. Model-provider
targets continue through the model connection facade.

Create validates the existing closed `ConnectionCreate` contract. MCP, Git,
provider API, OCI, Helm and typed SMTP declarations retain their supplied IDs as
unresolved metadata. Authenticated proposals capture an existing integration
identity's exact generation and intent digest in the same tenant, project and
environment. Its unverified intent is sufficient for this reservation. Anonymous
proposals require a null identity. SMTP references are never resolved, and nested
expiry is not a verification observation or reservation expiry.

Creation requires `project.integrations.manage`; authenticated creation also
requires `project.credentials.manage`. List and detail independently require
`project.integrations.read`. Current session, project content access, originating
permissions, Origin, CSRF, contract identity and one ASCII idempotency key are
checked before replay. Exact replay retains the original result, backend Location
and expiry. The current generated contract does not declare that Location header.
After checking current access, compare the request digest before resolving
a new identity. A changed identity or environment under the same key
returns 409. With a fresh key, the proposed identity must exist in that
project and environment or creation returns 404. A caller without project
visibility receives 404 even when reusing a key from another project.
An authenticated reservation requires both categories of management
permission even when the caller administers agents. Revoking credential
management prevents both replay and disclosure of a conflict.
The session must still be
active after a retry waits for the receipt lock. Expired sessions receive
401 without receipt metadata. The local upgrade trial checks an M66
reservation through restart and M71 replay. It checks that concurrent
disconnects create one operation, that replay returns the original operation
after upgrade and that a refused fresh disconnect leaves the reservation
intact. No external credential is involved.

Migration 22 stores canonical request bytes and SHA256, the public reserved record
and captured identity pins in one immutable row. The insert trigger enforces the
exact parent environment and pins as well as the reserved projection. Forced
project/tenant RLS and immutable-row triggers prevent metadata mutation. Migration
42 grants UPDATE on only the connection ID so runtime transactions can lock a row;
an unconditional trigger still rejects every UPDATE and DELETE, including owner
writes. The
existing command receipt and minimal audit/outbox pair commit atomically; audit
contains neither the request nor identity pins. Authority epochs, identity state,
model state and configuration activation remain unchanged.

List requires `application_project_id` and `environment_id`; filtering precedes
byte-bounded keyset pagination with the existing default of 50. Cursors bind both
selectors and current authority. Detail uses stored ownership through visible
projects. There is no platform-administration, revision, enrollment, OAuth,
verification or credential-submission implementation in this owner.

The separate [private MCP correspondence owner](connection-review-correspondence.md)
checks a reservation against current imported configuration and protected project
review. It preserves this inert record and requires current management grants and
an absent disconnect fence. Its observation does not implement enrollment or
establish continued eligibility after its transaction ends.

The [private native correspondence owner](native-connection-review-correspondence.md)
additionally checks the current enabled native-profile revision against its whole
signed Create request, with both lifecycle fences held under the same original
transaction. Captured identity integrity is separate from signed approval: native
Create contains no integration-identity binding. Matched local source and ordinary
installed checks pass. Native original scenarios cover Git over HTTPS with
controlled providers; other native target kinds and SSH retain pure coverage.
This grants no enrollment, provider ownership or runtime qualification.

## Disconnect a never-enrolled reservation

POST `/v1/tenants/{tenant}/agent-administration/connections/{id}/disconnect`
accepts the closed `ConnectionCommand` with both expected generations. It requires
current `project.credentials.manage`, project content access and the original
actor for retry/status; integration-management permission is unnecessary for this
authority-narrowing action. Only the immutable generation-1, authorization-1,
never-enrolled reservation is eligible.

Migration 42 validates all predecessor rows under exclusive locks and restores
forced RLS before commit. Unknown or enrolled predecessor metadata fails the
upgrade transaction. The command locks the reservation, then rereads current
authority and the sticky disconnect fence. One transaction stores the fence, an
exact succeeded `AdminOperation`, its audit/outbox pair and the command receipt.
Deferred journal completeness and immutable journal guards prevent partial or
rewritten history. An outbox fault rolls back the entire command. Exact retries
retain the original HTTP 202 operation; fresh duplicates conflict. Read-only
operation status reauthorizes the stored project and originating actor.

Current detail/list reads retain generation 1 and project, environment, identity
and configuration metadata; authorization generation becomes 2, state becomes
`disconnected`, and the blocker becomes `connection_disconnected`. Credential,
approval, verification and workload fields remain null. The schema admits this
exact never-enrolled projection without inventing an approval digest. Upstream
revocation remains `not_requested`: there were no enrolled credentials to revoke.

Native-profile attachment and revision lock the profile head before the
reservation, then check the fence in a separate fresh statement. The SQL insertion
guard follows the same order. An attachment that commits first retains its
history; a waiter after disconnection is rejected. This is local metadata
serialization, not active-consumer cancellation or provider revocation proof.

Focused verification:

```sh
python -m pytest tests/unit/test_credential_connections.py tests/unit/test_credential_connection_migration.py
python -m pytest tests/integration/backend/test_credential_connections.py tests/integration/backend/test_connection_disconnection.py tests/integration/backend/test_connection_disconnection_migration.py
```

The native suite uses the existing owned HTTPS/PostgreSQL fixture, actual identity
creation, independent SQL observations, exact resource cleanup and declared fault
injection. Local reservation proof does not qualify provider reachability,
credentials, catalog bindings, SMTP delivery, or deployed lifecycle behavior.
