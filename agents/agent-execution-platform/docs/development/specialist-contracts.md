# Specialist contract foundation

The specialist foundation validates release catalogs, input/result shapes and
model-binding choices. It does not call a provider, admit a task or qualify a
live runtime. A valid binding is a deterministic choice over supplied trusted
observations, not an authorization grant.

## Backend and frontend interfaces

`ai_support.specialist_contracts.SpecialistContracts` loads the packaged catalog
and validates the five core templates and nine versioned profiles. `profile`
requires the exact profile identifier, revision and digest. `profiles` returns
detached catalog records. `validate_input` and `validate_result` select each
template's canonical aliases; unknown templates and invalid shapes are rejected.

`TrustedBindingSlot` holds an immutable projection of a stored definition and
optional attachment. `BindingContext` combines those slots with tenant, project,
workspace, purpose defaults and eligible selections. The caller must obtain
these observations from authoritative owners; request payloads cannot supply
trusted authority. `choose_bindings` checks scope, identity, the bounded parent
graph, purpose, eligibility and override policy. An explicit invalid selection
fails instead of falling through to another choice. Each `BindingChoice` exposes
a detached selection. `SpecialistContractError.code` supplies a bounded rejection
category without disclosing input values.

The frontend exports `validateSpecialistContract`, `validateSpecialistInput` and
`validateSpecialistResult` from `src/lib/specialist-contracts.ts`. These validate
wire values against generated contracts. They do not replace server permission
checks or establish model availability. Static TypeScript assertions accompany
the runtime tests.

## Generated inputs

The canonical sources are `docs/contracts/agent-templates.json` and the domain
schema. Regenerate and then check the producer outputs through their owners:

```sh
uv run --locked python tools/specialist-contracts/generate.py
uv run --locked python tools/specialist-contracts/generate.py --check
node frontend/tools/openapi/generate.mjs
node frontend/tools/openapi/generate.mjs --check
```

`tools/specialist-contracts/generate.py` owns packaged catalog consistency.
`frontend/tools/openapi/generate.mjs` owns generated frontend types and runtime
schemas. The OpenAPI generator has its own locked npm dependencies in
`frontend/tools/openapi`; install both npm trees before generation.

## Acceptance and proof boundaries

Use the [specialist fixture instructions](../../tests/slice021/README.md) to
prepare an existing CPython 3.12 environment and run
`python -B tests/slice021/check.py complete`. The complete lane retains 286 unique
vectors and 453 results across backend, frontend, artifact and documentation
checks. It verifies original consumer/archive negatives, generated-output drift,
static type inclusion and an installed wheel outside the source trees.

The [profile catalog](agent-profile-catalog.md) and [agent drafts](agent-drafts.md)
add scoped API behavior. Provider execution, independently authenticated model
grants, full agent activation and production qualification remain separate
requirements. Neither fixture graphs nor passing shape checks confer delegation.
