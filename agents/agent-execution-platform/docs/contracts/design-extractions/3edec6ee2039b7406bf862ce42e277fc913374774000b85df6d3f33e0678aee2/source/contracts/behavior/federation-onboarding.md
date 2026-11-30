# Corporate SSO administrator guide

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Edition 1.31. This is the selected setup and operational journey for
[human access](human-access-and-federation.md), not evidence of a deployed portal.
All values shown by fixtures and previews are synthetic. The same workflow
applies to every company using a qualified OIDC provider.

## Responsibilities and prerequisites

| Owner | Responsibility |
| --- | --- |
| Platform operator | Enroll independent local password/MFA recovery, create the application tenant, approve exact provider profiles and network policy, configure the first connection and bootstrap the first tenant administrator. |
| Company identity administrator | Register the dedicated Web client, configure IdP admission/consent/MFA policies, provision its credential and manage directory-side rotation. |
| Tenant administrator | Configure, test and activate tenant connections; assign application groups/roles; suspend users and revoke application sessions. |

One person can hold several duties only through explicit authority. IdP
administrator status or Nebius cloud permissions never confer an AEP role.
The IdP registration is dedicated to one application tenant, environment and
connection. Platform profiles approve exact issuer/endpoints and supported
protocol behavior; company administrators cannot widen destination trust.

## Configure the first connection

1. The local platform operator creates the tenant and selects it explicitly
   through the existing platform bootstrap/recovery facade, with password/MFA
   freshness and an audited reason. Subsequent tenant administrators use the
   tenant access facade; both call the same identity owner.
2. Choose an approved provider profile and display label. Reserve the draft with
   `client_id: null`. Copy its server-generated callback URI. A reservation is
   inactive and performs no provider call or account creation.
3. The company identity administrator registers a confidential Web application
   with that exact callback and supplies the resulting client ID. AEP never
   creates directory applications or grants consent on the administrator's behalf.
4. Complete the existing draft with the client ID and approved profile. Stage
   the matching method-specific credential through protected write-only ingress.
   Check safe generation/status metadata after an uncertain response instead of
   uploading the material again blindly.
5. Reauthenticate the current administrator before starting the candidate test.
   Test the exact complete revision through a browser redirect. The returned
   receipt proves that candidate only; it changes no user, grant or administrator
   session. Missing security capabilities or rejected/ambiguous exchanges fail.
6. Activate using that unexpired receipt and expected candidate/active revisions.
   The five-minute recent-authentication requirement remains independent of the
   test. Reauthentication that rotates the session requires a new test. Failed
   activation leaves the working head unchanged.
7. The intended tenant administrator performs an ordinary first sign-in and
   appears as awaiting assignment. The local operator grants their first
   tenant-administrator group membership through the audited bootstrap operation.
   Typed email addresses never create an SSO principal. Confirm independent local
   recovery before handing routine administration to the tenant administrator.

Users open the tenant login URL, select an active connection and authenticate at
their company's IdP. AEP validates the callback and establishes its own opaque
session. First login grants no business access. Tenant/project groups and scoped
roles determine access after authentication. Equal emails across companies or
connections never merge identities; missing email is supported.

## Microsoft Entra profile

| Setting | Required selection |
| --- | --- |
| Registration | One single-directory application per tenant/environment/connection. Guests are eligible only under that directory's admission rules. |
| Authority | Explicit directory UUID; no unrestricted `common`, `organizations` or consumer authority. Validate configured issuer, `tid` and immutable `oid`. |
| Callback | Web platform; exact generated HTTPS URI at `/auth/callback/{connection_id}`. Use code response in query mode for the existing GET callback. |
| Flow | Backend Authorization Code plus S256 PKCE; browser receives only the AEP session cookie. |
| Scopes | Exactly `openid profile email`. No Graph directory-reading permissions, `User.Read` dependency or `offline_access`. Configure consent for these sign-in scopes under directory policy. |
| Admission | Enable enterprise-app assignment and assign ordinary users or supported groups. Apply the company's MFA/Conditional Access policy. |
| Credential | Production certificate client authentication. Upload only the public certificate to Entra; retain the matching private key in protected AEP Secret custody. |
| Freshness | Qualify signed ID-token `auth_time` and forced recent authentication; configure the claim where required. A successful login is not proof of newly performed MFA. |

App registration and enterprise-app assignment are separate controls. Group-based
assignment requires the appropriate Entra P1/P2 license and does not expand
nested membership. Assignment-required applications require administrator consent
to their requested permissions. Test assignment denial with an ordinary user:
Entra Global Administrators have an assignment exception. The application still
grants that principal nothing without an explicit AEP assignment.

Corporate Entra can independently authenticate this application and Nebius Cloud.
An existing IdP session may reduce prompts, subject to policy. Nebius-side SAML
does not require SAML here. Never reuse Nebius CLI/client credentials or treat
cloud access as application membership. Organization-specific onboarding and
review procedures stay in protected deployment guidance, not this public package.

## Operations, failure and recovery

- Rotate application credentials by staging, testing and activating a new
  generation; retire the old provider credential only after the new generation
  is proven. Activation revokes dependent sessions/leases under the existing
  contract. Client-ID or issuer replacement requires a new connection; it cannot
  inherit users or grants, even if the old connection is disabled.
- Handle IdP signing-key rollover separately at the pinned JWKS endpoint.
  Metadata/endpoint/profile drift requires retesting and cannot widen trust.
- Monitor login/test outcomes, credential expiry and uncertain generations,
  suspension propagation and authorization-paused work. Never log credentials,
  codes, callback queries, raw tokens or identifying metric labels.
- Local suspension immediately fences subsequent authorized boundaries. IdP
  disablement is detected through bounded revalidation and upstream propagation;
  the IdP cannot directly revoke AEP's cookie. Preserve earlier token expiry and
  the one-hour maximum lease. An outage cannot extend it.
- Local logout revokes the AEP session. Provider-wide logout and instantaneous
  upstream revocation are not promised. New login does not automatically resume
  paused work; the original user must explicitly reauthorize it.
- Recover through independently enrolled local operators. Replay denial history
  before reopening access; restoration must preserve prior suspensions, identity
  locks and retired connections. Deployment rollback cannot overwrite live
  identity configuration.

## Qualification and compatibility

Use IAM-07–IAM-10, IAM-17/IAM-20 and OIDC-01–OIDC-05 with the existing delivery
owners. Qualify Entra and one non-Microsoft OIDC profile; Okta is the second
candidate, not a prequalified product integration. Include callback reservation,
first-admin bootstrap, ordinary assigned/unassigned users, guests, missing email,
two-company isolation, client replacement, credential/key rotation, revocation
and independent recovery. Synthetic validators and this preview do not pass
those runtime gates.

OIDC support is limited to approved profiles satisfying the current HTTPS network
and security contract. Native SAML, private-endpoint IdPs, SCIM, automatic group
mapping/account linking, shared Entra multitenant registration and an AEP-operated
identity broker remain deferred. Direct Nebius-native human login has no verified
external-client contract and is not selected. See the
[research evidence](../research/corporate-sso-2026-11-07.md).
