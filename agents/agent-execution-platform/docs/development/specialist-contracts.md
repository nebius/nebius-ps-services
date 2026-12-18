# Specialist contract foundation

The specialist foundation validates release catalogs, input/result shapes and
model-binding choices. It does not call a provider, admit a task or qualify a
live runtime. A valid binding is a deterministic choice over supplied trusted
observations, not an authorization grant.

## Backend and frontend interfaces

`ai_support.agents.specialist_contracts.SpecialistContracts` loads the packaged catalog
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

### Launch examples and the current budget

Five positive `TaskLaunch` examples in the frozen corpus predate
`budget.max_model_calls`. Both test suites first reject the original
request. They require the vector ID and the SHA-256 of the complete
historical call to match before adding `max_model_calls: 1` to a copy.
The suites reject an unknown ID, changed input, zero, a boolean and a
value above 10,000. The historical bytes remain unchanged. No application
parser adds a missing budget or grants a call.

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
artifact probe preserves the historical consumer prefix and the three SDK
source additions. It checks the single added Markdown rule against an exact
inventory of support instructions. The probe verifies the migration and current
permission files separately, checks the fixed resource-control schema and binds
the installed consumer to the verified resource digests. The generated runtime
lock retains a separate byte comparison. Archive checks alone leave installation
and complete acceptance unverified.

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
The current runtime comparison follows 12 additional roots for deployment,
mandatory duties, activation, actions and Jira. It pins the 89 additional
definition names and checks the generated definitions against their sources.
All 1,218 original TypeScript members remain present. Of these, 1,153 are
unchanged and 65 have explicit before and after digests. The comparison
requires exactly 102 named additions and checks the declarations of the 38
most recent additions as a group. The 36 comparison tests include both-side
mutation and semantic reversion. Exported interfaces, type parameters and
heritage remain checked independently. These checks leave the original API
baseline, shape corpus and earlier complete acceptance evidence intact.

The [profile catalog](agent-profile-catalog.md) and [agent drafts](agent-drafts.md)
add scoped API behavior. Provider execution, independently authenticated model
grants, full agent activation and production qualification remain separate
requirements. Neither fixture graphs nor passing shape checks confer delegation.

## Callback-free JSON input restoration

Check exact built-in JSON types before serializing a snapshot or passing
an input or result to the schema registry. Reject foreign keys and values
without invoking their callbacks. Check that an error code is an exact
string before looking it up.

Keep the existing bounds, cycle checks and finite-float rules. Validated
inputs and results retain their identity. Binding selections and snapshots
remain detached from the caller's mutable data.

The [shared regression tests](../../tests/unit/test_json_input_boundaries.py)
use callback markers and serializer guards to check the ordering of these
operations on nested data.
