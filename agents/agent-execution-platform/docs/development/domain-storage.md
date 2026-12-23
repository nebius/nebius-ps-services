# Domain storage

This local W-01-C5/M-19 implementation separates application, knowledge and memory
authority on one explicitly bound PostgreSQL cluster. Each domain has a non-login
owner, a migration login and a runtime login. Role membership permits only the
domain migration login to explicitly assume its owner, without inherited access
or an administrative membership grant. Runtime identities cannot create schemas,
tables or temporary tables, connect across domains, assume another role, or read
and write migration ledgers.

## Declared provisioning workflow

`provision_domain_databases(admin_url, bindings, credential_files)` targets a
dedicated cluster. It validates the complete binding set and protected runtime
credential files before mutation. It rejects unexpected database ownership,
unsafe existing role attributes/memberships and mismatched replay credentials.
It does not reset passwords, drop data or adopt unrelated databases. Provisioning
removes PUBLIC database privileges, including those on administrative databases;
operators must not run it against a shared cluster with unrelated applications.
The caller supplies administrative authority only to deployment tooling.

Provisioning uses a cluster advisory lock. Database creation is not a single
atomic transaction across domains. On interruption, retain the current cluster
and classify the partial state before retry; unsafe or ambiguous partial state
fails closed. Migration preflight validates all three migration identities before
each domain commits its own transaction. Each ledger name resolves within the
`aep` schema, with explicit `aep.` qualification also accepted. Runtime users
receive only table DML privileges under forced tenant/project RLS. Migration
ledger replay preserves every existing version and timestamp. Knowledge and memory
ledgers may append their own migrations, including domain-budget version 2; the
oracle compares complete ledger rows across replay rather than fixing those
domains to the initial version.

`render_pooler` creates one explicit database mapping and runtime identity per
PgBouncer instance, with transaction mode, finite client/server limits, no reserve
overflow, SCRAM authentication and no wildcard routing or privileged auth user.
The caller mounts a protected auth file and controls private network placement.
The renderer targets the frozen local PgBouncer 1.18 fixture and omits
`max_prepared_statements`, introduced in PgBouncer 1.21. The local fixture uses
isolated plaintext transport; production TLS, pooler versions, network controls
and HA require their own qualification. `DomainPool` checks the configured and
connected identity, uses `prepare_threshold=None` to disable client prepared
statements for this transaction-pool profile, and bounds application connections
to the binding.
Transaction-local authority expires on commit or rollback. Pooler server reset
discards session state before reuse.

The API owns only the `application_db` runtime credential and one application
binding. Knowledge/memory credentials are rejected, not retained in unused pools.
The independent deployment package does not depend on the application package.
Its explicit identity seed adapter uses the application migration identity and
can write only the declared identity fixture preconditions.

`render_object_policies` generates per-domain policies for one bucket: object
read/write/delete under exactly that namespace, bucket location discovery, and
list requests constrained by `s3:prefix`. Bucket-root and foreign-domain listing
remain unauthorized. Deployment must attach each policy to its separately
supplied domain identity. The local test adapter applies these generated policies;
it never supplies missing grants or invents a replacement policy.

## Limits and proof

Prepare the combined local Linux/arm64 fixture explicitly from the application
directory with `make prepare-domain-fixture`. Its checked-in Dockerfile and
dependency manifest pin the public builder/runtime images, Go toolchain, exact
MinIO/mc module versions and checksums, and all 27 Debian package versions,
sizes and hashes. Debian packages are verified before offline installation.
Compilation is bounded; builds explicitly select the verified local daemon's
default builder, without ambient remote-builder overrides.

Preparation verifies native binary/package identities and records the exact image
ID in a protected, source-bound local receipt. Equivalent frozen source copies
can verify that same image. Ordinary tests never pull or build it: missing,
stale, substituted or unreceipted images fail with the preparation instruction.
Labels alone do not establish the image identity. This replaces the previous
unreproducible host-local image prerequisite; it does not claim an identical
rebuild of that earlier image or production supply-chain qualification.

The rebuilt fixture passes 24 preparation/identity guard tests and all nine
unchanged domain-storage oracle cases. Its PgBouncer 1.18 and structured S3 denial
criteria remain unchanged. Other architectures, production TLS, HA and restore
qualification remain separate.

The profile compiler includes all domain pool limits plus its declared critical
reserve in the aggregate cluster connection budget. Provisioning checks observed
`max_connections` with migration and server-reserved headroom. `describe_storage`
uses runtime identities and read-only transactions to expose observed
`max_connections`, `shared_buffers` and `statement_timeout`, alongside each pool
limit and cluster binding. Credentials and connection strings are excluded.
Shared WAL, PITR and I/O remain cluster-level constraints: separate databases do
not establish independent physical recovery or independent I/O capacity.

From the Git checkout root, run:

```bash
python3 agents/agent-execution-platform/tools/domain-validation/check.py all
```

The frozen driver snapshots the exact candidate, installs frozen locks and runs
complete foundation and M-19 SQL/pool/S3 assertions plus applicable lint, format,
type, package and frontend checks. Workflow workers must hold and verify both
declared runtime leases before using it. Fixtures own bounded labelled containers,
networks, volumes and protected runtime credential files, and verify teardown.
PgBouncer and PostgreSQL live on an internal-only Docker network. Credential-free
TCP relay containers publish only loopback ports from a separate network; they
do not alter SQL authentication, grants or transaction state.

S3 checks exercise real own-domain operations and cross-domain denials. The
decoder accepts the pinned `mc` structured S3 `AccessDenied` code for the fixture
bucket or its exact `PathInsufficientPermission` translation for the requested
path. Generic nonzero exit status, transport errors, malformed JSON or unrelated
errors do not prove authorization denial. This decoder contract is specific to
the pinned local client/server image.

Local conformance does not qualify production S3 semantics, production pooler
versions, CNPG, Kubernetes, HA, physical restore, complete W-01 or full feature
completion. The workflow records actual test outcomes independently.

## Referenced library behavior

- [PostgreSQL 18 role and database grants](https://www.postgresql.org/docs/18/sql-grant.html)
- [PgBouncer configuration and transaction reset](https://www.pgbouncer.org/config.html)
- [PgBouncer 1.21 prepared-statement setting introduction](https://www.pgbouncer.org/changelog.html)
- [Psycopg pool lifecycle](https://www.psycopg.org/psycopg3/docs/advanced/pool.html)
- [S3 prefix policy conditions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/amazon-s3-policy-keys.html)
