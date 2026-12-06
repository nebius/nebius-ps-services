# Product installation evidence — 2026-12-05

This research supports the selected [installation contract](../behavior/product-installation.md).
It records official documentation reviewed on 2026-12-05 and bounded read-only
inspection of the existing product and CLI. It is not installation, migration,
backup or recovery qualification. No private deployment paths, repository origins
or customer values are reproduced.

| Question | Evidence | Design consequence |
| --- | --- | --- |
| Can configuration drive standard delivery independently of a wizard? | [Flux concepts](https://fluxcd.io/flux/concepts/) describe declarative desired-state reconciliation. | cxcli supplies configuration; Helm/Flux remain standard delivery owners. |
| Does Flux readiness prove application activation? | [HelmRelease](https://fluxcd.io/flux/components/helm/helmreleases/) documents readiness dependencies, reconciliation and remediation. | Product migration/verification/activation still need their own postconditions; avoid competing native Helm writes and dependency cycles. |
| How are release artifacts bound? | [OCIRepository](https://fluxcd.io/flux/components/source/ocirepositories/) supports explicit references and verification. | Pin exact source/release inputs and verify the full product closure; a wizard must not introduce mutable deployment authority. |
| Does one product chart require a new agent operator? | [Kubernetes operators](https://kubernetes.io/docs/concepts/extend-kubernetes/operator/) describe domain-specific controllers. | Reuse the existing task controller; packaging alone does not justify Agent/Fleet CRDs. |
| Are CRDs ordinary chart lifecycle resources? | [Helm CRD guidance](https://helm.sh/docs/chart_best_practices/custom_resource_definitions/) explains the special installation and upgrade/deletion boundary. | Keep upstream operator/CRD lifecycles explicit and independently qualified. |
| Does leadership establish exclusion of old writers? | [client-go leader election](https://pkg.go.dev/k8s.io/client-go/tools/leaderelection) explicitly does not guarantee fencing. | Owner handoff and recovery require actual quiescence/exclusion, not a Lease or suspension alone. |
| Is protected Git immutable recovery storage? | [GitLab protected branches](https://docs.gitlab.com/user/project/repository/branches/protected/) documents configurable push/merge/protection permissions. | Retain protected inventory plus independent recovery custody; do not equate branch protection with undeletability. |
| Can provider object storage be assumed to provide WORM/replication? | [Nebius S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility) lists unsupported Object Lock/legal hold and cross-region/bucket replication features. | Qualify an actual independent retention strategy; do not invent those guarantees. |
| Does restoring configuration restore data? | [Nebius PostgreSQL backups](https://docs.nebius.com/postgresql/backups) treats restore as recovery into a cluster with backup/WAL prerequisites. | Git configuration and installation inventory are distinct from database recovery and admission authority. This is not a selection of managed PostgreSQL over the existing CNPG design. |

## Local feasibility and limits

The application already shares frontend/backend infrastructure while preserving
ASA/AEP API ownership. The packaging catalog lists component chart families;
existing foundation/worker chart implementations and their tests do not prove a
combined chart. The deterministic installation phases, migration identities,
retained-worker policy and local-journal recovery gates are reusable contracts.
The once-only original installation producer remains required implementation.

Read-only CLI inspection found reusable chart catalog/wizard, configuration,
rendering and Flux workflows. No AEP/ASA adapter is currently supplied. Some
source-chart rendering paths produce plain manifests, so the later adapter must
prove preservation of the product's release semantics. No CLI behavior was changed
or live-tested. Existing cluster/Flux bootstrap remains external to the product.

The one-chart composition, protected inventory producer, finite lifecycle delivery
and post-program adapter timing are product decisions, not claims that vendor
documentation supplies or proves these application features. Exact versions,
native delivery, recovery and production operation remain qualification work.
