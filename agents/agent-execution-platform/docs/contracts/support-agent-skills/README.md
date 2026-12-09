# support agent skill bundle for AEP

> Active design revision 2026-11-25. Runtime qualification remains not-run.

This is the first-party support subsystem source bundle accompanying [system design](../system-design.md). It contains 17 instruction-only skills and a candidate binding catalog for 15 specialist roles, schema 3 / bundle 0.4.1. It is not installed into this workstation and does not create an agent service, tool, credential or Kubernetes resource.

General AEP agents use the [platform template catalog](../agent-templates.json) and do not depend on this support bundle.

## Package contract

`catalog.json` is an **application-owned design candidate**, not a vendor runtime configuration. Each role lists mandatory skills, domain references and logical tool profiles. Troubleshooting roles additionally carry a signed diagnostic profile with mission, domain, scope boundaries and input/output definitions. The launcher compiles that role into trusted instructions and records its digest; the application owns route admission. The future application validator must compile those profiles to approved exact MCP tool IDs and resource grants. The catalog limits are selected baseline ceilings; runtime enforcement must be qualified. All child execution is application-managed.

Mandatory skills and references are compiled from the signed role catalog into each trusted prepared input. Optional skill selection uses approved metadata and requires a newly admitted context revision. The `agents/openai.yaml` files remain editor metadata, not runtime loading or permission authority. Instruction inclusion, behavioral use and runtime quality are qualified separately.

Bundle 0.4.1 explicitly requires the orchestration [delegation reference](skills/support-orchestration/references/delegation.md) for the seven troubleshooting roles and code-fixer. The ordinary application package carries exact canonical copies of the structured mandatory union: 17 skill entrypoints and nine references. The existing specialist-contracts generator follows required skills, their declared dependencies and explicit required references; it never discovers instructions by scraping Markdown links. Its read-only check rejects missing, altered or extra projected instruction files.

Selected support instruction verification binds each required file to its own authenticated source-blob carrier and its exact packaged bytes. This content check does not establish compiled catalog admission, tool grants, current selection, activation, inheritance or runtime behavior. Optional skills are not selected implicitly, and reference inclusion does not grant the referenced skill's tools or add its entrypoint.

The release builder selects only the approved role closure, mounts it read-only at `/opt/aep/skills` and records exact digests. Reject symlink escapes, duplicate names, writable instructions and missing references. Repository skills and attachments remain data until separately admitted; never load a developer home.

## Troubleshooting bundle

| Domain | Role | Focused skill |
| --- | --- | --- |
| Ambiguous/cross-domain | general-troubleshooter | support-general-troubleshooting |
| CPU/memory/scheduling | compute-troubleshooter | support-compute-troubleshooting |
| Network and networked code | network-troubleshooter | support-network-troubleshooting |
| Storage and application I/O | storage-troubleshooter | support-storage-troubleshooting |
| GPU workload/kernel/collectives | gpu-troubleshooter | support-gpu-performance-troubleshooting |

Every troubleshooting role also loads triage, orchestration, the shared causal method and evidence querying. Kubernetes and workload roles retain their complementary overlays. Direct-domain tasks need not pass through a general agent first. Leaf investigators return referrals; only the original admitted root requests another depth-one child. See the [normative method](../behavior/troubleshooting-method.md) and [research evidence](../research/troubleshooting-evidence.md).

## Source adaptation

| Existing skill | Adaptation here |
| --- | --- |
| global-context-management | Selective three-role delegation, concise handoffs and lifecycle reporting; no workstation hooks or private Markdown state path. |
| troubleshoot | Causal proof, competing hypotheses, smallest diagnostic and verification separation; infrastructure/GPU/network/storage/Kubernetes references rewritten for typed tools. |
| nebius | Resource/identity scope, provider ownership and passive versus active diagnostics; no provider installer or credentials copied. |
| nebius-grafana-query | Facts-only evidence, explicit selector/window and coverage; its human-token installation contract is intentionally not reused. Application gateways supply separately qualified identities. |
| code-review | Frozen-target findings and independent review; safe-repair mode removed from the application reviewer. |
| apply-security | Advisory risk review and concrete boundaries; no automatic security mutation. |
| container, helmchart, shell-scripting, terraform | Narrow source-review and diagnosis concepts only; do not import build/apply/publish workflows into read-only roles. |
| python-project | Excluded from default bundles; packaging/scaffold authority is not a support investigator capability. |

