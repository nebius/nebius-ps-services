# AEP deployment foundation

This independent Python package compiles a canonical DeploymentProfile into
finite, distinct database/role/pool bindings and an exact content digest.
Compilation never qualifies or activates runtime dependencies.

Run `uv sync --locked --python 3.12 --group dev` for local development, and
`uv run --locked python -m aep_deployment.foundation --help` for the pure compiler
interface. The packaged schema is an exact copy of the canonical domain schema.

`make smoke-wheel` builds an sdist, builds its wheel and installs it outside the
checkout. It verifies the packaged schema through its actual consumer and checks
the installed ownership normalizer, selection compiler, candidate instance
binder and candidate graph composer. Both artifacts include the canonical domain, packaging, deployment and
deployment-plan schemas.

`aep_deployment.selection.compile_selection` derives baseline/optional/self-hosted
workloads and a closed ordered recipe graph from explicit profile, manifest and
catalog inputs. It validates exact byte identities, inventory, operator/site
bindings and dependencies, returning detached immutable recipes. This structural
component does not authenticate inputs or qualify apply/runtime. Concrete instance
expansion and full compiler composition remain pending. See the
[selection guide](../docs/development/deployment-selection.md).

`aep_deployment.instance_bindings.bind_candidate_instance` recomputes selection
and validates one explicit candidate against its recipe, profile coordinates,
artifact family/version choices, transitive dependency closure and exact values
bytes. Results are detached and immutable. This verifies candidate structure and
identity; whole-plan dependencies, retained builds, authentication, values
generation, rendering and live ownership remain separate.

`aep_deployment.instance_graph.compile_candidate_graph` composes an explicit set
through the same binder and one validated input context. It checks recipe/site
coverage, expanded prerequisites, single-instance multiplicity, phase order,
cycles and release collisions. It returns a deterministic immutable graph with
structural dependencies verified; target/build expansion, release authentication,
retained workers, rendering and apply/runtime qualification remain separate.

`aep_deployment.plan.normalize_owned_resources` is a pure ownership planning
function for resolved inputs. It preserves explicit namespace, operator and site
bindings; requires separate cluster-owner grants; rejects identity collisions and
foreign observed owners; and returns sorted immutable resource identities.
Central project namespaces remain reserved for the project lifecycle controller.
Foundation output may target any of the five explicit static application
namespaces; ordinary releases remain restricted to their own bound namespace.
It does not render charts, verify releases, query clusters or apply changes.
Full compiler integration and live ownership rechecks remain pending.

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
