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
`python -B tests/slice021/check.py complete` with `AEP_COSIGN_EXECUTABLE` set to
the existing pinned local Cosign binary. Only the backend regression command
receives that prerequisite; its JUnit report must include the actual native
role-artifact test and contain no skipped or failed cases. The frontend-only
lane needs no Cosign binary. The complete lane retains 286 unique
vectors and 453 results across backend, frontend, artifact and documentation
checks. It verifies original consumer/archive negatives, generated-output drift,
static type inclusion and an installed wheel outside the source trees.

The historical build-wheel manifest and seven wheel identities are unchanged.
An explicit current source composition separately binds `pyproject.toml` and raw
`uv.lock`, rejecting old, mixed and changed inputs before setup effects. The
artifact probe binds the accepted current smoke implementation while preserving
the historical consumer prefix and archive predicates, with only three exact
SDK source-archive additions. Raw runtime-lock bytes are verified separately in
the sdist and wheel; they are build-derived, not a sixth canonical schema file.
These fixture-owner controls do not by themselves establish a new complete-lane
or installed-artifact result.

A fresh frozen 1,209-file candidate passes the complete specialist command:
all 453 original result identities over 286 unique vectors and all 24 stages.
The 16 declared commands include actual pinned Cosign verification, installed
consumers and 18,612 design assertions. Source/runtime and raw index bindings
remain stable; all seven owned temporary trees and phase owners are absent.
This includes current SDK/comparator inputs and the corrected journal readiness
row, but predates newer Case authority and saved-capability UI changes. Prior
failures remain retained. This is local contract/artifact qualification.

The generator probe preserves the original specialist, previous runtime and
model-draft schema closures, then admits explicitly enumerated reviewed consumer
extensions. The Support closure independently follows canonical references from
`CaseCreate`, `Case` and `CommandReceipt` and requires exactly six definitions.
Its TypeScript comparison retains all 1,218 original API member identities;
reviewed changes require explicit old/new byte bindings, and additions require
an explicit member list. The current comparison has 39 reviewed changes and
1,179 unchanged members, plus the same 33 additions. Twelve newly reviewed pairs
implement the accepted ASA/AEP boundary; one separately records the existing
federation test-start Location on HTTP 200. The prior 26 pairs remain unchanged.
All 26 comparator test methods pass, including both-side mutation and semantic
reversion controls. The separate source/archive-owner suite passes 69 checks;
neither result is a new full specialist or frontend acceptance run. Exported interface declarations, type parameters
and heritage remain checked independently; duplicate declarations and unexpected
members fail. The original API baseline and shape corpus remain unchanged.

The [profile catalog](agent-profile-catalog.md) and [agent drafts](agent-drafts.md)
add scoped API behavior. Provider execution, independently authenticated model
grants, full agent activation and production qualification remain separate
requirements. Neither fixture graphs nor passing shape checks confer delegation.
