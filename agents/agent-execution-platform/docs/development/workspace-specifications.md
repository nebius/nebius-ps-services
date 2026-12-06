# Workspace specification drafts

The existing workspace specifications collection accepts immutable draft
proposals and lists them. Creation requires `project.specifications.write`;
listing independently requires `project.specifications.read`. Both require
current private workspace ownership and active project/session authority.

A proposal selects an exact committed workspace revision and two artifact IDs
from its manifest. The service reuses the upload store's manifest, file and
custody integrity checks without requiring configured upload runtime adapters.
The source may be historical. Aliased paths and using the same artifact for both
documents are valid; this boundary adds no MIME or purpose requirement.

Each new request receives a new specification ID and revision one. The response
is always `draft`, with `SPECIFICATION_READINESS_UNASSESSED`. Acceptance IDs are
ordered, unverified declarations. No document parsing, acceptance, execution,
readiness promotion, workspace head movement or object-store write occurs.

The semantic digest hashes canonical JSON containing exactly the tenant,
project, workspace, source revision and manifest digest, the requirements and
design document objects (`file_id`, `artifact_id`, `sha256`), and the ordered
acceptance IDs. Migration 17 stores those immutable bytes, original document
references and the public record in one row. Composite foreign keys, forced
private-membership RLS and runtime SELECT/INSERT grants preserve source scope.

Creation uses the existing transaction/admission journal. Current authority and
source integrity are checked before a historical receipt can be returned. The
workspace is locked, then read again after the lock wait. Draft, audit, outbox
and retry receipt commit or roll back together. Exact retries preserve the
original result; conflicting requests using the same key fail. The receipt
Location identifies the existing collection GET. No detail route is invented.

Listing uses the existing signed, scope-bound cursor and byte-bounded server
cursor. Each returned proposal is checked against its retained source identity.
Malformed identifiers are rejected before database use.

Focused checks:

```sh
uv run pytest tests/unit/test_workspace_specifications.py
uv run pytest tests/integration/backend/test_workspace_specifications.py
```

The HTTP/PostgreSQL checks declare fixture-ready files to isolate proposal
transactions, including rollback, replay, owner isolation, pagination and
authority loss while waiting. They deliberately run with upload settings absent.
Independent read/write permission cases exercise the service boundary because
the current built-in user roles bundle both permissions.

The separate `test_workspace_specifications_native.py` trial requires an
explicit protected scanner binding and the installed product package used by
the custody child. It performs two actual uploads and scans, publishes the
manifest, creates/replays/lists the proposal and verifies immutable SQL facts.
A missing-source negative control runs before publication. Passive provider
trace with live read barriers verifies zero provider mutations during manifest
and proposal creation. Fixture setup is separate from those product steps;
this proof does not qualify specification acceptance or execution.

Local evidence passes 16 unit cases, 29 distinct fixture-ready cases and the
actual two-upload workflow. Independent review verifies the frozen source and
installed package bindings, eight canonical resource admissions and exact cleanup.
A separate combined migration 17/18/19 case passes; the integrated route and
migration wiring matches that reviewed candidate. Combined UI/browser and
deployment qualification remain separate.