These are newly authored application adaptations, not copies of the source catalog or modifications to it. Consult the source catalog for later licensed reuse of its resources; do not copy private prompts or proprietary automation into a public bundle.

## Validation and release

The frozen pre-change comparator is evaluation data under `evals/baselines`, excluded from skill discovery and release bundles; its manifest records the archive digest. It provides no legacy runtime or permission path.

The per-skill `evals/trigger-prompts.csv` files contain 102 trigger/scope/injection cases; `evals/evals.json` files contain 49 output-quality fixtures. They specify expected behavior; a CSV is not evidence that a fresh model selected a skill. [Validation report](validation-report.md) records actual static checks and review evidence. Before deployment, run fresh-surface routing/activation tests, adversarial tool traces, denied-resource tests and comparison against a no-skill baseline. Validate the catalog, role/domain mapping, allowed tool closure, result schema and the applicable A-01–A-22 lifecycle, DG-01–DG-18 diagnostic and CTX-01–CTX-11 context acceptance tests against the exact SDK runtime/client/serializer/tool image. CTX-06 is a mandatory compiler-lifecycle obligation.

The [SDK source register](../research/openai-agents-sdk-2026-10-28.md) records the selected framework and pinned extension seams; the earlier owned-runtime comparison is historical evidence. Application role compilation is the only skills activation path. Disable SDK automatic skills discovery and include SDK capability-generated instructions/tool descriptions in the signed closure. No API keys or target endpoints belong in this package.

## Canonical design and validation

The [system design](../system-design.md) and [contract index](../README.md) define the current application boundary. The catalog remains the sole support role/skill mapping and is checked by [its schema](../schemas/role-catalog.schema.json). The current validation report separates structural/install checks from unexecuted runtime qualification.

## Capability registry integration

The [capability inventory](../capabilities.json) names this bundle’s reusable sources; signed release definitions pin artifacts and complete file manifests. This catalog remains the sole support role map, with required_skills and optional_skills. Optional selection never grants tools. Registration, dependencies, trusted mandatory inclusion and revocation follow the [capability contract](../behavior/capability-registration-and-configuration.md). This first-party bundle remains instruction-only. [Hosted extensions](../behavior/hosted-extensions.md) separately support user-installed executable skills/hooks in qualified isolation. Agents cannot self-register or grant themselves permissions.

## Nonincident intake alignment

The pre-launch triage result explicitly separates diagnostic, knowledge and proven code-repair workloads. Knowledge requests use knowledge-researcher with TaskResult and no invented incident; direct repair requires a trusted frozen proof basis. Routing receipts and launches retain the selected workload. Two new quality fixtures specify these boundaries; model execution remains not-run. See [case-intent dispatch](../behavior/troubleshooting-method.md#case-intent-dispatch).

## Public research

The existing knowledge-researcher uses relevant authorized local evidence, internal context only when needed, vendor documentation MCPs first and governed Tavily retrieval for public gaps. Its optional public-web/public-web-research profiles select five tools without making a five-step workflow. [Skill guidance](skills/support-knowledge-research/SKILL.md) and its local reference preserve exact scopes, public-only inputs, automatic policy-authorized Research, uncertain-outcome accounting and original-source verification. [The normative contract](../behavior/public-web-research.md) owns gateway behavior; no laptop configuration or credential is copied into the bundle.

## Required task continuity

Bundle 0.4.0 explicitly attaches `support-context-management` to every admitted root/leaf role. The separate `task-context` and `evidence-artifacts` profiles provide bounded current context and progressive artifact reads; they confer no delegation privilege. The context skill is the single procedure referenced by evidence-query and orchestration. Its proposals are unverified claims; trusted services own authorization, input lineage, persistence, bounds and checkpoint construction. These are packaged design instructions, not evidence of runtime activation. See [the lifecycle contract](../behavior/agent-execution-and-skills.md#within-task-context-management).
