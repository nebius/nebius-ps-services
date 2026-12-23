# Connection reservation administration

`ConnectionReservations` provides project-owned create, list and detail controls
for the existing connection reservation API. Its caller supplies the verified
session, explicit execution project, shared session client and access refresh.
The root composition mounts it only for the explicitly selected active AEP
project and owns the `connection-reservation` create kind. Support excludes it.

Select an explicit environment before reading or creating metadata. Read access
requires `project.integrations.read`, independently of creation. Creation requires
`project.integrations.manage`; authenticated metadata additionally requires
`project.credentials.manage`. Anonymous requests send a null identity. An
authenticated author may enter an identity reference without read permission;
the backend owns exact existence, project, environment, generation and intent
admission. With read permission, a bounded same-environment identity list offers
selection. An unverified identity intent remains unverified.

The form constructs the closed `ConnectionCreate` contract. MCP, Git, provider
API, OCI registry, Helm repository and SMTP targets are supported; model-provider
connections use their existing separate owner. SMTP uses typed reference fields,
mandatory TLS port/mode agreement, authentication-specific metadata, bounded
integer settings and calendar-valid expiry syntax. Secret references and OAuth
connection references are metadata only. The form never accepts credential
material or dereferences a reference.

Confirmation requires the original POST's exact HTTP 201 and matching closed
`CredentialConnection` body. It checks tenant/project/environment ownership,
generation one, reserved state, the configuration-review blocker and absent
credential, verification, approval and workload authority. The API does not
declare a Location response header for this operation, so confirmation does not
depend on one. The original receipt is labeled separately from current list or
detail reads. The reservation ID can be entered in an existing native-profile
form; this component does not save or activate that profile.

The existing session client owns transport, CSRF, contract identity, permission
teardown and the project-wide uncertainty registry. Each create freezes its
original path, body and idempotency key. Malformed, mismatched or uncertain
responses retain the create barrier. A user can explicitly retry the exact
request only within the advertised server window. Visibility/navigation events
invalidate that retry window. Matching rows, later errors or navigation do not
infer success or authorize a new create. A validated late receipt resolves only
its original registry entry and cannot install UI state in a departed scope.

List and detail use the current verified authority, encode opaque identities and
bind pagination to the explicit environment. Closed schemas, ownership checks,
snapshot/cursor checks and immutable record comparisons reject foreign or
conflicting projections. Access loss clears displayed data and pending local
forms. A fresh session can restore reads without clearing unresolved creates.

The owned adapter and component tests cover typed metadata, permissions,
scope/receipt checks, exact retries, navigation, access loss, pagination and
late responses using the real shared session client with a local fetch fixture.
These are frontend checks. They do not qualify browser deployment, provider
ownership, credential custody, enrollment, SMTP delivery, activation or native
profile execution. Existing backend qualification remains a separate proof.

Related contracts: [design](../design.md),
[connection reservation backend](credential-connections.md),
[native integration drafts](native-profile-drafts-ui.md).

## Reviewed reservation disconnection

The current-detail control reviews the saved connection, environment and both
generations before sending `ConnectionCommand`. Unsaved create fields are excluded.
It requires current credential-management permission; read permission separately
controls whether the saved reservation can be displayed. Only the exact
never-enrolled reserved projection can be reviewed.

Confirmation requires HTTP 202, canonical Location and the succeeded disconnect
operation bound to the saved tenant, project, environment and connection. The
operation schema carries no generation fields: the submitted generations are
bound by the command receipt and backend fence. The UI installs the disconnected
projection and starts a new detail-read epoch; an older GET cannot restore the
reserved state. Status refresh is a GET of the immutable operation and never
resends the command. Switching reservations starts a separate control instance,
while refreshing the same reservation retains its confirmed operation.

Create and disconnect share one session uncertainty barrier. Unknown outcomes
block fresh writes across navigation; request body and retry key stay only in the
mounted control, and retries cannot extend the original server deadline. A denied
retry or a disconnected detail read does not confirm an earlier unknown command.
A fully validated late acknowledgement resolves only its own barrier without
writing UI state in a departed view. No secret is submitted, and no provider
revocation is claimed.

## Local browser evidence

A subsequent frozen local administration browser trial passes ordinary login,
identity creation and connection reservation through the mounted AEP UI, with
exactly two HTTP 201 writes followed by explicit reads and reload. Independent
SQL confirms the unverified identity, reserved connection and exact captured
identity generation/digest, with two receipts, audit events and outbox rows.
The 29 protected table families remain unchanged. A separate foreign-environment
request returns 404 with all 35 observed tables unchanged. All 18 cleanup checks
pass; source, dependencies and assets remain bound to the trial. The earlier
selector timeout is retained. Controlled issuer/static-asset setup limits this
proof to the local UI/API/storage journey; provider, activation, C-10 and complete
slice qualification remain open.

A separate frozen local disconnect trial confirms one reviewed HTTP 202 with saved
generations while excluding an unsaved create field, followed by the exact
operation GET and disconnected detail. Independent SQL confirms one fence and
one audit/outbox/receipt, unchanged original reservation and native-profile
history, and no effects from fresh duplicate or matching attachment refusals.
The first fixture lacked a valid attachment prerequisite; its partial evidence is
retained, and a fresh fixture passes the declared journey. Exact owned browser,
API, container, volumes and runtime-directory cleanup is independently verified.
This remains local never-enrolled metadata proof.
