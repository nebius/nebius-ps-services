# AEP + ASA web foundation

The React Router Data-mode application bootstraps current access through the
same-origin API. Project selection is explicit. Project creation displays a
pending receipt, without claiming an active execution environment. One mounted
foundation owns session and project state for persistent AEP and ASA navigation.
Project-selection overviews are `/execution` and `/support`; scoped destinations
are `/t/:tenantId/p/:projectId/execution` and `/t/:tenantId/p/:projectId/support`.
Foreign deep links do not select a project. Logout clears both areas. Agent
creation/execution and support workflows are explicitly pending, with no fake data
or unsupported API commands.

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
