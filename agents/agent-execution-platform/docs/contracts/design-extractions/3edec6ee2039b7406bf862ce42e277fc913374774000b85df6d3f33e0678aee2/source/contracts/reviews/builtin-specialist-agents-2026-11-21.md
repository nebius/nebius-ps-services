# Built-in specialist agents: design review and delivery plan

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

21 November 2026 · edition 1.40 · semantic design selected; application delivery
**not-started**, formal schema/API materialization **pending**, runtime/model
qualification **not-run**.

## Accepted decisions and scope

[REQ-SA-01–REQ-SA-09](../behavior/builtin-specialist-agents.md#requirements-and-acceptance)
capture optional Decision Advisor, Troubleshooter and Judge templates, direct and
helper use, provider-first discovery, user-selected model settings, installation
defaults with authorized overrides, reasoning-model availability when a dedicated
scorer is absent, and diagnose/propose troubleshooting defaults.

The universal same-model rule is superseded for all agents, not just built-ins.
Root, ordinary helpers, specialists, reviewers and verifiers may use independent
eligible configurations. Per-binding immutability, mandatory duty ownership,
current authority, aggregate budgets and no silent substitution remain required.
The [research record](../research/builtin-specialist-agents-2026-11-21.md) compares
Cynefin, RPD, bounded rationality, ReAct, Reflexion, ToT, MCTS/LATS and modern loops,
and qualifies the Jev/vLLM model claims.

The existing standalone design directory remains the requested destination. It
has no Git root or canonical managed spec pair. Apply the spec-maintenance
method's stable requirements, traceability and independent delivery status in this
layout; create no shadow document pair or publication receipt. This amendment
writes design artifacts and delivery metadata, not application code or services.
No CHANGELOG exists. Preserve historical edition evidence and the selected stack.

## Architecture and security review

| Concern | Selected resolution |
| --- | --- |
| Duplicate agent/tool registry | C-23 templates → project AgentDefinition revision → workspace attachment → typed helper binding; Agents is a discovery category. |
| Model equality conflicts with specialization | Independent per-binding resolution; retain one canonical admitted collection including root and immutable resume behavior. |
| Provider listing mistaken for task fitness | Separate discovery, capability conformance, evaluation, recommendation, configuration and activation states. |
| Typed scorer mistaken for reasoning agent | Optional narrow scoring step; reasoning model owns full analysis and explanations. Native scoring adapter requires qualification. |
| Helper authority laundering | Current caller/project/workspace/task/agent/attachment intersection and binding-specific gateway capability. |
| Judge treated as approval or verified truth | Advisory rubric result, abstention, deterministic checks and independently owned mandatory duties. |
| Correlated judges and pattern bias | Independent labeled holdouts, order/verbosity tests, competing hypotheses and disconfirming evidence. |
| Cost/recovery multiplication | Existing child admission, finite depth/fan-out, disjoint reservations, idempotent receipts and quiescence before release. |
| Evidence contamination | Diagnose/propose default; classify checks by effects and separate product execution from fixture/recovery interventions. |
| Readiness inflation | New acceptance entries are obligations; no template/schema/runtime/provider quality claim from document checks. |

The ai-agent-design review freezes all four behavior classes: deterministic
control, direct scoring/judging, fixed analysis workflows and bounded dynamic
troubleshooting. The AI component decision retains existing runtime/gateway and
reasoning-model access; typed scorers are conditional, branching/training/new
serving infrastructure deferred. The system-design review covers domain/data/API
ownership, security, recovery, cost, observability and rollout. Nebius consultation
is documentation-only; provider compatibility and account state remain unmeasured.
No application-stack reselection, migration shim or new component owner is needed.

## Formal materialization handoff

Before exposing the feature, W-01/W-02 must produce a matched contract candidate:

1. Extend the existing agent-template/result combinations, role catalog and
   AgentDefinition settings for the three templates and explicit helper references.
   The current two-template catalog remains the prior executable design baseline.
2. Materialize the pending workspace attachment/selection/binding prerequisites
   together with helper closure, readiness and scoped selection interfaces.
3. Replace the single `RunExecutionSnapshot.resolved_model` representation with
   one bounded canonical model-binding collection including root. Extend
   `ResolvedModelSelection` provenance and bind TaskLaunch, checkpoints, final
   prepared requests and usage to a binding ID/digest. No parallel old/new dispatch.
4. Support purpose-specific project defaults and authorized per-binding overrides;
   validate definition/attachment scope, mandatory duty ownership, precedence,
   dependency cycles and explicit invalid-choice rejection. Preserve complete
   model/settings/caching pairs within each binding.
5. Extend closed specialist input/result contracts, API request/response references,
   permission/object checks, data/protocol constraints, provider reservations and
   negative fixtures. Reuse existing agent/Run/model/workspace route owners.
6. Update the existing single-selection resolver and template-inventory assertions
   when their matched schemas/catalogs materialize. Keep recovery's `AEP_MODEL_PIN`
   oracle; apply it to each binding rather than deleting it. Add mixed-model
   success fixtures and cross-binding substitution/credential denial fixtures.

Existing domain/OpenAPI wires, template JSON and synthetic predicates are left
unchanged by this semantic edition. Narrative data/protocol and acceptance records
describe the new target with this explicit gap. In particular, static PC cache
fixtures do not prove multi-binding cache propagation. The public application root
was empty at planning; inspect it again before runtime implementation.

## Ordered delivery through existing packages

| Package | Vertical contribution | First owned SA obligations / scoped proof |
| --- | --- | --- |
| W-01 | Catalog, typed binding/input/result, data/API foundations and pending workspace prerequisites. | SA-01, SA-03: template lifecycle and independent binding materialization; no runtime-readiness claim. |
| W-02 | Provider/default setup receipts, helper authority and model/grant admission. | SA-02, SA-05: scoped selection, current grants, narrowing, no silent fallback or account sharing. |
| W-03 | Evidence/context lineage and bounded specialist handoff. | SA-10: authorization before relevance; hostile source and cross-workspace denial. |
| W-04 | Actual per-binding dispatch, lifecycle and three specialist behaviors. | SA-04, SA-06–SA-09: provider serialization, cancellation, resource/authority bounds, diagnostic and judge semantics. |
| W-05 | Optional verified reflection memory under existing retention/revocation. | Inherit SA-10; no generated lesson becomes authority or verified truth. |
| W-06 | Provider/setup and Tools & Connections → Agents journeys; direct/helper use. | SA-11: accessible saved drafts, recommendations, overrides, review and scoped failures. |
| W-07 | Only useful auth-scoped model/catalog/readiness caching. | Inherit SA-02/SA-04/SA-10; no stale catalog grants access or rewrites model pins. |
| W-08 | Exact-release model/rubric quality, safety, performance and operational rollout. | SA-12 and all inherited SA obligations; Q-SPECIALIST-AGENTS plus existing gates. |

Keep all W packages not-started and SA obligations not-run until complete evidence
exists. I-22 freezes provider/adapter/model/settings compatibility before dispatch;
I-23 freezes evaluation/operational inputs before promotion. Setup's provisional
recommendations cannot close either input. Missing thresholds are explicit
qualification inputs, not invented passing scores or unresolved product behavior.

## Validation and acceptance

Required scenarios include direct and helper use, ordinary helper/reviewer/verifier
model differences, per-purpose defaults, qualified inheritance, invalid overrides,
provider outage and missing dedicated scorer, supported/unsupported settings,
template revision/detachment, undeclared binding and cross-child credential use,
changed defaults during resume, current revocation, cancellation, uncertain usage,
stale/contradictory evidence, familiar-but-wrong hypotheses, unauthorized repairs,
Judge order/verbosity/self-preference/injection and calibrated abstention.

Model quality tests compare expert-labeled holdouts and deterministic postconditions,
not the same model's self-certification. Freeze trial boundaries and exclude
intervened results from product-fixed claims. Compare a simple baseline against
each added method under matched budgets. Rollout qualifies exact configuration
revisions; disable fences new work and rollback never rewrites admitted pins.

Static validation for this documentation amendment will record contract/catalog
checks, Markdown/Python lint as applicable and changed-scope content/security
review. Runtime tests, provider inference, browser product testing and performance
trials are not part of this amendment. Existing synthetic HTML previews remain
unchanged and do not represent the new UI journey.

## Amendment verification

Observed changed-scope results:

- Integrated read-only contract validation passed **28,631 checks**, covering
  **445 definitions**, **347 API operations** and **543 runtime acceptance
  specifications**. The latter are specifications, not executed runtime tests.
- Markdown lint passed for all **17 changed Markdown documents**. Existing Python
  validators passed `ruff check --no-cache contracts`; no Python source changed.
- Independent design/security review found no actionable issue. Follow-up review
  confirmed synthetic packaging checks use `deployment_required` with no evidence
  claims, and negative fixture expectations/tamper cases remain unchanged.
- A separate traceability check confirmed one first owner for each of the 12 SA
  obligations, all runtime acceptance not-run and delivery packages not-started.

Validation used the documented `jsonschema==4.25.1` and
`openapi-spec-validator==0.7.2` in isolated temporary tooling outside this directory.
Comparison against a task-start snapshot covered 26 changed/new files. The first
validation pass exposed stale synthetic catalog/gate copies and two copied
delivery mutation lists; these were refreshed without weakening expected errors.
No new schema, application, provider, browser-product or model-quality behavior
was implemented or qualified. This evidence closes the documentation amendment,
not the formal materialization or runtime gates.
