# Prompt-cache contract foundation

This guide describes the local W-01-C16 contract foundation and its PC-01
conformance surface. The [prompt-prefix caching contract](../contracts/behavior/prompt-prefix-caching.md)
owns the complete behavior; the [implementation plan](../implementation-plan.md)
and [acceptance catalog](../contracts/acceptance.json) retain the later work.
Passing local checks establishes structural agreement and exact matching of
synthetic observations. It does not qualify current authority, provider support,
cache hits, billing, browser behavior or production readiness.

## Canonical shapes and generated artifacts

The [domain schema](../contracts/schemas/domain.schema.json) owns ten closed roots:

| Root | Structural purpose |
| --- | --- |
| `PromptCacheOption` | Named mode, native mapping, lifetime and billing basis. |
| `PromptCacheCapabilities` | Capability state, options, retention/scope metadata and qualification identity. |
| `PromptCachePolicy` | Allowed options/default, cache scopes and retention ceiling. |
| `PromptCacheChoice` | Selected option and expected capability/policy digests. |
| `PromptCacheOptionsView` | Eligible-choice projection, state, default and bounded blocker. |
| `ResolvedPromptCache` | Pinned option, digests and selection source. |
| `ServiceModelBinding` | Service owner and authority-domain binding. |
| `ServiceModelCacheAdmission` | Request/reservation/profile identities, digests and resolved caching. |
| `CacheWriteUsage` | One cache-write usage class. |
| `ModelUsage` | Usage availability, token counters, write classes and cost metadata. |

The [Python generator](../../tools/prompt-cache-contracts/generate.py) reads that
schema and emits [structural types](../../src/ai_support/prompt_cache_types.py),
including nested references and a source SHA256. Type annotations do not enforce
runtime constraints. The server validator reads the packaged domain schema;
conformance checks its agreement with the canonical source.

The [client generator](../../frontend/tools/openapi/generate.mjs) reads the
[OpenAPI document](../contracts/openapi.json) and domain schema. It adds the ten
roots to an in-memory generation document, emits their TypeScript types in
`frontend/src/lib/generated/api.ts`, follows local references into
`runtime.schema.json`, and records original source hashes in `identity.json`.
Internal records receive types without adding public routes or modifying the
canonical OpenAPI document. Generated artifacts must be regenerated, not edited
by hand.

The surrounding canonical records carry caching through model profiles,
configuration policy/options, model selection, resolved selection and prepared
input. `ModelReceipt.usage` uses `ModelUsage`; `usage_tokens` has no compatibility
alias. `ServiceModelRequest` exposes no caller-supplied caching parameters.
These shape relationships do not implement persistence, admission or dispatch.

## Callable behavior and authority boundary

The [server module](../../src/ai_support/prompt_cache_contracts.py) exposes:

```python
validate_cache_contract(name, value)
validate_cache_profile_option(profile, wire, option_id, observation)
```

`validate_cache_contract` accepts one of the ten root names, validates a closed
JSON object against its schema and returns a detached copy. Unknown roots,
unknown fields, missing required fields and invalid schema values raise
`ValueError`. It rejects non-JSON objects, cycles and nonfinite values without
coercion. Schema validation does not settle cross-field policy, accounting or
qualification semantics.

The [client validator](../../frontend/src/lib/prompt-cache-contracts.ts) exports
`validateCacheContract(name, value)`, `CacheContractName` and `CacheContracts`.
It validates and returns the same detached snapshot using the generated runtime
schema, without coercion, defaults or removal of unknown properties. Invalid
inputs throw a bounded error without echoing their contents. This is shape-only
validation; the browser cannot establish authority or provider support.

`validate_cache_profile_option` validates the supplied `ModelProfile` and
`ModelWireContract`, then requires exactly these observation fields:

```text
current_authorized, qualification_verified,
profile_digest, wire_contract_digest, serializer_digest,
qualification_record_id, model_profile_id, provider_revision,
wire_contract_id, protocol, option, native_fields
```

Both authority flags must be literal `True`. The profile and wire digests must
match their canonical JSON bytes; the capability digest excludes its own digest
field. Qualification identity, profile identity, revision, wire identity and
protocol must match the supplied records. The selected option must exist exactly
once, equal the observed option and have the exact permitted native projection.
Disabled options additionally require `disable_supported=True`. Success returns
a detached `PromptCacheOption`; rejection raises `ValueError`.

