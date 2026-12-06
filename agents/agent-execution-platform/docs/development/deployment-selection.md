# Deployment selection

`aep_deployment.selection.compile_selection` resolves enabled workloads and a
closed recipe graph from a DeploymentProfile and explicit release/catalog bytes.
It is an internal, pure compiler component in the independent deployment package.
It makes no network requests, runs no subprocess and changes no infrastructure.

The inputs are `profile`, `raw_manifest`, `packaging_catalog_bytes` and
`deployment_catalog_bytes`. The existing foundation compiler validates the whole
profile. Packaged canonical schemas validate the manifest and both catalogs.
The profile's manifest reference must match the exact manifest bytes; the
manifest's catalog and configuration-schema digests must match the supplied
catalogs and packaged domain schema. Formatting changes to those bytes therefore
require updated digests. The canonical profile digest is separate from its
declared private configuration reference.

Selection includes every baseline workload and only explicit optional selections.
Self-hosted observability includes its entire backend bundle. Missing release
inventory, unknown/excluded selections, incomplete UI/decoder or gateway/connector
pairs, invalid namespace/operator/watch bindings, CNPG/Barman namespace mismatch,
duplicate sites and colliding release coordinates fail with bounded error codes.
The omitted observability mode uses the schema's external default.

Catalog checks reject duplicate identities, missing workload coverage, invalid
chart/runtime owners, dangling dependencies, cycles and backward phase edges.
Unconditional recipes and recipes containing enabled workloads are selected.
Mandatory prerequisites must be active; optional edges are included only when
their target is selected. Selection never silently enables another workload to
satisfy a missing prerequisite.

The result contains sorted workload IDs, detached immutable recipes in
phase-respecting topological order and exact input digests. Recipe dependencies
are closed; their workload lists include only enabled members. Both catalog
schemas ship in the sdist and wheel alongside the domain schema. JSON inputs
reject duplicate keys, non-finite numbers and unsupported shapes. Limits are
16 MiB for manifest bytes, 1 MiB per catalog, 100,000 JSON nodes and 64 nesting
levels; profile string content is additionally bounded to 16 MiB.

`authenticated`, `qualified_for_apply` and `qualified_for_runtime` remain false.
Identity equality does not establish release signatures, configuration approval
or artifact qualification. Tests use unsigned synthetic manifests. The eventual
compiler must compose the canonical authenticated release verifier before a
complete plan or apply path. Concrete worker/target/site expansion, exact artifact
version expansion, generated values, Helm rendering, locking and live ownership
rechecks remain separate stages. One site recipe can describe several future
instances; it is not a Helmfile or CompiledPlan.

## Explicit candidate instance binding

`aep_deployment.instance_bindings.bind_candidate_instance` takes the same four
selection inputs plus a canonical deployment-plan `Instance` and `values_bytes`.
It recomputes selection and accepts only an active recipe with the candidate
release/configuration digests. Required artifact families must match exactly;
each binding selects an explicit manifest artifact ID. Multiple family versions
are allowed without choosing the first entry. Selected dependency closure must
exist, be acyclic and include the catalog-required dependency families. Duplicate
artifact IDs are rejected across the manifest.

The binder checks static profile coordinates, exact operator bindings and each
explicit site target. Deployment-owned instances keep the deployment owner;
external reference owners remain explicit and unverified. Local project execution
namespaces are reserved. Only workers carry a build ID, required postconditions
must remain present, and reuse requires a platform operator and ownership evidence
reference. That reference is not itself verified live ownership.

Helm release/job instances require namespace/release names within the schema and
DNS syntax limits plus nonempty immutable values bytes of at most 8 MiB. Their
digest must match exactly. Hashing does not validate generated values semantics.
Other instance kinds reject values bytes, values digests and release names.

The result contains the selection, detached immutable instance and sorted artifact
closure IDs. `instance_dependencies_verified`, `authenticated`,
`qualified_for_apply` and `qualified_for_runtime` remain false. This stage rejects
self-dependencies but cannot prove whole-plan graph closure, multiplicity,
release-coordinate collisions, retained worker compatibility or rendered resource
ownership. Those checks belong to complete compiler composition. The instance
schema is packaged with the other three schemas and checked for canonical parity.

## Candidate graph composition

`aep_deployment.instance_graph.compile_candidate_graph` takes the four selection
inputs, an explicit `instances` list and an exact `values_by_instance` mapping.
Every instance ID must appear in the mapping, with bytes for Helm recipes and
null for other kinds. The set is limited to 500 instances and 64 MiB of total
values while retaining the 8 MiB per-instance bound. One detached validated
context is shared by the existing binder; callers cannot submit a verified record.

The set must contain exactly the selected recipes, one instance for each single
recipe, and exactly one instance per configured site. Every dependent instance
must name every instance of each prerequisite recipe, including selected optional
edges and multiple explicit candidate worker builds. Extra edges must resolve,
respect recipe phases and remain acyclic. Helm coordinates must be unique across
the candidate set. Bindings are returned in deterministic phase-respecting
topological order, with no mutable caller-owned data retained.

`instance_dependencies_verified` is true on the graph result only; each individual
binding still makes no whole-graph claim. `target_expansion_verified`,
`authenticated`, `qualified_for_apply` and `qualified_for_runtime` remain false.
This stage checks the supplied candidate set, not complete diagnostic targets,
worker roles, retained-worker/predecessor compatibility, generated values,
rendered ownership or live observations. A historical manifest substitution is
rejected by the candidate binder. It is not a CompiledPlan or an upgrade path.

Run the focused checks from the project root:

```bash
uv run --project deployment --locked pytest deployment/tests/unit/test_selection.py
uv run --project deployment --locked pytest deployment/tests/unit/test_instance_bindings.py
uv run --project deployment --locked pytest deployment/tests/unit/test_instance_graph.py
uv run --project deployment --locked python deployment/scripts/smoke-wheel.py
```

The installed smoke builds an sdist and its wheel, installs outside the checkout
and invokes the real selection, instance-binding and candidate graph consumers
with public unsigned structural fixtures.
