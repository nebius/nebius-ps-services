# Project model configuration editor

The AEP project page contains the model configuration panel. ASA Support uses
its dedicated ticket page and does not mount this authoring editor.
It lists saved candidates, reads current detail and saves explicit draft intent
through the existing session client. The backend workflow is documented in
[Project model configuration drafts](project-model-configurations.md).
No additional route, transport, dependency or editor framework is introduced.

## Scope and permissions

The panel requires an active session and an exact principal, tenant and selected
project. Reads require `project.models.read`; creation and revision require
`project.models.manage`. These permissions are independent. The server determines
whether a changed effective binding additionally requires
`project.credentials.manage`; the form does not infer that from display metadata.
An unavailable or suspended project exposes no model configuration content.
The area overview makes no model configuration requests.

Responses are validated against the four generated public runtime contracts.
The adapter also rejects unsafe path identities, scope mismatches, unsafe integer
values, duplicate page entries and invalid continuations. List requests ask for
50 entries. Current detail cannot replace an observed newer revision, and a
changed candidate digest at the same revision is rejected.

## Authoring

Select **New model configuration**, supply the environment and connection,
provider and model references, provider revision, a purpose and all three limits.
References are operator supplied; there is no public approval catalog. Purposes
are general, code, investigation, decision, troubleshooting, judging, review and
verification. Numeric fields begin blank and accept exact nonnegative safe
integers; output tokens and deadline must be positive. Limits are requested
ceilings, not evidence of model support.

Review the fields, then select **Save model configuration draft**. Creation sends
null connection-grant and cache-policy values. Revision keeps the environment,
existing grant and cache policy, and sends the current `expected_revision`.
The form offers no cache-policy, reasoning, temperature, recommendation,
validation, activation or agent-model-selection controls.

Unavailable model settings and caching read **Not checked**, without invented
options or defaults. A verified `not_applicable` cache projection reads
**Not applicable**. Saving a draft does not qualify capabilities, activate the
candidate or make it eligible for agent model selection.

## Save receipts and uncertainty

Each submission is sent once. **Retry exact configuration save** is an explicit
action that retains the same path, body, idempotency key and expected revision.
It requires the existing session client's server-derived retry window. Expiry is
checked again at the click; page lifecycle changes invalidate retry permission.
There is no automatic resend or browser persistence of the pending request.

A successful replay may describe an older immutable saved revision. The panel
reports that saved revision separately and fetches authoritative current detail
before allowing another edit. It constructs the detail path from the validated
configuration ID; a `Location` response header is not required. A failed or stale
current-detail read keeps editing paused. A conflict requires current detail
before another submission.

An unconfirmed create leaves a distinct opaque `model-configuration` marker in
the existing session client. Navigation and access refresh preserve that marker
while clearing editor-local payload and retry key. Matching list rows, a missing
record, an expired retry window or a later denial do not prove the original
create failed. A fully validated exact success resolves only its own marker,
including a late success after the original editor has left. Stale results never
populate another view. Initial definitive admission or validation rejection can
release its own marker; later retry rejection cannot. Sign-out, client disposal
or a full page reload ends the in-memory session guard. There is no operation-key
lookup or durable recovery interface in this increment.

## Verification boundary

The adapter, component and session tests cover permission and scope denial without
requests, both product pages, bounded pagination, unsafe IDs, numeric bounds,
unavailable capability labels, exact save/CAS, historical receipts, current-head
refresh, lost responses, expiry, navigation, access refresh, logout and stale
responses. UI unit tests use a declared fetch fixture through the real session
client; they do not prove live HTTP, PostgreSQL, browser or provider behavior.

Run focused checks from `frontend`:

```sh
npm test -- src/ModelConfigurationDrafts.test.tsx \
  src/lib/__tests__/model-configurations.test.ts src/lib/session.mutation.test.ts
npm run typecheck
npm run build
```

The separate frozen production-browser trial passes real local HTTPS/API and
PostgreSQL create, list, detail, revision and reload. Exactly two browser saves
produce one draft head, two immutable revisions and two receipts. Independent
read-only SQL verifies exact settings, source pins, candidate and request digests,
null active/credential fields and unchanged prerequisite connection, authorization,
audit/outbox and the declared execution tables. Unknown capabilities remain
unavailable. All 957 source files and three built assets remain unchanged; the
390px layout, empty browser storage, no page errors and exact owned cleanup pass.

The identity setup uses a synthetic signed issuer and an injected outbound
transport/resolver. Only static assets are fulfilled by the browser harness;
application API requests reach the real service. This is local inert persistence
proof, separate from external identity-provider networking, model qualification,
activation, execution, deployment and complete accessibility acceptance.
