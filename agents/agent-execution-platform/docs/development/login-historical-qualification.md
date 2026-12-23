# Historical login producer in the current dependency environment

The historical login fixture runs the original version 1–3 producer with
the current test interpreter. Its focused checks cover the dependency changes
for the workspace custody SDK and the package data for Knowledge and Memory
migrations, human access and the mandatory duty policy. The package data
change leaves the dependency lock unchanged.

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
original `inventory.json` and case identities remain unchanged. The inventory
reader in `check.py` verifies the original inventory bytes and every original
row listed in `CURRENT_POSTIMAGES`. For each listed caller, including the
identity upgrade test, it accepts only the reviewed current bytes and original
mode. Other rows must match their original hashes and modes. The reader
returns the original inventory. The reviewed foundation fixture now records
replica and restart module origins separately so each process can retain its
own evidence. The primary evidence path stays fixed. Changes require explicit
review.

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
regenerated or extended inventories. The PostgreSQL tests run the retained
producer under `python -I -B`. The original Application versions 1–3 and
Knowledge and Memory version 1 must keep their timestamps. Fresh setup and
upgrade require contiguous Application versions 1–71 and Knowledge and Memory
versions 1–3 with timestamps. Replay must preserve every row. The tests also
verify rejection of a malformed sparse snapshot without partial migration.
The fixture checks ownership before removing its container and volumes.

These checks qualify that historical producer/caller combination against the
declared current inputs. They are not a new full login acceptance run, an update
to historical results, or deployed identity-provider qualification. A later
dependency change requires a separately reviewed exact binding and another
focused trial; do not rewrite the retained manifest or original case inventory.
