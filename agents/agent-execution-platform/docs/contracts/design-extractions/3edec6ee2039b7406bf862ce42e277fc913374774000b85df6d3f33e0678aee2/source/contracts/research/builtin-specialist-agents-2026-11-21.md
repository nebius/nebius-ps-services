# Built-in specialist agents: research and design evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

21 November 2026 · edition 1.40 · public primary-source research and local contract
inspection. No provider calls, deployment, benchmark, training or live incident
trial was performed. [Selected behavior](../behavior/builtin-specialist-agents.md)
and [delivery review](../reviews/builtin-specialist-agents-2026-11-21.md) separate
documented mechanisms, design choices and unverified AEP outcomes.

## Executive assessment and provenance

Decision frameworks and agent algorithms solve different problems. Cynefin
selects a response strategy, Recognition-Primed Decision (RPD) proposes a plausible
course of action, and bounded rationality explains resource-limited search and
satisficing. ReAct supplies a reasoning/action/observation loop; Reflexion adds
feedback-derived episodic learning; Tree of Thoughts and MCTS/LATS add branching
search. Combining them is a design hypothesis, not established evidence of better
AEP incident diagnosis.

Local authority is the edition 1.39 design package, including platform agents,
workspace tools, provider administration, distributed tasks and prompt caching.
The referenced public application root was inspected and empty during planning;
no runtime implementation was available to qualify. The user explicitly removed
the prior cross-agent same-model requirement. Current wire schemas still encode
the prior single-selection baseline; this is a materialization gap, not runtime
support for the new policy. No internal organizational question required Slack or
Confluence retrieval; those sources were deliberately not queried.

Research used original papers, framework-owner explanations, first-person accounts,
official provider documentation and official project source. The Nebius public
documentation connector did not cover the Token Factory model API; Tavily
Search/Extract retrieved its separate official documentation site. Returned model
API examples had rendering artifacts, so the evidence supports the documented
catalog interface, not an independently validated client implementation. RPD's
publisher chapter/DTIC record was unavailable; Klein's own explanation and
interview support the mental-simulation account. The pasted attachment begins
mid-entry; no identity or claim was inferred for its missing first model.

## Concepts, mechanics and comparison

