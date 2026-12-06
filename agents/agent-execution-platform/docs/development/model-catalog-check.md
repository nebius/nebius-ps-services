# Staged credential catalog observation

The API, private control/gateway composition and WebUI observe a model catalog
using an explicitly selected staged credential. A catalog response does not
verify credential validity, ownership, billing, inference access or model
compatibility. It never promotes a credential or activates a model.

## Selected ownership

The project API admits an explicit catalog-check command with current model
and credential management permissions, candidate revision/digest and the exact
staging operation/generation. Existing staging approval alone grants no provider
access. A separate protected catalog approval selects the reviewed destination,
authentication profile, trust and finite limits.

The existing protected control owner derives one-use execution claims from the
actual admitted operation, current original actor, retained staged Secret UID
and approved inputs. Only the designated, registered gateway may claim work.
The gateway retains no database credentials; the public API and protected
control owner do not send upstream keys or perform provider requests.

The gateway retrieves the exact immutable Secret through its custody owner.
It then obtains a definite committed dispatch decision after another current
authority, candidate, approval, gateway-registration and deadline check. A
missing or ambiguous decision permits no provider request. One dispatch marker
allows one fixed GET; it never allows a retry. Cancellation, process loss and
uncertain remote outcomes preserve the claim and block another check. No timeout,
new boot or repeated command releases an unresolved sender. Automatic recovery
and explicit release of unresolved claims remain unavailable.

`catalog_control_config` builds the real protected control application and mTLS
transport. `catalog_gateway` boots an actually registered gateway and constructs
its database-free executor and Kubernetes custody client. Deployment scheduling
and automatic pickup of admitted operations remain unfinished; these composition
owners are not an installed background worker.

Staging validates the custody receipt's HMAC. Catalog execution binds to that
retained receipt and retrieves its exact immutable Kubernetes Secret UID. The
gateway does not receive the application's HMAC key or claim a fresh HMAC check.

## Fixed transport and result

The initial Token Factory wire profile is a bearer-authenticated `GET /v1/models`
over HTTPS with the single documented `ai_project_id` query parameter. Protected
approval supplies the exact provider project, origin and CA bytes. No ambient
provider-project default is used. Callers cannot provide URLs, headers, arbitrary
queries, credentials or callbacks. Use explicit certificate and
hostname verification, no ambient proxy or TLS key logging, no redirects or
transport retries, a total deadline and bounded headers/body/model count.
Material is transient and never appears in result records or diagnostics.

Accept a complete JSON list with bounded unique model identifiers. Retain only
those identifiers and fixed sanitized outcome fields. Treat provider text and
headers as untrusted; do not persist response bodies, reasons or arbitrary
metadata. A successful catalog observation leaves credential access unverified,
identity/billing unverified, inference/runtime qualification required and
promotion not performed. Discovered IDs do not create ModelProfile records,
capabilities, routing keys or defaults.

The provider documents this list operation in its
[official API reference](https://docs.tokenfactory.nebius.com/api-reference/models/list-models).
Its documented shared base is an operational selection; no particular model or
provider project becomes a reusable product default.

## Verification boundaries

Transport tests use declared synthetic credentials and controlled real TLS
listeners. They must prove exact destination/header separation, trust failures,
response limits, malformed/duplicate inputs, redirects, deadline enforcement,
no retries and sanitized failures. They do not establish operation admission,
current authority, custody or live provider compatibility.

Integrated native trials stage through the actual owner, register and designate
the real mTLS peer, boot through the product protocol and use real custody and
provider TLS transports with synthetic credentials. They cover current-access
revocation after custody, Secret UID replacement, competing dispatch, dropped
dispatch replies, gateway boot replacement, completion limits and exact replay.
They independently verify retained uncertainty, unchanged active/promoted state
and resource cleanup. Controlled providers do not establish live provider
compatibility. Operator connectivity checks cannot substitute for this workflow.

## WebUI

The project credential view offers an explicit catalog check after successful
staging, requiring both model and credential management permissions. It retains
the original request key and staging revision across navigation, and checks only
that operation or key when the user requests status. There is no automatic POST,
polling or resend. Unknown operations block another check; stale staging cannot
start new work. Access changes withhold retained content. The request reference
must be retained separately for recovery after a full browser reload.

Discovered IDs are displayed as text. They do not select a configured model,
change a default, qualify inference or activate a credential.
