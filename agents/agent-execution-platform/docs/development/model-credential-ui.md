# Model credential staging UI

The model connection draft panel exposes a separate credential section for an
existing visible tenant or project connection. Tenant visibility uses
`tenant.models.manage`; project visibility uses `project.models.read`. Staging
independently requires the matching `credentials.manage` permission. Project
model-management permission is not required for this action. This slice adds no
credentials-only discovery surface.

## Secret input and dispatch

The field is masked and uncontrolled. The value remains in the password input
until an explicit submission, then the DOM is cleared before validation and
dispatch. It never enters React state, query cache, a retry record, browser
storage, review text or diagnostics. Releasing JavaScript references is not a
memory-erasure guarantee.

This UI supports single-line API keys. Password controls sanitize line breaks,
so multiline paste and drop are rejected before their default browser action,
with a nonsecret message. Single-line whitespace and Unicode are preserved
exactly. No HTML `maxLength` truncates UTF-16 units: validation counts Unicode
code points and checks the 65,536-character and 262,144-byte UTF-8 limits. Lone
surrogates are rejected rather than replaced during encoding. The API's existing
full scalar contract remains unchanged; this masked UI is not a multiline editor.

Submission uses the current connection revision, candidate digest and promoted
credential generation, with a new opaque operation key. A single POST sends the
secret through the existing same-origin, CSRF/contract-bound session client.
There is no automatic retry or saved secret payload. Provider profile approval
and custody selection remain server-owned; the browser selects neither a Secret
destination nor a credential reference.

## Metadata recovery

The existing session owner retains only scoped outcome metadata: original key,
original revision, optional operation ID and safe status. Tenant/project,
connection and principal identities remain separate. Navigation and access
refresh preserve this metadata; logout and client disposal clear it. Current
permission loss hides it and fences requests and late responses.

An explicit status check uses the original-key lookup when the operation ID is
unknown, or the exact operation GET after it is known. Response validation checks
owner scope, connection, original revision, credential operation kind, allowed
state and the canonical relative Location where required. A competing operation
hint does not identify the original submission. Missing, denied, malformed or
foreign responses never authorize resending the secret.

Credential staging requires HTTP 202. Status, current connection detail and
explicit reconciliation require HTTP 200. A different success status leaves
the outcome unconfirmed. Use **Check credential submission** to recover it.

Explicit reconciliation first reads the current connection and uses its current
revision/digest in `ModelConnectionCommand`. Verify its canonical settings digest
and the same credential connection identity before sending. A current detail
failure sends no reconciliation command. The returned operation still belongs
to the original submitted revision. Its status is not copied onto the connection
or used to change active revision, promoted generation or provider qualification.
The panel offers no probe, activation or automatic provider call.

Terminal admitted outcomes retain the local submission barrier. `succeeded`
means staged material only. `failed` and elapsed eligibility time do not prove
custody was released; operator recovery may still be necessary. The public DTO
provides no positive custody-release observation, so this UI does not infer one.
Full page reload loses session-memory correlation and does not discover an
unknown submission. The server's retained-custody checks remain authoritative.
Operator cleanup and reload discovery are outside this slice.

## Metadata disablement and retained custody

Project connection disablement uses model authority and retains earlier credential
outcome metadata. Disabled heads reject fresh staging; original status and
reconciliation remain available with current credential authority. An uncertain
metadata command blocks staging and reconciliation, including after an awaited
detail read, while original status remains readable. The unsent input is cleared
when metadata writes, authority or the connection state make staging unavailable.
See [connection disablement](model-connection-disablement.md) for accepted,
dispatched, staged and uncertain custody outcomes; none implies provider cleanup.

## Verification boundary

An offline Playwright trial exercised the production build at 320, 390, 1024
and 1440 pixels with intercepted responses. It verified a single masked fixture
submission, original-key lookup after unexpected HTTP 200, rejection of a
substituted catalog generation and recovery via an exact status read. It
sent no external request and used no real credential or custody service.

Focused adapter and component tests cover scope/permission separation, exact
Unicode material, pre-normalization paste/drop rejection, safe operation and
Location validation, one-send behavior, uncertain outcomes, current-candidate
reconciliation, terminal barriers and session teardown. Existing model-draft and
federation tests protect neighboring behavior. Component HTTP doubles prove
browser logic, not a deployed Kubernetes cluster, provider credential validity
or end-to-end custody. Actual API/browser qualification is a separate trial.
