# AEP deployment foundation

This independent Python package compiles a canonical DeploymentProfile into
finite, distinct database/role/pool bindings and an exact content digest.
Compilation never qualifies or activates runtime dependencies.

Run `uv sync --locked --python 3.12 --group dev` for local development, and
`uv run --locked python -m aep_deployment.foundation --help` for the pure compiler
interface. The packaged schema is an exact copy of the canonical domain schema.

For local, unqualified C-21 template compilation, supply all three options:

```bash
uv run --locked python -m aep_deployment.foundation profile.json \
  --release-manifest release-manifest.json \
  --resource-profile-id runtime-profile-id \
  --runtime-content-output runtime-content.json
```

The compiler binds exact inputs, renders one fixed PodTemplateSpec and atomically
publishes canonical JSON. It does not verify release signatures, assign a service
account, qualify an image or create a Pod. See the
[runtime-content guide](../docs/development/runtime-content-templates.md) for
accepted inputs and the remaining controller and platform obligations.

With `AEP_HELM_EXECUTABLE` set to an explicit verified local Helm binary,
`make smoke-wheel` builds an sdist, builds its wheel and installs it outside the
checkout. It verifies the packaged schema through its actual consumer and checks
the installed ownership normalizer and actual runtime-content CLI success/refusal
paths. It also compares every declared resource from source through sdist, wheel
and installation, then compiles foundation values and renders the installed chart
and its Helm archive into the existing ownership normalizer. Helm may normalize
`Chart.yaml` in its own archive; its metadata and resulting render are compared
semantically. Both Python artifacts retain exact resource bytes.

`aep_deployment.plan.normalize_owned_resources` is a pure ownership planning
function for resolved inputs. It preserves explicit namespace, operator and site
bindings; requires separate cluster-owner grants; rejects identity collisions and
foreign observed owners; and returns sorted immutable resource identities.
Central project namespaces remain reserved for the project lifecycle controller.
It does not render charts, verify releases, query clusters or apply changes.
Full compiler integration and live ownership rechecks remain pending.

`aep_deployment.foundation_chart.compile_foundation_values` binds one explicit
foundation install instance to validated profile namespaces and the compiler's
exact quotas. It returns detached canonical values and their digest, explicitly
unqualified for runtime. The packaged `data/charts/aep-foundation` chart renders
fifteen retained static objects: five Namespaces, five ResourceQuotas and five
default-deny NetworkPolicies. Its empty default values require complete explicit
input; it supplies no workloads, RBAC, hooks, adoption or PodSecurity policy.
The ownership normalizer's cross-namespace exception is limited to those two
namespaced GVKs for that foundation instance. Actual cluster behavior remains
unqualified. See the [foundation chart guide](../docs/development/foundation-chart.md).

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
It accepts identity preconditions and `credential_location` metadata only. It
does not read a credential seed file, accept a `client_secret` value, or encrypt
issuer material into the database. The application resolves the exact declared
Kubernetes Secret at the protected credential boundary. `private_key_jwt` remains
unsupported by this local client-secret profile. The adapter cannot create
authenticated sessions or pending project results. The independent parent-owned
fixture controls labelled bounded
PostgreSQL resources and their cleanup. No live profile activation, production
infrastructure, CNPG or HA behavior is claimed by this package.
