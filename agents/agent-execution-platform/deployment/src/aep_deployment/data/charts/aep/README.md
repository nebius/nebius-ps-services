# AEP product chart

This is the single first-party chart, `chart:aep`. Its closed profiles are
`central`, `connector`, and `lifecycle`. Empty defaults fail validation.
Use `aep_deployment.product_chart.compile_product_values` with the selected
installation plan, exact release/source records, original manifest/catalog bytes,
and explicit runtime contracts for every selected workload.

The central profile renders first-party Deployments, static quotas, and default-deny
network policies across five declared trust zones. Connector releases render only
their bound site workload. Lifecycle releases render finite Jobs with an operation
and attempt identity. Upstream charts remain independent. Namespace creation,
bootstrap credentials, coordination records, and recovery inventory have separate
retained custody; this chart never creates a Namespace.

Every process command, probe, UID/GID, writable mount, service-account reference,
port, deadline, and resource profile must come from the image/runtime owner.
Images are digest-pinned. Secrets remain external Secret references; do not put
secret values in environment literals, values files, or Helm history. Service accounts
must already exist with the independently approved permissions. The chart creates no
RBAC, service accounts, ingress, or automatic network allowances. Existing workloads
need their declared network contracts before runtime assembly is complete.

Local rendering from previously compiled nonsecret values:

```bash
helm lint ./aep --strict --values compiled-values.json
helm template product ./aep --namespace control --values compiled-values.json
```

Use the exact release name/namespace carried by the values. The release delivery
owner is either native Helm or Flux, bound to that exact identity. These commands
only inspect/render the chart; the product installation boundary remains unavailable
until the full original-intent, owner exclusion, lifecycle and postcondition workflow
is implemented and qualified.

Values compilation and render success confer no authentication, runtime readiness,
capacity, upgrade, rollback, uninstall preservation, or restore qualification.
The supplied runtime contracts do not implement missing image entrypoints.
Self-hosted operator custom resources and optional observability resources still
require their owning typed runtime assembly; the compiler rejects them explicitly
instead of accepting generic manifests.
