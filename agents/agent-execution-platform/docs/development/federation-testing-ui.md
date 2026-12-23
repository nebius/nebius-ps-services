# Federation sign-in testing in Settings

The existing tenant identity-provider Settings page can start an explicit test
of a saved generic OIDC candidate with an unexpired staged client secret. It uses
current tenant federation authority and requires no selected project. Testing
does not activate a provider or change grants, sessions, or active sign-in settings.

**Verify current sign-in** uses the existing login endpoint with the authoritative
session tenant slug and current session provider. That provider can differ from
the candidate being tested. Sensitive reauthentication returns to the existing
home page; the page does not invent a tenant slug, provider, or return destination.

**Start sign-in test** submits the exact saved candidate revision with one original
request key. The existing session uncertainty owner retains only the tenant-scoped
outcome marker. The mounted editor alone retains the original revision/body/key and
advertised retry window. An unknown outcome pauses new tests throughout that
tenant. Reads, denied retries, and expiry never settle the marker. Navigation,
access refresh, and teardown discard editor retry information without recreating
an uncertain command; explicit logout clears the session owner. No full-document
reload recovery or browser-storage persistence is claimed.

Credential expiry is checked again at the explicit Start click. Navigation timing
keeps the wall and monotonic clock observations from before request dispatch;
waiting for a response or current-provider read cannot establish a newer deadline.

An exact HTTP 200 receipt and canonically quoted test Location acknowledge only
the original admission. The redirect must pass runtime validation, a 32768-byte
original UTF-8 bound, absolute HTTPS/authority checks, and rejection of raw control
characters, spaces, DEL, backslash, userinfo, and fragment. The generated OIDC
parameters must occur exactly once and match the saved client, callback, and
scopes. State and nonce remain opaque. OIDC request overrides are rejected.
The retained URI schema requires ASCII serialization; Unicode query values use
percent encoding. Raw Unicode URLs are rejected without normalizing their bytes.
Unrelated approved endpoint parameters remain unchanged. The producer owns
endpoint approval; the UI has no independent host allowlist or endpoint projection.

A historical receipt may be valid after its URL expires. Acknowledging it neither
renews cookie eligibility nor proves a passing test. After acknowledgement, a fresh
authorized provider read must match the original saved candidate before the page
offers **Continue sign-in test**. Only that explicit link can navigate; receipt
arrival, reads, retries, and denied requests never navigate. Expiry, a changed
candidate, browser lifecycle events, or lost authority remove the URL. A failed
current-provider read unloads the editor. The server still enforces the original
test/session/candidate bindings at callback.

The test callback's producer returns to the fixed, canonically quoted tenant-ID
identity-provider Settings route. A fresh authorized read reports only **Current
candidate has a passing test** or **No current passing test**. There is no attempt
status DTO, test-ID/receipt-ID equivalence, or automatic restart. Activation is a
separate explicit command after a current passing test.

## Activating saved settings

**Activate tested settings** reviews the saved candidate independently of unsaved
form values. It first reads the current provider and requires every displayed
saved field, receipt and credential generation to remain exact. Changed settings
require another explicit review. The command carries candidate revision, nullable
active revision and the public test receipt ID; equal revisions do not make a
new credential generation active. IDs use the contract's Unicode scalar bounds
and existing canonical URI quoting. The server owns current sensitive authority,
original test-session eligibility, expiry, consumption and publication.

Only HTTP 200, the exact canonical provider resource Location, and a complete
matching publication acknowledge activation. State becomes active, the active
revision becomes the submitted revision, staged credentials become verified, and
an initially absent first activation timestamp is supplied. Other frozen fields
must remain exact. Existing first activation timestamps cannot change. Historical
acknowledgements remain valid after their original credentials expire; a separate
fresh read supplies current status, never the old command response.

The shared principal/tenant federation-write marker pauses this client's new
federation draft, credential, test, activation and disablement writes. Authorized reads remain available. Only
the mounted command can retry its exact original path, body and key within the
original advertised window. Retry responses do not extend that window. Reads,
denial, expiry, navigation and remount do not settle uncertainty or reconstruct a
command. Explicit logout and client disposal keep their existing clearing rules.

Activation revokes all sessions using the target provider, including the caller
when applicable. A valid receipt resolves its own marker before local access is
cleared. Foundation retains only a safe sign-in message and target link, above
the editor's teardown. Its captured session and access generation reject late
handoffs after refresh, project selection, logout or unmount. Actual 401/403
responses deliver their reason through the existing teardown callback before
query cancellation can obscure the error. A preflight denial reports that no
activation was sent and creates no marker; a denied dispatched command remains
unconfirmed. A validated receipt followed by denied current-state read stays
confirmed. Clearing access does not clear unrelated uncertainty markers.
An authentication-loss handoff does not re-enter the transport's in-progress
clear operation; each teardown runs once. Confirmed self-activation clears local
access explicitly because its successful response has not already done so.

Self-activation clears local session, project, selection, receipt and editor
views immediately. It does not send logout or bootstrap requests. The explicit
**Sign in with this provider** link uses the captured authoritative tenant slug,
target provider and ordinary login purpose through the existing same-origin
endpoint. It never invokes sensitive reauthentication or navigates automatically.
An unconfirmed target may be unavailable; configured-provider sign-in guidance
remains visible. A new login freshly bootstraps access and never resumes the old
activation command.

The focused adapter and component tests use synthetic HTTP responses through the
real session client. They cover exact status/Location, candidate parameters,
unsafe URLs, original-key retries, expired receipt acknowledgement, current-detail
refresh, uncertainty across navigation, lifecycle events, permission changes,
logout, and absence of implicit navigation. Activation controls additionally cover
full publication matching, same-revision rotation, saved-versus-unsaved review,
retained uncertainty, actual query cancellation on access denial, parent teardown
and stale handoffs. These are synthetic response tests, separate from the
producer's actual TLS/PostgreSQL checks and from an actual browser/issuer trial.

[Reviewed disablement](federation-disablement.md#identity-provider-settings) uses
the same session barrier. Beginning that command invalidates any retained sign-in
test continuation; a prior redirect does not bypass an unresolved federation write.
