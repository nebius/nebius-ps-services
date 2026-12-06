# Offline foundation chart

`aep_deployment.foundation_chart.compile_foundation_values` consumes a complete
DeploymentProfile, its explicit deployment ID and one existing foundation plan
instance. It calls the existing profile compiler, including its namespace and
quota validation. There is no second allocator or implicit release naming rule.
The adapter validates the consumed owner, cluster, unit, mode, site and release
coordinates. Other plan-instance fields retain their existing plan/artifact owner.

The result contains immutable canonical JSON bytes, their SHA-256 and
`qualified_for_runtime=False`. Its `values` property returns a detached object.
Feed the digest to the plan owner's `values_digest`; it is not a signature or an
authorization. ReleaseManifest verification and `artifact_bindings` still select
the exact trusted chart artifact. Development SemVer `0.1.0-dev.1` carries no
release-trust claim.

The installed package exposes the nine chart files under
`aep_deployment/data/charts/aep-foundation`. Both wheel and sdist explicitly include
them. The three resource templates emit readable JSON documents, which are valid
YAML, separated by standard document delimiters. They contain exactly:

- Five static Namespaces from the profile.
- Five `v1` ResourceQuotas with fixed name `aep-foundation-quota` and the exact
  compiler-generated `hard` quantities, including explicit zero ceilings.
- Five `networking.k8s.io/v1` NetworkPolicies named
  `aep-foundation-default-deny`, selecting all Pods with both policy types and
  empty ingress/egress arrays.

No Pods, workloads, RBAC, service accounts, Secrets, dynamic project namespaces,
allow rules, PodSecurity labels, hooks or CRDs are included. The empty default
values intentionally fail validation. Keep Helm schema validation enabled. The
closed values schema, template namespace checks and exact release-name/namespace
checks reject missing/extra fields, collisions and reserved project ranges.

Every resource carries fixed `helm.sh/resource-policy: keep`. Declared identity
labels/annotations are not observed ownership or permission to adopt resources.
Helm can orphan retained objects; neither reinstall nor an existing control
namespace bypasses the future installer's ownership checks. There is no deletion,
adoption or force-replacement switch.

The existing ownership normalizer admits only the two exact namespaced GVKs above
across the five validated static namespaces for a foundation install instance.
It keeps that instance's release in control. Cluster-owned Namespace resources
still need explicit grants; duplicate ownership and foreign observed identity
still fail. Other units and kinds keep their existing namespace boundaries.

Run focused tests in the existing locked deployment development environment:

```bash
python -m pytest tests/unit/test_foundation_chart.py tests/unit/test_plan_boundaries.py
```

Set `AEP_HELM_EXECUTABLE` to an explicit absolute, previously verified local Helm
binary to include actual offline rendering and Helm-package archive checks.
Without it, those cases explicitly skip and no Helm proof is claimed. Tests clear
ambient Helm configuration, use private local directories, and parse the actual
rendered JSON documents with bounded document count/bytes before passing them to
the existing ownership normalizer. They do not contact Kubernetes or download
dependencies. Retain the exact Helm version and executable digest with results.

Installed-package/archive validation must use the existing deployment wheel smoke
owner. Set the same explicit `AEP_HELM_EXECUTABLE` before `make smoke-wheel`;
the command fails before building if that executable is unavailable. It compares
all nine chart resources through source, sdist, wheel and installation, calls the
installed values adapter and compares its quotas with the installed profile CLI.
Actual installed-chart and Helm-archive renders must agree and pass the existing
normalizer with explicit Namespace ownership grants. Helm's normalized
`Chart.yaml` metadata is compared semantically; the other eight archive members
retain exact bytes. This module supplies no parallel installer or build framework. Source,
installed-byte and offline-render checks do not establish Kubernetes server-side
validation, actual install/upgrade/retention behavior, quota admission, CNI traffic
denial, PodSecurity or complete C-02 qualification.

See [Helm templates](https://helm.sh/docs/helm/helm_template/) and
[retention semantics](https://helm.sh/docs/howto/charts_tips_and_tricks/#tell-helm-not-to-uninstall-a-resource).
