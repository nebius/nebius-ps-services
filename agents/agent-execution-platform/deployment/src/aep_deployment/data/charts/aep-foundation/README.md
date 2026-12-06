# AEP static foundation chart

This offline chart renders exactly fourteen objects: four Namespaces, five
ResourceQuotas and five default-deny NetworkPolicies. The control Namespace is
owned by protected installer bootstrap; the chart renders the integrations, data,
Temporal and observability Namespaces. Quotas and policies still cover all five
profile namespaces, including control. It contains no workloads, dependencies, hooks, CRDs,
RBAC, Secrets or PodSecurity labels. Values have no defaults: the complete closed
input comes from `aep_deployment.foundation_chart.compile_foundation_values`.
That adapter reuses the existing DeploymentProfile compiler's quotas and returns
canonical bytes, their SHA-256 and `qualified_for_runtime=False`.

Write those bytes to a local values file and use the instance's exact release
name and control namespace:

```bash
helm template example-foundation ./aep-foundation \
  --namespace example-control --values foundation-values.json
```

Replace both illustrative coordinates with the explicit instance values. Empty,
incomplete or extra values fail schema validation. Colliding namespaces, reserved
project namespace prefixes and mismatched release coordinates fail rendering.
Keep schema validation enabled; no dependency download or cluster lookup is needed.
For `helm lint --strict`, compile a separate explicit lint instance using the
observed lint release name and pass its control namespace with `--namespace`.
Lint has no positional release-name argument; no production coordinate check is
disabled for lint.

Labels and annotations declare supplied identity, not observed ownership. Every
object has `helm.sh/resource-policy: keep`. Helm may leave retained resources
orphaned; there is no adoption, deletion or force-replacement option. Before chart
application, protected installer bootstrap must establish the control Namespace
and verify its deployment/target ownership. That bootstrap owner also owns its
coordination Lease and nonsecret receipts; none are chart objects. The release
namespace remains control. The resource normalizer rejects a foundation grant for
that core Namespace even when the grant is unused. Installer bootstrap remains
outside the ordinary rendered-plan normalizer. A same-named Namespace alone does
not establish ownership or authorize adoption.
See [Helm retention semantics](https://helm.sh/docs/howto/charts_tips_and_tricks/#tell-helm-not-to-uninstall-a-resource).

The development chart version is not release trust. The signed ReleaseManifest
and plan artifact bindings select the actual chart artifact and digest. Offline
rendering does not validate server APIs, exercise quota admission or prove CNI
traffic isolation. Actual install, upgrade, retention, PodSecurity and complete
C-02 qualification remain separate work.
