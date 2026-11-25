# Provider-neutral platform and open-source baseline

Active design revision 2026-11-25, based on Edition 1.41. Design-only; all runtime qualification is not-run.

## Product and deployment contract

AEP is an open-source, Apache-2.0 product for any customer. Its production
baseline is standard Kubernetes and Helm on an operator-supplied cluster.
Nebius is an optional deployment profile and an intended internal customer;
it is not a required identity, storage, model, registry or observability provider.
No production single-host mode is selected. The application installer does not
provision a cloud account, Kubernetes cluster, Ceph cluster or external registry.

The product license does not relicense third-party software, model weights or
data. Release preparation records exact artifact/source/chart/image versions,
digests, SPDX expressions, transitive dependencies, source availability and
notice obligations. Redis 8+ may use its AGPLv3 option for the OSS baseline;
Redis 7.4–7.8 RSAL/SSPL distributions are not represented as that baseline.
Managed/commercial alternatives are optional, explicitly selected profiles.

## Required capabilities and reference choices

| Boundary | Portable baseline | Optional specialization |
| --- | --- | --- |
| Compute | Qualified Kubernetes, CNI, CSI, ingress, DNS and TLS; Helm-owned AEP resources | Any compatible managed Kubernetes, including Nebius |
| Human identity | Qualified OIDC federation plus local emergency recovery | Entra and other corporate OIDC profiles |
| Service identity | Internal workload mTLS and task capabilities; signed generic identity adapter records | Nebius WIF, other cloud exchange or attached identity |
| Secrets | Kubernetes Secrets with encryption at rest, least-privilege RBAC, backup/recovery and restricted consumers | External secret store/SecretStash profile |
| Storage | Operator-provided Ceph RGW S3 and Rook/Ceph RBD CSI reference, with separate task/core pools and credentials | Qualified S3/CSI alternatives |
| Models | Qualified provider/model/protocol capabilities, including self-hosted endpoints | OpenAI, Token Factory, native Anthropic Messages |
| Telemetry | Existing VictoriaMetrics/Loki/Tempo/Grafana OSS bundle or explicitly selected compatible external backends | Nebius managed-first only inside its profile |
| Publication | Capability-qualified OCI registry; externally operated Harbor reference | Qualified hosted OCI registry or classic Helm repository |

Reference selection is a design choice, not proof of compatibility. Signed
release and deployment manifests freeze actual versions and operator inputs
before executable qualification. Same Ceph platform means a shared failure
domain even with separate pools; the operator must either accept and qualify
that domain against RPO/RTO or supply independent storage platforms. Core
database volumes never reside on task execution hosts.

`DeploymentProfile.spec.platform_profile_id` selects the generic platform;
`workload_identity_bindings` resolve `WorkloadIdentityBinding` records with exact
adapter/config-schema digests. Provider-specific payloads remain strictly
validated by the selected schema. Nebius configuration uses its existing
Nebius-specific records behind this adapter, without requiring them on other
deployments. Internal authorization is independent of external cloud IAM.

`ProviderMetadata` distinguishes self-hosted locality/budget ownership from
managed project/region/billing references. Do not fabricate cloud identifiers
for self-hosted connections. Generic observability `scope_id` is validated by
the selected provider profile; the Nebius adapter still requires its actual
project format and endpoint equality.

## Observability profiles

The OSS bundle retains its existing defaults: 30 days metrics, 14 days logs,
7 days traces. These are self-hosted defaults, not provider retention promises.
Each selected deployment records its actual required history and proves the
backend keeps it. A customer may choose a longer trace requirement explicitly.
Only the optional Nebius profile prefers managed storage, independently operated
Grafana and at least 14 days of initial required history. If an enabled backend
cannot meet its requirement, activation fails; there is no silent fallback.

The Nebius profile must qualify eight areas independently: metrics export/read;
logs export/read; traces export/read or an explicit qualified alternative;
dataset retention; least-privilege credentials; production support/readiness;
dashboard/query integration; and independent outage alerting. Custom-log
14-day defaults must not be conflated with monitoring-agent metric full-one-month/reduced-one-year
history. Custom-metrics read requirements may imply an editor role whereas
provider metrics have a reader path; this is a least-privilege gate, not a reason
to invent a narrower role or grant broad access automatically. Trace retention
and preview production commitments require actual profile evidence.

