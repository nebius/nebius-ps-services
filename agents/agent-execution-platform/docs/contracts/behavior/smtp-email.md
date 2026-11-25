# SMTP setup wizard and governed email

Active design revision 2026-11-25, based on Edition 1.41. Design-only; all runtime qualification is not-run.

## Administrator journey

The Admin connection wizard selects consuming project/provider, destination
host and TLS mode, authentication, sender and recipient policy, then a handshake
test, optional separately approved harmless email, review and activation.
Use existing connection create/verify/enable/disable and generation CAS APIs;
`ServiceTarget.kind=smtp` requires `SmtpSubmissionProfile`. Configuration changes
require integration management; credential/destination identity changes also
require credential management. No Gmail or Microsoft Graph API is required.

Supported authentication is password, app password, renewable OAuth or explicitly
expiring pasted token. Store secrets only through the existing protected secret
enrollment owner; configuration contains SecretRefs. SMTP PLAIN/LOGIN requires
verified TLS. XOAUTH2 and OAUTHBEARER are distinct mechanisms, not interchangeable
labels. Provider presets declare actual SMTP scopes, grant type and refresh
support. An expiring token without refresh authority stays explicitly expiring.
Google SMTP OAuth uses the broad mail scope; app passwords depend on account
policy and two-step verification. Microsoft recommends OAuth; do not claim
SMTP AUTH Basic is already universally removed based on an obsolete timeline.

## Transport and destination policy

Port465 uses implicit TLS; port587 requires STARTTLS, followed by EHLO again.
Require TLS1.2 or newer, certificate-chain and hostname validation. Reject absent
STARTTLS, downgrade, alternate-port/plaintext fallback or an unauthenticated
relay default. Resolve and pin actual peer under the destination policy; deny
loopback/metadata and DNS rebinding. Private SMTP is permitted only with an
explicit approved network zone and trust profile. No MX autodiscovery.

Handshake verification sends EHLO/TLS/AUTH/QUIT only. It never sends MAIL, RCPT or
DATA. A result binds configuration, credential and authorization generations;
stale completion cannot activate new settings. The optional test-email proposal
creates fixed harmless MIME for normal review/approval. A separate test command
dispatches that exact approved action and returns its durable ActionView/status
link. Credential-admin authority alone cannot send or disclose email.

## Review and effect boundary

Freeze MIME bytes before approval, including Date, Message-ID, visible From,
Reply-To, body and attachments. Strip Bcc headers; separately bind envelope
MAIL FROM plus complete To/Cc/Bcc recipients. Reject CRLF/header injection,
unsupported SMTPUTF8, oversized message/attachments, disallowed recipient or
sender and altered digests. Approval binds profile, connection/credential/policy
generations and current disclosure evidence. Sender identity does not imply
the SMTP server will deliver to an inbox.

Use the existing ActionProposal/ActionView/approval/effect ledger. Scheduled
notifications use `StandingEmailAuthorization` with exact template, sender,
recipient and classification digests, finite count/bytes/rate and expiry.
Revocation or drift blocks new effects. Per-attempt journals do not create a
second action authority or refill quotas.

## Submission and ambiguity

Use bounded synchronous Python `smtplib` in a Temporal synchronous Activity or
bounded executor, never a FastAPI event loop or workflow thread. Disable automatic
effectful Activity retries; enforce socket, phase and total attempt deadlines.
Persist attempt before any possible effect. MAIL followed by all RCPT commands
precedes DATA; any refusal causes RSET/close before DATA, with zero partial send.
Initial profile excludes BDAT/CHUNKING. Persist submission_started before DATA.

A final positive DATA reply means `accepted_by_server`, never `delivered`.
Disconnect/crash after possible acceptance becomes `outcome_unknown`; do not
automatically resend. Message-ID is not an idempotency key. Known final refusal
can permit a separately authorized bounded retry after worker quiescence and
ledger reconciliation. QUIT failure after observed success preserves acceptance.
Cancellation cannot unsend mail and cannot prove a timed-out thread stopped;
the owner must observe exact worker/socket quiescence before another attempt.

Show sanitized status and reason codes without SASL, credentials, message bodies
or recipient lists in logs. External outage notifications need independently
operated contact authority and a path that survives the failed AEP dependency.

## Contract and qualification mapping

The [domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), [protocols](../protocols.json), [data ownership](../data-model.json) and [permissions](../human-access.json) define the machine-readable boundary.

### SMTP configuration and effects

First implementation owner: `W-06`; authoritative component: `effects`.

