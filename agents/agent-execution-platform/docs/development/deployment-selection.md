# Deployment workload selection

`aep_deployment.selection.select_workloads` is the deterministic selection step
between validated configuration and later instance expansion. It accepts a
`DeploymentProfile`, the packaging and deployment catalogs, and the explicit
`selected_workload_ids` declaration from a release. It returns a frozen
`WorkloadSelection` containing sorted workload IDs, sorted lifecycle unit IDs,
four canonical-input SHA-256 digests and `qualified_for_runtime: false`.

```python
selection = select_workloads(
    profile=profile,
    packaging_catalog=packaging,
    deployment_catalog=deployment,
    selected_workload_ids=release["selected_workload_ids"],
)
```

The function composes `foundation.compile_profile` for strict profile and domain
safety validation. It validates both complete catalogs against packaged copies
of their canonical JSON Schemas, then checks identifier uniqueness, workload
coverage, exclusions and selected unit dependency closure. The two catalog
schemas have no external references. Byte-parity tests keep their deployment
copies aligned with the contract owner.

## Selection rules

- Every catalog baseline workload is enabled. A release's larger available
  inventory does not enable optional workloads. Every enabled workload must
  exist in that declaration; unknown, duplicate and excluded IDs reject.
- `external` enables no telemetry backend bundle. `self_hosted` enables the
  complete catalog backend bundle. Missing `ObservabilityProfile.mode` uses
  the explicitly documented `external` default.
- Authored Temporal UI and codec decoder selections require each other.
  Kubernetes site bindings require the authored site gateway and connector
  pair, and that pair requires declared sites.
- Exact `IntegrationProfile.mcp_server_id` values `grafana` and `victoriametrics`
  independently derive their corresponding diagnostic workload. Each requires
  a declared telemetry `ServiceBinding` and typed `telemetry_query_policy`.
  Omission from the optional-ID list does not suppress a configured target;
  an optional diagnostic ID without its target rejects. Product telemetry,
  Grafana provisioning and endpoint names never imply diagnostic targets.
- Explicit managed Grafana provisioning requires `observability-resources`,
  a declared telemetry provisioning identity and its typed owned asset/query
  inventory. The schema's `export_only` default does not create a managed job.
- CNPG, Barman and certificate bindings form the exact operator set; self-hosted
  telemetry also requires the Kafka operator. Barman resides in the declared
  CNPG operator namespace. Watch references resolve static namespace roles;
  CNPG and Barman watch `data` and `temporal`, plus `observability` in self-hosted
  mode. Additional valid static roles are permitted. Watch scope does not select
  an operator's residence or install/reuse mode.
- The five static namespaces are valid, distinct Kubernetes namespace names.
  Static namespaces, operators and same-cluster sites cannot occupy the
  project execution namespace prefix or its descendants. A remote site's
  explicit namespace belongs to its independent cluster binding. Site IDs and
  concrete site release coordinates cannot collide.

Unit selection includes units with an enabled workload and the catalog's
workload-free credential units. Required unit dependencies must already be
selected; optional dependencies participate only when enabled. Dependency
cycles reject. Several lifecycle units can consume the same workload, and a
mixed unit such as Temporal remains selected while its optional UI is disabled.
Selection does not silently enable a missing dependency.

## Evidence and effects boundary

The result's scope is `local-workload-selection`. All returned collections are
detached immutable tuples; changing caller input does not change an existing
result. Hashes identify canonical JSON input values, including the original
array order. They are not hashes of authenticated raw manifest/catalog bytes.
A caller's verification flag is not accepted, and this API does not authenticate
release declarations, signatures, payloads, target permissions or credentials.
The release-verification owners remain responsible for those boundaries.

The only reads are installed schema resources. Selection never discovers target
objects, opens credential files, connects to services, renders charts, invokes
Helm or Kubernetes, writes configuration or activates workloads. Operator
install/reuse modes remain explicit configuration; existing objects cannot make
that choice. Unit IDs such as `verification` and `activation` describe future
plan recipes and grant no execution authority.

This is not a complete compiled plan. Worker builds, each diagnostic target and
each site still need instance expansion, exact artifact/namespace bindings,
rendered-resource ownership, qualification and activation checks. The existing
`plan.normalize_owned_resources` consumes those already resolved instances;
selection does not substitute for it or claim runtime readiness.

## Focused checks

From `deployment/`, use the locked environment:

```bash
PYTHONPATH=src uv run --locked --no-sync pytest -q \
  tests/unit/test_workload_selection.py tests/unit/test_foundation.py \
  tests/unit/test_plan_boundaries.py tests/unit/test_resource_ownership_oracle.py
```

The installed-wheel smoke checks both packaged catalog resources and their
schema consumers outside the source checkout. The canonical rules are in
[installation and upgrades](../contracts/behavior/installation-and-upgrades.md)
and [observability](../contracts/behavior/observability.md).
