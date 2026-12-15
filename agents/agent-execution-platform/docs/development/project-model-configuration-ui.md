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

Responses are validated against the generated public runtime contracts.
The adapter also rejects unsafe path identities, scope mismatches, unsafe integer
values, duplicate page entries and invalid continuations. List requests ask for
50 entries. List and detail require HTTP 200. The environment stays fixed
for a configuration. Its digest and settings must agree at the same revision.
A changed revision, state, active predecessor or credential generation in the
list pauses fresh edits and operations until you refresh current detail.
Disabled or revoked configurations stay closed if an older draft reappears.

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
activation or agent-model-selection controls. Local validation below uses the
saved candidate, separately from unsaved form fields.

Unavailable model settings and caching read **Not checked**, without invented
options or defaults. A verified `not_applicable` cache projection reads
**Not applicable**. Saving a draft does not qualify capabilities, activate the
candidate or make it eligible for agent model selection.

The read-only summary uses the server's cache projection. It gives a bounded
explanation for an unavailable option. A ready projection shows its default
and any alternatives, with reuse and cost guidance. Ambiguous choices or a
missing default keep the summary unavailable. An administrator cannot
change policy here. Active choices used in local tests are synthetic.

## Save receipts and uncertainty

Each submission is sent once. **Retry exact configuration save** is an explicit
action that retains the same path, body, idempotency key and expected revision.
It requires the existing session client's server-derived retry window. Expiry is
checked again at the click; page lifecycle changes invalidate retry permission.
An earlier deadline on any retry shortens the window. A missing or unusable
deadline stops retries. There is no automatic resend or browser persistence
of the pending request.

Only HTTP 200 can confirm a draft save. Check the exact environment, submitted
settings, next revision and sole initial blocker. A new configuration has
no active revision or credential generation. A revision receipt must preserve
both observed values, including an existing protected generation. The API
owns the source pins used in the candidate digest. The editor compares that
digest with subsequent reads of the same revision.

A successful replay may describe an older immutable saved revision. The panel
reports that saved revision separately and fetches authoritative current detail
before allowing another edit. It constructs the detail path from the validated
configuration ID; a `Location` response header is not required. A failed or stale
current-detail read keeps editing paused. Repeated read failures cannot lower
the saved revision required to resume. A conflict requires current detail
before another submission.

An unconfirmed create or revision save leaves a distinct opaque `model-configuration` marker in
the existing session client. Navigation and access refresh preserve that marker
while clearing editor-local payload and retry key. Matching list rows, a missing
record, an expired retry window or a later denial do not prove the original
save failed. A fully validated exact success resolves only its own marker,
including a late success after the original editor has left. Stale results never
populate another view. Initial definitive admission or validation rejection can
release its own marker; later retry rejection cannot. Sign-out, client disposal
or a full page reload ends the in-memory session guard. There is no operation-key
lookup or durable recovery interface in this increment.

## Saved configuration validation

Validate a saved model configuration through the existing local validation API.
The command binds its saved revision and candidate digest, using current read
and model-management permissions. The backend additionally enforces any original
credential-management requirement. The browser does not infer that requirement
from displayed provider metadata.

A successful operation confirms local validation only. It does not contact the
provider, qualify model capabilities, publish configuration or activate a model
or agent. The saved head, settings, active revision and credential generation
stay unchanged; unavailable capability views remain **Not checked**.

The panel checks the exact operation identity, scope, revision, digest and
terminal result before displaying success. Refreshing the operation uses its
validated status route and never resends the command. A historical receipt does
not replace current configuration detail or authorize another edit.
Refreshing detail in the same editor retains an outstanding validation or
disablement command for its original revision. A newer revision needs its
own review and checks.

Local validation shares the existing configuration uncertainty barrier with
saves and disablement. An unknown outcome blocks fresh commands across
navigation. An explicit retry uses the original path, body and key within the
original server-derived window; later responses cannot extend that window.
Missing data, expiry or later denial does not prove the original command failed.
Permission, session and project changes clear view-local data, while the existing
session owner retains unresolved command custody.

## Reviewed draft disablement

Select **Review draft disablement** on a saved never-active candidate. Review
its saved revision, candidate digest and retained-history impact, then explicitly
confirm. Unsaved editor fields never enter the command. The control validates
HTTP 202, the complete terminal operation and its canonical same-origin status
Location. **Refresh disablement operation** reads that immutable operation and
never resends the command. See [draft disablement](model-configuration-disablement.md).

An unknown disable outcome shares the session's `model-configuration` barrier:
fresh creates, revisions and disable commands remain paused across navigation.
Only the mounted editor holds the original body/key for an exact retry within
the original server window. A later retry response cannot extend that lifetime;
lifecycle changes invalidate it. Initial definitive denial may release only its
own marker; a denied retry cannot resolve an earlier uncertain result.

A validated terminal receipt fences prior detail/list reads and cache request
deduplication before fetching the current head. It immediately makes the bound
candidate non-editable. A same-revision stale draft projection cannot reopen it.
Active predecessors, disabled heads and revoked heads expose no fresh disable.

## Verification boundary

The adapter, component and session tests cover permission and scope denial without
requests, both product pages, bounded pagination, unsafe IDs, numeric bounds,
unavailable capability labels, exact save/CAS, historical receipts, current-head
refresh, lost responses, expiry, navigation, access refresh, logout and stale
responses. UI unit tests use a declared fetch fixture through the real session
client. An offline Playwright trial at 320, 390, 1024 and 1440 pixels used
intercepted responses to verify exact retry after HTTP 202, a preserved
credential generation, rejection of a substituted environment and the pause
after a newer listing. These results cover the editor only. Live HTTP,
PostgreSQL and provider behavior require separate evidence.

Run focused checks from `frontend`:

```sh
npm test -- src/ModelConfigurationDrafts.test.tsx \
  src/ModelConfigurationValidation.test.tsx src/ModelConfigurationDisable.test.tsx \
  src/lib/__tests__/model-configurations.test.ts \
  src/lib/model-configuration-operations.test.ts src/lib/session.mutation.test.ts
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

Saved-revision validation has a separate frozen browser/API/PostgreSQL trial.
After changing an unsaved field, one keyboard-activated validation sends only
the authoritative saved revision and digest. Its exact HTTP 202 receipt and
canonical operation Location pass validation; a subsequent operation GET returns
the same immutable receipt without another command. Independent SQL proves one
new local validation operation and idempotency receipt, no send claim, and
unchanged heads, revisions, credentials, qualifications, publication records and
agent definitions. The draft and Not checked labels remain. All 1,631 frozen
source/build inputs remain unchanged; 390px layout, empty Web Storage, no page
errors, browser closure and exact fixture resource cleanup pass.

This trial uses real API login and a synthetic signed HTTPS issuer bridge during
fixture setup; identity-provider routing is not an acceptance claim. Two earlier
attempts failed before the SQL baseline because that synthetic redirect was not
resolved; both failed results and cleanup evidence are retained. The final
validation workflow intercepts no product requests or results. Focused frontend
checks pass 166 cases and the production build. Native backend checks pass 32
cases initially and the remaining expiry-lock case after correcting its fixture
activity deadline; the original failure remains retained. These are local
validation results, not provider qualification, activation or full S091 acceptance.
