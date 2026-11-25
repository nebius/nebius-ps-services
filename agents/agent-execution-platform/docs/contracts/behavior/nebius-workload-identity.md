# Nebius workload identity and authorization

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative edition 1.25 contract. This owns machine authentication to Nebius
IAM-authenticated APIs. [Domain schemas](../schemas/domain.schema.json) own
configuration fields; [task permissions](task-permissions-and-sandboxing.md) own
task authority; [human access](human-access-and-federation.md) owns browser SSO.
[Research evidence](../research/nebius-workload-identity-2026-11-01.md) records
provider limits and the reviewed Python SDK source. Runtime qualification is
`not-run`; no accounts, trusts, permits or application services exist by virtue
of this document.

## Decision and eligibility

Use a dedicated external workload identity to obtain short-lived Nebius IAM
access tokens through federated credentials and the **Nebius Python SDK**.
This is one-way trust: Nebius maps an external issuer and subject to a selected
Nebius service account. It is not account synchronization, a mutual federation,
or a grant of resource permissions. No Nebius CLI subprocess participates in
provisioning, token acquisition or renewal in the application implementation.

| Workload or destination | Selected authentication and activation boundary |
| --- | --- |
| Trusted Pod on Nebius MK8s | Projected Kubernetes ServiceAccount JWT → Nebius federated credentials → IAM access token. MK8s public issuer discovery is documented. The federation feature remains public preview; production support must be explicitly qualified. |
| External Kubernetes, external VM/service, or CI with OIDC | Same exchange only after the issuer can issue the required audience and exact stable subject. Current Nebius custom external issuer discovery requires early-adopter eligibility; alternatively select provider-supported explicit JWKS storage with an accountable rotation owner. Neither route is automatically qualified by this design. |
| Native Nebius Compute VM | Attach a dedicated Nebius service account and use the documented instance-metadata IAM token source. No second federated trust is needed. The Python runtime must refresh by returned expiry, verify the attached account and isolate metadata access; the exact renewable SDK adapter remains a release qualification obligation. |
| External workload without a suitable OIDC assertion | Unsupported until an approved identity source is established. Do not synthesize an identity from a service-account name or silently introduce an authorized key. |
| S3 data operations, Token Factory inference, SaaS/MCP, Grafana and selected Nebius telemetry profiles | Preserve the specific endpoint's qualified authentication. IAM federation is not evidence that an endpoint accepts an IAM bearer. A reviewed new endpoint profile is required to change those contracts. |

