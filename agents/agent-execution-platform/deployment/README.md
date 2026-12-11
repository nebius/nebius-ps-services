# AEP deployment foundation

This independent Python package compiles a canonical DeploymentProfile into
finite, distinct database/role/pool bindings and an exact content digest.
Compilation never qualifies or activates runtime dependencies.

Run `uv sync --locked --python 3.12 --group dev` for local development, and
`uv run --locked python -m aep_deployment.foundation --help` for the pure compiler
interface. The packaged schema is an exact copy of the canonical domain schema.
The package includes a `py.typed` marker for its inline type information; the
artifact smoke check verifies this marker through installation as well.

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

`aep_deployment.instance_graph.compile_candidate_graph` binds the selected
catalog, release/step graph, exact source and artifact coordinates, values bytes,
and candidate/retained worker manifests. First-party values must pass the closed
product schema and reconstruct exactly from those inputs; a matching digest alone
is insufficient. Upstream chart schema qualification remains separate.

`aep_deployment.product_chart.compile_product_values` produces canonical values
for the packaged `data/charts/aep` chart. It takes explicit runtime handoffs and
resource-profile references; it does not infer commands, probes or credentials.
The fixed `pending_worker_runtime` handoff preserves the implemented pending
Case-worker process. Central Deployments, connector-only Deployments and finite
lifecycle Jobs use separate closed profiles of the same chart. Unsupported
operator custom-resource assembly refuses explicitly. All qualification flags
remain false. See the [product chart guide](../docs/development/foundation-chart.md).

`normalize_installation_resources` binds each rendered resource to an explicit
release or retained owner, selected lifecycle step, namespace and exact GVK.
Resource identity excludes API version; placement authorization includes it.
These pure checks do not prove that a renderer produced the supplied objects,
authenticate manifests or replace live ownership checks.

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