Grafana stores nonsecret mediator URLs/configuration only. A protected mediator
process holds narrowly scoped backend credentials, validates fixed upstreams,
methods, paths and scopes, and rejects arbitrary forwarding. Strip spoofed
auth-proxy headers at restricted ingress, disable login tokens for this profile,
and inspect actual Grafana databases/backups during qualification. An external
watchdog must retain an independent alert path when AEP or its control database
fails; an application-hosted SMTP sender alone cannot prove outage alerting.

## Publication and alternatives

`PublicationDestinationProfile` requires server-enforced immutability or atomic
conditional creation, exact digest verification, signature trust and no mutable
version aliases. Harbor is an optional external OSS reference, not a bundled
new AEP registry. Public destinations prove anonymous pull and denied anonymous
push; private destinations prove denied anonymous pull. ChartMuseum's
existence-check-before-write is not atomic conflict proof. A destination that
cannot prevent different bytes overwriting the same version is ineligible.

The former Nebius-only defaults were rejected because they prevented customer
portability. Unconstrained provider plugins were rejected because a generic
interface without qualification weakens identity, consistency and data policy.
The selected capability registry preserves strict boundaries while allowing
provider substitution through explicit new qualification.

## Contract and qualification mapping

The [domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), [protocols](../protocols.json), [data ownership](../data-model.json) and [permissions](../human-access.json) define the machine-readable boundary.

### Portable deployment and open source

First implementation owner: `W-01`; authoritative component: `platform`.

- **PORTABLE-01 — Install without provider account:** Install baseline on qualified non-Nebius Kubernetes using operator-provided object/CSI storage, OIDC, Secrets and model endpoints; no Nebius CLI/account/ID, Entra, Token Factory or cloud IAM is required.
- **PORTABLE-02 — License and artifact closure:** Freeze every release artifact, direct/transitive dependency, container base, chart, model and data license/SPDX plus source/notice obligations. Apache-2.0 applies to AEP only. Redis 8+ uses explicitly selected AGPLv3 option; 7.4–7.8 cannot be labeled OSS baseline.
- **PORTABLE-03 — Secrets and workload identity:** Generic identity adapter validates exact config schema and issuer/subject/audience; revoke/expiry and encryption-at-rest/RBAC/recovery checks pass. No task sandbox receives provider credentials, projected tokens or host sockets.
- **PORTABLE-04 — Provider metadata without fictional billing:** Self-hosted model connection succeeds with locality/budget owner; managed connection requires project/region/billing metadata. Both deny unknown/mismatched profile and unauthorized model use.
- **PORTABLE-05 — Independent optional service failure:** Disable optional Nebius and managed profiles without breaking generic baseline. Selected unavailable mandatory backend fails closed; no provider switch or data-residency expansion.

### Optional Nebius observability qualification

First implementation owner: `W-08`; authoritative component: `observability`.

- **NOBS-01 — Managed backend qualification:** For optional Nebius profile, independently verify all eight gates: metrics write/read, log write/read, trace write/read or explicitly qualified alternate, retention, least-privilege credentials, production readiness, dashboard/query integration and outage alert route. Preview labels and missing API/trace evidence cannot pass by inference.
- **NOBS-02 — Credential-free Grafana database:** Only nonsecret mediator URLs/config in Grafana database; protected process holds backend credentials. Restrict upstreams, methods, paths and scopes; strip spoofed auth-proxy headers, restrict ingress, disable login tokens. Inspect actual persisted database/backups and denied cross-scope requests.
- **NOBS-03 — Retention and role differences:** Verify selected dataset retention independently: custom-log and custom-metric documented14day limits differ from monitoring-agent metrics full1month/reduced1year. Provider metric reader vs custom metric editor limitation is evaluated explicitly; no broader role invented as least privilege. Self-hosted profile remains usable when managed option cannot qualify.

All cases are specified in [acceptance](../acceptance.json), assigned exactly once in [implementation](../implementation.json), and remain **not-run**. Current primary-source evidence and alternatives are in the [research register](../research/design-closure-2026-11-25.md).

## Immutable admission records

Immutable admission pins copy ModelConnectionSettings.provider_metadata exactly. A self-hosted endpoint carries locality and budget ownership, never fabricated cloud metadata. credential_generation is null only for an exact qualified authentication profile with auth_profile=none; credentialed profiles require the active promoted generation. Current revocation overlays always apply and cannot rewrite this snapshot.
