# Connection reservation metadata

The tenant connection create, list and detail routes persist project-owned,
immutable proposals. They return `reserved`, generation 1, authorization generation
1 and `configuration_review_required`. They do not enroll or verify credentials,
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
Changed intent under the same key conflicts.

Migration 22 stores canonical request bytes and SHA256, the public reserved record
and captured identity pins in one immutable row. The insert trigger enforces the
exact parent environment and pins as well as the reserved projection. Forced
project/tenant RLS and SELECT/INSERT-only runtime grants prevent mutation. The
existing command receipt and minimal audit/outbox pair commit atomically; audit
contains neither the request nor identity pins. Authority epochs, identity state,
model state and configuration activation remain unchanged.

List requires `application_project_id` and `environment_id`; filtering precedes
byte-bounded keyset pagination with the existing default of 50. Cursors bind both
selectors and current authority. Detail uses stored ownership through visible
projects. There is no platform-administration, revision, enrollment, OAuth,
verification, disconnect or credential-submission implementation in this owner.

Focused verification:

```sh
python -m pytest tests/unit/test_credential_connections.py tests/unit/test_credential_connection_migration.py
python -m pytest tests/integration/backend/test_credential_connections.py
```

The native suite uses the existing owned HTTPS/PostgreSQL fixture, actual identity
creation, independent SQL observations, exact resource cleanup and declared fault
injection. Local reservation proof does not qualify provider reachability,
credentials, catalog bindings, SMTP delivery, or deployed lifecycle behavior.
