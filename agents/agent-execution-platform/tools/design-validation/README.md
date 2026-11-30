# AEP design validation

Validate the active design package with Python 3.12 and locked dependencies.
From the AEP project root:

```bash
uv sync --project tools/design-validation --locked
uv run --offline --project tools/design-validation --locked python tools/design-validation/validate.py --project-root .
```

Add `--json-output /path/to/report.json` for machine evidence. Choose an output
outside `docs` and `tools/design-validation`, so it cannot change captured inputs.
Exit 0 means static checks passed, 1 means a validation failure, and 2 means
invalid invocation or unreadable inputs/output. The default output is a summary.
Installation may use the network; validation never retrieves remote schemas.

The report binds relative input paths and SHA-256 digests, validator sources,
fixture registry, dependency lock, Python and installed dependency versions.
Input bytes are captured once for parsing and hashing and rechecked before
success. Symlinks, references outside the project and remote references fail.
Running code must match the selected project's source. Generated build/cache
files and frozen `design-extractions` are excluded from the active input set.
Archive links are checked for existence; archive content is preserved separately.
Maintained provenance must cover every active contract and tooling file, plus the
canonical requirements/design pair, with matching hashes and no duplicate paths.
Schema identities must be unique, including nested `$id` aliases. Local JSON
pointers follow [RFC 6901](https://datatracker.ietf.org/doc/html/rfc6901).

The explicit registry covers 26 fixture files and 98 families: 1,229 shape
examples, 86 HTTP examples, 1,954 synthetic predicate/hybrid rows and 42 unexecuted
runtime plans. It also binds 102 trigger definitions, 49 quality definitions and
28 diagnostic plans. Missing/new families and unsupported predicate pointers
fail, including families nested in list containers; add a runner and tests before
deliberately updating the registry.
Configuration/base objects are inputs, not tests. Suite assertion counts include
cross-catalog checks and repeated shape checks; they are not distinct runtime
cases. Packaging constructs current synthetic catalog bindings before evaluating
mutations; its signatures and observation flags are not cryptographic evidence.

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

`make -C tools/design-validation smoke-wheel` locally verifies the built distribution.
The enclosing repository's AI Support Agent CI retains its existing checkout and
result-evidence controls and runs the validator, Ruff and pytest for AEP changes.

Dependency locking follows [uv's locked sync contract](https://docs.astral.sh/uv/concepts/projects/sync/).
Offline schemas use [jsonschema's local referencing registry](https://python-jsonschema.readthedocs.io/en/stable/referencing/).
