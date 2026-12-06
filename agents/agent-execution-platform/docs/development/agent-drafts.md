# Durable agent drafts

Authorized project authors can save and revise agent settings through the API.
They can also disable a saved definition, removing its active head while retaining
its immutable history. A later draft revision does not reactivate it.
Readers can list and retrieve the current revision. These operations save
configuration only; they do not activate an agent or create workspaces, Runs,
tool sessions, model requests or schedules. The WebUI lists saved drafts and
edits their purpose, resource/budget references, finite usage limits and requested
Safeguards through Purpose → Capabilities → Review while preserving other settings and profile
provenance. Authors can create a new draft from any release profile
or Custom through the same editor. Profile selection remains read-only until
Save draft. Eligible model/tool/connection selection, configuration checks and
activation remain pending.

## Routes and authority

All routes use `/v1/tenants/{tenant_id}/projects/{application_project_id}`:

| Method and suffix | Input | Result |
| --- | --- | --- |
| `POST /agents` | `AgentDefinitionCreate` | `201 AgentDefinition` |
| `GET /agents` | Optional `limit` and `cursor` | `AgentDefinitionPage` |
| `GET /agents/{id}` | No query parameters | `AgentDefinition` |
| `POST /agents/{id}/revisions` | `AgentDefinitionRevision` | `200 AgentDefinition` |
| `POST /agents/{id}/disable` | `AgentDefinitionCommand` | `200 AgentDefinition` |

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

Disable requires both the exact `expected_revision` and `candidate_digest`.
It reports `disabled`, a null `active_revision`, and `agent_disabled` without
creating a settings revision. Settings, digest and creation time stay unchanged.
Stale commands return `409`; exact receipt replay preserves its earlier response
without disabling a subsequently saved revision. A repeated new command for the
same still-current definition is harmless and has its own receipt.

## Storage and pagination

