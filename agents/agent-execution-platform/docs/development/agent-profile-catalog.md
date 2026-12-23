# Agent profile catalog

Select a project, open **AEP · Agent Execution**, then choose a starting profile.
The preview shows its purpose, examples, starting instructions, requested
capabilities, model requirements and revision. **Custom** is a blank General
starting point. All profiles remain **Not evaluated**.

Selecting a profile grants no access and starts no work. Authorized authors
can follow Purpose → Capabilities → Review to save a conversation-only draft.
Decision Advisor, Troubleshooter and Judge show model requirements and role
limits. Expand **Release profile details** to inspect the exact starting
profile and output contract. A profile supplies no provider, evaluation,
scorer, repair approval or independent verification.

## API and authority

`GET /v1/tenants/{tenant_id}/projects/{application_project_id}/agent-profiles`
implements the canonical `list_agent_profiles` operation. It returns an
`AgentProfilePage` with `items` and `next_cursor`. Use `limit` from 1 through 100
(default 50); send the opaque continuation as `cursor` for the next page.

Each request resolves current session, tenant and project access through
`Domain.session(content=True)` and requires `project.agents.read`. Administration
alone does not grant catalog access; suspended projects are denied. Cursors bind
the principal, tenant, project, authorization revisions, effective permissions,
release identity and catalog content. They cannot be reused across those changes.
Malformed or stale cursors fail closed; begin a new traversal after refreshing
current access. Responses are `no-store` with a server-generated request ID.

`SpecialistContracts` owns the packaged release catalog. Listing and draft
admission share one snapshot. Startup rejects a changed profile under an
old digest, a noninteger revision or the reserved Custom identifier.
The digest covers all other fields as canonical JSON, including the order
of model requirements. Listing returns detached copies. Deterministic
hashed profile identifiers provide stable page ordering. No second catalog,
database table, credential path or authorization owner is introduced.

## Frontend lifetime

The mounted foundation supplies its existing session client to the catalog.
Fetching requires a matching project route and current read permission. Runtime
schema checks reject malformed pages. Only a final HTTP 200 supplies profiles.
The editor checks the SHA-256 before preview, initialization and submission.
It retains the profile identifier, revision and digest in component memory.
Editing the instructions changes the draft and preserves the starting profile
reference. Profile changes and paging ask before discarding edits. A pending
create locks both controls. Changing scope or leaving the view clears selection.

The catalog registers with the existing session teardown lifecycle. A denial on
another shared request clears displayed profiles as well as cached requests;
late results cannot restore them. Explicit access refresh obtains a new bootstrap
without retrying a rejected mutation. Effect cleanup follows
[React's documented asynchronous cleanup pattern](https://react.dev/reference/react/useEffect).
The synchronous database route follows
[FastAPI's path-operation execution model](https://fastapi.tiangolo.com/async/).

## Verification and remaining work

Run the ordinary component checks:

```bash
uv run --locked pytest tests/unit/test_agent_profiles.py
npm --prefix frontend test -- src/ProfileCatalog.test.tsx
```

The focused local integration trial uses the existing digest-pinned PostgreSQL
fixture, real HTTPS API and a controlled signed issuer:

```bash
uv run --locked pytest tests/integration/backend/test_agent_profiles.py
```

Fixture setup obtains login and project creation through the product. Explicit
SQL changes inject grant revocation and suspension; they do not prove access
administration APIs. The catalog trial verifies complete pagination, denied and
foreign scope, malformed cursors, current authority and no authoring side effects.
The fixture owns and checks cleanup of its database and API processes.

These scoped checks do not replace the existing full login/specialist acceptance
lanes or close W-01-C141, WT/CW/SA, browser accessibility, cloud or production
qualification. An offline Chromium check covers three specialist profiles at
four viewport widths, keyboard confirmation, draft retention and explicit
same-key retry after a simulated HTTP 202. A separate local HTTPS replay
stopped at project creation with HTTP 503 before catalog access. Provider
recommendations, activation and complete authoring remain open.
