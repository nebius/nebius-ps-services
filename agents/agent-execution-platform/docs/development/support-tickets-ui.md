# Support ticket intake, metadata and messages

The dedicated Support page uses the existing ASA Case API and the shared
session transport. It mounts no agent, model or native integration editors.
The canonical behavior is described in [Web UI](../contracts/behavior/web-ui.md)
and the [ASA/AEP boundary](../contracts/behavior/asa-aep-api-boundary.md).

`/support` is a project selection overview. Manual intake lives at
`/t/:tenantId/p/:projectId/support`; ticket metadata uses
`/t/:tenantId/p/:projectId/support/cases/:caseId`. A deep link grants no access
and does not select a project. The Foundation session owner preserves its
locator only after explicit matching project selection and fresh bootstrap.
A different project selection returns to that project's Support intake.

Intake requires current `chat.use`. It sends the literal message and selected
`application_project_id` to `POST /v1/cases`. The optional source binding remains
supported by the contract; this manual form has no source selector or opaque
source-ID input. Missing agent selection does not block ticket intake.

Only a schema-valid `202 CommandReceipt` with the exact command Location
confirms admission. A receipt describes the durable command, not completed
CaseWorkflow startup, an investigation or agent readiness. Receipt refresh is
an explicit `GET /v1/commands/{command_id}`, under current originating authority.
No polling, automatic resend or automatic investigation occurs.

Before dispatch, the existing session owner records a principal/tenant/project
case marker. An uncertain result blocks new intake. The mounted editor alone
retains the exact body, original idempotency key and original server retry
window for explicit retry. No body, key or message is put in browser storage.
Navigation or access refresh discards retry intent while preserving the safe
unknown marker. Denials, unavailable routes, unrelated reads and expiry do not
settle it. Logout/disposal clears the session's marker maps. A validated receipt
settles the send even when a later authorized read is unavailable.

Metadata independently requires `case.read`, validates exact Case and project
identity, and rejects older projection versions. It shows Case workflow health,
delivery/cleanup metadata and nullable execution references. The Case projection
contains no message, title or conversation history; the page does not invent
those fields or turn references into execution authority. There is no Case list
API implied by this page. Epoch checks, aborts and session teardown suppress
late responses and clear protected content on authority changes.

## Ticket message contribution

The existing detail page adds a message form only after loading a matching Case
under the active project session. It requires both `chat.use` and
`case.contribute`; metadata still independently requires `case.read`. The form
sends the literal message, loaded `generation` and loaded
`expected_objective_revision` to `POST /v1/cases/{case_id}/messages`. It does not
select agents or call AEP provisioning APIs.

An exact HTTP 202, canonical command Location and schema-valid receipt matching
the original Case and generation, with a positive sequence, confirm admission.
Message receipt validation is separate from intake validation: a schema-valid
nullable Run correlation does not prove execution or require an agent. The
current backend's null Run value remains a backend invariant. Explicit receipt
refresh checks the originating command, Case, generation, sequence, workflow
binding, Run correlation and nondecreasing projection version under current
contribution authority. There is no automatic polling or resend.

The project-scoped `case-message` marker is independent of the `case` intake
marker. Unknown responses retain the exact original path, body, idempotency key
and original finite retry window only in the mounted form. A 409, a later denial,
changed metadata or a different response retry window cannot replace that intent
or establish admission. Retry uses the original fences even after an explicit
metadata refresh; the page never silently reopens a sealed ticket. Navigation,
access refresh and teardown discard the protected retry payload while preserving
the shared uncertainty marker. Expiry does not create permission to send under a
new key. Logout and client disposal retain their existing marker cleanup.

The displayed receipt describes command admission and its explicitly read
status. Submitted text is cleared after a validated receipt and is never shown
as persisted conversation history. Application to a conversation, investigation
progress, SIGNAL delivery and full post-seal outcomes require separate evidence.

The runtime generator owner adds the already-public, reference-free `CaseMessage`
root to the existing 160-definition closure, preserving all earlier definitions
and unchanged OpenAPI, declaration and identity bytes. This leaf consumes that
generated validator without changing API routes or schemas. Focused synthetic
HTTP/component checks cover literal Unicode bounds, exact receipt correlation,
original retry identity across changed metadata and 409 responses, independent
markers, explicit reads, permission loss and late responses. Integrated backend
and browser qualification remain separate.

The runtime generator adds the existing `CaseCreate`, `Case` and
`CommandReceipt` roots. An independent client oracle preserves all prior 143
definitions and requires precisely six additional definitions, for 149 at that
change. Later administration roots extend the shared closure to 158 definitions.
No OpenAPI route, DTO, permission or backend implementation changes here.

Focused checks exercise the real session client against synthetic HTTP
responses, including exact status/Location, original retry identity, unknown
outcomes across remount and access refresh, permissions, cancellation, metadata
correlation and deep-link selection. They do not qualify actual ASA admission,
CaseWorkflow registration/start, source authorization, Temporal, agent execution
or a browser journey. Unavailable backend routes are shown as unavailable;
backend and browser results retain separate evidence and source boundaries.
Qualification on newer source and external-provider environments remains open.

## Local browser evidence

A frozen local browser trial now exercises ordinary login through a controlled
issuer, manual Support submission with HTTP 202, explicit receipt and metadata
reads, and reload. A separate forbidden agent_id request returns 422. Independent
database observations verify one durable intake graph with no Run or investigation
and unchanged agent, model, connection and authority records. All 18 cleanup
checks pass. Earlier failed trials remain retained. Controlled issuer setup and
the declared local TLS exception limit this proof: it predates newer Case
authority, Event, journal and administration UI changes and does not qualify
external SSO, Temporal execution or a complete slice.

## Received-message browser evidence

The current frozen ordinary-login/intake/message/receipt/metadata/reload journey
passes with 26 requests, responses and completions. Independent SQL correlates
the actual browser-session message input, unchanged initial START, one pending
SIGNAL at sequence two, next sequence three and five journal rows. No business
message, projection, Event, Run linkage or agent is created. Nineteen independent
cleanup checks and owner absence pass, monitoring joins, and source/runtime/assets
remain exact. Prior C10/source data are fixture prerequisites. This trial does
not claim uncertainty/409/retry handling, Signal dispatch or conversation
application; synthetic controls and later runtime qualification remain separate.
