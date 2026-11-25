# Agent Execution Platform — Design and Implementation Guide

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

**Agent Execution Platform (AEP)** hosts configured agents for users in explicit
tenants and projects. **Agent Execution** provides persistent cloud workspaces for
prompt-led or document-led work, multi-day execution and user automations.
**AI Support Agent** handles support tickets, customer troubleshooting,
resolutions and authorized remediation through the same shared platform.

**Current contract edition: 1.41.** This package contains selected architecture,
typed contracts, synthetic fixtures, UI previews and static validators. Application
services, runtime deployment and live qualification remain not-started/not-run.
The [alignment record](contracts/reviews/agent-authoring-alignment-2026-11-23.md)
tracks tool-setup recovery, model-purpose enforcement and specification-acceptance
corrections, with static checks kept separate from runtime proof.

The [agent creation and tools design](contracts/behavior/workspace-tools-and-sandboxes.md#agent-profiles-safeguards-and-tool-setup--edition-141)
uses **Purpose → Capabilities → Review**. Choose one of nine curated profiles or
Custom; configure **Model**, **Tools & knowledge**, and **Safeguards**. Tool setup
can happen during creation or later editing: save the draft, use the existing
project installation/connection flow, then explicitly select the ready capability.
Creating an agent starts no work; Test agent and Start work are separate actions.

Edition 1.41 materializes the common profile/Safeguards/authoring contracts,
independent model-binding collection, and minimum private-workspace start,
upload, specification and finite authorization dependencies. The single-model
Run fields are removed, with no compatibility aliases. The [research](contracts/research/agent-authoring-and-safeguards-2026-11-23.md)
and [alignment record](contracts/reviews/agent-authoring-alignment-2026-11-23.md)
record decisions, checks and evidence limits. Wider workspace sharing/export,
automation/email, organization profile publishing and native/scorer adapters
remain separately gated. Static validation does not qualify runtime behavior.

**Implementation readiness:** begin with W-01 and freeze its required inputs.
The existing W-01–W-08 delivery sequence, fixed architecture and production
qualification gates remain unchanged. The [current materialization map](contracts/README.md#current-materialization-and-qualification-boundaries)
distinguishes available contracts from outstanding implementation and proof.

## Start here

1. Read the [system design](Agent-Execution-Platform-Design.md) for platform and subsystem ownership.
2. Read [cloud workspaces and automations](contracts/behavior/cloud-workspaces-and-automation.md) for the two product areas, what users provide, specifications, sustained work and scheduled email; then [platform and agents](contracts/behavior/platform-and-agents.md) for configured agents, provider grants, model selection and dedicated runtime Pods.
3. Use the [contract index](contracts/README.md#authority-and-reading-order) for authoritative schemas, APIs, protocols and data ownership.
4. Follow the [delivery sequence](Agent-Execution-Platform-Design.md#implementation-sequence-and-decisions): external Dev prerequisite → W-01–W-07 → W-08 candidate milestone 8A → production qualification and launch 8B. Each phase carries the whole platform's assigned work, scoped checks and lessons; W-08 retains all applicable release obligations.
5. Use the [current whole-design alignment and open-gate map](contracts/reviews/agent-authoring-alignment-2026-11-23.md) to identify remaining materialization and qualification work. The [final scope review](contracts/reviews/final-design-review-2026-11-08.md), [whole-package alignment](contracts/reviews/whole-package-alignment-2026-11-08.md), [native delivery amendment](contracts/reviews/git-build-publication-alignment-2026-11-09.md), [implementation entry](contracts/behavior/qualification-and-delivery.md#final-implementation-entry--edition-133) and [native delivery entry](contracts/behavior/qualification-and-delivery.md#native-delivery-implementation-entry--edition-134) record earlier input baselines; apply the current amendments before freezing each package.
6. Apply the cumulative [delivery contract](contracts/behavior/qualification-and-delivery.md#agent-authoring-delivery--edition-141), including editions 1.37–1.41 workspace, authoring, caching and specialist obligations. The [edition 1.35 handoff](contracts/behavior/qualification-and-delivery.md#whole-design-phase-alignment--edition-135) remains the phase baseline, not the complete current scope. Check the [current evidence](Agent-Execution-Platform-Design-Validation.md#agent-authoring-alignment--edition-141) before treating design statements as delivered behavior.

## Project repository roots

Public application source will live under `agents/agent-execution-platform/` in
`nebius-ps-services`. That root is intentionally empty until scaffolding and
implementation begin. The internal Nebius installation keeps the private
`ai-support-agent` configuration repository on internal GitLab. This design package
is separate from both checkouts. See the
[five-boundary repository bindings](contracts/behavior/information-boundaries.md#repository-bindings)
for the exact local paths and unchanged ownership rules, and the
[clarification evidence](Agent-Execution-Platform-Design-Validation.md#repository-root-clarification--edition-134)
for verification scope.

## Connect repositories and publish artifacts

Use [Git repositories, builds and publication](contracts/behavior/git-repositories-and-artifact-registries.md) for public/private Git, OCI images/charts, classic Helm,
and AEP-hosted publishing skills. Register project connections, verify their actual
scope, prepare isolated inputs, build/test on AEP and publish only verified approved
bytes through the effects owner. The [interactive preview — excluded source artifact](../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
uses synthetic state and accepts no credentials. Hosted skill adaptation and real
provider/builder qualification remain not-started/not-run.

## Set up company sign-in

Follow the [corporate SSO administrator guide](contracts/behavior/federation-onboarding.md).
Each company connects its own approved OIDC identity provider. Reserve a callback,
register a dedicated Web client, complete its settings, stage the credential,
test and activate the exact revision, then assign application access. Entra is
the first qualification target; other providers require the same security proof.
Nebius is a deployment example, not a required human identity provider. Local
platform recovery remains independent. The preview accepts no real credentials.

## Product journeys

Choose a tenant/project → **Agent Execution** → create/select an agent →
**Start work** → prompt or upload. Creating an agent saves configuration; starting
independent work automatically creates a private workspace and admits a Run.
Continue work reuses its context; explicit workspace reuse or workspace-first
document preparation remains available. Review proposed
specifications and acceptance checks, select ready tools/environment/model,
authorize a finite Run, and return to durable progress and results. AEP continues
admitted background work while the laptop is disconnected, under an explicit
revocable delegation. Schedule repeat work through Automations; email uses
qualified connections and exact or constrained standing send authority.

Choose **AI Support Agent** for Cases, Investigations, Customer Environments and
Resolutions. It shares execution, models, tools, knowledge, memory, authorization
and verification with Agent Execution. General work requires no support ticket.
These are selected product journeys; the application is not yet implemented.

## Find the right document

| Need | Start here |
| --- | --- |
| Platform architecture and executive overview | [System design](Agent-Execution-Platform-Design.md), [offline presentation — excluded source artifact](../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) |
| Persistent workspaces, user inputs, multi-day work and scheduled email | [Workspace design](contracts/behavior/cloud-workspaces-and-automation.md), [research/gaps](contracts/research/cloud-workspaces-2026-11-20.md), [delivery handoff](contracts/reviews/cloud-workspaces-design-2026-11-20.md) |
| Agent authoring, Runs and runtime Pods | [Platform contract](contracts/behavior/platform-and-agents.md), [distributed Runs](contracts/behavior/distributed-agent-runs.md) |
| Built-in specialists, helper assignments and independent model choices | [Specialist design](contracts/behavior/builtin-specialist-agents.md), [research](contracts/research/builtin-specialist-agents-2026-11-21.md), [delivery plan](contracts/reviews/builtin-specialist-agents-2026-11-21.md) |
| Prompt caching and model choices | [Caching contract](contracts/behavior/prompt-prefix-caching.md), [research](contracts/research/prompt-caching-2026-11-21.md), [implementation handoff](contracts/reviews/prompt-caching-2026-11-21.md) |
| Provider/model selection and credentials | [Model administration](contracts/behavior/model-provider-administration.md), [current research](contracts/research/aep-platform-2026-11-07.md) |
| Agent creation, workspace value, tools and sandbox boundaries | [Selected interface/design](contracts/behavior/workspace-tools-and-sandboxes.md), [research](contracts/research/workspace-tools-and-boundaries-2026-11-20.md), [delivery review](contracts/reviews/workspace-tools-and-boundaries-2026-11-20.md) |
| MCP, skills, hooks and installation | [Hosted extensions](contracts/behavior/hosted-extensions.md), [support bundle](support-agent-skills/README.md) |
| Git repositories, builds and publication | [Native delivery contract](contracts/behavior/git-repositories-and-artifact-registries.md), [provider research](contracts/research/git-and-registry-integrations-2026-11-09.md), [interactive preview — excluded source artifact](../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) |
| Tenancy, human and workload identity | [IAM](contracts/behavior/identity-and-access-management.md), [project isolation](contracts/behavior/tenancy-and-projects.md), [workload identity](contracts/behavior/nebius-workload-identity.md) |
| Web UI design, stack and user/admin experience | [Dedicated design topic](Agent-Execution-Platform-Design.md#web-ui-and-user-experience), [complete UI contract](contracts/behavior/web-ui.md), [visual study — excluded source artifact](../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md), [research](contracts/research/web-ui-2026-11-13.md) |
| Resource controls and capacity | [Resource management](contracts/behavior/agent-resource-management.md), [capacity amendment](docs/nebius-capacity-planning.md#aep-dedicated-runtime-amendment--edition-130) |
| Packaging, installation and information custody | [Packaging](contracts/behavior/packaging-configuration-and-deployment.md), [installation](contracts/behavior/installation-and-upgrades.md), [information boundaries](contracts/behavior/information-boundaries.md) |
| Delivery status and evidence | [Validation report](Agent-Execution-Platform-Design-Validation.md), [qualification](contracts/behavior/qualification-and-delivery.md) |

## Validate this package

From this folder, use Python 3.10+ with `jsonschema==4.25.1` and
`openapi-spec-validator==0.7.2` available in the selected environment:

```sh
python -B contracts/validate.py
```

Success prints `PASS` with the current contract/check counts. The command reads
local schemas, fixtures, references and Markdown links; it does not install
dependencies, contact providers or execute the application. A missing dependency
is an environment error, not a passing result. See
[validation scope](contracts/README.md#schemas-and-fixtures) for the evidence limits.

With the existing Markdown and Python linters installed:

```sh
markdownlint --disable MD013 MD033 -- '**/*.md'
ruff check --no-cache contracts
node contracts/ui/validate-preview.cjs
node contracts/ui/validate-web-workspace.cjs
```

The browser checks require existing Playwright and Chrome; see the [preview guide](contracts/ui/README.md#reproduce-local-browser-checks). They use disposable synthetic state.

The Markdown allowances preserve contract tables and explicit HTML anchors.
Validate changed surfaces after every contract edit, keep stable IDs, update
dependent examples and package inputs, and retain unexecuted runtime checks as
`not-run`. The [release gate](contracts/implementation.json) owns completion;
neither a green static validator nor this guide establishes production readiness.
