# AEP deployment foundation

This independent Python package compiles a canonical DeploymentProfile into
finite, distinct database/role/pool bindings and an exact content digest.
Compilation never qualifies or activates runtime dependencies.

Run `uv sync --locked --python 3.12 --group dev` for local development, and
`uv run --locked python -m aep_deployment.foundation --help` for the pure compiler
interface. The packaged schema is an exact copy of the canonical domain schema.

`aep_deployment.domain_storage` owns dedicated-cluster SQL provisioning,
bounded transaction-pool configuration, scoped S3 policy generation and read-only
storage diagnostics. Inputs contain protected credential-file references;
existing credentials are authenticated before replay and never replaced.
The compiler checks aggregate pool limits plus the critical connection reserve.
The pool renderer targets the frozen local PgBouncer 1.18 fixture, omitting the
1.21-only `max_prepared_statements` directive while retaining transaction mode,
finite bounds and session reset. Client prepared statements remain disabled;
production pooler versions require separate qualification.
See the [domain storage guide](../docs/development/domain-storage.md) for the
provisioning boundary, failure handling and local validation command.

`seed_identity_fixture` is an explicit scoped-migration local development adapter.
Its login assumes only the application's non-login owner within the transaction.
It accepts identity preconditions only and encrypts issuer credential material
from protected runtime files. It cannot create authenticated sessions or pending
project results. The independent parent-owned fixture controls labelled bounded
PostgreSQL resources and their cleanup. No live profile activation, production
infrastructure, CNPG or HA behavior is claimed by this package.