Application migration 6 adds immutable `agent_definitions` revisions and a
current `agent_definition_heads` row. Runtime credentials cannot update or
delete revision rows. Both tables enforce tenant and project row-level security.
Settings, current head and retry receipt commit atomically; a failed write leaves
none of those partial effects. Revising a definition preserves its previous
active revision without mutating that revision's settings.
Disable locks the same head before reading its immutable revision, then clears
the active pointer and stores the receipt in one transaction. The separate
post-lock read uses the current committed head under PostgreSQL's
[Read Committed semantics](https://www.postgresql.org/docs/current/transaction-iso.html).
Failure to store the receipt rolls back the head change too.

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

## Draft WebUI

Choose a profile or Custom, then **Use this starting point**. Profile name,
purpose, instructions, examples and exact release provenance become editable
starting content; Custom starts blank with the General template. Enter purpose,
then explicit resource/budget references and positive integer call, cost and
duration limits. Review before **Save draft**. Missing references or limits
cannot silently acquire defaults. References remain unchecked draft intent.

New drafts start with no model, tools, references, extensions or helpers.
Optional Safeguards start off and change only when the author requests them;
profile capability suggestions are not selections or grants. Saving reports
`draft` and `configuration_not_checked`, never readiness.

An uncertain create leaves an opaque marker in the existing session client,
separate from model creates and scoped to the principal, tenant and project.
Navigation and access refresh clear protected editor content but retain that
marker. Matching saved rows cannot resolve it. A validated late success can
resolve only its own marker; a rejection of a later retry cannot prove the
original had no effect. Exact retries remain available only while the editor
retains its payload and the server retry window is valid. No request is replayed
automatically. The guard ends at sign-out, client disposal or full page reload;
it is not durable recovery across browser sessions.

Within an explicitly selected AEP project, current readers can open saved drafts;
current authors can revise the name, description, instructions, examples,
resource/budget references and model-call, cost and duration limits. The shared
Safeguards editor also supports explicit public-web, work-file, isolated-code,
external-change, project-memory and background-eligibility requests. Other
capability selections and profile provenance remain unchanged.
The same required-reference and positive integer bounds apply before Review.
Authors can return through Purpose to correct invalid configuration values.
Saving retains unchecked intent; it does not resolve references or grant access.
Review shows the requested ceilings and states that effective access is unchecked.
Public-web research does not enable code networking. Turning code execution off
also clears code-egress and destination requests, as disclosed beside the control;
other selections are preserved. Background eligibility never creates a schedule.
Model, tool, helper, private-connection and approved-destination selection controls
remain unavailable until their authoritative eligibility owners are implemented.
Save sends the selected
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

**Disable agent** is available to current authors for a saved, unchanged
definition. Save or explicitly discard unsaved edits first. The command retains
the same settings revision, and the client verifies the returned scope, identity,
revision, digest, creation time, settings and disabled state before confirming it.
An uncertain disable retains the original payload/key with the same retry lifetime
and scope fences as saves. Checking the latest definition may establish its
current disabled state without attributing that state to the original request.
An unchanged non-disabled head leaves the uncertain command unresolved; a newer
revision must be reviewed before another mutation. Reads never replay commands.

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
timing boundaries. These workflows also passed in the earlier 495-test frontend run,
including model-create and path-identity guards.
A controlled
Playwright trial with declared synthetic API responses exercises one CAS save,
preserved capabilities, required headers, a 390px viewport, keyboard order,
area navigation and sign-out teardown. Later timing and stale-projection guards
are covered by component tests. This is not a browser-to-database trial or full
accessibility qualification. Full W-01, end-to-end authoring, provider execution
and deployment remain open.

The disable checks cover the definition-head transition, including a synthetic
active predecessor. Runtime dispatch fencing and reconciliation of already
admitted effects remain pending with the execution owner; these tests do not
qualify activation or stopping live work. No new browser trial is claimed for
Disable agent.
The native draft suite passes eighteen cases, followed by two additional
commit-wait trials proving stale rejection and exact newer-revision success.
The saved-draft component suite passes 51 cases and the full frontend gate passes
562 tests, lint, formatting, types and build. The isolated installed-wheel smoke
also confirms the disable route registration.

The new-draft UI has 30 focused cases covering all release profiles, Custom,
explicit limits, permissions, exact retry keys, malformed responses and
uncertain-create lifetime. The final full frontend gate passed 533 cases,
with lint, formatting, type checks and the production build passing.
A synthetic API Playwright trial exercised one actual UI create request,
CSRF/idempotency headers, keyboard save, a 390px viewport without overflow,
area navigation, saved-draft reopening and sign-out. The trial uses controlled
responses, so it does not prove browser-to-database persistence or full login.
The browser oracle waits for transitions before asserting protected content
teardown, following [Playwright's assertion guidance](https://playwright.dev/docs/actionability).

A later local Playwright trial uses the actual HTTPS API and disposable
PostgreSQL. It creates Custom and General-profile drafts, revises the Custom
draft, navigates between areas, reloads with explicit project selection, reopens
the saved revision, checks a 390px viewport and signs out. Independent SQL
confirms two inactive draft heads and three immutable revisions, unchanged
predecessor bytes, canonical digests, profile provenance, optional access off and
no new work commands. The final session request returns `401`; browser and fixture
cleanup pass. No page errors or horizontal overflow were observed.

Authentication through the product HTTP fixture and author grants are declared
setup. Playwright serves only the exact compiled static files; API responses are
not mocked. This qualifies local browser-to-database draft persistence, not the
browser login flow, deployment/static serving, full accessibility, configuration
checks or activation.

The saved-configuration increment adds nine regression cases for exact settings
preservation, invalid reference/limit rejection and navigation back to correct
invalid input. The retry case also checks edited limits and references retain
the exact payload and key. The focused saved/new draft suites pass 65 cases;
the full frontend gate passes 542 cases across 13 files, lint, formatting, types
and production build. Review found no confirmed issue. These new controls have
component coverage; the earlier browser trial does not qualify them.
