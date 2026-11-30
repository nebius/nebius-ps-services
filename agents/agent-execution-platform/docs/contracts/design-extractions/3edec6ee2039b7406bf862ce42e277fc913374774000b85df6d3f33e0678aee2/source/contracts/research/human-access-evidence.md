# Human access research evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Edition 1.24 supersedes earlier single-provider and tenant-only product choices. See [current project/OIDC evidence](project-isolation-and-federation-2026-10-31.md); Entra source facts below describe one supported profile, not the whole provider model.

## Sensitive-authentication review — October 30, 2026

Fresh Microsoft Learn search and full-page retrieval verified that
[authorization-code `prompt=login`](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow)
requests authentication without reusing single sign-on, while the optional signed
[`auth_time` claim](https://learn.microsoft.com/en-us/entra/identity-platform/optional-claims-reference)
records when the user last authenticated. A new code/token validation timestamp
therefore cannot stand in for the application's sensitive-authentication policy.

ASA retains its existing five-minute policy and adds a server-owned proof bound
to the current active provider, principal, session and authority revisions. The
60-second clock-skew ceiling is an application decision, not a provider promise.
The current provider proves the administrator; a candidate configuration test
proves only that candidate. The documented prompt is not proof of fresh MFA.
Actual registration claims, Conditional Access/MFA, local-factor verification,
same-user binding and concurrency remain IAM-07/IAM-08/IAM-12 runtime trials.
No organizational credentials or live directory were inspected. Internal sources
were unnecessary for this protocol defect; operator onboarding remains unchanged.

## Original provider and authorization review

Verified 2026-10-26 using Microsoft Learn documentation tools and official OWASP material. This register supports the selected design; it is not live tenant qualification. The current product stack already selects backend OIDC, FastAPI and PostgreSQL. Organization-specific onboarding was checked separately and is not reproduced in reusable product artifacts.

| Primary source | Verified constraint and design consequence |
| --- | --- |
| [Microsoft ID token claims](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference) | `oid` is immutable within its directory; `tid` identifies that directory. Email, name and preferred username are mutable. Bind identities to verified directory/object IDs, retain issuer/provider context and never link by email. |
| [Microsoft tenancy models](https://learn.microsoft.com/en-us/entra/identity-platform/single-and-multi-tenant-apps) | A third-party application can require a customer-created single-tenant registration. ASA supports multiple tenant-specific registrations; Microsoft multitenant app registration is a distinct deployment choice. |
| [Authorization Code flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) | Backend confidential clients support OIDC/code with PKCE and exact registered redirects; client secrets or certificate credentials are supported, with certificates recommended for security. Use a maintained library, Web callback, S256 and backend custody. |
| [Registration](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app) | Directory-side registration establishes trust and selects audience/callbacks. A portal configuration form cannot supply directory administration or consent authority. |
| [Group claims and application roles](https://learn.microsoft.com/en-us/entra/identity/hybrid/connect/how-to-connect-fed-group-claims) | Group claims can overflow; filtered assigned groups and nested membership have constraints. Entra application roles are a valid alternative, but portal-owned membership/roles were selected. No group claims or Graph access is required for this first release. |
| [Revoking user access](https://learn.microsoft.com/en-us/entra/identity/users/users-revoke-access) | Entra cannot directly revoke a cookie issued by an application. ASA owns immediate suspension and bounded revalidation. The one-hour lease is an ASA policy, not a Microsoft propagation guarantee. |
| [OWASP authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) | Deny by default and validate authorization for every request. RBAC remains intersected with tenant/object/source relationships and current policy. |
| [OWASP authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) | MFA, safe authentication responses, session controls and recovery are required concerns. Local operator login remains a separately hardened limited capability. |

Selected: tenant-local JIT accounts, portal-managed groups, finite permission catalog, dedicated local recovery and draft/test/activate identity settings. Rejected for V1: relying on email as identity, accepting arbitrary Entra role/group claims, shared provider tokens in the SPA, and dual Git/database ownership of federation. Deferred: SCIM/group synchronization, SAML, ordinary local accounts, automatic identity linking, shared Microsoft multitenant registration and an additional identity-broker service.

Fixed application/AI stacks were retained; every new capability is deterministic. The system-design review added protected administration grants, exact configuration test binding, task freshness fencing, transactional last-administrator protection and denial-aware restore. Cloud IAM/provisioning and model/runtime selection are unchanged. Current application/credential existence, exact registration permissions, organization Conditional Access, upstream propagation, concurrency and production behavior remain unverified until IAM acceptance trials.

## Existing Slack channel alignment

The 26 October review used Tavily Extract against official Slack documentation because no vendor documentation connector was available for Slack. [message.im](https://docs.slack.dev/reference/events/message.im/) is an Events API direct-message event with `channel_type=im` and requires the reviewed `im:history` scope; [request verification](https://docs.slack.dev/authentication/verifying-requests-from-slack/) specifies signing-secret verification over original request bytes. The bounded two-channel account-pairing sequence, exact commands, expiry and portal identity lease are product design decisions, not a Slack-provided SSO capability. Existing installation permissions must qualify this flow; no scope or installation was changed.
