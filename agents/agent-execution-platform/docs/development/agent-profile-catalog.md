# Agent profile catalog

Select a project, open **AEP · Agent Execution**, then choose a starting profile.
The preview shows its purpose, examples, starting instructions, requested
capabilities, model requirements and revision. **Custom** is a blank General
starting point. All profiles remain **Not evaluated**.

Selection only previews. Authors can choose **Use this starting point** to enter
the [draft editor](agent-drafts.md), supply explicit configuration references
and limits, and save through Purpose → Capabilities → Review. Requested
capabilities are suggestions, not grants or automatic selections. Configuration
checks, activation, tool installation, workspaces and Runs remain subsequent work.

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

`SpecialistContracts` owns the packaged release catalog. Listing returns detached
copies of its nine profiles; Custom is not added to the catalog. Deterministic
hashed profile identifiers provide stable page ordering. No second catalog,
database table, credential path or authorization owner is introduced.

## Frontend lifetime

The mounted foundation supplies its existing session client to the catalog.
Fetching requires a matching project route and current read permission. Runtime
schema checks reject malformed pages. Selection retains the exact profile's
identifier, revision and digest in component memory; it is discarded on scope
changes or leaving the view. Paging clears the previous selection.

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
qualification. Configuration-check/activate replay and the complete authoring
journey remain open.
