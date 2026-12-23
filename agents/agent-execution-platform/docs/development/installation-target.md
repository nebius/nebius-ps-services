# Existing installation-target observation

`ai_support.deployment_control.installation_target.observe_installation_target`
authenticates existing Kubernetes identities for the future installation producer.
It performs four bounded GETs and returns immutable observations. It creates no
resources and grants no installation, bootstrap, journal or recovery authority.

## Inputs and identity

Supply a deployment-owned `KubernetesRuntime` and a protected expectation file.
The closed `schema_version: 1` document contains `api_origin`, `ca_sha256`,
`deployment_id`, `environment_id`, `expires_at`, `cluster_namespace` and
`control_namespace`. Each namespace pin has exactly `name` and `uid`. The system
name is `kube-system`; the control namespace is distinct and must equal the runtime
namespace. The two UIDs must differ and use canonical UUID strings. Expiry is a
UTC timestamp with seconds.
The document is bounded to 8 KiB and must be an owned protected regular file.

The exact normalized HTTPS API origin must match the runtime. Capture the CA once,
check its bytes against the independently selected SHA-256 digest, and construct
TLS trust from those same bytes before any request. The reader reopens the protected
token file for each request to support credential rotation. Neither credentials
nor their file paths enter the returned observation.

The caller must independently select and authorize the original target bindings.
A protected file proves custody, not approval. There is no discovery fallback,
replacement-UID adoption, approval flag or caller-provided observation shortcut.

`cluster_uid` in the installation reservation denotes the original `kube-system`
Namespace UID under this product's installation-domain convention. The control
Namespace UID is a separate pin. Object UIDs identify object lifetimes; copied or
restored cluster state can retain them. A match does not prove physical uniqueness,
absence of an earlier installation or exclusion of an old writer. A mismatch is
unresolved continuity and cannot authorize initialization as a fresh installation.

## Observation and limits

The existing Kubernetes reader requests the system and control namespaces twice
through fixed routes. Requests use explicit CA trust, disabled redirects and
environment proxies, bounded bodies and strict JSON. They omit resource-version
query selectors to request current objects. Both rounds must agree on object kind,
API version, name, UID and opaque resource version; deleting objects refuse.
Resource versions are not ordered numerically. Two matching rounds do not establish
an atomic cross-object snapshot or guarantee that objects remain unchanged afterward.

The observer retains the reader's request and response limits and a total operation
deadline capped at 60 seconds and the supplied expiry. It returns scope, API/CA
binding, expectation digest, both observed objects and timing bounds. It checks
the deadline again after client cleanup before returning success.

Shared asynchronous client custody retains one original close task. Cancellation
joins cleanup within its existing bound. A pending close may later establish
quiescence; failed or cancelled cleanup stays uncertain and cannot be retried
against an emptied pool to claim success. Preserve a cleanup-pending error and its
actual owner until the owner confirms completion. Ordinary errors expose only
static refusal codes, without response bodies or credentials.

## Remaining installation owners

Target observations do not create or substitute for the approved bootstrap
footprint, [reviewed original content](installation-originals.md), the fixed
[reservation witness](installation-intent.md), an original `InstallationLocator`,
immutable journal pin, genesis object version or recovery qualification. The
installation producer must join those independently authorized originals before
effects. Public combined installation remains unavailable.

Component tests use actual authenticated TLS responses and synthetic original
pins. Installed-package verification must bind the exact authored source and
verify cleanup independently. Those fixtures do not qualify a live cluster,
bootstrap issuance or complete installation.

The identity convention uses Kubernetes' documented [object UID semantics](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/)
and [API observation and deletion semantics](https://kubernetes.io/docs/reference/using-api/api-concepts/).
Continuity and approval rules remain product-owned requirements.