| Method | Mechanism and purpose | Engineering use | Limitations / cost | Primary source |
| --- | --- | --- | --- | --- |
| Cynefin | Situational sense-making: clear, complicated, complex, chaotic and confused/aporetic domains guide different responses. | Procedures for clear work; analysis for complicated work; bounded probes for emergent behavior; authorized stabilization during chaos. Reassess as evidence changes. | Not a diagnosis algorithm; "complex" is not synonymous with difficult. Multiple domains may coexist. | [Framework owner](https://thecynefin.co/effective-decision-making-support-tool) |
| RPD | Recognize a plausible first option and mentally simulate consequences, adapting or rejecting it sequentially. | Generate hypotheses from incident patterns/runbooks and predict observations before acting. | Human expertise is not equivalent to LLM familiarity. Require competing hypotheses and falsification to limit confirmation bias. | [Klein](https://www.gary-klein.com/rpd), [first-person interview](https://www.arcadiacognerati.com/podcast/recognition-primed-decision-making-with-dr-gary-klein) |
| Bounded rationality / satisficing | Search within limited information/computation and stop at an acceptable outcome rather than exhaustive optimization. | Explicit acceptance criteria, time/tool/token/cost bounds and an honest insufficient-evidence outcome. | Resource limits cannot relax safety or authorization. It supplies a decision principle, not model calibration. | [Simon Nobel lecture](https://www.nobelprize.org/uploads/2018/06/simon-lecture.pdf) |
| ReAct | Interleave reasoning, external actions and observations, updating the next step from feedback. | Default evidence-driven diagnostic loop with trusted authorization around tools. | Tool observations can be incomplete or misleading; original QA/interactive results do not establish infrastructure repair safety. | [Original paper](https://arxiv.org/abs/2210.03629) |
| Reflexion | Turn task feedback into textual reflections retained across trials in episodic memory. | Optional lessons from failed checks and verified outcomes under memory governance. | No weight update; self-generated lessons can be wrong. Retries/context add cost and must remain bounded. | [Original paper](https://arxiv.org/abs/2303.11366) |
| Tree of Thoughts | Explore, evaluate and backtrack among intermediate reasoning paths. | Bounded comparison when alternatives are consequential and evaluable. | Additional calls; weak evaluation can favor persuasive errors. Original puzzle/writing tasks are narrow evidence for engineering. | [Original paper](https://arxiv.org/abs/2305.10601) |
| MCTS / LATS | Allocate exploration among state/action branches; LATS combines search, evaluation, simulation, backpropagation and reflection. | Conditional planning research with reliable rewards and safe/replayable state. | Branching and environment interactions are costly; live effects are not undone by memory rollback. A simulator is an AEP restriction for this use, not a universal LATS prerequisite. | [LATS paper](https://arxiv.org/html/2310.04406v3) |
| Modern agent loops | Compose simple model calls, tools, feedback, checkpoints, stopping criteria and optional evaluator/optimizer steps. | Choose the simplest direct call, fixed workflow or bounded agent that meets the task. | More autonomy or agents do not automatically improve outcomes; require measurable value for added stages. | [Anthropic practitioner guidance](https://www.anthropic.com/research/building-effective-agents) |

Recommended composition, as an AEP design inference: establish objective/evidence/
authority/budget → revisable Cynefin strategy → RPD-inspired hypothesis and
predicted falsifier → bounded ReAct investigation → independent assessment → stop,
escalate or iterate. Optional Reflexion records verified lessons. Branching search
remains deferred until matched-budget tests show benefit. This uses deterministic
policy around probabilistic judgment rather than putting policy inside a prompt.

## Dedicated models versus reasoning models

| Candidate | Verified mechanism | AEP disposition and limits |
| --- | --- | --- |
| Eligible provider reasoning model | Existing AEP model profiles support the selected provider-qualified reasoning/tool path; actual capabilities vary by exact model and adapter. | Required for full decision analysis/explanations and dynamic troubleshooting. Select from the user's provider; no universal model winner or fixed model ID. AEP workload quality remains unmeasured. |
| TypeSafe Jev | Evaluates supplied state and typed questions, returning answers/probabilities rather than generated explanations. Vendor documentation says calibration is population-level and does not guarantee individual correctness. | Conditional bounded scorer; preserve logic and authority in code. No proof of Token Factory availability, AEP compatibility or calibrated performance on AEP tasks. [Official contract](https://docs.typesafe.ai/concepts/system-one), [judgment versus decision logic](https://typesafe.ai/blog/dont-call-it-a-decision-model) |
| vLLM Semantic Router Decision 2.0/3.0 | Official project design describes dedicated decision-model runtimes and interfaces; Decision 3.0's model recipe describes typed choices/yes-no/scores without text generation. | Conditional scorer through an explicitly qualified adapter. Model-runtime design is not deployment evidence; adopting a model does not require adopting the entire router. No self-hosted service is selected. [Runtime design](https://github.com/vllm-project/semantic-router/blob/main/src/model-runtime/docs/design.md), [Decision 3.0 recipe](https://recipes.vllm.ai/vllm-sr/d3) |

The vendor release identifies Jev's early-access introduction, but speed, price,
"zero hallucinations" and cross-vendor benchmark claims are not adopted as AEP
guarantees. Typed outputs can still be wrong judgments. The supplied example
probabilities are illustrative, not observed incident evidence. [Official release](https://typesafe.ai/blog/introducing-system-one-models-and-jev)

Token Factory documents `GET /v1/models` and richer model metadata examples.
Its model catalog provides discovery, not a universal "decision model" suitability
label. Select only current authorized models with qualified purpose/capability
profiles; support a suitable reasoning model if no dedicated scorer is available.
Do not infer tool use, strict output, retention, quota, calibration or model
ownership from a successful listing. [Model API](https://docs.tokenfactory.nebius.com/api-reference/models/list-models),
[catalog examples](https://docs.tokenfactory.nebius.com/api-reference/examples/list-of-models),
[inference overview](https://docs.tokenfactory.nebius.com/ai-models-inference/overview)

Recommendations therefore need two evidence layers: provider availability and
capabilities, plus AEP task-fit evaluations. Show provisional recommendations when
only the first layer exists. Keep user selection and activation explicit. Typed
scoring protocols are not automatically compatible with Responses; capability and
accounting conformance is an independent gate. Model/provider names and settings
remain replaceable configuration, not template implementation dependencies.

## LLM-as-judge

The MT-Bench study documents position, verbosity and self-enhancement biases,
limited reasoning and cases where judges repeat candidate errors. Agreement with
human preferences in its tested setting does not establish factual correctness
or operational safety. Reference-guided grading and answer-order changes are
useful mitigations, not guarantees. [Original study](https://arxiv.org/html/2306.05685v4)

Design inference: provide a versioned rubric, immutable evidence, explicit
abstention and criterion-level assessments. Test blinded identities, answer-order
permutations, irrelevant verbosity, prompt injection and fabricated evidence
against independent expert labels. Report false acceptance/rejection, abstention
and calibration by task slice. Deterministic tests verify observable claims;
mandatory independent review and effect authorization retain their own owners.
An independently configured model is allowed, but changing model alone does not
create independent verification.

## Alternatives, operations and recommendation

| Option | Benefit | Cost / reason selected or rejected |
| --- | --- | --- |
| Existing general agent with instructions/skills | Lowest configuration and implementation effort. | Baseline for comparison; lacks the explicit specialist result/model/evaluation contract requested here. |
| Versioned built-in templates using existing agent/attachment/child owners | Discoverable specialists, typed outputs, explicit per-agent model configuration and bounded use. | Selected; requires coherent binding/catalog/schema materialization and representative quality evaluation. |
| Prompt-only specialist skill packs | Simpler content delivery and easy authoring. | Viable lighter alternative, but insufficient as the sole representation of independently configured reusable agents. |
| New multi-agent framework/router and mandatory dedicated models | More routing and search machinery. | Rejected as the default: duplicates existing owners, excludes providers without those models and adds cost without measured benefit. |

Required components are existing AEP agent definitions, C-23 compilation, C-20
admission/gateway, C-21 runtime and qualified reasoning-model configurations.
Typed scorer adapters and feedback-derived memory are Conditional on selected
configuration and passing gates. ToT/MCTS profiles, tuning and self-hosted model
serving are Deferred. Silent provider/model substitution and model-controlled
authority are Rejected. Application-stack and agent-kernel selection remain fixed.

Bind every experiment and rollout to exact template, prompt, model/adapter,
settings, rubric, tool, policy and dataset versions. Compare framework additions
with identical models/evidence/budgets; compare models with the remaining setup
held constant. Measure quality before claiming speed/cost improvements. Freeze
thresholds and holdouts before evaluation; customer traces are not a default
benchmark source. Observe per-binding latency, usage, verdicts, failures and drift
without logging credentials/private transcripts. Rollback affects new admissions;
current revocation and uncertain spend remain authoritative.

Confidence is high in the distinction between frameworks, typed scorers and
reasoning models; confidence in AEP quality/efficiency gains is unmeasured. The
research does not select a universally best model, prove current provider account
inventory, qualify native adapters or establish production readiness. Primary
source links above are the reference register; deployment-specific evidence is
reserved for I-22/I-23 and SA acceptance.
