# AEP foundation chart

This chart declares exactly five application namespaces and one ResourceQuota in
each. It creates no process, Secret, RBAC, operator namespace or installer
coordination resource. The installer and project lifecycle controller retain
their separate namespaces and authority.

Chart version `0.1.0` is independent of the informational `appVersion: unreleased`;
there is no image selection. The chart has no dependencies or lifecycle hooks.
Adding a dependency requires a reviewed lock and exact package-byte verification.

## Required private values

All values are explicit. Empty defaults intentionally fail validation. The closed
schema rejects unknown fields, arbitrary objects and secret-value inputs.

| Values | Meaning |
| --- | --- |
| `deployment_id`, `owner_id`, `instance_id`, `cluster_binding` | Declared installation and resource identities. |
| `release_manifest_digest`, `configuration_digest` | Exact candidate SHA-256 references. |
| `release_name` | Must equal the Helm release name used for rendering. |
| `namespace_bindings` | Distinct `control`, `data`, `integrations`, `observability` and `temporal` namespaces. |
| `bootstrap_namespace`, `operator_namespaces` | Protected names that this chart must never create or target. |
| `project_namespace_prefix` | Reserved project-controller namespace range, also excluded. |
| `quotas` | Explicit ceilings for every one of the five namespace roles. |

Each quota requires `requests_cpu_millis`, `limits_cpu_millis`,
`requests_memory_mib`, `limits_memory_mib`, `storage_gib`, `pods` and
`persistent_volume_claims`. These are integers from zero through 2,147,483,647.
CPU uses millicores, memory uses MiB and storage uses GiB. Request ceilings cannot
exceed their limit ceilings. Zero denies consumption; it never selects a default.
Test fixture quantities are synthetic, not production capacity recommendations.

Rendering must use the declared release name and control namespace:

```sh
helm template <release-name> deploy/charts/aep-foundation \
  --namespace <control-namespace> --values <protected-derived-values.json>
```

Do not bypass schema validation. The compiler must bind the values bytes, verify
release/configuration authority, inventory the ten rendered objects and obtain
separate grants for the cluster-scoped Namespace identities before apply. The
`aep/` annotations describe declared identity; they do not establish current UID,
ownership or adoption permission. The installer must reject foreign ownership
and release collisions before apply.

## Verification and retention

From the application root, install the locked dependencies with `make sync` and
provide [Helm 4.3.2](https://github.com/helm/helm/releases/tag/v4.3.2). Use
`AEP_HELM_EXECUTABLE` when the exact renderer is outside PATH. Then run:

```sh
make check-charts
```

The native tests isolate Helm directories and kubeconfig, check the renderer
version and unchanged binary, exercise strict lint, deterministic rendering,
schema and semantic rejection, packaging, chart-structure inspection and the
actual deployment ownership normalizer. They contact no Kubernetes API. The
normalizer runs in its separately prepared deployment environment; no source-path
import joins the application and deployment distributions. The regular `check`
and `check-offline` gates include these tests. CI fetches the exact Linux amd64
archive and checks its release-published SHA-256 before executing it.

Both resource kinds carry keep annotations as defense in depth. The installer
uninstall policy must preserve namespaces, quotas and dependent data; annotations
alone are not a retention guarantee. Live installation, collision observation,
uninstall preservation, network policy, measured capacity and runtime readiness
remain unqualified by these offline checks.

See [Kubernetes quota semantics](https://kubernetes.io/docs/concepts/policy/resource-quotas/)
and [Helm chart schemas](https://helm.sh/docs/topics/charts/).
