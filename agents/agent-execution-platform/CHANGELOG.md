# Changelog

## [Unreleased]

- Add the local authenticated foundation: signed OIDC login, current permissions,
  forced PostgreSQL row-level security and atomic pending project receipts with
  scoped idempotent replay.
- Add a scoped web foundation, authorized project/model pagination and inactive
  model-connection drafts. Reject unsupported identity-provider kinds and bound
  issuer fetches and resolver concurrency.
- Enforce contract identity before mutation effects, including logout, and offer
  explicit client reload without replaying rejected mutations.
- Add independent database/protocol oracles, focused backend/client regressions
  and isolated reproducible contract generation. Validation covers local fixtures;
  full W-01, Kubernetes deployment and production qualification remain pending.
- Add the initial root Python package, independent deployment package and React
  frontend scaffold, with separate dependency locks and development checks.
- Preserve the designed `src/ai_support/`, `frontend/` and `deployment/` layout.
