# Nebius workload federation evidence — 2026-11-01

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Research scope: inbound external workload authentication, Python SDK support,
permissions, eligibility, token lifecycle and integration into edition 1.25.
The [selected contract](../behavior/nebius-workload-identity.md) owns the design.
This evidence does not prove tenant eligibility, live token exchange, effective
IAM permissions, application enforcement or production support.

## Primary evidence and consequences

| Source | Verified fact and design consequence |
| --- | --- |
| [Federated credentials](https://docs.nebius.com/cli/reference/iam/federated-credentials/) | Public preview. MK8s issuers are available; custom external providers require early-adopter availability or local JWK set storage. External K8s/VM/CI eligibility is a gate, not an assumption. |
| [Create API fields](https://docs.nebius.com/cli/reference/iam/federated-credentials/create) | Parent, target IAM `subject_id`, external `federated_subject_id`, OIDC `issuer_url` and optional `jwk_set_json`. The external subject is the JWT `sub`; no audience property exists in this trust resource. |
| [MK8s public OIDC](https://docs.nebius.com/kubernetes/networking/oidc-public-endpoint) | Every cluster exposes unauthenticated issuer discovery and public verification keys under the cluster-specific OIDC endpoint. This does not require a public Kubernetes API. |
| [Nebius Kubernetes SecretStash integration](https://docs.nebius.com/mysterybox/kubernetes) | Documents exact KSA-subject to Nebius-service-account trust and token exchange. ESO workload identity requires 2.10.0 or later. This is provider evidence for the mechanism, not a decision to add ESO/SecretStash here. |
| [pysdk IAM v1 at v0.6.7](https://github.com/nebius/pysdk/blob/v0.6.7/src/nebius/api/nebius/iam/v1/__init__.py) | Generated `FederatedCredentialsServiceClient`, create/get/update/delete requests, `FederatedCredentialsSpec` and `OidcCredentialsProvider` support SDK lifecycle. The client repeats the preview/custom-issuer limitation. |
| [SDK federated bearer](https://github.com/nebius/pysdk/blob/v0.6.7/src/nebius/aio/token/federated_credentials.py) | `FederatedCredentialsBearer` wraps exchange with renewable credentials; accepts a file path and target account, exposes `set_channel`, refresh/retry controls. Use explicit `SDK(credentials=bearer)`. |
| [SDK file reader and exchange request](https://github.com/nebius/pysdk/blob/v0.6.7/src/nebius/base/service_account/federated_credentials.py) | Reads the file on every exchange. External JWT goes in `actor_token`; target IAM account is a `subject_identifier`. The file contains the raw JWT despite misleading JSON filenames in illustrative docstrings. |
| [Kubernetes projected tokens](https://kubernetes.io/docs/tasks/configure-pod-container/configure-service-account/) | Explicit audience/expiry projection, kubelet rotation and application reload are separate responsibilities. API-side bound-token invalidation does not prove immediate revocation by an external verifier. |
| [Nebius IAM roles](https://docs.nebius.com/iam/authorization/roles) | Groups and resource-scoped access permits grant permissions separately from identity. Broad roles can include data access; effective inherited grants require review. |
| [Compute metadata](https://docs.nebius.com/compute/virtual-machines/instance-metadata#getting-service-account-information) | An attached service account supplies IAM token and expiry via instance metadata. Native VM authentication does not require an external OIDC trust. Exact Python renewable adapter remains unqualified. |
| [Access tokens](https://docs.nebius.com/iam/authorization/access-tokens) | General documentation describes twelve-hour IAM access tokens. Runtime uses actual returned expiry; source-token TTL and application authorization expiry must not be conflated with it. |
| [Registry authentication](https://docs.nebius.com/container-registry/authentication) | Registry clients can use short-lived IAM access tokens. SDK-derived credentials do not grant push rights or alter release-signing and anonymous-pull contracts. |
| [Outbound WIF](https://docs.nebius.com/iam/wif/index) | Nebius access-token to destination-audience ID-token exchange is a different direction. It does not establish inbound custom-issuer availability or human SSO. |

SDK source was read at the v0.6.7 tag resolving to commit
`588cbf081c6b996f9e953c163c1b31f8549cf385`. This establishes reviewed API/source
behavior only; it is not a latest-version claim or a tested application pin.
Release qualification must record the actual installed wheel and resolved closure.

## Source coverage and design choices

Local normative documents, schemas, fixtures and validation code were inspected
first. No application services or deployment charts exist in this workspace.
The prior target-access paragraph chose authorized-key renewal; edition 1.25
intentionally replaces it. Kubernetes Secrets remain the baseline credential
store; the human OIDC design and S3/model/SaaS/telemetry endpoint profiles remain
separate. Organization messaging searches were unnecessary: the open questions
concern public provider contracts and the user's explicit design intent.

Nebius documentation MCP supplied the provider evidence, including the linked
CLI reference and the current preview restriction. GitHub's connector supplied
complete pinned official SDK source. Tavily retrieved Kubernetes documentation
and initially supplied SDK excerpts before full source inspection. No community
claims or generated research report were used as decisive evidence.

The selected `sts.nebius.com` projected audience, 600-second requested source
lifetime, dedicated per-purpose/project identity, no ambient fallback and
application denial fences are profile/design requirements. The trust schema
does not configure audience. Wrong-audience rejection, actual token lifetime,
provider revocation propagation, discovery/JWKS caching and source rotation
must be demonstrated against the target before activation.

## Trade-offs and remaining evidence

Federation removes stored IAM private keys but retains bearer-token theft risk
and adds issuer/STS/JWKS availability and key-rollover dependencies. Explicit JWKS
supports the documented external-provider alternative while adding manual or
controller-owned key lifecycle; it is not an automatic discovery fallback.
Attached identity is simpler for a native VM but exposes a metadata isolation
boundary. A provider-specific static/API credential remains appropriate only
under that destination's distinct qualified contract.

Unknown: target tenant custom-issuer eligibility, preview production commitments,
exact effective inherited grants, enforceable scopes for every selected API,
native-VM SDK renewal adapter, external assertion supply, cached-token residual
authority and per-endpoint IAM bearer acceptance beyond documented IAM/registry
routes. WI-01–WI-10 require independent live evidence. No infrastructure,
credential, IAM or provider action was performed during this research.