- **SMTP-01 — Wizard and credential generations:** Complete admin scope, destination/TLS, auth, sender and handshake steps. Secrets stored only in secret store. Test completion binds configuration/credential/authorization generation; stale callback cannot activate or overwrite newer generation.
- **SMTP-02 — TLS and destination controls:** 465 requires implicit TLS; 587 requires STARTTLS and post-TLS EHLO. Reject absent STARTTLS, wrong chain/hostname, downgrade/port fallback, metadata/loopback or DNS rebinding; private SMTP requires explicit approved network/CA. No AUTH before verified TLS.
- **SMTP-03 — Authentication mechanisms:** Password/app-password PLAIN/LOGIN only over verified TLS. XOAUTH2 and OAUTHBEARER profiles encode distinct SASL exchanges/scopes. Expired pasted token fails and is never portrayed as refreshable; no unauthenticated relay default.
- **SMTP-04 — Handshake versus email test:** Verify connection observes EHLO/TLS/AUTH/QUIT and no MAIL/RCPT/DATA. Explicit test-email needs current effect/disclosure approval and fixed harmless content; credential admin alone cannot send.
- **SMTP-05 — Frozen MIME and envelope:** Approval digest binds exact MIME bytes (Date, Message-ID, From, Reply-To, attachments), envelope MAIL FROM and all To/Cc/Bcc recipients, profile/credential generations and policies. Strip Bcc headers, reject CRLF injection and changed digest before dispatch.
- **SMTP-06 — All-recipient admission:** Issue MAIL then all RCPT commands before DATA. Any recipient refusal triggers RSET/close and zero DATA; no partial send. Recipient policy and size/SMTPUTF8 limits checked before attempt; initial profile forbids BDAT.
- **SMTP-07 — Accepted versus unknown delivery:** Final positive DATA completion records accepted_by_server, never delivered. Disconnect/crash after possible DATA acceptance becomes outcome_unknown and cannot auto-resend. Message-ID is not dedup. QUIT failure after observed final success preserves accepted_by_server.
- **SMTP-08 — Activity retry and cancellation:** Bounded synchronous smtplib runs off event/workflow threads with socket/phase/total deadlines. Temporal retry disabled for effectful submission; persisted journal and independent worker quiescence prevent overlap. Cancellation after possible send reconciles unknown rather than declaring no effect.
- **SMTP-09 — Standing authorization and quotas:** Expired/revoked/changed sender, recipient, template, classification or connection policy rejects standing authority. Per-message/recipient/rate/total byte/count quotas commit in existing effect ledger; retry never replenishes quotas.
- **SMTP-10 — Outage alert independence:** External watchdog alert route operates when app/API/database or Grafana control path fails using independently held limited contact authority; no shared failed dependency falsely proves alert delivery.

All cases are specified in [acceptance](../acceptance.json), assigned exactly once in [implementation](../implementation.json), and remain **not-run**. Current primary-source evidence and alternatives are in the [research register](../research/design-closure-2026-11-25.md).

## Admin test authority

The proposal request names the consuming project. Server validation creates a narrow ConnectionTestBinding with the current user lease, connection/configuration/credential/authorization generations and finite expiry. ActionProposal.authority_kind=connection_test reuses existing approval/effect owners with no task or Run. It permits only one harmless frozen template/recipient under explicit human disclosure approval; it cannot authorize general mail or agent work. Status access rechecks current binding and originating scope.

## SMTP authentication closure

SMTP connections are project-owned even on tenant administration routes. ProviderAuthenticationProfile, IntegrationProfile and connection modes must match: smtp_password→password, smtp_app_password→app_password, smtp_expiring_token→expiring_token; OAuth uses its separately qualified service/delegated profile. Active/renewing modes require promoted SecretRef/generation, verified subject/ownership and test timestamp. Nested password/token SecretRef must equal the promoted credential exactly; no second pointer or refresh claim. Reserved draft handles are not active. A mismatched mode, generation, ownership, mechanism or expiry rejects before activation/dispatch.

## Task-free approval decision

Existing approve/deny endpoints return200 ActionView for stored connection_test authority after a local versioned approval/action/audit/idempotency transaction. They require the same explicit human disclosure eligibility and do not create a Run, command workflow or mail dispatch. The separate test-email command claims that approved action once; get_action exposes its current authorized state. Ordinary task/access-provisioning approvals retain their declared202 CommandReceipt. The browser follows the actual response schema.

## Standing authorization and typed notification wiring

`WorkAuthorizationCreate.email_grants` is explicit consent for reviewed, frozen
envelope/template/classification and connection/profile/credential generations,
finite count/bytes/rate and expiry. Nonempty grants additionally require
`approval.decide`, current original-user connection/source/disclosure rights and
any review required by policy. The API issues subordinate
`StandingEmailAuthorization` records atomically with their parent. The existing
parent revocation fences all subordinate grants; expiry cannot exceed the parent.
`get_work_authorization` reloads this authority for its authorized originating user.

Automation settings/revisions bind the exact subordinate ID/revision, or use null
references when notifications are off. Workers call `ensure_automation_notification`
for a stored occurrence event. C-13 derives and freezes the sanitized MIME and
`EmailProposal`, deduplicates the committed RunEvent sequence and emits
`EmailNotificationIntent`. Existing `notification_send` service effects consume
that protected intent, recheck current authority and atomically reserve existing
effect quotas with their ServiceEffectIntent before dispatch. Preparation creates
no effect or reservation. Workers cannot choose recipients, payload or principal.
This path never makes notification delivery part of Run success.

`native.smtp.send.v1` registers the proposal and receipt manifests for ordinary
task actions and harmless connection tests. Existing `EffectReceipt` resolves the
protected `EmailSubmissionReceipt` artifact. SMTP handshake verification returns
`AdminOperation.smtp_test_receipt`; terminal SMTP operations require that typed
receipt. Neither a handshake nor server acceptance proves inbox delivery.
