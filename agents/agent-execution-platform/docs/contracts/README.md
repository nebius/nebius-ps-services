# Active design contracts

Edition1.41, active revision2026-11-25. This directory is the single normative
contract tree for implementation. `design-extractions/` is immutable historical
provenance; dated research/reviews describe evidence at their original dates.
Current canonical [requirements](../requirements.md) and [design](../design.md)
own accepted intent; machine contracts and linked behavior jointly define it.
Conflicts must be resolved at the owner before implementation, never by choosing
an archive or a permissive fallback. No application runtime is delivered.

## Machine contracts

- [Domain schemas](schemas/domain.schema.json) and [OpenAPI](openapi.json).
- [Permissions](human-access.json), [protocols](protocols.json), [data ownership](data-model.json).
- [Acceptance](acceptance.json), [implementation](implementation.json), [readiness](design-readiness.json), [qualification gates](compatibility.json).
- [Components](components.json), [deployment](deployment.json), [packaging](packaging.json), [observability](observability.json).
- [Native integrations](native-integrations.json), [capabilities](capabilities.json), [role catalog](support-agent-skills/catalog.json).

## Behavior contracts

- [Administrator capabilities and connections](behavior/administration-and-connections.md)
- [Agent execution and skills](behavior/agent-execution-and-skills.md)
- [Agent feature and context-engineering roadmap](behavior/agent-feature-roadmap.md)
- [Agent resource management and self-monitoring](behavior/agent-resource-management.md)
- [Built-in specialist agents and independent model bindings](behavior/builtin-specialist-agents.md)
- [Cache and Redis](behavior/cache-and-redis.md)
- [Capability registration and configuration](behavior/capability-registration-and-configuration.md)
- [Channels and public API](behavior/channels-and-public-api.md)
- [Cloud workspaces, sustained work and automations](behavior/cloud-workspaces-and-automation.md)
- [Identity, client contracts and shared context bounds](behavior/contract-consistency.md)
- [Distributed agent Runs](behavior/distributed-agent-runs.md)
- [Corporate SSO administrator guide](behavior/federation-onboarding.md)
- [Git repositories, builds, and artifact publication](behavior/git-repositories-and-artifact-registries.md)
- [Combined ASA/AEP installation and recovery](behavior/product-installation.md)
- [Installation evidence](research/product-installation-2026-12-05.md)
- [Repository workspaces and parallel engineering](behavior/repository-workspaces.md)
- [Hosted extensions](behavior/hosted-extensions.md)
- [Human access and federation](behavior/human-access-and-federation.md)
- [Identity and access management](behavior/identity-and-access-management.md)
- [Information boundaries and handling](behavior/information-boundaries.md)
- [Whole-system installation and upgrade contract](behavior/installation-and-upgrades.md)
- [Integrations and credentials](behavior/integrations-and-credentials.md)
- [Knowledge retrieval and memory](behavior/knowledge-retrieval-and-memory.md)
- [Model purpose, native adapters and evaluation](behavior/model-and-evaluation-profiles.md)
- [Model provider administration](behavior/model-provider-administration.md)
- [Nebius workload identity and authorization](behavior/nebius-workload-identity.md)
- [Nebius observability deployment and investigation](behavior/observability-nebius.md)
- [Observability runbooks](behavior/observability-runbooks.md)
- [Observability](behavior/observability.md)
- [Operations ha and recovery](behavior/operations-ha-and-recovery.md)
- [Packaging configuration and deployment](behavior/packaging-configuration-and-deployment.md)
- [Agent Execution Platform](behavior/platform-and-agents.md)
- [Portable execution, storage and publication profiles](behavior/portable-execution-profiles.md)
- [Prompt-prefix caching and model-selection controls](behavior/prompt-prefix-caching.md)
- [Provider-neutral platform and open-source baseline](behavior/provider-neutral-platform.md)
- [Governed public-web research](behavior/public-web-research.md)
- [Qualification and delivery](behavior/qualification-and-delivery.md)
- [OpenAI Agents SDK integration](behavior/sdk-runtime-integration.md)
- [Security and governance](behavior/security-and-governance.md)
- [SMTP setup wizard and governed email](behavior/smtp-email.md)
- [Task permissions and sandboxing](behavior/task-permissions-and-sandboxing.md)
- [Tenants, projects and execution isolation](behavior/tenancy-and-projects.md)
- [Troubleshooting method, routing and specialist roles](behavior/troubleshooting-method.md)
- [Web UI and agent workspace](behavior/web-ui.md)
- [Workflows and effects](behavior/workflows-and-effects.md)
- [Workspace lifecycle, Run controls and schedules](behavior/workspace-lifecycle-and-schedules.md)
- [Workspace tools, agent assignments and execution environments](behavior/workspace-tools-and-sandboxes.md)

## Evidence and provenance

- [Current research](research/design-closure-2026-11-25.md).
- [Closure and remaining qualification](../reports/design-closure-2026-11-25/closure.md).
- [Source-to-active mapping](../reports/design-closure-2026-11-25/provenance.json).
- [Whole-package validation](../reports/design-closure-2026-11-25/validation.md).

## Authority and reading order

Read canonical requirements/design, this active index, then the owning machine and behavior contracts. Historical extraction/research cannot override current product intent.

## Schemas and fixtures

All schemas and synthetic fixture families are active under schemas/ and fixtures/.
The [whole-design alignment fixtures](fixtures/design-alignment.json) cover schedule
windows/states and strict calendar syntax, with explicit unexecuted semantic
plans. Shape checks do not execute semantic or runtime acceptance cases.

## Current materialization and qualification boundaries

The previously incomplete dependent interfaces are materialized in this active contract tree. Exact-profile activation remains gated by the acceptance and compatibility catalogs; all runtime qualification is not-run.

## Reproducible validation

Use the [project-owned validator](../../tools/design-validation/README.md) from the
AEP root. It checks active contracts, fixture coverage, ownership and navigation
without network access; it never advances runtime acceptance or package delivery.
