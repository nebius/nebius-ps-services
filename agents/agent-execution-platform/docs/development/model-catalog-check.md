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

For every catalog command the control service checks the peer certificate,
registration, designation and requested boot before opening the tenant
transaction. It releases the deployment locks, acquires the tenant lock and
requires the same gateway rows and boot when it reacquires the deployment
locks. It checks the registration and certificate against database time
after the locked reads, including before returning discovery or status.

Claim and dispatch must also precede both the operation expiry and the end
of staged credential eligibility. Check those deadlines after locking the
claim and again before commit. A current gateway can report a late outcome
for its original claim. Recording or replaying the outcome grants no send.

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
its database-free executor and Kubernetes custody client. `run_catalog_gateway`
owns that boot, continuing automatic pickup and joined shutdown. Deployment
packaging must supply the original protected registration/designation, trust,
custody and approval inputs; the worker creates none of those prerequisites.

Discovery uses the current designated boot and forced project RLS. It returns
only accepted, unfinished, unexpired operation IDs matching independently
approved provider policies in that project/environment, at most eight per page.
These selectors grant neither a claim nor dispatch authority. The worker rotates
through finite approved scopes, keeping a separate ordered cursor per scope and
resetting only an exhausted page. Refused operations cannot hold up later pages.
Held, dispatched and uncertain operations are never rediscovered or adopted.

The caller supplies an `asyncio.Event` for shutdown and may select an interval
from 0.05 to 30 seconds (default one second) between pages. Idle waits are
interruptible. Setting the event prevents new discovery/execution and joins an
already-started operation before custody closes. Task cancellation still joins
bounded control calls and preserves ambiguous dispatch outcomes. A failed
discovery request or malformed discovery page stops this worker; it never
retries boot CAS.
Expected per-operation control refusal or uncertain custody advances the cursor
without retrying within that page. Unexpected failures propagate.

Expired accepted operations retain their unfinished connection slot. Automatic
delivery does not provide expiry cleanup, reconciliation or release authority.
Deployment packaging remains open.

## Installed process command

Run the installed gateway module with its protected startup file:

```sh
python -m ai_support.model_gateway catalog --config /run/aep/catalog-startup.json
```

This command consumes deployment-supplied originals and performs the existing
registered boot. It creates no registration, designation or approval. The
existing backend image still starts its Case-worker prerequisite; the command
does not select a chart workload or install the catalog gateway.

The startup JSON has exactly these fields:

| Field | Meaning |
| --- | --- |
| `deployment_profile_file` | Absolute path to the original DeploymentProfile JSON. |
| `staging_approvals_file` | Absolute path to the original staging approvals JSON. |
| `catalog_approvals_file` | Absolute path to the original catalog approvals JSON. |
| `control` | Exactly `origin`, `certificate_file`, `key_file`, `ca_file`. |
| `custody` | Exactly `api_origin`, `namespace`, `ca_file`, `token_file`. |
| `deployment_id`, `environment_id`, `registration_id` | Exact original lifecycle identities. |
| `expected_designation_revision`, `expected_boot_epoch` | Exact original boot CAS predecessors. |
| `poll_interval_seconds` | Finite interval from 0.05 to 30 seconds. |

All file references are absolute. The startup file is limited to 64 KiB; each
profile or approval file is limited to 2 MiB. These four files must be regular
files owned by the process user with no group/world permissions; symlink leaves
are rejected. Deployment packaging must materialize suitable protected files.
The loader captures and rereads them to reject changed startup inputs. Keep them
stable throughout startup; this is not an atomic multi-file snapshot or an
ancestor-directory ownership check. Existing control TLS and custody owners keep
their own file and credential checks.

Staging and catalog approvals are validated against the same deployment profile
through their existing owners. The selected environment needs an approved
scope. Actual boot confirms the deployment and registration identity; profile
display metadata does not establish it. Unknown fields, duplicate keys, invalid
types and caller-supplied boot receipts or authority flags are rejected.

On Unix, SIGINT and SIGTERM set the worker's stop event. New intake stops and
the current bounded operation is joined before custody closes. Repeated signals
do not cancel that work or resend it. Normal shutdown exits successfully;
startup or runtime refusal exits nonzero with a fixed diagnostic. No protected
input or exception details are printed. Help opens no startup files or network
connections. Unsupported signal ownership fails before boot.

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

Automatic-delivery trials observe the real worker discovering before API
admission, then completing without a fixture executor call. They verify policy,
project and environment filtering, rejected old/unknown boots, two approved
provider profiles, and progress across projects and beyond eight refused
operations. Lost dispatch replies retain the sender without rediscovery; stopping
during custody or provider work joins the active owner. Scripted unit controls
separately cover malformed pages, lower-ID insertion and lifecycle input bounds.

## WebUI

The project credential view offers an explicit catalog check after successful
staging, requiring both model and credential management permissions. It retains
the original request key and staging revision across navigation, and checks only
that operation or key when the user requests status. There is no automatic POST,
polling or resend. Unknown operations block another check; stale staging cannot
start new work. Access changes withhold retained content. The request reference
must be retained separately for recovery after a full browser reload.

Admission requires HTTP 202 and lookup or status requires HTTP 200. The
session retains the first confirmed staged credential generation for the
operation. A different generation cannot replace it or supply model IDs.
Use the existing status action to read the original operation again.

Discovered IDs are displayed as text. They do not select a configured model,
change a default, qualify inference or activate a credential.
