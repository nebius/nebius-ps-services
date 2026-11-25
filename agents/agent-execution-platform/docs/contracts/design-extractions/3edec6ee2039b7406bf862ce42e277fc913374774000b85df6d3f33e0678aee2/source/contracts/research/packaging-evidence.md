# Packaging evidence and qualification limits

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Reviewed October 19, 2026. The accepted design and existing local contracts establish product intent; official sources below establish documented upstream behavior. Scoped public Slack and Confluence searches for this product's packaging/installation returned no matching project decision; unrelated organization results were not used. Local contracts remain the project authority. No registry, image build, Kubernetes deployment or runtime authorization was exercised. Version-sensitive claims must be rechecked against the exact selected releases, not a moving documentation page.

| Subject | Evidence and implication | Remaining qualification |
| --- | --- | --- |
| Helm OCI | [Official registry documentation](https://helm.sh/docs/topics/registries/) specifies a parent push prefix, appended chart name/version and hostname-only login. An OCI manifest digest differs from its chart-content layer digest. | Exact Helm/registry client behavior, digest installation and media preservation. The current page carries a Helm 4 applicability warning; no automatic latest-version selection. |
| Helm dependencies | [Dependency build](https://helm.sh/docs/helm/helm_dependency_build/) reconstructs from the lock, but falls back to update if it is absent. | Release tool must reject absent required locks and verify dependency bytes independently. |
| Nebius authentication and paths | [Authentication](https://docs.nebius.com/container-registry/authentication) documents token piping to standard Docker/Helm login. [Management](https://docs.nebius.com/container-registry/registries/manage) describes project ownership and the registry namespace without the `registry-` prefix. | Real public namespace is supplied privately; publish credentials and permission scope need qualification. No OIDC federation flow is inferred. |
| Nebius public distribution | The inspected [registry API](https://github.com/nebius/api/blob/main/nebius/registry/v1/registry.proto) and [provider reference](https://docs.nebius.com/terraform-provider/reference/resources/registry_v1_registry) do not establish an anonymous-download switch for the selected registry. | This is an evidence gap, not proof of impossibility. Clean anonymous image/chart/evidence downloads, denied anonymous publishing, immutability and retention must pass before selecting the destination. |
| Signatures | [Cosign container signing](https://docs.sigstore.dev/cosign/signing/signing_with_containers/) supports detached bundle output; [blob signing](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/) and [verification](https://docs.sigstore.dev/cosign/verifying/verify/) support protected-key workflows. | Pin exact client/bundle format, independently provision trusted public key fingerprints, verify bytes/subjects and qualify mirror relocation. OCI referrer support is not assumed. |
| Temporal authorization | [JWT claim mapper](https://github.com/temporalio/temporal/blob/main/common/authorization/default_jwt_claim_mapper.go), [default authorizer](https://github.com/temporalio/temporal/blob/main/common/authorization/default_authorizer.go) and [RPC metadata](https://github.com/temporalio/temporal/blob/main/common/api/metadata.go) show the built-in coarse permission model. [Server options](https://docs.temporal.io/references/server-options) expose mapper/authorizer registration. | Inference for this product: minimal custom Go assembly is required for exact mTLS relay/worker/release/recovery permissions. Test the selected source/chart/API surface and internal operations; no built server is claimed. |
| CNPG | [Vendor PostgreSQL images](https://github.com/cloudnative-pg/postgres-containers) include pgvector; [official charts](https://cloudnative-pg.io/charts/) and [Barman installation](https://cloudnative-pg.io/plugin-barman-cloud/docs/installation/) support upstream reuse. | The opinionated cluster chart must expose every required durability, backup and pooling field. A proven gap permits narrowly owned typed resources, not a PostgreSQL image fork. |
| Redis | [redis-ha maintainer source](https://github.com/DandyDeveloper/charts/blob/master/charts/redis-ha/README.md.gotmpl) is a community chart candidate. | Persisted Sentinel identity/TLS/restart/HA behavior and licensing of exact images need qualification. Do not describe the chart as Redis vendor official. |
| OTel and vendor MCP | [Collector chart](https://opentelemetry.io/docs/platforms/kubernetes/helm/collector/), [GitHub MCP source](https://github.com/github/github-mcp-server), [Grafana MCP Helm](https://grafana.com/docs/grafana/latest/developer-resources/mcp/set-up/deploy-with-helm/) and [VictoriaMetrics MCP chart](https://docs.victoriametrics.com/helm/victoria-metrics-mcp/) support upstream reuse. | Pin local tool schemas/auth, native binaries and chart fields. GitHub stdio remains inside a trusted adapter image. Hosted MCP cannot be pinned as a local binary. |
| Optional observability | The existing [observability evidence](observability-evidence.md) covers external-default collection and optional HA VM/Loki/Tempo/Kafka/Grafana. | Preserve operator/chart maintainer provenance, storage ownership and no backend creation in external mode. No new observability stack selection. |

Selected alternatives: use values and separate releases before chart forks; reuse upstream images before custom builds; use a minimal Temporal assembly before a server-engine fork; use detached public evidence before requiring unproven registry referrers; use independent registry prefixes before provider-specific application configuration. Private authenticated pulls, per-role runner images, a whole-stack umbrella chart and a second deployment-control service do not satisfy the accepted baseline.

## Nebius registry boundary update — October 30, 2026

The project owner selects Nebius Container Registry with authenticated pushes and
anonymous pulls. This supersedes the earlier candidate-selection wording above;
it is accepted project intent, not a live access result. Use `charts/` and `images/`
under a supplied approved public prefix. Confidential ownership IDs and derived
registry-ID paths remain private; the public prefix itself must be safe to disclose.

Fresh reads through Nebius's documentation service confirm the
[token-to-Helm/Docker login](https://docs.nebius.com/container-registry/authentication)
and [ordinary ID-derived path](https://docs.nebius.com/container-registry/registries/manage).
[Helm's OCI documentation](https://helm.sh/docs/topics/registries/) confirms that
push takes the parent prefix and appends the chart name/version. Nebius documentation
search and a bounded Tavily fallback restricted to official Nebius pages did not
establish anonymous-access configuration; no invented switch or IAM command is
specified. The supplied private target and actual public-prefix mapping were not
queried, sent to external research tools or copied into reusable documentation.

The design separates source ownership, public OCI distribution, private publisher
configuration and protected credentials. Keeping distribution folded into public
source would hide this access/custody distinction; requiring private pulls would
violate the selected consumption contract. Existing provider-neutral artifact
schemas and mirror rules remain useful portability boundaries, with no application
or AI stack reselection. Publishing and verification remain deterministic release
tooling, with no new model call or agent authority. Later implementation must pass
P-32/P-35/P-37 on the selected target; other release gates remain unchanged.

## Whole-system lifecycle review

The [installation contract](../behavior/installation-and-upgrades.md) applies the following official-source findings. Its typed graph, exact instance binding and upgrade edge design are product decisions, not capabilities provided automatically by Helm.

| Subject | Verified upstream behavior | Product consequence and remaining proof |
| --- | --- | --- |
| Helm client/toolchain | [Helm 4 overview](https://helm.sh/docs/overview/) describes renamed failure/force flags, plugin changes and apply behavior; [install reference](https://helm.sh/docs/helm/helm_install/) defines wait strategies. | Qualify one exact Helm/Helmfile/plugin combination and its options. Do not assume cross-major command compatibility or select a version from the documentation banner. |
| Helmfile dependency selection | [Release DAG documentation](https://helmfile.readthedocs.io/en/latest/releases/) distinguishes ordinary, direct and transitive dependency inclusion; [CLI](https://helmfile.readthedocs.io/en/latest/cli/) exposes dependency-resolution controls. | Compile the exact permitted apply set. Verify reused prerequisites separately; neither omitted dependencies nor transitive shared-operator mutation is acceptable. |
| Hook/resource lifecycle | [Helm hooks](https://helm.sh/docs/topics/charts_hooks/) documents separate hook resource handling; [CRD guidance](https://helm.sh/docs/chart_best_practices/custom_resource_definitions/) describes upgrade/delete limitations. | Explicit operation receipts and operator-owned CRD procedures are required. Rendered hook inventories must prove there is no competing migrator. |
| Temporal chart schema ownership | [Current official values](https://github.com/temporalio/helm-charts/blob/main/charts/temporal/values.yaml) exposes schema hooks and datastore database/schema-management controls. [Server upgrades](https://docs.temporal.io/self-hosted-guide/upgrade-server) separates schemas and server version steps. | Map exact selected chart keys and disable competing schema creation/update. Qualify persistence and visibility schema Jobs before server changes; no guessed historical values path. |
| Barman prerequisites | [Official installation](https://cloudnative-pg.io/plugin-barman-cloud/docs/installation/) requires the operator installation namespace, compatible CNPG and cert-manager availability. | Separate namespace residency from watch scope and wait for certificate/API/plugin readiness before database CRs. Exact version compatibility remains a release gate. |
| Python lock semantics | [uv synchronization](https://docs.astral.sh/uv/concepts/projects/sync/) documents automatic lock/sync and locked checks. | Resolve dependencies in release builds, verify the lock and embed runtime dependencies. Product apply/startup never invokes an unconstrained package update. |
| Existing Nebius platform | [Kubernetes version management](https://docs.nebius.com/kubernetes/manage-versions) separates supported control-plane/node lifecycle. | Product preflight consumes a qualified cluster/version/storage contract; it does not upgrade the cluster or infer capacity from API availability. Project-specific checks remain unrun. |

No community-source claim determined the design. Context7 official Helm material and direct vendor/source retrieval were cross-checked; moving upstream examples are evidence of behavior, not installable product pins. Static fixtures test metadata predicates only. Compilation, cryptography, complete render/image inventory, actual installs, supported upgrade edges and recovery remain unqualified until P-41–P-48 pass on exact artifacts.