The caller owns authentication, current authorization, qualification evidence
and observation freshness. The predicate compares supplied observations; it does
not independently obtain or authenticate them. `serializer_digest` is checked
for digest syntax, not against a loaded serializer or signed qualification
record. No request is dispatched, credential acquired, policy ceiling enforced,
signature verified, cache entry created or usage settled by either validator.

The implemented comparison table is a local predicate contract, not a promise
that a provider currently supports or admits any option:

| Protocol | Wire mode / mode / lifetime | Compared native fields |
| --- | --- | --- |
| `responses` | `provider_default` / `automatic` / `provider_managed` | Empty object. |
| `responses` | `openai_implicit` / `automatic` / `30m` or `12h` | `prompt_cache_options` with `mode=implicit` and the exact `ttl`. |
| `responses` | `openai_bypass` / `disabled` / `none` | `prompt_cache_options` with `mode=explicit`. |
| `messages` | `anthropic_automatic` / `automatic` / `5m` or `1h` | `cache_control` with `type=ephemeral` and the exact `ttl`. |
| `messages` | `anthropic_bypass` / `disabled` / `none` | Empty object. |

Other combinations fail, including provider-default caching under `messages`.
Synthetic Messages comparison does not activate a native Messages adapter.
The canonical protocol/runtime qualification gates still apply. TTL and Off
are not deletion guarantees; cache keys and options do not establish tenant
isolation or permission to retain content.

## Project policy resolution

The W-02 [project resolver](../../src/ai_support/prompt_cache_policy.py)
accepts keyword arguments `profile`, `wire`, `serializer_digest`,
`effective_policy`, `observations` and `choice`. The caller must supply
current management authority, the complete policy after applying tenant
and platform ceilings, and authenticated observations keyed by allowed
option ID. The resolver cannot establish these facts or publish a policy.

Require one exact observation per allowed option. Check the profile, wire,
native fields and current serializer even for options the user did not
select. Reject the whole configuration if its default is outside the list
or any offered option fails. Automatic caching needs permission and a known
upstream scope allowed by policy. A hard ceiling requires a proven maximum
after the last eligible use or refresh. A reuse TTL supplies no such proof.
Disabled mode requires the qualified bypass mapping. It makes no deletion
claim and leaves the ordinary data policy in force.

A null choice inherits the configuration default. An explicit choice must
match both the capability digest and the SHA-256 of the complete canonical
effective policy. Any mismatch raises `ValueError` without a fallback.
Success returns independent `PromptCacheOptionsView` and
`ResolvedPromptCache` records. The project path excludes service profiles.
The live configuration owner must still recheck authority, preserve the
selection and coordinate publication and replay. Existing unavailable
draft views stay unavailable.

Run `python -m pytest tests/unit/test_prompt_cache_policy.py` to check this
component separately from the original conformance inventory.

## Prepared Responses requests

Use [`check_response_plan`](../../src/ai_support/model_request_plan.py)
for a qualified serverless Run binding with token billing. Pass the
independently verified preparation digest and IDs, admitted binding,
current owner facts, measured input count, reservation and actual request
bytes. The plan digest covers the canonical `CanonicalModelRequestPlan`.
`planned_request_bytes` counts the canonical body. The wire byte limit
also applies to the received bytes. The input manifest digest identifies
the original task inputs. Check the request against the exact schema,
tool manifest, model and qualified native fields. Preserve numeric
literals, ordered arrays and text.

