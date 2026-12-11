# AEP design validation

Validate the active design package with Python 3.12 and locked dependencies.
From the AEP project root:

```bash
uv sync --project tools/design-validation --locked
uv run --offline --project tools/design-validation --locked python tools/design-validation/validate.py --project-root .
```

Add `--json-output /path/to/report.json` for machine evidence. Choose an output
outside `docs`, `tools/design-validation` and the two captured deployment
modules, so it cannot change validation inputs.
Exit 0 means static checks passed, 1 means a validation failure, and 2 means
invalid invocation or unreadable inputs/output. The default output is a summary.
Installation may use the network; validation never retrieves remote schemas.

The report binds relative input paths and SHA-256 digests, validator sources,
fixture registry, dependency lock, Python and installed dependency versions.
Input bytes are captured once for parsing and hashing and rechecked before
success. Symlinks, references outside the project and remote references fail.
Running code must match the selected project's source. Complete-plan predicates
come directly from the existing `aep-deployment` sibling package, installed as a
locked non-editable dependency. Its `__init__.py` and `plan.py` join captured
inputs, provenance, executing-code checks and output protection; the executed
predicate closure otherwise uses only supplied data and the standard library.
The native directory-source lock row has a dynamic version; the report records
the installed version while binding its actual code. Registry dependency version
checks remain unchanged. Generated build/cache
files and frozen `design-extractions` are excluded from the active predicate set.
The complete documentation snapshot also captures every regular file under
`docs`, including hidden and historical files. Its bytes and inventory are
rechecked at exit and included in the result manifest; archives remain historical
evidence rather than current schema or runtime authority.
Maintained provenance must cover every active contract and tooling file, plus the
canonical requirements/design pair, with matching hashes and no duplicate paths.
Schema identities must be unique, including nested `$id` aliases. Local JSON
pointers follow [RFC 6901](https://datatracker.ietf.org/doc/html/rfc6901).

The default `delivery-coverage` suite validates the
[delivery map](../../docs/development/delivery-map.md), all document roles and
bindings, original slice/phase identities, exact current obligation catalogs and
reviewed current overlays. Markdown headings and blocks, JSON/YAML scalar leaves
and empty containers, and CSV headers/rows have deterministic structural units.
YAML expansion is bounded to 100,000 visited nodes and 64 ancestor containers;
aliases cannot create unbounded expanded work. Duplicate keys, merge keys,
cycles, non-JSON types and non-finite numbers are rejected.
Each source commits to the entire ordered unit inventory; document-level routing
does not imply that every clause has independently verified implementation proof.
Reviewed unit routes refine named objects and Markdown blocks. Exact pointer-token
and heading boundaries prevent prefix collisions; uncovered units, duplicate or
unused selectors, unknown owners and missing gap references fail validation.
Requirement-domain joins bind the canonical owning reference to the readiness
scope contract. Comments, code examples, escaped links and images cannot supply
that declaration; gate acceptance and supplemental same-contract associations
remain distinct and do not establish per-clause equivalence.
The map, its human view and provenance are bound by the enclosing result snapshot
instead of circular self-hashes. Missing sources, changed units, unknown ownership
and overstated summary claims fail. A valid map may contain explicit open gaps;
the report exposes those gaps and grants no new full-slice acceptance credit.

The explicit registry covers 27 fixture files and 102 families: 1,294 shape
examples, 86 HTTP examples, 2,109 synthetic predicate/hybrid rows and 42 unexecuted
runtime plans. It also binds 102 trigger definitions, 49 quality definitions and
28 diagnostic plans. Missing/new families and unsupported predicate pointers
fail, including families nested in list containers; add a runner and tests before
deliberately updating the registry.
Configuration/base objects are inputs, not tests. Suite assertion counts include
cross-catalog checks and repeated shape checks; they are not distinct runtime
cases. Packaging constructs current synthetic catalog bindings before evaluating
mutations; its signatures and observation flags are not cryptographic evidence.

The authoring runner includes 10 sequential setup-receipt cases and 32 concrete
workspace-binding cases. Setup checks current ownership and permissions before
scoped retry lookup, retains the original result before later CAS checks, and
returns detached setup/receipt state together only after success. Workspace cases
join schema-valid attachment, capability and execution records to selection,
shared agent revision and principal; optional selected components narrow through
the existing intersection oracle. Shared definitions remain unchanged. These
synthetic object/CAS checks do not prove database atomicity, HTTP replay, installation,
current runtime authority or complete dependency closure. The whole SLICE018
dependency and later tool/user journeys remain separate obligations.

Human API checks distinguish the closed staged-credential catalog command from
secret ingestion. Catalog requests contain only saved revision, digest and
operation references; ingestion and reconciliation retain metadata-only secret
receipt persistence checks. This static distinction does not qualify execution.

All 605 acceptance cases remain `not-run`, all 23 qualification inputs remain
`not-qualified`, and W-01–W-08 remain `not-started`. The absent historical
`shared-diagnosis-0.1.0.zip` comparator is explicitly unavailable. HTML previews,
model quality, provider behavior and application execution are not validated.

Run the tooling checks:

```bash
uv run --offline --project tools/design-validation --locked ruff check tools/design-validation
uv run --offline --project tools/design-validation --locked ruff format --check tools/design-validation
uv run --offline --project tools/design-validation --locked pytest tools/design-validation/tests
```

`make -C tools/design-validation smoke-wheel` builds both actual source
distributions and wheels, then checks their ordinary installed consumer and exact
source bindings. It exercises complete-plan criteria and rejects selected-source
mismatch and drift. The deployment package has its own installed-wheel smoke;
these static/component checks do not exercise a cluster or grant apply authority.
The enclosing repository's AI Support Agent CI retains its existing checkout and
result-evidence controls and runs the validator, Ruff and pytest for AEP changes.

Dependency locking follows [uv's locked sync contract](https://docs.astral.sh/uv/concepts/projects/sync/).
Offline schemas use [jsonschema's local referencing registry](https://python-jsonschema.readthedocs.io/en/stable/referencing/).
