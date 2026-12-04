# Durable agent drafts

Authorized project authors can save and revise agent settings through the API.
Readers can list and retrieve the current revision. These operations save
configuration only; they do not activate an agent or create workspaces, Runs,
tool sessions, model requests or schedules. The WebUI lists saved drafts and
edits their purpose through Purpose → Capabilities → Review while preserving
their other settings. Profile previews remain read-only. New draft creation in
the UI, configuration checks and activation remain pending.

## Routes and authority

All routes use `/v1/tenants/{tenant_id}/projects/{application_project_id}`:

| Method and suffix | Input | Result |
| --- | --- | --- |
| `POST /agents` | `AgentDefinitionCreate` | `201 AgentDefinition` |
| `GET /agents` | Optional `limit` and `cursor` | `AgentDefinitionPage` |
| `GET /agents/{id}` | No query parameters | `AgentDefinition` |
| `POST /agents/{id}/revisions` | `AgentDefinitionRevision` | `200 AgentDefinition` |

Reads require current `project.agents.read`; writes require current
`project.agents.manage`, Origin/CSRF checks, the session contract identity and an
`Idempotency-Key`. Tenant/project administration alone does not grant content
access. Suspended projects and revoked author permissions are checked before
receipt replay. Unknown or foreign objects are not disclosed.

Creation accepts canonical `AgentSettings`. Revision also requires the exact
`expected_revision`; concurrent conflicting revisions return `409`. Exact retries
return the admitted result, including an earlier revision after a later edit.
Reusing a key with different input returns `409`. Preserve the same request and
key only within the server's published retry lifetime.

Name and instructions must contain non-whitespace text. A selected profile must
match the release catalog's identifier, revision and digest, plus its template
and output contract. Unsupported NUL text is rejected before persistence.
Agent path identifiers reject NUL and values longer than 512 characters before
storage access or retry admission.
Unresolved model, resource, budget and tool references may be stored as draft
intent; they grant no capability and are not silently replaced with defaults.
Every new revision reports `draft` and `configuration_not_checked`.

## Storage and pagination

Application migration 6 adds immutable `agent_definitions` revisions and a
current `agent_definition_heads` row. Runtime credentials cannot update or
delete revision rows. Both tables enforce tenant and project row-level security.
Settings, current head and retry receipt commit atomically; a failed write leaves
none of those partial effects. Revising a definition preserves its previous
active revision without mutating that revision's settings.

List requests accept 1–100 items (default 50) and return an opaque continuation
bound to current scope and authority. A page may contain fewer items to remain
under 1 MiB. Continue until `next_cursor` is null. The database cursor fetches
one document at a time, with at most one document of lookahead beyond the page.
Responses use the existing `no-store` and request-ID boundary.

Bounded asynchronous body admission precedes the complete synchronous transaction
in the existing thread pool. Connections stay wholly within that worker. Actual
HTTPS lock-wait tests verify independent session responsiveness while a draft
writer is blocked, followed by the product's revision commit after fixture lock
release. The agent and model draft suites pass 28 cases together.

## Saved-draft WebUI

Within an explicitly selected AEP project, current readers can open saved drafts;
current authors can revise the name, description, instructions and examples.
Capabilities are shown for review and retained exactly. Save sends the selected
revision as `expected_revision`. The client validates the returned identity,
scope, revision and settings before displaying success, and rejects an older
projection. Scope changes, access refresh and sign-out clear protected content.

An uncertain save retains the exact request and idempotency key. Explicit retry
requires valid server time and expiry headers, with a conservative allowance
measured from request start using both wall and monotonic clocks. Page lifecycle
changes revoke retry permission, including for a response still in flight.
Missing or expired timing and conflicts require checking the latest revision.
There is no automatic replay or replacement key for an uncertain save. Definitive
validation rejection leaves the input editable.

## Verification

```sh
uv run --locked pytest tests/integration/backend/test_agent_drafts.py \
  tests/integration/backend/test_agent_profiles.py
uv run --locked python scripts/smoke-wheel.py
```

The integration trials use disposable PostgreSQL, the actual HTTPS API, a
controlled signed issuer and independent SQL observations. Author grants,
revocation/suspension injections, a synthetic active predecessor and large-data
clones are explicit fixture setup; they do not prove administration or activation
workflows. Checks cover CAS/concurrent retries, rollback without receipts,
immutable predecessors, forced isolation, release provenance, byte-bounded pages
and current authority. A 101-document trial observes two fetched documents for
a large one-item page and verifies cursor cleanup.

This evidence covers local draft persistence. Successful configuration checks
need an authoritative signed configuration revision and current model/tool grants.
Seventy-eight focused UI/client tests cover the saved-draft workflow and mutation
timing boundaries. These workflows also pass in the final 495-test frontend run,
including model-create and path-identity guards.
A controlled
Playwright trial with declared synthetic API responses exercises one CAS save,
preserved capabilities, required headers, a 390px viewport, keyboard order,
area navigation and sign-out teardown. Later timing and stale-projection guards
are covered by component tests. This is not a browser-to-database trial or full
accessibility qualification. Full W-01, end-to-end authoring, provider execution
and deployment remain open.
