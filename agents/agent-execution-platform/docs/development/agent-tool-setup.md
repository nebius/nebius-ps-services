# Saved agent tool-setup context

The existing project agent API now implements `GET` and `PUT` on
`/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{id}/tool-setup`.
This stores the initiating user's place in an already saved agent draft. It does
not install tools, select capabilities, create a workspace or start execution.

PUT accepts the canonical `AgentToolSetupWrite`. It requires current
`project.agents.manage`, the exact saved draft revision and candidate digest,
and an independent `expected_setup_revision`. Use zero only when no saved context
exists. A successful write increments that user's setup revision and returns
`AgentToolSetupRecord`. The return step is always `tools_and_knowledge`.
GET requires current `project.agents.read` and returns only the initiating user's
record. A missing private record is 404. Advancing the draft does not hide the
old context: it remains readable for display, but another save must use the
current draft and setup revisions.

The shared mutation owner enforces origin, CSRF, contract identity and retry key.
Current permission is checked before receipt lookup and after lock waits. An
exact retry returns its original immutable response, including after later draft
or context writes; a changed request under that key conflicts. Exact integer
validation precedes retry lookup, so JSON floats cannot alias integer receipts.
The shared strict JSON parser rejects integers beyond its safe range with 400;
schema and exact-type violations return 422. Stale revisions or digests return
409. No context write or receipt survives a failed transaction.

Only `installation: null` is currently supported. A non-null installation first
requires current `project.tools.read`, then returns 503 because the genuine
installed inventory owner is not implemented. Neither a browser assertion nor a
quarantined upload supplies that authority. This boundary must be replaced at the
inventory owner before installed-version recovery can be qualified.

Migration 50 adds an initially empty table with tenant, project and principal
row-level security, forced for the table owner as well. Foreign keys retain the
actual immutable draft and principal. Runtime grants permit selection, insertion
and updates to revision/content fields; they permit neither deletion nor identity
rewrites. The migration does not reconstruct context from historical receipts.

Writers hold the agent head with `FOR SHARE`, read the immutable revision in a
new statement after any wait, then lock the private context for setup CAS. A
concurrent first insertion uses a uniqueness conflict to choose one winner.
These choices follow PostgreSQL's documented [row lock semantics](https://www.postgresql.org/docs/18/explicit-locking.html#LOCKING-ROWS)
and [row-security rules](https://www.postgresql.org/docs/18/ddl-rowsecurity.html).

The native HTTPS/PostgreSQL tests exercise original saves and recovery, immutable
retry, independent draft/setup conflicts, concurrent first and subsequent saves,
permission loss during waits, principal privacy, forced RLS, narrow grants and
transaction rollback. A timing-only gate holds an actual draft revision before
commit; setup must reject the stale draft or accept the newly committed one.
Migration tests start at version 49 and exercise late DDL failure, unchanged
history, empty context storage and idempotent upgrade. Identity and role grants
are explicit fixture setup. These tests do not qualify external identity
providers, installation, selection, the browser callback flow or Run execution.

This is the saved-context subset of S039/W-02-C141. Full authoring, installed
tool recovery and program acceptance remain open.
