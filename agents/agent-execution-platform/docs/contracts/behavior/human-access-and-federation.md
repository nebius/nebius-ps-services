# Human access and federation

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

## Scope and ownership

This is the normative human authentication, federation and session contract. The [IAM architecture](identity-and-access-management.md) owns the cross-system scoped authorization model. It implements the selected design in specifications and synthetic checks only; no portal, identity provider, directory account or credential is deployed. [Human access catalog](../human-access.json) owns the permission vocabulary and built-in access roles. [Domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), [protocols](../protocols.json) and [data model](../data-model.json) own their respective interfaces. [Research](../research/human-access-evidence.md) distinguishes upstream facts from product decisions.

Reuse the React frontend, FastAPI API, deterministic policy owners and application_db. No identity broker, model call, agent framework or additional database is introduced. Application tenants are organization partitions; an Entra directory is an external authentication authority, not an application tenant ID. Each tenant can activate multiple approved OIDC connections. Use a dedicated client registration per application tenant, environment and connection; Entra connections use an explicitly configured directory. No shared multitenant registration or identity broker is introduced.

Company-neutral onboarding connects directly to the selected approved OIDC IdP. Qualify the generic OIDC reference profile and local emergency recovery; qualify Entra separately when selected. Nebius is one deployment example, never the product human authentication authority. The [administrator guide](federation-onboarding.md) owns setup and the [current research register](../research/design-closure-2026-11-25.md) distinguishes provider facts from pending runtime evidence.

| Authority | Owner and allowed writer |
| --- | --- |
| Fixed permission keys and built-in human role definitions | Product release; human-access.json. These are not agent personas or tool grants. |
| Tenants, users, groups, custom access roles, memberships and role assignments | application_db; authenticated deterministic identity/access API. |
| Tenant federation drafts, tested revisions, active head and credential metadata | application_db; dedicated identity administration operations. This is an explicit exception to private-Git desired configuration. |
| Provider host/cloud allowlist, public origin, bootstrap/recovery policy and deployment ceilings | Private deployment configuration, verified by existing compiler/lifecycle owners. Tenant admins cannot change them. |
| Usable client credentials, local MFA seeds and bootstrap material | Existing protected Kubernetes Secret custody. Password/recovery-code verifiers are one-way hashes in the identity database; never plaintext. |
| Current denials, epochs and recovery high water | Existing independently recoverable denial journal and application identity owner. Neither rollback nor JIT can erase them. |

Remove global `ServiceBinding.kind=oidc`; there is one canonical tenant-connection path. Capability editors cannot change federation, bootstrap or issuer trust. Git exports of identity state are not activation inputs. Changes to platform trust constraints must fence incompatible active connections; they cannot silently replace their settings.

## Tenant and identity lifecycle

Platform administrators create a tenant with immutable ID and unique display slug. Tenant suspension fences every dependent session and user-authorized dispatch. Tenant deletion and public tenant self-registration are out of scope. `/t/<slug>/login` selects an organization without listing other organizations. The backend binds the resolved tenant, active connection revision, redirect, browser, state, nonce, PKCE verifier and purpose into a finite, single-use login transaction. An email hint does not select an authority.

After successful OIDC validation, atomically upsert an internal user and external identity link using `(tenant_id, identity_provider_id, issuer, subject)`. Exact issuer and subject are immutable identity components. Entra additionally validates configured directory and immutable object identity; generic providers do not invent Entra fields. One link resolves to one user; concurrent callbacks cannot create duplicates. Display name and email may update, never identity, groups, roles or suspension. Do not merge accounts by email or accept a caller-supplied user ID. A person in two application tenants has independent records. Replacing a directory creates a new provider identity and new pending users; old groups are not carried across.

The first ordinary SSO creates an `enabled` user with derived access state `awaiting_assignment`, no groups and no task permission. The waiting screen exposes only their own status and safe instructions. An enabled user with at least one nonempty effective grant is `active`; removing all grants returns them to awaiting assignment. Explicit user/tenant suspension wins over both states and survives later sign-ins. Tenant admins can inspect pending users, assign existing users to groups, suspend/re-enable them and revoke sessions. No ordinary manual user creation or email invitation is required in V1.

Provider `groups`, `roles`, email domain and directory administrator claims never grant portal permissions. Directory group mapping, SCIM, native SAML, ordinary local users and automatic cross-provider linking are deferred. Independently qualified OIDC providers are in scope. Entra enterprise-app admission assignments remain an independent upstream login gate.

## Human roles and privilege boundaries

