# AEP deployment foundation

This independent Python package compiles a canonical DeploymentProfile into
finite, distinct database/role/pool bindings and an exact content digest.
Compilation never qualifies or activates runtime dependencies.

Run `uv sync --locked --python 3.12 --group dev` for local development, and
`uv run --locked python -m aep_deployment.foundation --help` for the pure compiler
interface. The packaged schema is an exact copy of the canonical domain schema.

`seed_identity_fixture` is an explicit owner-only local development adapter.
It accepts identity preconditions only and encrypts issuer credential material
from protected runtime files. It cannot create authenticated sessions or pending
project results. The independent parent-owned fixture controls labelled bounded
PostgreSQL resources and their cleanup. No live profile activation, production
infrastructure, CNPG or HA behavior is claimed by this package.
