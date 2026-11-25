# Company-neutral SSO evidence — 2026-11-07

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Supports edition 1.31 and the [administrator guide](../behavior/federation-onboarding.md).
Official pages were retrieved through Nebius Docs and Microsoft Learn tools.
OIDC/OAuth standards and Okta documentation were retrieved through Tavily because
no corresponding vendor documentation tool was exposed. Internal onboarding was
checked separately for the initial deployment; no internal identifiers, URLs or
procedures are reproduced. No registration, credential, provider call or runtime
integration was performed.

## Verified provider and protocol facts

| Primary evidence | Finding and design consequence |
| --- | --- |
| [Nebius SSO](https://docs.nebius.com/iam/federations/saml-sso), [Entra federation](https://docs.nebius.com/iam/federations/configure-sso-entra-id) | Corporate providers authenticate users into Nebius. This is not evidence of a third-party human client-registration contract. Register AEP separately at the corporate IdP. |
| [Nebius workload federation](https://docs.nebius.com/iam/wif/index) | Workload ID-token exchange is machine authentication; it does not establish AEP browser identity or membership. |
| [Entra authorization code](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) | Code/S256 PKCE supports server-based Web applications, backend credential use and query-mode code callbacks. SAML to another relying party does not constrain this registration's OIDC flow. |
| [Entra registration](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app), [OIDC discovery](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc) | Single-directory registration can include guests. Use explicit directory authority and the correct Web callback; application tenant and directory are distinct identities. |
| [Assignment](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/assign-user-or-group-access-portal), [assignment exception](https://learn.microsoft.com/en-us/troubleshoot/entra/entra-id/app-integration/error-code-aadsts50105-user-not-assigned-role) | Assigned groups require P1/P2, nested membership is unsupported, and assignment-required applications need admin consent. Global Administrators are exempt from assignment checks; ordinary accounts must prove denial. |
| [Sign-in scopes](https://learn.microsoft.com/en-us/entra/identity-platform/scopes-oidc), [claims](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference) | Email may be absent or mutable; sub is client-specific; oid/tid identify an Entra directory object. No directory-reading permission or email identity mapping is needed. |
| [Client credentials](https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-credentials), [certificate assertions](https://learn.microsoft.com/en-us/entra/identity-platform/certificate-credentials) | Microsoft recommends certificate credentials for production. private_key_jwt proves the client using its private key; it is independent of IdP token-signing JWKS. Current Entra documentation specifies PS256 and x5t#S256; pinned library/profile behavior still needs qualification. |
| [OIDC Core](https://openid.net/specs/openid-connect-core-1_0.html#AuthRequest), [optional claims](https://learn.microsoft.com/en-us/entra/identity-platform/optional-claims-reference) | max_age requires auth_time; validate actual authentication time for sensitive operations. Entra auth_time is an available optional claim. A newly issued token or prompt does not establish fresh MFA. |
| [OAuth security BCP](https://www.rfc-editor.org/rfc/rfc9700.html#name-mix-up-attacks) | Multi-provider clients require mix-up protection, including response-issuer validation or qualified distinct callbacks before code exchange. |
| [Session revocation](https://learn.microsoft.com/en-us/entra/identity/users/users-revoke-access) | The application owns its session cookie. Upstream disablement is not instantaneous application-cookie revocation. |
| [Okta OIDC](https://developer.okta.com/docs/concepts/oauth-openid) | Code plus PKCE is an available recommended pattern. This establishes a second-provider candidate, not complete profile/runtime compatibility. |

## Selected decisions and alternatives

Keep direct multiple OIDC connections with dedicated registrations, application
RBAC, existing server sessions and independent local recovery. Entra-only would
exclude other companies; a new broker adds a security service without a V1 SAML
requirement. Nebius-native login lacks the required verified external contract.
Company-operated upstream brokers are eligible only through a qualified OIDC
profile. SAML-only and private-endpoint IdPs are outside the selected V1 boundary.

Callback reservation, strict write-only credential variants, durable identity
locks after activation, five-minute sensitive proof, one-hour maximum lease and
30-minute ordinary idle timeout are application decisions. They are not provider
availability, licensing or revocation guarantees. No legacy credential blob or
alternate activation API is retained.

Research/design, Nebius advisory guidance and the system-design checklist were
applied. The review retained separate authentication/authorization owners, exact
candidate activation, independent recovery and explicit operational responsibility.
Application and AI stacks remain fixed; all SSO capabilities are deterministic.
Runtime provider behavior, registration policy, cryptographic parsing/signing,
concurrency, recovery, network controls and rollout remain not-run under existing
IAM/OIDC qualification gates.
