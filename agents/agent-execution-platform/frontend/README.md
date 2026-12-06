# AEP + ASA web foundation

The React Router Data-mode application bootstraps current access through the
same-origin API. Project selection is explicit. Project creation displays a
pending receipt, without claiming an active execution environment. One mounted
foundation owns session and project state for persistent AEP and ASA navigation.
Project-selection overviews are `/execution` and `/support`; scoped destinations
are `/t/:tenantId/p/:projectId/execution` and `/t/:tenantId/p/:projectId/support`.
Foreign deep links do not select a project. Logout clears both areas. Agent
activation/execution and support workflows are explicitly pending, with no fake data
or unsupported API commands.

The scoped Agent Execution area loads the release-owned profile catalog only with
current `project.agents.read` permission. Users can preview the nine profiles or
choose Custom as a blank General starting point. Responses are schema-validated;
scope changes, logout and shared client invalidation clear previews and reject late
results. Profile selection grants nothing and does not save or activate an agent.
See the [profile catalog guide](../docs/development/agent-profile-catalog.md).

Saved drafts can be listed, opened and revised through Purpose → Capabilities →
Review. Authors can edit purpose, resource/budget references and model-call, cost
and duration limits, plus explicitly requested scalar Safeguards. The editor preserves other capability settings and profile
provenance and submits the exact expected revision. It validates returned scope, settings and revision, rejects
older projections, and clears protected content when scope or access changes.
Authors can also start a new draft from a profile or Custom, supply explicit
resource/budget references and finite usage limits, and save after review. No model
or optional capabilities are selected automatically. Review distinguishes requested
ceilings from unchecked effective access; saving grants nothing. Code-off clears
its code-egress/destination requests with a visible disclosure. Eligible capability selection,
configuration checks and activation remain pending.

Current authors can disable a saved agent after saving or explicitly discarding
unsaved edits. Disable clears the active head and preserves revision history.
The editor validates the exact command result and retains an uncertain command's
payload/key for an eligible explicit retry. Scope changes discard protected
content and reject late responses. This control does not qualify runtime stopping
or reconciliation of admitted effects.

A local Playwright trial now verifies Custom/profile draft creation, revision,
navigation, explicit project selection after reload, narrow layout and sign-out
against the actual HTTPS API and PostgreSQL. Independent storage observations
confirm immutable revisions, profile provenance and no execution effects.
Authentication and static-file delivery are fixture setup; see the
[draft verification boundary](../docs/development/agent-drafts.md#verification).

Model connections have their own tenant/project owner selector and permission
checks. Users can create metadata drafts, inspect them, and save immutable
revisions using the expected revision. Tenant administration does not require
project membership; model access does not require agent access. Managed and
self-hosted provider metadata remain unverified draft intent. These forms do not
stage credentials, contact providers, or activate connections. See the
[model draft guide](../docs/development/model-connection-drafts.md).

Uncertain agent and model creation leave separate opaque operation markers in the
existing session client, preventing a fresh create after owner navigation or access
refresh. Validated late success clears only its own marker; a denial on a later
retry does not prove that the original request had no effect. The guard is
in-memory and ends at sign-out, client disposal or full page reload.

Uncertain saves retain their payload and retry key in memory. Explicit retry
requires a valid server-advertised window, checked against both elapsed clocks;
page lifecycle changes revoke retry permission. Missing or expired timing,
conflicts and uncertain outcomes require checking the latest revision. Validation
rejections leave input editable. No mutation is automatically replayed.

Session credentials remain in Secure HttpOnly cookies; CSRF exists only in
memory. Query keys include principal, tenant, project and authorization
revisions. Scope changes cancel requests through body consumption, dispose
registered streams and remove prior cache data. Late results cannot repopulate
that scope. No browser persistence or automatic mutation retries are enabled.

Logout sends the same current contract identity as other mutations, without
adding an idempotency key. A `409 contract_mismatch` response offers **Reload
current access**. Reload obtains a fresh session bootstrap and preserves safe
form text in memory; it never repeats the rejected action. The user must invoke
any subsequent mutation explicitly. Missing or malformed identity is a separate
`422 invalid_input` response, not a release-reload signal.

## Development

Use the exact Node/npm support interval and dependency pins in `package.json`.
Run `make sync` from the application root (or `npm ci` and
`npm --prefix tools/openapi ci` here), then `npm run dev`. `npm run build` checks TypeScript and builds
with Vite. The local development server does not provide a fake login.

`npm run generate:contracts` regenerates the canonical OpenAPI types and the
transitive runtime schema subset. The generator has its own lockfile and
TypeScript 5.9.3 under `tools/openapi`; application TypeScript remains 7.0.2.
Generated schema properties and source identities are preserved exactly.

The independent foundation oracle owns first acceptance. Focused body-lifetime
regressions are in `src/lib/session.body.test.ts`; guarded logout and explicit
reload cases are in `src/lib/contract-identity.test.tsx`. These supplement the
unchanged full foundation oracle after it passes. This is local foundation
coverage; full browser journeys, accessibility qualification and production
release gates remain open.
