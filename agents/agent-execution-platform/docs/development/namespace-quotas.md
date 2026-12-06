# Static namespace quota compilation

`aep_deployment.foundation.compile_profile` requires explicit allocations in
`DeploymentProfile.spec.namespace_quotas`. The same profile binds exactly five
static namespaces: `control`, `integrations`, `data`, `temporal`, and
`observability`. Dynamic project namespaces remain owned by project lifecycle.

Each allocation supplies all ten integer quantities:

| Input                      | Kubernetes `spec.hard` key   | Encoding                       |
| -------------------------- | ---------------------------- | ------------------------------ |
| `requests.cpu_millicores`  | `requests.cpu`               | Decimal millicores, suffix `m` |
| `limits.cpu_millicores`    | `limits.cpu`                 | Decimal millicores, suffix `m` |
| `requests.memory_bytes`    | `requests.memory`            | Decimal bytes                  |
| `limits.memory_bytes`      | `limits.memory`              | Decimal bytes                  |
| `requests.ephemeral_bytes` | `requests.ephemeral-storage` | Decimal bytes                  |
| `limits.ephemeral_bytes`   | `limits.ephemeral-storage`   | Decimal bytes                  |
| `nonterminal_pods`         | `pods`                       | Decimal count                  |
| `job_objects`              | `count/jobs.batch`           | Decimal count                  |
| `persistent_volume_claims` | `persistentvolumeclaims`     | Decimal count                  |
| `requested_storage_bytes`  | `requests.storage`           | Decimal bytes                  |

Values must be exact integers from zero through 9007199254740991, with each
request ceiling no higher than its corresponding limit ceiling. Zero explicitly
denies that resource. Missing values, booleans, fractions, extra roles, unknown
dimensions and arbitrary scope filters are rejected. There are no inferred
allocations or compatibility defaults. Production allocations must be supplied
by the deployment owner; the current contract fixtures contain synthetic values
that provide no evidence of available capacity.

The compiler returns five detached `v1` ResourceQuota objects in the logical
order above, under `namespace_resource_quotas`. Each has the fixed name
`aep-foundation-quota` in its exact bound namespace, and only `apiVersion`,
`kind`, `metadata`, and `spec.hard`. It emits no status, UID, ownership proof or
scope selector. Static namespace names, uniqueness and exclusion of the reserved
project namespace range are validated by foundation; selection retains its
operator and site checks. No physical namespace can be supplied as a quota key.

The existing profile command exposes the rendered objects:

```sh
python -m aep_deployment.foundation /path/to/deployment-profile.json
```

The canonical profile bytes and digest include every allocation. The result
remains `qualified_for_runtime=false`; compilation does not contact Kubernetes,
reserve capacity, establish scheduling or rollout headroom, apply quotas, or
grant tenant/project resources. This component adds no chart or apply engine.
Per-container resources, LimitRange/admission, platform enforcement and dynamic
project quotas remain separate owners and qualification obligations.

Kubernetes `pods` counts nonterminal Pods; `count/jobs.batch` includes retained
completed Job objects. Quota changes do not evict existing resources. The
unfiltered quotas constrain the namespace's matching resources, including
resources created by other workload controllers. These meanings come from the
[ResourceQuota API](https://kubernetes.io/docs/reference/kubernetes-api/policy-resources/resource-quota-v1/)
and [quota documentation](https://kubernetes.io/docs/concepts/policy/resource-quotas/).
The selected Kubernetes release and actual admission behavior still need
independent qualification.

Focused compiler/selection checks cover exact output, units, ordering, detached
inputs/results, integer boundaries, complete allocations and namespace safety.
`deployment/scripts/smoke-wheel.py` exercises the profile command from a freshly
installed wheel, including rejection of a missing allocation block. These checks
are local and installed compiler evidence; no cluster claim follows from them.
