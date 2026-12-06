# Historical login producer in the current dependency environment

The historical login fixture executes the retained version 1–3 producer using
the current test interpreter. Adding the workspace custody SDK changed that
interpreter's dependency inputs. This requires a new, bounded qualification of
the current caller; it does not amend the earlier login acceptance evidence.

`tests/fixtures/oidc_login/identity.py` contains the one current qualification.
It requires Python 3.12 and exact hashes for the current `pyproject.toml` and
`uv.lock`, the original historical manifest, and both unchanged producer entry
points. Every source member named by that manifest is still checked. A different
interpreter minor or any changed input fails before historical material/request
creation and producer dispatch. The inherited fixture has already allocated its
owned PostgreSQL instance at that point and cleans it up on failure.

The custody dependency change adds boto3, botocore, jmespath, python-dateutil,
s3transfer and six without changing an existing locked package version. Anyio
was already locked and became a direct dependency. Those facts explain this
qualification's scope; they do not establish compatibility without the trial.

The retained `historical_v1_3` manifest and sources, `historical_canonical.py`,
original `inventory.json`, and original test declarations remain unchanged.
The current `check.py` inventory reader binds the original inventory bytes and
its original identity-caller row, then requires exactly the reviewed current
caller bytes for that one row. Every other source hash and mode remains strict.
It returns the original inventory and case identities, not a regenerated copy.
There is no alternate historical environment or automatic pin update.

## Focused verification

Use an isolated Python 3.12 environment synchronized with `uv sync --locked`.
The PostgreSQL tests use the existing local fixture and its already available,
digest-pinned image; they do not build an image or provision a remote database.

```bash
python -m pytest -q tests/unit/test_login_historical_qualification.py
python -m pytest -q \
  tests/integration/backend/test_login_identity.py::test_v3_real_historical_upgrade_preserves_declared_rows_and_removes_ciphertext \
  tests/integration/backend/test_identity_migration_prerequisites.py
```

The unit tests reject changed dependency inputs, producer or retained source
bytes, interpreter minors, unsafe input files, changed caller modes, and
regenerated or extended inventories. The unchanged PostgreSQL tests execute the
canonical retained producer under `python -I -B`, check preservation through the
current migration, and independently observe that the malformed sparse snapshot
is rejected without partial migration. The adjacent retained-contract check
binds the provider DTOs and sparse producer. The fixture verifies exact ownership
before deleting its container and volumes during teardown.

These checks qualify that historical producer/caller combination against the
declared current inputs. They are not a new full login acceptance run, an update
to historical results, or deployed identity-provider qualification. A later
dependency change requires a separately reviewed exact binding and another
focused trial; do not rewrite the retained manifest or original case inventory.