The trusted compiler supplies a [sequence](../../src/ai_support/response_prefix.py)
of canonical, separately approved arrays. Keep stable instructions first,
then references in their original lower-trust channel, history and the
current turn. Preserve opaque reasoning and complete tool exchanges.
Review the provider guidance on [prefix stability](https://developers.openai.com/api/docs/guides/keep-prefix-unchanged),
[reasoning items](https://developers.openai.com/api/docs/guides/reasoning#keeping-reasoning-items-in-context)
and [function results](https://developers.openai.com/api/docs/guides/function-calling#handling-function-calls)
when qualifying a profile.

For same-binding history, `ResponseContext.select_history` supplies
the current ordered [continuation records](../../src/ai_support/response_history.py)
from the task owner. Use one approved model response and one record
per following tool result in each interaction group. Keep user messages
in separate groups. The exact rendered array needs independent approval
even when it is a preview of a larger protected payload. Use the original
record and artifact identities, producing receipt, model profile and
complete input manifest to check provenance. A different producer changes
the prefix identity even if it generated the same text.

Apply the lower original and current context bounds. Limit the number of
records by `closure_members` and their combined record and payload bytes
by `closure_metadata_bytes`. The controller must return the same approved
selection at release. A missing original, mixed task binding or changed
authorization blocks the request. Possession of an SDK transcript supplies
no approval. See the [history checks](../../tests/unit/test_response_history.py).

Reassemble task context and verify all inherited inputs, including
uncited sources. Count repeated references against the effective
dependency limit. Keep the returned prefix identity protected. Supplying
it on append requires unchanged settings, ordered groups and dependency
versions. Reconstruct with no prefix claim when the foundation changes.
Both paths check authority, time and the current resource decision at
release. The [provider cache](https://developers.openai.com/api/docs/guides/prompt-caching)
may still miss.

The accounting owner supplies the active hold, price revision, prices and
complete permitted write classes. Use the full input and reserved output.
Reject a shortfall, a hold above the profile ceiling or write charges
under bypass. The caller still verifies signatures, selects mandatory
material from the original records, measures the complete input with the
qualified tokenizer and fences lease, permission and funds through
dispatch. These checks perform no network calls or ledger changes.

## Service and accounting checks

The owner supplies current authorization and verified evidence to
[`resolve_service_cache`](../../src/ai_support/service_cache_bindings.py).
The candidate record binds the canonical service request and exact native
body. Routing and extraction use the service profile default. Embeddings
and verified absence of caching use null. On replay, pass the retained
admission, its verified digest and original profile to `recheck_service_cache`.
The original choice must satisfy both policies. A replacement profile,
owner, reservation, body or revoked choice fails the check.

[`check_model_usage`](../../src/ai_support/model_usage.py) returns detached
counters and the known input total or lower bound. No input evidence gives
a null bound. The qualification verifier and capability record decoder
also require complete zero-cost token observations without cache writes.

[`reservation_cost`](../../src/ai_support/model_accounting.py) uses integer
microunits per declared token block. Supply the verified price revision,
all permitted write classes, full input count and output limit. It rounds
the worst-case sum up once. `check_receipt_cost` checks exact request,
reservation and model binding correspondence. Held reservations return
null. For settlement it requires a verified provider receipt with a billed
amount or complete counters and exact prices. A fractional result requires
the billing owner's decision. A no-charge release needs explicit evidence.
Preserve the hold and quarantine contradictory receipts.

These checks do not verify signatures, dispatch, settle accounts or retry
calls. The caller must obtain the current originals and commit changes in
the owning domain. Dedicated GPU billing remains with the capacity owner.

## Generation and drift checks

The browser generator retains the original 208 definitions and 29 reviewed
controls. Run, TaskGroup and TaskView and their three page types bring
the browser total to 243. It refuses deployment, service database and private approval
roots, including indirect references. The 60 definitions reached only by
the deployment graph remain subject to exact canonical and packaged server
comparisons. The complete reviewed inventory covers 303 definitions.
No server schema or public API operation changes with this split.

Run these commands from `agents/agent-execution-platform`. The conformance driver
requires Python 3.12, uv 0.13.10, Node.js 26 and npm 11.20.0, using the committed
Python, frontend and generator locks. The root project's wider development
version support does not widen this frozen conformance environment.

Regenerate the Python artifact, or compare its exact bytes without writing:

```bash
python3.12 -B tools/prompt-cache-contracts/generate.py
python3.12 -B tools/prompt-cache-contracts/generate.py --check
```

Install the locked client generator dependencies, then regenerate or compare:

```bash
npm ci --prefix frontend/tools/openapi --no-audit --no-fund
node frontend/tools/openapi/generate.mjs
node frontend/tools/openapi/generate.mjs --check
```

Each generator's `--check` exits nonzero for missing or stale generated bytes.
The client check prints `status=current` or `status=stale` with the mismatched
filenames. Generation alone is not runtime validation. The conformance driver
also runs the client drift check under a read-only Node filesystem permission
boundary.

## Local conformance commands and evidence

From the same project directory, select one mode:

For `all`, explicitly set `AEP_COSIGN_EXECUTABLE` to the absolute path of the
locally prepared pinned native verifier. The driver validates this prerequisite
before sanitizing child environments and forwards it only to backend verification.
Native tests verify its exact digest; missing or skipped native proof fails.
See [validation-driver obligations](prompt-cache-validation.md) for the canonical
signature/file-consumer mapping and source-bound evidence.

```bash
python3.12 -B tools/prompt-cache-validation/check.py server
python3.12 -B tools/prompt-cache-validation/check.py client
python3.12 -B tools/prompt-cache-validation/check.py components
AEP_COSIGN_EXECUTABLE=/absolute/path/to/cosign \
  python3.12 -B tools/prompt-cache-validation/check.py all
```

| Mode | Required local coverage |
| --- | --- |
| `server` | Server shape/profile oracle, focused Ruff and mypy checks, locked Python inventory and Python generation drift. |
| `client` | Client shape oracle, frontend lint/format/type checks, locked application/generator inventories and client generation drift. |
| `components` | Both lanes plus independent Python/TypeScript shape parity. |
| `all` | Components plus the foundation backend contract oracle, backend type checking, documentation links and frozen source-obligation closure. |

For the complete scoped conformance command from the Git checkout root, use:

```bash
AEP_COSIGN_EXECUTABLE=/absolute/path/to/cosign \
  python3.12 -B agents/agent-execution-platform/tools/prompt-cache-validation/check.py all
```

The driver freezes tracked and safe nonignored untracked project files in a
private snapshot. Dependencies are installed from frozen locks there; caller
package-manager, test and provider configuration is not a substitute for this
environment. Mandatory cases must be collected and pass, with no skipped or
unexpected outcomes used to fill coverage. Tests exercise synthetic profiles,
negative shapes, mapping rejection and agreement across independent oracles.
The `all` mode is this scoped suite, not every repository test or live campaign.

Each stage reports an exit code and a private diagnostic report path. The final
JSON includes `status`, `mode`, snapshot identity, `first_failure`, `diagnostics`
and `qualification=local-contract-and-synthetic-profile-predicate-only`.
Reports retain bounded classifications, safe frames and hashes; unavailable or
truncated detail is not evidence of success. Source/snapshot stability and
snapshot cleanup are explicit stages. Cancellation or unverified cleanup can
retain an owner cleanup lease instead of certifying teardown. Preserve failed
evidence and follow the controlling workflow's recovery procedure.

## Remaining qualification obligations

The [implementation contract](../contracts/implementation.json) assigns the
remaining work to existing owners. A local conformance result is not an
acceptance-catalog update or a release/activation receipt.

| Owner criterion | Acceptance | Evidence still required beyond this foundation |
| --- | --- | --- |
| W-01-C16 | PC-01 | Current-authority integration and exact qualified profile/option mapping before real dispatch; retain full PC qualification. |
| W-02-C11 | PC-02, PC-03 | Scoped management rights, authoritative policy intersection, CAS publication, API readback and qualified retention and scope evidence. |
| W-04-C19 | PC-05, PC-06, PC-07, PC-08, PC-09, PC-10 | Immutable Run/service pins, independent model/cache bindings, trusted stable prefixes, fresh lineage/revocation checks, signed native dispatch, disjoint usage, conservative reservations and unknown-spend handling. |
| W-06-C20 | PC-04 | Real API/browser model-selection journey, permitted/inherited/unavailable states, accessible review and stale/foreign-choice rejection. |
| W-08-C15 | PC-11, PC-12 | Exact-release measurements of quality, latency and accepted-task economics, realistic provider failures, rollout and rollback. |

Full PC-01–PC-12 and [Q-PROMPT-CACHE](../contracts/compatibility.json) remain
required for the exact provider/API/model/deployment/adapter/serializer/options/
price release. [I-21](../contracts/design-readiness.json) also requires native
Q-AGENT-RUNTIME conformance and independent current-authority, signed-request,
billing, browser, latency and rollback evidence before activating an option or
exposing it as eligible for Run admission. Unqualified choices stay unavailable.
Do not infer cache hits, savings, a verified bypass or safe retention from static
types, synthetic flags or passing local checks. Mixed-binding materialization,
paid runtime calls and production qualification remain separate obligations.

## Callback-free JSON input restoration

Check built-in object, array and scalar types by identity before any key
comparison or serialization. Reject subclasses, cycles and nonfinite numbers.
The existing field schemas decide where finite floats are valid. Validation
returns a detached result and leaves the caller's input intact.

The [shared regression tests](../../tests/unit/test_json_input_boundaries.py)
use callback markers and serializer guards to check the ordering of these
operations on nested data.
