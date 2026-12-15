# Project integration identity intents

The tenant administration API stores initial project-owned declarations through
`tenant_create_integration_identity`, `tenant_list_integration_identities` and
`tenant_get_integration_identity`. Creation returns HTTP 201, a generated identity,
generation one, `owner_scope: project` and `verification_state: unverified`.
The Location and idempotency expiry headers support recovery of an accepted
request. The local restart trial records each API process separately and checks
the API module and interpreter prefix against the first process. It creates
the intent at M66 and verifies replay at M71. A refused new receipt leaves
the intent unverified. Session expiry during a retry takes precedence over
returning either a conflict or the original Location.

Creation requires both current `project.integrations.manage` and
`project.credentials.manage`. This includes an unchanged historical retry.
Reading and listing independently require `project.integrations.read`. Tenant
administration alone does not grant access to a project's identity records.
Detail lookup resolves stored ownership through currently visible project scopes;
callers cannot choose a different owner for an existing identity.

`intent_digest` is SHA-256 of the canonical `IntegrationIdentityRequest`, with
all declarative fields preserved exactly. Generated identity, tenant route scope,
generation and verification observations are outside that digest. Array order,
Unicode spelling and timestamp representation are not normalized. The closed
schema enforces conditional Entra references, unique approved-resource/permission
lists and a valid RFC 3339 review timestamp. PostgreSQL-incompatible NUL characters
are rejected. An individual record must also fit the byte-bounded page; an
oversized representation returns HTTP 413. Declarations are not evidence that an external owner, permission,
approval, environment or provider principal has been verified.

List requests require `application_project_id` and `environment_id`. Filtering
precedes stable keyset pagination; responses are bounded by item count and bytes.
Opaque continuations bind the environment, project, collection and current
authority. `snapshot_id` identifies that authorization and filter scope; it does
not promise a database snapshot across page requests. A scope or authority change
invalidates an earlier cursor. A later insertion can appear on a subsequent page.

Migration 18 adds one immutable table with a project-qualified foreign key,
forced tenant/project row security and runtime SELECT/INSERT privileges only.
Creation atomically writes the record, safe audit/outbox metadata and the existing
idempotency receipt. It does not increment authorization epochs, create credentials,
reserve connections, call providers or change signed configuration or activation.
Platform administration, revisions, verification, enrollment and activation remain
unavailable in this increment.

Focused checks:

```sh
PYTHONPATH=src uv run pytest tests/unit/test_integration_identities.py
PYTHONPATH=src uv run pytest tests/integration/backend/test_integration_identities.py
```

The native checks use the existing owned HTTPS API and PostgreSQL fixture. Synthetic
issuer login, explicit role grants, controlled lock waits and transaction faults
are fixture setup. Product requests perform identity creation and reading; separate
read-only SQL observations verify atomic effects and unchanged authority and model
state. Restart checks preserve the same protected server configuration and database.
These checks do not establish external provider ownership or runtime qualification.