The public preview and custom-issuer conditions are explicit in the
[federated-credentials API reference](https://docs.nebius.com/cli/reference/iam/federated-credentials/).
Native VM identity is documented under
[instance metadata](https://docs.nebius.com/compute/virtual-machines/instance-metadata#getting-service-account-information).
Do not confuse inbound federation with the separate
[Nebius-to-external OIDC flow](https://docs.nebius.com/iam/wif/index).

## Identity and authorization boundaries

Allocate distinct principals and trust bindings per environment, application
project, trusted workload and privilege purpose. Read-only diagnostics, approved
effects, IAM provisioning, recovery and artifact publishing have separate
identities. Their external `(issuer, subject)` identities must also be distinct
across those boundaries: using separate Nebius service accounts with the same
source KSA/subject lets that source request the more privileged account. Reject
such reuse across the inventory and verify all actual trusts issued to each source.
A shared process is not a reason to share customer credentials;
separate credential-bearing executor processes when independent custody cannot
otherwise be enforced. Application project IDs and Nebius project IDs are
different namespaces and require an explicitly reviewed mapping.

Authentication establishes the Nebius service account. Authorization separately
requires its exact group membership and resource/role access permits. Inspect
inherited tenant/project grants and supported resource granularity; placement in
a project is not isolation. Never use default tenant-wide editor/admin membership
as a convenience. Successful STS exchange is not proof of an allowed target call.

The effective operation still intersects upstream rights, configured target
scope, current requester/project entitlement, task lease/epoch, purpose,
approval, budget and output-audience rules. Cloud tokens neither create an
application session nor authorize internal workload/task APIs. C-02 project
namespace provisioning does not create cloud IAM grants. Existing permission
proposal and effect owners remain deterministic; models cannot choose an issuer,
service account, token path, destination or permission grant.

C-33 sandbox/runner code receives no projected cloud-identity JWT, IAM token,
metadata access, Kubernetes API credential or general service credential.
C-21 coordination does not acquire cloud authority merely by running an agent.
The trusted integration/effect executor resolves an approved binding only after
current application authorization. A read binding cannot select an effect or
IAM-administration identity. These rules apply to subprocesses and sidecars too.

## Trust provisioning and lifecycle ownership

The platform/IAM owner provisions or explicitly adopts the target service
account, dedicated group/membership, narrowly scoped permits and federated
credential. The workload chart owns its Kubernetes ServiceAccount and projection.
Existing Terraform-managed IAM resources stay Terraform-owned; the application
SDK reads and verifies them. When SDK bootstrap is the declared IAM owner, it
uses generated SDK clients with a separately authorized bootstrap identity.
Never let a runtime workload create its own trust or expand its permissions.

Record exact parent, service-account, group, permit and trust IDs, expected
membership, issuer/subject, owner and operation IDs in protected infrastructure
state. Reuse requires exact ownership/readback, not a name collision. Serialize
writers, use supported resource-version preconditions, bound requests and
operation waits, and reconcile partial/unknown outcomes before another write.
Never delete foreign grants or recreate after a timeout without reconciliation.

For MK8s, verify the advertised issuer and discovery metadata rather than deriving
it from the Kubernetes API URL. The logical `cluster_binding` and actual
`source.kubernetes.nebius_cluster_id` are separate fields; resolve and verify their
mapping before constructing an issuer. Its documented issuer is
`https://oidc.mk8s.api.nebius.cloud/<cluster_ID>`; discovery/JWKS are public while
the cluster API can remain private. Custom discovery requires approved HTTPS
issuer/JWKS endpoints, safe redirects/egress and Nebius eligibility. An explicit
`jwk_set_json` supplies public verification keys only; it transfers rotation and
emergency removal responsibility to the IAM owner. Select one verification mode;
do not switch modes when discovery fails. Never put private signing keys in it.

Illustrative typed request construction for the reviewed `nebius==0.6.7` API:

```python
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.iam.v1 import (
    CreateFederatedCredentialsRequest,
    FederatedCredentialsSpec,
    OidcCredentialsProvider,
)

request = CreateFederatedCredentialsRequest(
    metadata=ResourceMetadata(parent_id=nebius_project_id, name=binding_name),
    spec=FederatedCredentialsSpec(
        subject_id=nebius_service_account_id,
        federated_subject_id=f"system:serviceaccount:{namespace}:{service_account}",
        oidc_provider=OidcCredentialsProvider(issuer_url=verified_issuer),
    ),
)
```

The authorized owner submits this through `FederatedCredentialsServiceClient`,
waits for terminal success and independently reads the resource and effective
permissions back. The request itself is not a provisioning implementation.
The API has no audience field in this trust spec: audience belongs to the source
JWT and STS validation. Do not invent an SDK `audience` property on the resource.

## Runtime token flow and renewal

1. Use a named, dedicated Kubernetes ServiceAccount with
   `automountServiceAccountToken: false`. Explicitly project a bound token only
   into the authorized trusted consumer, requesting audience `sts.nebius.com`
   and `expirationSeconds: 600`. These are the selected profile values; validate
   actual issued claims/expiry and STS rejection of a different audience.
2. Match the exact issuer and `system:serviceaccount:<namespace>:<name>` subject.
   Restrict Pod creation, ServiceAccount token requests, exec/debug access and
   template mutation: those permissions can exercise the workload's cloud rights.
   Namespace separation alone is insufficient.
3. Mount the projection directory read-only with suitable non-root permissions.
   Preserve the projected path across kubelet rotation; no `subPath`, resolved
   backing symlink, environment-value copy, Kubernetes Secret copy or init-only
   token read. External sources must likewise provide a protected renewable file.
4. Use `FederatedCredentialsBearer` and its SDK token exchange/renewal. The
   source JWT is the exchange's actor token; the requested Nebius service-account
   ID is the subject identifier. Do not send the Kubernetes JWT as an IAM bearer.
5. Keep returned IAM tokens in the trusted process's memory, renew before actual
   expiry, and close the owned SDK. Bound authentication, refresh and RPC attempts.
   No ambient profile, developer token, private-key or CLI fallback is allowed.

```python
from nebius.aio.token.federated_credentials import FederatedCredentialsBearer
from nebius.sdk import SDK

bearer = FederatedCredentialsBearer(
    federated_credentials="/var/run/agent-execution-platform/identity/token",
    service_account_id=approved_service_account_id,
    max_retries=2,
)
sdk = SDK(credentials=bearer, parent_id=approved_nebius_project_id)
bearer.set_channel(sdk)
# Use async with sdk, generated service clients, explicit call/auth deadlines,
# and application authorization before every operation. Never print get_token().
```

The SDK file reader rereads the path for each exchange and the bearer wraps
exchange with renewable credentials. This source-level fact does not prove the
complete Pod/STS rotation path. Pin the SDK and dependency closure in release
evidence; `0.6.7` is the researched baseline, not a claim about the latest release.

Kubernetes token TTL, issued IAM token TTL, application authority lifetime and
secret-payload freshness are separate. Do not assume a ten-minute source token
caps the IAM token lifetime. Pod/ServiceAccount deletion, trust deletion or key
retirement does not prove immediate invalidation of an already issued bearer.
Use current application denial fences, stop new protected dispatch, reconcile
in-flight effects and measure provider propagation/expiry independently.

During source/STS/JWKS failure, a still-valid cached IAM token may serve only
currently authorized operations within the qualified policy. Expiry, local
revocation or invalid binding stops protected dispatch. Never extend expiry or
switch credentials. Readiness names the affected capability; liveness does not
cause restart storms. Emit bounded refusal/renewal/expiry metadata without JWTs,
tokens, secret payloads or raw auth exceptions.

## Configuration and integration map

`DeploymentProfile.spec.workload_identity_bindings` owns generic nonsecret
`WorkloadIdentityBinding` records. The qualified adapter registry binds adapter
ID, destination kind/purpose and exact config-schema digest; Nebius-specific
source, target and trust configuration lives in that adapter's validated payload.
There is no Nebius-only deployment field or implicit provider fallback.
`ServiceBinding.workload_identity_binding_id` selects the exact matching record,
with empty `secret_refs` for workload identity. Compiler/reference checks reject
unknown adapters, kind/purpose/schema mismatches, cross-scope references and
revoked or unqualified profiles before rendering. A selected Nebius IAM read
adapter must preserve the read-only site destination boundary; generic registry
support does not authorize effects through a read route.

Remote Kubernetes connectors resolve their selected adapter's
`source.kubernetes.site_binding_id` through `InstallationSettings.kubernetes_sites`
for their own cluster/namespace; the central deployment cluster is not substituted.
No source token or IAM token is a `SecretRef`.

For a Nebius `CredentialConnection` using the registered
`nebius-federated-oidc-v1` or `nebius-compute-metadata-v1` authentication profile,
`auth_profile=workload_identity`, a matching `workload_identity_binding_id` after
reviewed enrollment, and
null `credential_ref`/`credential_generation` are required. An inert `reserved` connection has a null workload binding; the
server derives it from the approved destination configuration during enrollment,
never from an untrusted create request or a model argument. Current configuration,
identity and authorization generations still fence dispatch; renewal does not
promote a new secret generation or relax approved identity. Active connections
require verified subject, provider tenant and timestamp. Other providers retain
their existing qualified workload-identity profiles.

| Integration owner | Required use |
| --- | --- |
| W-01 configuration compiler, installer and chart adapters | Validate typed inventory, one lifecycle owner and qualified issuer mode; verify trust/grants before consumer activation. Render only KSA/projection and nonsecret references. No circular bootstrap dependency. |
| Trusted Nebius diagnostic adapter / site gateway | Read-purpose binding and scoped SDK clients; independent site-to-platform identity and Kubernetes/host access remain required. An external site needs federation only if it calls Nebius IAM APIs. |
| Effect / IAM executors | Separate effect and provisioning identities; existing exact action and independent readback gates. Automatic IAM provisioning remains disabled until qualified. |
| Connection administration | Reuse project-local identity verification, generation fencing and denial tail. Tenant/project administrators do not gain cloud IAM authority by editing application metadata. |
| Registry publisher / CI | Dedicated publishing identity and registry-scoped grants. Eligible CI OIDC uses SDK exchange and passes a short-lived token directly to the approved registry client through protected runtime custody. Existing protected handles may reference this ephemeral runtime credential; do not persist it in Git or build layers. Release signing remains independently protected. Anonymous public pulls need no workload token. |
| Recovery owner | Independently recover trust/grant inventory and current denial state. A rebuilt cluster has a new issuer: reviewed rebind and requalification precede activation. Restoring old configuration cannot reactivate revoked trusts. |
| Optional SecretStash consumer | Only if explicitly adopted later: the same IAM flow plus exact-secret `mysterybox.payload-viewer`; IAM renewal does not refresh a secret payload. Kubernetes Secrets remain the baseline backend. ESO is not introduced by federation. |

Deployment manifests expose no new generic token-export API. The compiled plan
binds the configuration digest; identity changes invalidate consumer plans and
activation evidence. Public artifacts contain generic profiles only; exact trust,
tenant/project identifiers, permission inventories and target evidence stay in
private configuration/protected infrastructure. Application PostgreSQL holds
connection metadata and denial generations, never provider tokens or IAM keys.

## Acceptance, rollout and recovery

WI-01–WI-10 and Q-WORKLOAD-IDENTITY require actual positive and negative trials
according to [profile applicability](#applicability):
wrong issuer/subject/audience, out-of-scope resource, other project/environment,
privilege substitution, missing eligibility, source rotation and IAM expiry,
JWKS rollover/outage, metadata containment, revocation/restore, partial bootstrap
and absence of ambient fallback. Prove both authentication and resource denial;
synthetic schema fixtures cannot verify signatures, STS, IAM or containment.

Qualification binds the exact SDK/dependency pin, cluster/issuer, trust/grants,
workload template, endpoint profile, configuration and target. Cover duplicate
subject names on another cluster, reused namespace/ServiceAccount names,
new signing keys, cached-token residual lifetime, simultaneous refresh, audience
confusion and attempted token theft by a sandbox. Explicit JWKS mode requires
planned overlap, removal and recovery trials with the issuer owner.

Start with an isolated trusted read-only workload and harmless allowed/denied
resource operations. Expand to each intended executor/publisher only after its
own identity and scope pass. Never repair permissions during a trial and label
the result non-intervened. Rollback disables the affected binding and preserves
receipts/denials; it does not restore key-based or ambient authentication.

## Alternatives and design review

The previous authorized-key-first executor design requires long-lived private-key
custody and rotation; it is superseded for these IAM workload paths, with no
compatibility shim. Federation removes those stored keys but adds issuer/STS
availability, preview support and signing-key lifecycle dependencies. Native VM
attached identity is the simpler option for a Nebius VM. Retaining a separately
qualified provider-specific credential is necessary where an endpoint does not
support IAM tokens; that is a destination contract, not runtime fallback.

The system-design review resolves authority, bootstrap, credential custody,
multi-project blast radius, outage behavior, revocation and recovery ownership.
Auth and provisioning are deterministic code. The existing application stack,
AI capability classifications, Agents SDK, Temporal and PostgreSQL are fixed;
no AI/stack reselection, new identity broker or per-token database is introduced.

## Applicability

Nebius is an optional adapter. WI-01 generic registry/authority closure and
WI-05 credential/metadata containment are baseline obligations for every
deployment. WI-02/03/04/06/07/08/09/10 require the exact enabled Nebius profile;
otherwise retain signed disabled-profile refusal/exclusion evidence, never a
fabricated pass. The package and Q-WORKLOAD-IDENTITY gates use the same selection.

## /plan handoff

1. **W-01 foundation:** implement `deployment/config` validation and rendered
   identity closure, `integrations/nebius/auth` explicit SDK provider selection,
   and the declared infrastructure/bootstrap owner. Freeze exact pins and safe
   auth errors; keep resource mutation outside the runtime bearer factory.
2. **W-04 containment:** prove only trusted consumers receive identities and
   sandbox/runner code cannot obtain projected tokens or VM/node metadata.
3. **W-06 vertical slice:** current project/task authorization → exact trusted
   read executor → source assertion → STS → scoped Nebius read → independent
   allowed/denied evidence. Extend through the existing effect owner only after
   read identity, separate permissions and approval fencing pass.
4. **W-08 operations:** qualify each enabled external issuer, native VM adapter
   and publisher, rotation/outages, recovery/rebinding and preview support.
   Close Q-WORKLOAD-IDENTITY with actual evidence before production activation.

These are target application paths, not existing modules. This package contains
design contracts and fixtures; the historical validator is not an active
executable. See the [scoped static validation report](../../reports/design-closure-2026-11-25/validation.md).
Live SDK/STS, cluster, CI and resource trials belong to the implementation
repository/harness and apply only to the selected optional Nebius profile.

## Application IAM alignment

The [IAM architecture](identity-and-access-management.md#nebius-and-workload-mapping) keeps cloud and application identities independent. Human role assignment does not create Nebius membership/permits; federation does not create application grants. Project Model Administrator and Credential Administrator are application roles, not Nebius IAM roles. Existing issuer eligibility, exact trust bindings, generation fencing and live qualification requirements remain in force.