Groups are flat and owned either by the tenant or by one application project. Membership and role assignment are separate records; AccessRoleAssignment names a group, role and explicit tenant or project scope. Role permissions combine additively; no inheritance, negative role rules, wildcard permission keys, arbitrary expressions, nested groups or ordinary direct user-role assignments. [Catalog](../human-access.json) defines eighteen built-in roles. The original eight remain below; eight focused project roles and the separate Tenant Model Administrator and Tenant Credential Administrator complete the [exact IAM role matrix](identity-and-access-management.md#permission-and-role-catalog):

| Role | Scope and authority |
| --- | --- |
| Platform Administrator | Explicit local operator principal; tenant creation, recovery and existing deployment/environment administration. Not assignable to tenant groups. |
| Tenant Administrator | Own tenant identity, groups, roles, federation and mandatory tool foundations. Does not imply User, Agent Administrator or access to conversations. |
| Agent Administrator | Tenant-owned capability/connection inventory and approved configuration changes; never shared resources, new tool authority or review bypass. |
| Project Creator | Tenant grant to create a project within aggregate tenant quotas. |
| Project Administrator | Own project groups, allowed project grants and project administration; no implicit content access. |
| User | Project-scoped support tickets and admitted investigations; own or explicitly shared objects subject to source/action policy. AEP Run and agent authoring roles remain separate. |
| Approver | Eligible exact proposals for which object/source access and independent-approval policy also pass. |
| Auditor | Tenant security/administration metadata, excluding conversation/evidence bodies and credentials. |

Tenant administrators create custom roles from the catalog's `custom_assignable` permissions. Identity/RBAC administration and platform powers are reserved built-ins. Tenant administrators manage tenant-owned groups and tenant grants. Project administrators manage only their project-owned groups and allowed project-scoped assignments; they cannot edit tenant groups, tenant roles, role definitions, federation or platform policy. Custom roles cannot mint reserved administration powers. Project creation atomically records a project administrator group, creator membership with matching initial membership-revision metadata, and separate ProjectAdministrator and User assignments; retries never recreate removed membership or reseed removed grants. Existing memberships without revision metadata are not automatically backfilled. Platform operators configure the first federation through the explicit `/v1/platform/tenants/{tenant_id}/identity-providers/` bootstrap/recovery facade, requiring recent local password plus MFA, `platform.recovery.manage`, a selected tenant and audited reason. It calls the same identity owner and draft/test/activate protocol without impersonating a tenant user. Platform operators establish the first tenant-administrator group membership after that person's ordinary JIT login. This explicit bootstrap/recovery operation is separately audited and never creates an SSO principal from typed email. Local operator grants are a protected installation authority, not an exception exposed by tenant role APIs.

The catalog and OpenAPI bind every human operation to explicit permission keys and all/any matching. Only own-session/channel-link operations, preauthentication and the origin-authorized command receipt have empty static permission sets; no business endpoint defaults to allowing an unmapped operation. Command receipts require the original actor and current originating-operation permission/policy from the immutable admitted Command, so Approver-only and cancel-only roles can poll their own receipts without reading cases. Case creation needs `chat.use`; ordinary messages and reopen retain their Case contribution/source checks without `task.start` merely to persist ticket state. Actual investigation admission additionally needs current `task.start` and admitted Case authority. Ordinary messages do not admit execution. Approvers may fetch only an eligible exact proposal without obtaining general case access.

The [ASA/AEP boundary](asa-aep-api-boundary.md) keeps support User capabilities
separate from AEP Run Operator and Project Agent Administrator grants. The ASA
backend calls AEP with a distinct registered service identity and the stored
investigation command; it never fabricates a browser session or human lease.
The private mTLS listener requires certificates and a narrow operation allowlist,
while the browser listener keeps session/Origin/CSRF controls. The existing
protected operator registrar enrolls an externally supplied approved-CA
certificate, not a new issuer. Runtime checks registration scope, generation,
expiry and revocation plus current invocation authority on every request.
For human-triggered work retain the original human, current lease and Case/source
rights; service identity cannot renew an expired lease. An autonomous invocation
needs the separately qualified finite WorkAuthorization contract, not connector
ingestion authority. No service credential is exposed to the browser.

Each request, stream event/page, protected artifact download and workflow/effect boundary checks current tenant/user status, governance or selected-project permissions, tenant and project authorization revisions, object ownership/sharing, source/audience rights and existing policy. The browser receives separate governance_permissions and optional explicit project_permissions projections for rendering; it is not an authorization token. Resource IDs and path tenants are cross-checked against the session. Project data uses tenant/project-qualified foreign keys; tenant governance retains tenant-qualified keys. Both use row-level security under non-owner/no-BYPASSRLS application identities; transaction-local context is reapplied on retry.

Existing `/v1/admin/` capability routes remain environment-operator routes. Tenant Agent Administrators use the separate `/v1/tenants/{tenant_id}/agent-administration/` facade, which pins tenant governance ownership before calling the same deterministic owners. It cannot forward arbitrary admin paths. Project credential/integration routes require the corresponding model/integration/credential/agent category grants and explicit project context for create/list; resource IDs and OAuth transactions retain immutable project ownership. Tenant Agent Administrator alone cannot manage a project credential. Shared bindings are read-only or unavailable there; new capability/credential authority still follows private-configuration review. Platform operators require an explicit authorized environment selection. Neither human role replaces agent RoleBinding, workload credentials, task scope, budgets or action approval.

Membership/role/status changes serialize on the tenant authorization guard, atomically commit audit, epoch and denial/outbox state, and invalidate projections. Use expected revisions and standard scoped idempotency. No network operation occurs under database locks. Last-administrator checks include indirect group/role edits, suspension and concurrent removals; preserve a usable tenant administrator or the independently qualified local platform recovery route. Platform local-account changes serialize on a separate platform guard and cannot remove the last enrolled, enabled operator. Platform operations do not use fabricated customer tenant IDs or bypass tenant RLS for ordinary data.

Deleting a project access group retains historical Case audience projections but
invalidates their live eligibility through the existing authorization epoch and
current group checks. The projection cannot prevent ordinary authorized deletion
or recreate access. Its publisher validates the live tenant/project/group at every
publication; the database enforces that write-time join under the same tenant
guard. See [audience lifecycle](asa-aep-api-boundary.md#audience-snapshot-and-source-grants).

## Local administrator bootstrap and recovery

The privileged installer consumes a one-time protected bootstrap bundle through a Secret reference, never chart values, command-line passwords or Git. The operator enrolls a local username, password and TOTP second factor through this restricted installation ceremony before the account can administer anything. Bootstrap state permits enrollment only. The product hashes the password using a maintained Argon2id implementation and recovery codes individually, stores the MFA seed in protected Secret custody, and consumes bootstrap authority once. The enrollment bundle/recovery codes are disclosed once only through the protected operator output; ordinary portal APIs never return them. Multiple separately enrolled local operators are supported through the same authenticated, audited lifecycle ceremony, not a public registration endpoint.

The portal's local login is explicit and independent of Entra availability. A same-origin preauthentication transaction supplies a browser-bound CSRF challenge; password verification advances to MFA, and a fresh valid TOTP or single-use recovery code completes login. Generic errors, bounded account/IP throttling, constant-time verifier checks, replay-resistant TOTP counters and transaction expiry apply. First-factor success never issues a privileged session. Successful completion rotates into the existing opaque session cookie. Never log authentication request bodies or cache password/code-bearing idempotency responses.

Local operator sessions expire after one hour, with a 15-minute idle limit. Require password plus MFA reauthentication within five minutes for platform recovery or federation activation. A recovery-code login is restricted to second-factor recovery until MFA is re-enrolled through the protected ceremony; consume the code atomically and revoke other sessions. There is no email-only reset. Protect backup availability of MFA custody and the independent recovery authority; document and qualify recovery without Entra. Tenant SSO admins use organization-enforced MFA/Conditional Access and recent OIDC reauthentication for sensitive changes; a client-supplied MFA claim is not evidence.

The deployment profile requires `human_access.local_binding_key_ref` separately
from `bootstrap_secret_ref`. Its control-namespace Secret belongs to the
`local-authentication` consumer and retains exactly 32 random bytes beyond
bootstrap removal. Preserve the existing deployment/environment-scoped HMAC
identity through ordinary operation; replacement, rotation or same-name Secret
adoption is not authorized by an observation. The
[original key borrower](../../development/installation-local-key.md) verifies
original profile and Secret/Namespace identities before exposing a bounded HMAC
handle. The [protected operator lifecycle](../../development/installation-local-operators.md)
now requires this concrete custody and checks schema/original anchor/journal pin
inside each transaction. Only initial prepare reads bootstrap material; later
management retains original profile and recovery provenance. Confirmation obtains
fresh protected factor input after original authentication. Fresh schema
postconditions version 3 permit named runtime metadata reads, including the
irreversible [local mutation seal](local-operator-journal.md). Original operator
and authentication children refuse state changes after that seal. A private
transaction-local predicate checks the runtime login/effective identity, schema,
original anchor and exact journal pin without switching roles or loading migration
credentials. Its caller must still authenticate originals and own cancellation
and commit. Runtime authentication integration, workload permissions and recovery
qualification remain unfinished.

## Sensitive authentication proof

Federation activation (tenant or platform route) and protected platform recovery
require actual authentication within `sensitive_reauthentication_seconds` (300),
separately from the one-hour identity-validation lease. Other operations retain
their declared permission and approval requirements; a recent-authentication check
does not create a new role or widen scope. The server constructs the internal
`SensitiveAuthenticationProof`; a browser never submits a timestamp, freshness
boolean or bearer proof. Keep only verified metadata in application_db, with
current session/principal, provider revision, authorization revision and recovery
generation. No raw token, code, password or TOTP enters that record.

`GET /auth/login?tenant=<slug>&connection_id=<connection>&purpose=sensitive_reauthentication` requests the
ceremony. Require an existing live tenant-user session matching the slug. Bind a
single-use browser transaction to that immutable user and the **current active**
connection (not an inferred default), session, authorization/recovery revisions and five-minute expiry.
Reject a pairing continuation or candidate-provider test in this transaction.
Use the qualified OIDC code/S256 PKCE flow with `max_age=0` and a profile that
returns signed ID-token `auth_time`. Provider-specific prompt hints may supplement it. Validate the full ordinary token
contract plus the same connection, issuer and subject (also directory/object for Entra). An account switch,
provider change, missing claim, denied exchange or ambiguous exchange fails the
ceremony without changing the existing session or executing a pending operation.
No JIT user or grant is created by this purpose.

The signed `auth_time` must be no earlier than transaction start minus the
60-second clock-skew ceiling and no later than verification time plus that
ceiling. Verification must occur during the bound transaction. Authentication age
at sensitive admission must be less than 300 seconds; permitted clock skew does
not extend this window. Proof expiry is at most the earliest of authentication
time plus 300 seconds, verification time plus 300 seconds and session expiry.
Callback time, token `iat`, identity `validated_at`, a silent code refresh and a
successful `federation_test` cannot replace authentication evidence. Forced login
alone does not prove fresh MFA; the organization's Conditional Access/MFA policy
and actual claim behavior require separate qualification.

On success rotate session and CSRF, invalidate the predecessor session's proof,
and bind the new proof to the successor session. Use it before starting the
candidate federation test so that test receipt and activation name the same
session. A subsequent reauthentication invalidates the earlier test's session
binding and requires retesting. Activation checks the current proof and both
candidate and nullable active-head revisions under the existing locks. A stale
proof returns the existing authorization denial and changes no active head;
reauthentication never retries or approves the mutation automatically. Recheck
current authority for an idempotent committed retry under the API contract.

Local operators reuse server-observed password-plus-TOTP authentication from the
current session when it is still within the same five-minute bound. Otherwise
`GET /auth/local?purpose=sensitive_reauthentication` starts the existing restricted
password/MFA flow, bound to the current operator and browser. Require the same
principal and fresh factors in one finite transaction; rotate session/CSRF before
constructing the proof. Recovery-code-only sessions cannot supply this proof.
Local proofs have no fabricated tenant or provider binding. Logout, suspension,
session replacement, authorization/provider revision change and recovery invalidate
the proof; protected recovery still uses its independently qualified ceremony.

## Federation draft, test and activation

Tenant administrators supply provider kind/profile, exact issuer and display name.
Entra requires a directory ID; generic OIDC leaves that field null. Reserve an
inert draft with `client_id: null` through the existing creation route to obtain
the server-derived callback before registering the client with the IdP. Complete
the registration through the existing draft revision route. Null client ID is
valid only with state `draft`, null active head, null `first_activated_at` and no
test receipt. Incomplete reservations cannot test, activate, disable or log in;
complete their draft first. They trigger no IdP network operation or JIT account.

The same draft route selects an approved `provider_profile_id`. Its issuer,
provider kind, directory and subject namespace must remain unchanged. Before
first activation a client ID may be corrected; any candidate edit invalidates
test evidence. First activation sets `first_activated_at` exactly once under the
connection lock. After that, reject a changed or null client ID even while the
connection is disabled, retired or restored. A new issuer/client identity needs
a new connection and independent pending users, never copied grants. Profile
updates preserving identity require a new tested revision and cannot overwrite
the current active head before activation.

Staged or verified credential metadata must include method-specific expiry
provenance; unknown expiry never establishes credential readiness.

Credential ingress uses strict method-specific, write-only variants, with a
64 KiB total request ceiling. `certificate` requires `certificate_pem` (one
X.509 PEM leaf) and `private_key_pem` (matching unencrypted PKCS#8 PEM key).
Use maintained parsers to validate both, key match, the profile's signing
algorithm and current certificate validity before staging. Derive `expires_at`
from the certificate and `certificate_sha256` from SHA-256 of its DER bytes;
return `expires_at_source: certificate`. `client_secret` instead requires
`client_secret` and a future `declared_expires_at`; return expiry provenance
`administrator`, never a provider-verified expiry claim. Missing expiry metadata
has provenance `unknown` and null expiry/fingerprint. Reject the old
`secret_value` shape, mixed variants and caller-selected credential generations.

The method must match the platform-approved profile and environment policy.
Production Entra uses certificate client authentication; a secret requires an
explicitly approved provider/environment policy. `client_assertion_algorithm`
pins outbound `private_key_jwt` signing separately from inbound
`id_token_algorithms`; secret-authentication profiles set it null. The Entra
profile follows its qualified certificate assertion/thumbprint contract. IdP
token-signing JWKS and application client credentials have independent rotation
lifecycles; neither reuses a Nebius application registration or its credentials.

Credential requests are metadata-only for retry/audit, with exact submitted
bytes held only in protected Secret custody. Stage the dedicated Secret under
the reserved draft ID; reconcile a lost ingress response through generation
metadata rather than resubmitting after an ambiguous result. Usable values never
enter PostgreSQL, Temporal history, generic idempotency storage, URLs, ordinary
responses or the synthetic preview. Only safe status, generation, expiry
provenance and certificate fingerprint are exposed. Uncertain, absent, revoked,
expired or profile-incompatible credentials cannot test or activate.

### Credential staging and reconciliation

The first staging increment qualifies the approved generic OIDC `client_secret`
profile with a completed, nonnull client ID, at most 4096 decoded secret bytes
and the existing 64 KiB JSON ceiling. Certificate staging, other provider
qualification, connection testing, activation and platform recovery remain
separate implementation boundaries.

Use one tenant-qualified journal and a nullable
`candidate_credential_generation` attempt pointer. Allocate them only after
valid admission. Internal `accepted` and `uncertain` project public `uncertain`;
`staged` projects `staged`; `failed` projects `absent`, meaning no usable binding,
not proof that a Secret does not exist. Retain the reserved generation, future
administrator-declared expiry, `client_secret` method and null certificate
fingerprint. Draft edits clear the attempt pointer without changing immutable
history or active login fields.

Before reading an upload body, authenticate and validate headers, look up the
principal-scoped idempotency key and any outstanding operation, and capture
actor, target, key and current candidate/generation fences in memory. This
preflight is read-only. A known key or outstanding operation returns `409` with
`Location` before consuming another secret body. Otherwise validate the bounded
body, submitted revision, secret size and future expiry. In a short transaction,
reauthorize, lock the head, check key/outstanding operation again, then compare
all captured fences. Admission, dispatch and finalization use the existing
exclusive tenant authorization guard before subordinate locks so logout and
revocation cannot pass between authority validation and commit. Recheck session
and credential expiry against fresh wall time after any lock wait, not only
transaction-start time. Only the winner allocates a generation and inserts the
accepted journal, attempt pointer and operation-bound HMAC metadata. Invalid,
partial or stale submissions create no binding. Concurrent initial requests
may both read their bodies; only one may admit and dispatch.

Before the single immutable Secret POST, freshly check authority, fences and
expiry, CAS `accepted` to `uncertain`, commit and release all database locks.
Only a definite CAS winner may dispatch. An ambiguous database commit grants
no dispatch. A reconciler may CAS `accepted` to `failed` before dispatch; a
delayed original writer then loses its CAS and cannot send. After the dispatch
CAS, a Secret `404` cannot establish absence or writer quiescence: retain
`uncertain` without resend, recreation, cancellation or takeover. No lease,
background engine or lock held across network I/O is needed.

Use a domain-separated HMAC under the existing protected server secret, with
operation nonce, tenant, provider, ingestion revision, generation and method.
Verify the actual recovered Secret bytes; matching labels are insufficient.
Pin the original actor/session, tenant and principal authorization revisions,
recovery/provider fences, approved profile, candidate and predecessor generation.
Recheck these and future expiry at finalization. A newly authorized reconciler
cannot rebase the unfinished original authority. Once custody is committed as
staged, its continued existence does not require the submitting browser session.
Confirmed stale custody remains an inactive retained orphan; this increment
does not delete active, unknown or orphan Secrets.

GET and list are pure database projections. Detail GET may include `Location`
as a reconciliation action hint, not a redirect, for the unique unresolved
generation even if its candidate has advanced. Any current tenant federation
manager can discover and reconcile it. Reload reads the current revision and
action hint, then submits `AccessRevisionCommand` to
`POST /v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials/{credential_generation}/reconcile`.
The command's `expected_revision` always CASes the current candidate; the
original ingestion revision is a separate immutable fence. Never attach an old
generation to a new candidate. An already staged old generation returns `409`
without rewriting history. The response is existing
`FederationCredentialMetadata`; only safe metadata receipts are retained under
`CREDENTIAL-INGEST-METADATA-ONLY`. Preserve Origin/CSRF, contract identity,
idempotency and current permission checks on every command.
Candidate credential metadata comes from its attempt pointer and journal; never
substitute an unrelated active connection credential after staging or clearing
the candidate pointer.

For a lost upload response with an unknown generation, retain only the original
opaque upload key and explicitly read
`GET /v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials/operations/{operation_key}`.
Validate the decoded key with the same 16–128 character alphabet as ingestion.
Require current tenant federation authority and fresh session expiry, then select
the exact tenant/provider/current-principal/key journal record. Return only
`FederationCredentialMetadata` and its matching generation reconciliation
`Location`, including terminal and older-candidate operations. Never substitute
another outstanding operation. This read has no body, mutation headers, Secret
access, receipt insertion or state transition, and uses `Cache-Control: no-store`.
An unknown or foreign-principal key returns `404`: the operation is not observed;
an earlier request may still admit, so uncertainty and the no-resubmission fence
remain. Other current managers retain the existing unresolved-detail hint.

An unknown-generation upload marker keeps its original key. Generic detail hints
cannot bind that marker to another administrator's operation. Only a validated
direct upload success or exact-key lookup establishes that correlation. A direct
upload `409` definitively rejects that request before body admission; its action
hint may describe another outstanding operation and is keyless recovery context,
not proof that the returned generation belongs to the rejected upload key.

The UI may resolve its local operation marker from a correlated terminal lookup,
then refresh authoritative current detail. A generation result describes that
operation only; never overwrite the current candidate's credential projection
with an older generation. For an uncertain operation, refresh detail to obtain
the current candidate revision before explicit generation reconciliation.
Malformed bodyless upload probes and inferred correlation from list/detail state
are not recovery paths. This follows read-only
[HTTP GET semantics](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.3.1).

The initial Web administration surface is tenant-scoped Settings at
`/t/:tenantId/settings/identity-providers`, gated by current
`tenant.federation.manage` and an exact session-tenant match. List and inspect
connections, revise an existing draft while preserving its approved profile,
stage a generic OIDC client secret and explicitly reconcile metadata. Approved
profile discovery and guided connection creation are separate pending work;
never invent a profile choice. Testing, activation and platform recovery remain
unavailable until their owners are implemented and qualified.

Reuse the session client's request, abort and epoch owner. Expose bounded
response action metadata and validate every reconciliation Location against the
exact current tenant/provider and positive generation before use. Reject
redirects on JSON mutations so the browser cannot resend an upload body through
a redirect. Keep the existing logout redirect behavior separate. Clear the
password field on submission and protected form state on scope/access teardown.
Retain only safe operation metadata after upload, never a secret-bearing retry
record. A lost or uncertain result permits explicit status refresh and metadata
reconciliation only; a cached or absent detail response cannot prove that an
earlier writer is quiescent or authorize automatic secret resubmission.

Platform-approved OIDCProviderProfile pins exact issuer, authorization/token/JWKS endpoint relationships, client authentication method, signing algorithms and supported mix-up/auth_time capabilities. The callback is derived from the public origin and `/auth/callback/{connection_id}`. Before code exchange verify transaction and exact connection callback; use only its pinned token endpoint. Validate authorization-response issuer when supported. Otherwise require qualified distinct-callback protection, including providers sharing an issuer. Token checks after exchange alone are insufficient. Discovery/JWKS fetches use controlled DNS and destination validation on every connection attempt, reject private/link-local/reserved addresses, and pin the vetted address with TLS hostname validation to close DNS rebinding. Reject redirects by default. Limits are 3 seconds, 256 KiB and 32 keys; unknown key refresh is bounded and rate-limited. Endpoint/metadata changes require retest; approved signing-key rotation at the pinned endpoint remains routine. Requested scopes are exactly `openid profile email`; no Graph permissions or `offline_access`. Use maintained OIDC libraries, Authorization Code with S256 PKCE, exact issuer/audience/tenant/nonce/state/redirect validation and supported signing-key rotation. Register the callback as Web, not SPA; tokens are handled by the backend.

`draft → tested → active` is an explicit versioned workflow. A test redirects to the selected provider with purpose `federation_test`, tied to the initiating administrator's live session and exact draft digest, credential generation, tenant, expected directory/client, recovery generation and finite expiry. The callback proves only that configuration; it neither rotates the administrator session, creates an ordinary JIT user nor assigns access. The UI polls the authorized draft detail for a sanitized receipt. Rejected or ambiguous exchanges cannot produce passing evidence or be replayed.

Activation requires a successful unexpired test of that exact revision, current administrator authority, recent authentication and an expected active revision. Serialize on tenant/provider guards, consume the test receipt once and switch the active head atomically. Concurrent edit/activate, credential rotation, administrator revocation and recovery invalidate the receipt. Replacing an active revision revokes dependent sessions and freshness leases. Failed activation leaves the previous head intact; failed new-provider staging leaves local recovery available. Up to ten active connections may exist per tenant/environment, with one active revision per connection. Sign-in selects an explicit connection; it is unavailable until that connection is tested and active. Retired provider identities and denials survive rollback. A previously tested configuration must be retested before reactivation; directory changes cannot adopt old users.

Nebius deployment operators must obtain their registration and credential through the organization's reviewed onboarding process. Product docs contain only public instructions and synthetic placeholders; no internal directory IDs, URLs or credentials. The portal cannot create app registrations, consent to directory permissions or modify Entra accounts. Conditional Access/MFA, enterprise-app assignment, credential ownership and rotation are prerequisites to live qualification.

Provider neutrality means qualified compatibility, not acceptance of arbitrary
discovery URLs. Profiles must prove code/S256, backend client authentication,
query-mode callback, mix-up protection, signed `auth_time`/`max_age`, strict
claim validation and key rollover. Keep Entra `tid`/`oid` checks in its profile;
generic OIDC uses issuer/subject. Email is optional display data, and missing
email never blocks otherwise valid login. Guests follow the configured IdP
directory's admission rules and receive no implicit application grant. Native
SAML and private-endpoint IdPs remain outside the selected V1 network/profile
contract. A company-operated broker can be an upstream IdP only if its OIDC
interface independently passes that contract; AEP operates no broker.

## Freshness, suspension and durable work

Each successful ordinary SSO creates a trusted user identity lease ending no later than `min(ID token expiry, validation time + 3600 seconds)`. Local operator sessions have the same one-hour upper bound. Tenant policy may shorten but never extend it. No cached token or portal-cookie activity can renew an identity lease: renewal requires a new validated authorization-code round trip. The signed-in user remains subject to upstream propagation; this is a bound on application revalidation, not an instantaneous directory-revocation promise.

Pending users can access only their own session/status/logout and the explicitly bounded own-channel pairing flow; pairing grants no business access. Ordinary browser sessions also have a 30-minute idle limit; streaming heartbeats do not count as activity. Reauthentication preserves the tenant-local user only after fresh verified claims; it rotates session/CSRF and cannot reinstate suspended access. Provider unavailability blocks new logins and renewal, never extends expiry. Local recovery remains independent.

Admission records the initiating human identity and lease reference in trusted task/case authority, not agent-supplied payload. Slack-originated human requests resolve an existing verified installation/user-to-tenant-user binding and require the same current portal access and freshness; missing/unlinked identities receive a safe tenant login instruction. Slack signature verification is not an alternative to this policy. Existing service-owned ingestion/notification effects retain their separate explicit authority and do not acquire a fake human lease.

At expiry, suspension or removal of a needed permission, fence further investigative calls, model/tool dispatch, effect admission and protected result publication. Tasks expose `authorization_required` with a safe reason through the case/task projection and events. Already admitted effects may complete; independent service-owned reconciliation, cancellation, cleanup and required lifecycle notifications continue under their own current policy. Revocation cannot undo an external effect or retract downloaded data. Reads/streams reauthorize at each boundary; suspension commits the durable fence before acknowledgment.

### Explicit work reauthorization

A later login alone never resumes work. The original initiating user explicitly
submits one of these existing-owner commands after fresh authentication:

- A standalone or visible linked Run uses
  `POST /v1/tenants/{tenant_id}/projects/{application_project_id}/runs/{id}/resume-authorization`
  with `RunResumeAuthorization`: expected objective revision, authorization-block
  revision and cancellation generation. The path and stored ownership resolve the
  Run; the request cannot supply a different user, lease, Case or budget.
- The support Case journey retains `POST /v1/cases/{id}/resume-authorization`
  with expected objective revision, Case generation and authorization-block
  revision. The server resolves its current linked Run and cancellation fence;
  without admitted work it rejects instead of creating execution authority.

`WorkAuthorizationState` is shared by Run, Case and task projections. Its revision
is the concurrency token for the current authorization state, not a new grant.
Service-owned work may have null human authorization and cannot use human resume.
Current receipt/read permissions determine what a caller can see.

Preserve each entry point's permissions: the Run route requires the declared
project Run, agent and model permissions; the Case route keeps `case.contribute`
and `task.start` plus existing object/source policy. A Run route for linked work
additionally enforces those Case permissions. Neither path grants an administrator
the right to impersonate the initiating user, and neither requires Case-only users
to gain general Run-authoring permissions. Both recheck the current agent/model,
extension and target grants using the authority of their admitted entry point.

Under API receipt → Case (when linked) → Run locks, verify current ownership,
the immutable Case generation/current Run link, expected revisions and current
authority. Reject canceled/terminal work, a pending steer, exhausted deadlines or
an ineligible initiating identity. After resolving authorized duplicates, require
non-null `authorization.state = authorization_required` before admitting a new
intent. Already-authorized work cannot use resume as restart; service-owned work
cannot acquire a human identity through this route. Commit the immutable command, receipt, outbox
and a unique semantic resume claim `(tenant, canonical Run, authorization-block
revision)` together. Admission retains the dispatch fence. Fresh transport keys
or the other route cannot create another claim. An exact normalized duplicate
returns the original receipt only after its immutable originating-operation
authorization; another candidate conflicts. Never rewrite receipt origin to make
the second route readable. No network call occurs under these locks.

Temporal drains that command through the existing owner. Reconcile prior effects,
prove old-writer quiescence and preserve the canonical checkpoint. Immediately
before applying, recheck the original user's fresh lease, current permissions,
binding, revisions, grants, cancellation and all deadlines: a lease can expire
while the command is queued. Atomically consume the claim/block revision and
admit at most one successor epoch before clearing the authorization fence.
Preserve immutable selection, spent/held/uncertain budgets, original deadlines
and approval validity; ordinary resource/task admission remains mandatory.

A rejected or expired resume closes its claim and advances the authorization
revision while keeping dispatch blocked. A later attempt needs the refreshed
revision, fresh authority and an explicit new intent; retrying the old transport
key returns its original receipt. Cancellation dominates and cannot be cleared by
resume. `202` means accepted, not resumed; the command receipt and current
Run/Case projection show the actual outcome. A 24-hour approval wait can remain
durable, but dispatch still needs current approval and fresh initiating authority.

### Existing Slack channel identity

A Slack installation is pinned to one application tenant by the existing reviewed installation configuration. A signed, replay-checked original human `message.im` event containing exactly `connect account` from that installation creates a finite pairing intent with its Slack subject and tenant held server-side. Deliver `/t/<slug>/login?pairing=<opaque-handle>` only in that user's private Slack DM. The server issues at least 256 random bits, stores a one-way handle lookup and binds it to installation/subject/tenant/expiry; login consumes it into a browser-bound transaction. Unknown, replayed, expired or tenant-mismatched handles fail. Redact login query strings and use no-referrer responses; the handle is not returned by ordinary API views. The link selects ordinary login purpose with a trusted channel-pairing continuation, never an arbitrary subject/tenant; it must complete ordinary OIDC validation and resolve the immutable portal user before showing the verified workspace/user and organization for confirmation. It neither assigns groups nor extends an existing lease without that new validation.

`GET /v1/session/channel-links` exposes only the authenticated user's sanitized pending/current links. `POST /v1/session/channel-links/{id}/confirm` requires the browser-bound attempt, current user and revision, and explicit portal confirmation. Then send a final private prompt through the registered Slack installation. It requires the exact DM command `confirm connection <one-use-reference>`; the reference is server-issued, hashed in storage and bound to this attempt after portal confirmation. Only a fresh signed original message.im event from the same subject/channel and installation consumes it and activates the link. Bot, edited, deleted, subtype, forwarded/reference-mismatched and duplicate events fail. This reuses the existing Events API and adds no interactive callback or LLM interpretation. Both proofs are mandatory, single-use and expire after five minutes. Forwarded links alone cannot pair another browser or activate a binding. Conflicts with an existing active mapping fail; relinking requires revocation and a new dual proof, never an overwrite. The same connection-qualified ExternalIdentityLink remains the account identity; HumanChannelLink is a separate channel mapping.

API identity owner stores HumanChannelLink in application_db with tenant-qualified foreign keys and unique active `(installation_id, channel_user_id)` ownership. The existing Slack ingress owns signature/replay verification and forwards trusted pairing observations; it cannot invent portal confirmation. Self revoke, user/tenant suspension, installation removal and provider retirement fence link use with audit/denial history. Restores quarantine links until denial reconciliation and fresh identity validation. A linked Slack message still needs current permissions, source scope and the user's unexpired identity lease; pairing or a Slack message never renews it. Unlinked/expired users receive a private connection or sign-in instruction and no task is admitted. Browser-signature and portal CSRF evidence are never stored in ordinary responses or logs.

## Local session dispatch and platform federation activation

Public local routes consume the current guarded opening in the local-operator
owner. Check opening revision/generation before factor work and check current
operator authority when identity is bound. Session projection, refresh and platform
mutation require current opening and current operator/session authority. Recheck
captured revision, original deadlines and authority after waits or external work.
Local SessionView tenant_id, tenant_slug, tenant_display_name, identity_provider_id
and project_permissions are null. Do not insert local actors into tenant principals/
sessions or pass synthetic tenant identity to Domain.session. Tenant authentication
keeps its existing path. Recovery-only sessions retain their specified restrictions.
Only explicit protected installation authority supplies platform permissions.

platform_activate_federation consumes a separate closed PlatformFederationActivate
body: exactly expected_revision, expected_active_revision, test_receipt_id with
their existing FederationActivate constraints, and required reason. Reason has
1..512 Unicode scalar values, no NUL or surrogate, and a non-whitespace scalar.
Whitespace here is exactly U+0009..U+000D, U+0020, U+0085, U+00A0, U+1680,
U+2000..U+200A, U+2028..U+2029, U+202F, U+205F and U+3000. Preserve accepted text;
do not trim, normalize, truncate or derive it from a header. Tenant activation
retains its existing closed three-field body.

Include all four fields in the canonical operation/target/body digest before
receipt lookup. Scope the platform retry key to actual local operator plus
deployment/environment, operation and selected tenant/provider target. Current
opening, operator, enabled target tenant and recent password/MFA checks precede
exact replay. Same key with changed reason conflicts; exact replay returns the
original immutable result without repeating provider work or activation, subject
to current authority. New activation consumes only a current passed test belonging
to that same local actor/session and exact candidate, credential generation,
target, original deadlines and predecessor head.

Use an explicit private actor union in the same federation owner. Tenant actor
references its tenant principal/session; platform actor references its scoped
local operator/session and protected opening. Selected tenant is resource ownership,
not platform identity. Persist exactly one actor branch through credential
operations, tests, consumption and receipts. Preserve existing tenant foreign keys
and current-authority guarantees. A tenant-authored test is not transferable merely
because both actors are administrators. Do not pass a fabricated principal through
Domain.admitted or create a second federation activation algorithm.

Commit the platform receipt and federation transition with a platform audit/outbox
event in one application transaction. Acquire platform guard before the selected
tenant authorization guard and existing session/provider locks; recheck original
authority/deadlines after waits. Tenant-only paths must not acquire platform guard
in reverse order. The platform event retains the checked database-role actor and
adds real operator identity/revision, target tenant/provider, operation,
before/after revisions, outcome and exact reason. changed_permissions is empty for
activation; never impersonate a tenant AccessAuditEvent actor. The complete event
remains at most 4096 canonical UTF-8 bytes: reject overflow before mutation, never
truncate identifiers or reason. Preserve audit/outbox/head ordering, atomic
rollback and immutable replay facts. Never put tokens, credentials or request
bodies in diagnostic logs. Existing governed audit access/retention applies.
Existing target-federation bookkeeping must retain the explicit platform actor
discriminator and exact platform event reference; no tenant-principal assertion
may be fabricated merely to satisfy an existing tenant-only audit foreign key.

## Recovery, audit and qualification

Extend the existing independently protected denial journal to tenant/user suspension, removed grants, federation retirement, credential revocation and local operator disables. Commit sequence/high-water evidence with the denial protocol; do not acknowledge a weakening operation without its required recoverable evidence. Restore replays the complete tail before enabling affected tenants; missing history quarantines them. Rotate recovery generation and invalidate old sessions, leases, login/test transactions and bootstrap tokens. Application deployment/configuration rollback cannot overwrite live identity state or erase denials.

Audit actor, authority scope, tenant, operation, before/after revision, changed permission keys, outcome and safe correlation IDs. Do not log user-submitted credential fields, raw tokens, authorization codes, callback queries, broad directory claims or chat/evidence content. Identity admins see tenant identity metadata; Auditors see bounded security metadata only. Reuse retention, governed deletion and audit tombstones; no ordinary user purge endpoint. Metrics cover login outcomes, pending access, federation/test failures, expiry/rotation health, suspension propagation and authorization-paused work without identifying labels or tokens.

IAM-01–IAM-20 and Q-HUMAN-ACCESS require real provider, API, RLS, concurrency, workflow, restore and browser trials on pinned releases. Synthetic fixtures validate shapes and declared predicates only. Pilot one organization in development, prove isolation with a second, then qualify production. Stop activation for failed token checks, uncertain credential state, incomplete denials, missing local recovery or tenant leakage. Keep existing infrastructure/agent-runtime production gates. Entra group synchronization/SCIM or a broker is a later reviewed capability, not a hidden fallback.

## Connection selection and lifecycle boundaries

GET `/auth/tenant-connections?tenant=<slug>` supplies the tenant login page with a bounded server-owned list of active connection IDs and display labels for that exact tenant; it never lists tenants, provider endpoints, directory IDs or credential metadata. Selection constructs the required connection_id login parameter. Pairing carries its opaque continuation across this selector without choosing a default provider. Rate limits, no-store and generic unknown-tenant responses apply. SessionView names the selected identity provider and only the explicitly selected project's permissions; switching projects reauthorizes without linking identities.

Issuer changes, and client or sector changes affecting pairwise subject identity, require a new connection. Other edits create a new tested revision. Activation pins the exact issuer/client/endpoint/profile/digest tuple, validates signature, issuer, audience, authorized party, subject, nonce and time claims, and discards transient tokens after creating the application session. Retiring/disabling a connection fences its sessions, proofs, transactions and new dispatch while preserving an independently usable administrator/recovery path. Same-issuer connections remain independent identities.

OIDC authenticates users; OAuth 2.0 supplies the authorization flow. Corporate users who also use Nebius sign into this product through a separate registration at their corporate IdP. Nebius permissions and application permissions remain independent. Direct sign-in using only Nebius-native credentials is unqualified; do not reuse the CLI client identity. Workload federation is a separate machine-identity mechanism.

Local logout revokes the application session. An upstream IdP cannot directly invalidate our cookie; disablement becomes effective through bounded identity revalidation and provider propagation, not an instantaneous guarantee. Provider-wide logout is a separately qualified capability. New authentication does not prove fresh MFA or automatically resume tasks. See [research](../research/project-isolation-and-federation-2026-10-31.md) and [project boundaries](tenancy-and-projects.md).

## Browser idle implementation

The current API enforces the ordinary browser's 30-minute idle deadline through
application migration 49. Original login or sensitive rotation creates a
tenant-qualified activity row atomically with its session, capped by the
unchanged identity lease. Upgrade creates no historical activity; prior sessions
must authenticate again. Forced RLS and a session foreign key apply, with runtime
updates restricted to the deadline column.

One authenticated browser request may advance an unexpired idle deadline in a
short transaction before the application transaction. The existing connection
is reused and the activity lock is released before command/resource waits.
Current authorization is independently resolved again. Repeated in-request
checks, streaming requests and background authority observations cannot renew
activity. Current-session resolution and application commit reject missing or
expired idle evidence, including expiry after waits. No activity update renews
identity, changes grants or creates recent-authentication proof.

Local signed-issuer/HTTPS/PostgreSQL trials cover expiry, two API processes,
renewal, rollback, RLS and existing concurrent logout/rotation behavior. The
[implementation guide](../../development/browser-session-idle.md) records the
fixture and migration boundaries. Selected-provider propagation, SSE transport,
deployment and complete OIDC-04 qualification remain open.

## Machine identity separation

The [Nebius machine identity contract](nebius-workload-identity.md) maps external
workload assertions to cloud service accounts. It cannot authenticate a human
browser, create application membership, grant content access or replace this
document's OIDC/session rules. A cloud project and an application project require
an explicit reviewed mapping; matching IDs or names are not authorization.

## Distributed Run and extension alignment

The human permission catalog includes `project.tools.read`, `project.tools.install` (Install tools), `project.tools.manage`, `tenant.tools.manage`, and separate Run read/create/steer/cancel keys. Tenant administrators manage foundations without project content rights. Project administrators receive installation/lifecycle rights; custom scoped roles may grant installation separately. Credentials and action approvals remain independent.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Edition 1.37 unattended work

[WorkAuthorization](cloud-workspaces-and-automation.md#unattended-authority) is the selected new contract for finite background work and user automations. It requires explicit human delegation and qualified current-principal revalidation; it does not renew an interactive session or synthesize its lease. The interactive rules below remain authoritative for existing wire paths. Materialize new grant types, permission vocabulary, dispatch bindings and I-17 evidence before enabling unattended work.

## Current contract completion

The [2026-11-25 completed contract](contract-consistency.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
