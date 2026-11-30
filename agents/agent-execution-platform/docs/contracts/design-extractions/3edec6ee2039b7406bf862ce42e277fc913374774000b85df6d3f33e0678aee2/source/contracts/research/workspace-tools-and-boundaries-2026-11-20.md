# Research: workspace value, tools and execution boundaries

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Date: 20 November 2026. Decision input for edition 1.38; researched design, not
implemented product or live qualification. The [selected contract](../behavior/workspace-tools-and-sandboxes.md)
and [delivery review](../reviews/workspace-tools-and-boundaries-2026-11-20.md)
own synthesis and implementation sequencing.

## Executive summary

Retain a lightweight workspace inside an AEP project, but make **create/select
agent → start work** the primary user journey. AEP can create a private workspace
for new work automatically. Continuing work keeps its durable context. Users
need explicit workspace organization only for reuse, document-led initiatives
or collaboration. Creating an agent must not allocate a computer or start work.

Keep workspace and sandbox distinct. A workspace groups persistent inputs,
specifications, settings and outcomes; a sandbox isolates an admitted code
execution attempt. A Run is closest to starting an agent in a terminal. The
terminal analogy is useful for session identity, not security or durability.

Tool onboarding needs a contextual composition of existing project installation,
connection consent and narrower workspace/agent assignment. The missing piece
is binding these correctly, not a second package manager or universal credential.

## Source coverage and provenance

Local evidence: edition 1.37 README/main design; workspace, tenancy, platform,
hosted-extension, integration, capability and containment behaviors; strict
schemas/OpenAPI; extension, acceptance, delivery, component and readiness
catalogs; current validator code. The public application root was rechecked as
empty. No deployed behavior or consumer inventory is inferred from that fact.

No unresolved organizational question required Slack/Confluence, so those sources
were skipped. Public Nebius evidence came from its documentation MCP. Other
official protocol/vendor pages were retrieved through Tavily because no matching
MCP/Agent Skills/Claude/gVisor documentation connector was available. Searches
discovered pages; original pages were then read for decisive claims. No community
claims, credentials, paid runtime trials or private queries were needed.

MCP evidence uses AEP's selected **2026-07-28** specification, not older examples
or draft behavior. Agent Skills and vendor user guides are current retrieved
pages; exact SDK/server/runtime versions still require release qualification.
Facts below are upstream behavior; recommendations are AEP design inferences.

## Core concepts and workspace value

Vendor terminology is not uniform. Claude describes projects as bounded spaces
for conversations, uploaded knowledge and instructions. That supports the value
of retaining related context, but does not prescribe AEP's hierarchy: AEP already
uses Project for access, infrastructure and shared integration ownership.
[Claude projects](https://support.claude.com/en/articles/9517075-what-are-projects).

GitLab places workspaces under projects and describes them as isolated development
environments with tools/dependencies. Stopping releases compute while retaining
volume storage; termination removes associated resources and unsaved/uncommitted
data. This is evidence for separate compute/storage lifetimes, and a warning
against treating environment termination as deletion of durable user work.
[GitLab workspaces](https://docs.gitlab.com/user/workspace).

GitHub Codespaces also separates stopping/restarting from deletion. Its
`/workspaces` directory survives container rebuilds, while other paths generally
do not; deletion can remove work not saved elsewhere. Neither product's process
lifetime proves autonomous multi-day task recovery. AEP needs explicit artifact
commits and durable Run/effect state beyond a persistent development container.
[Codespace lifecycle](https://docs.github.com/en/codespaces/about-codespaces/understanding-the-codespace-lifecycle),
[Codespace filesystem](https://docs.github.com/en/codespaces/about-codespaces/deep-dive).

### Does AEP need another construct?

Yes, **as a logical object**, under current requirements. A project already owns
team policy, connections, installations, aggregate budgets and execution namespace.
Reusing that infrastructure across several unrelated initiatives avoids repeating
administrative setup. Each initiative still needs its own accepted specification,
files, selected tools, context and result history. A Run alone is finite and
cannot own every later attempt or scheduled occurrence's reusable inputs.

| Option | User benefit | Cost/risk | Decision |
| --- | --- | --- | --- |
| Project + Runs only; every initiative gets a project | Fewer domain nouns | Repeats project configuration; existing project provisioning has operational consequences; unsuitable for several private initiatives in one team project | Viable simpler product if multi-initiative persistence is removed |
| Lightweight workspace inside project, automatic on new work | Retains initiative context across Runs; reuses eligible project connections; can hide setup | Adds object authorization, manifests, retention and selection semantics | Selected for the accepted workload |
| Workspace equals always-on VM/container | Familiar remote desktop | Couples data retention to compute; shared agents can collide; new credential/security/cost surface | Rejected as baseline |
| Workspace is only a UI folder over Runs | Cheap grouping | Cannot own accepted specs, versioned shared inputs, tool assignments and lifecycle safely | Insufficient for this request |

Use new workspaces for independent work contexts; use new Runs for independent
attempts within an explicitly reused context. Do not create a workspace for every
retry, child agent or sandbox restart. Do not require a workspace for case-led
support. Avoid nested workspaces and independent workspace role/billing systems.

This is a workload-based recommendation, not empirical proof of user value.
Before launch, compare first-use and repeated-work tasks against a project-only
prototype: setup steps, wrong-context errors, time to authorized first result,
context reuse, abandonment and users' ability to explain the hierarchy. No
invented percentage improvement or production capacity claim is made.

## Agent-creation interface research

The follow-up research examined complete authoring journeys, rather than only
the Create button. Microsoft Learn and OpenAI documentation MCPs supplied their
original pages; Google and W3C originals were retrieved through Tavily. This
compares documented interaction patterns, not tested competitor interfaces.
No browser interaction, screenshot-based evaluation or user trial was performed.

Copilot Studio separates basic identity/instructions from knowledge, tools,
skills, model and optional memory/connected agents. Its publication documentation
distinguishes drafts from a live revision and subsequent distribution; edits to
the draft do not change that revision until publication. Its guidance also
identifies testing as potentially billable. These patterns support progressive
setup, explicit version state and visible test usage. AEP retains its own
self-service activation and authority rules rather than importing Microsoft's
channel/admin process.
[Create an agent](https://learn.microsoft.com/microsoft-copilot-studio/agents-experience/build-new-agent),
[publish lifecycle](https://learn.microsoft.com/microsoft-copilot-studio/agents-experience/publication-fundamentals-publish-channels).

Google's documented chat-agent authoring includes name, description,
instructions, model, connected data/tools, optional reference files and starter
prompts, with preview and scheduling. It illustrates a useful completeness
checklist; its visual subagent flow is not evidence that AEP needs a graph editor.
For AEP, schedules remain distinct finite automations, and Create must not
silently execute a job.
[Google chat-agent authoring](https://docs.cloud.google.com/gemini/enterprise/docs/workflow-builder/create-chat-agent).

OpenAI documents reasoning effort and defaults as model-dependent. Higher effort
can trade latency/token usage for response quality; it is not a universal quality
guarantee or a permission/budget increase. AEP should populate the effort control
from the selected qualified model/adapter profile, pin it with execution settings
and reject unsupported values. Do not present a universal enum or translate
settings between providers without qualified semantics.
[Reasoning effort](https://developers.openai.com/api/docs/guides/reasoning#reasoning-effort).

W3C recommends breaking long forms into logical stages and indicating progress.
Use that pattern only where needed: three short sections with advanced controls
collapsed, persistent inputs and an error summary. The existing AEP accessibility
contract still requires keyboard, focus, labels, live status and mobile proof.
[W3C multi-page forms](https://www.w3.org/WAI/tutorials/forms/multi-page).

### AEP interface completeness checklist

| Area | Selected interface | Important distinction |
| --- | --- | --- |
| Identity and purpose | Name, description/purpose, template and editable instructions | Reusable agent behavior versus the next task's objective |
| Model | Eligible model/provider list, explicit default, supported reasoning effort | Availability, authorization and qualification are separate; no silent fallback |
| Tools | Existing/native/MCP, upload skill/hook/plugin, explicit dependencies | Installed, connected, assigned and permitted-to-act are different states |
| Knowledge and files | Reusable authorized references versus files for this job | Agent configuration is project-visible; private job content belongs to workspace |
| Permissions/autonomy | Exact operation/target scope and approval summary | Authoring cannot grant upstream rights or bypass action authority |
| Execution | Automatic isolation requirements; eligible environment presets | No code sandbox when unnecessary; no unisolated uploaded code when selected |
| Usage | Finite profile, limits and visible test/Run usage | Saving, enabling, testing and running have different effects/costs |
| Outputs | Template result contract, examples and task-level success criteria | Formatting preference cannot replace independent verification |
| Memory/delegation | Optional governed settings, hidden from minimal path | No ambient cross-workspace memory or default multi-agent swarm |
| Test | Configuration check versus explicit admitted test Run | Synthetic and real tools must be labeled; no implicit external send |
| Lifecycle | Draft, validation, activation, active revision, failed update, disable | New configuration does not mutate active Runs |
| Start/continue/schedule | Separate clear actions with durable receipts | Workspace created on new work, not agent creation; schedule needs its own grant |
| Usability/recovery | Saved drafts, input preservation, inline blockers, OAuth return, duplicate-click handling | Successful metadata save cannot be reported as a running/tested agent |

The existing local AgentSettings does not yet provide explicit reasoning-effort,
authoring metadata or reusable reference-selection fields. Those are selected
semantic additions requiring strict profile/schema/request validation, not UI-only
free-form JSON. Existing runtime/resource/budget/model defaults must resolve
approved IDs instead of hiding invalid configuration behind friendly labels.

Recommended layout: **Purpose → Capabilities → Review**, followed by **Start
work**. A configuration summary is always available; optional assisted authoring
edits the same candidate as manual configuration. No paid live call, uploaded
script or schedule starts on page load or save. A separate expert graph editor
and private-agent sharing model remain outside this increment. WT-15–WT-18
cover the missing interface details and current-model setting checks.

## Tools: architecture and internal mechanics

MCP gives a host interoperable capability discovery and invocation, not AEP's
business authority. The selected revision permits auth-dependent tool catalogs;
catalog changes must not silently expand an existing agent's authority. Preserve
scoped discovery, exact schema/operation mapping and current authorization at use.
[MCP tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).

MCP's HTTP authorization uses protected-resource discovery; the selected spec
requires audience/resource handling and forbids passing a token through to a
different audience. Vendor credentials, application authorization and user consent
remain different concerns. A remote endpoint URL is therefore insufficient input
for protected access. AEP should guide users through a product-owned account flow.
[MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization),
[authorization security](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations),
[security practices](https://modelcontextprotocol.io/specification/2026-07-28/basic/security_best_practices).

The 2026-07-28 transport carries per-request version/capability metadata. Streamable
HTTP replies are request-scoped; sampling, elicitation and roots use
InputRequiredResult/inputResponses rather than independent server requests.
This materially differs from older session/initialization examples. AEP retains
its selected profile and rejects unsupported combinations without downgrade.
[Transport overview](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports),
[Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http).

Roots describe file URIs and require access checks; they do not transfer cloud
files to a remote server or implement filesystem isolation. Sampling can ask the
host for inference, while elicitation can request user interaction; URL acceptance
does not prove an external interaction completed. AEP keeps these capabilities
disabled until separately qualified and handles account consent in its own flow.
[Roots](https://modelcontextprotocol.io/specification/2026-07-28/client/roots),
[sampling](https://modelcontextprotocol.io/specification/2026-07-28/client/sampling),
[elicitation](https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation).

Agent Skills specifies SKILL.md plus optional scripts, references and assets and
progressive loading. Its experimental `allowed-tools` field has host-dependent
support. It cannot replace AEP's authorization or guarantee that dependencies and
script execution are supported. Compile selected portable procedures into the
existing governed runtime; fail clearly on missing capabilities.
[Agent Skills specification](https://agentskills.io/specification).

Hooks are host-specific lifecycle extension points, not a portable security
standard. Claude's command hooks run with the user's permissions; copying that
execution model into a multi-user hosted service would be unsafe. Retain AEP's
versioned event adapter, isolated attempts and denial-only policy contributions;
report unsupported mappings instead of silently translating them.
[Claude hooks](https://code.claude.com/docs/en/hooks#security-considerations).

## Sandbox mechanics and limits

gVisor limits exposure to host-kernel vulnerabilities, but an application can
still use its mapped files and permitted network. Sandboxing does not supply
business authorization, data lineage, durable artifacts or safe remote services.
Its documented isolation model must be qualified with the actual mounts,
runtime, network and application. No documentation claim proves AEP containment.
[gVisor security model](https://gvisor.dev/docs/architecture_guide/security).

Nebius documents a disk attachment to one node at a time and shared-filesystem
CSI for Pods across nodes. Those are storage choices, not user isolation, merge
policy or per-workspace quota enforcement. AEP retains immutable workspace
manifests and task-local copies; task-node exclusion from database host mounts
and enforced storage limits remain independent qualification gates.
[Nebius disk CSI](https://docs.nebius.com/kubernetes/storage/disk-over-csi),
[Nebius filesystem CSI](https://docs.nebius.com/kubernetes/storage/filesystem-over-csi).

## Gap map and recommendations

| Observed local baseline | Gap | Selected design |
| --- | --- | --- |
| Project installs and agent installation IDs already exist | No workspace attachment or deterministic intersection | Revisioned workspace selection and agent attachments, exact dependency closure and current-rights checks |
| CloudWorkspace introduced in edition 1.37 | Purpose versus Project/Run/sandbox and first-use value insufficiently explicit | Agent-first start; automatically created private work context; explicit reuse; no standing compute |
| Credential custody is project-owned | Workspace sharing could appear to share account access | Per-execution-principal connection eligibility; personal grants never copied by membership |
| Five-step project installation exists | User must understand project inventory before starting work | Contextual Add with durable setup/subreceipts and honest partial success |
| Signed bundles and safe-point adoption exist | Workspace/agent changes and removal not bound to Run state | Immutable resolved capability binding; expansion via steering, immediate denial generations |
| Both trusted vendor stdio and uploaded MCP packages exist | Transport can be mistaken for a trust category | Separate trusted adapters from uploaded untrusted integration containment |
| Persistent file manifest and C-33 identities exist | “Cloud laptop” can imply a single durable shared sandbox | Many isolated attempts from selected inputs; authorized verified exports; independent lifecycles |

## Design principles and behavior classes

Keep setup, upload scanning, dependency resolution, installation, OAuth state,
authorization, binding, readiness, environment allocation and lifecycle control
**deterministic code/workflows**. Optional one-shot explanation of a setup error
is a **direct model call** with sanitized input and no authority. A fixed
planning/test/report sequence may be a **deterministic workflow containing model
calls**. Choosing research/coding actions from observations remains a **bounded
agent**, using only its resolved tools. Adding tools does not require another
agent topology. Multi-agent work remains conditional on independent tasks or
review duties; shared tools never imply shared credentials or writable trees.

## Use cases, advantages and disadvantages

The selected model supports a coding agent with repository/test tools, a research
agent with read-only sources, and a reporting agent with approved mail actions.
They may use separate workspaces or intentionally collaborate on versioned inputs.
Advantages are reusable setup, clear context, finite isolated execution and
user-visible assignment. Costs include resolver/selection state, dependency
qualification, cold starts, retained storage and potentially confusing nouns.
Progressive UI disclosure and concrete readiness errors address usability; only
actual user trials can establish that they succeed.

## Operations, alternatives and uncertainty

Prefer existing typed native adapters for known application actions; MCP is useful
for independently reusable integrations, skills for procedures and hooks for
bounded event handling. A plugin packages these without increasing authority.
Do not turn every native action into MCP or every CLI dependency into a service.

Pin exact bundles and qualify remote drift; bound discovery, install jobs, streams,
resource reservations and queues. Do not cache auth-dependent catalogs globally.
Retain current denial after restart, reconcile unknown effects and keep storage
retention separate from compute cleanup. The existing fixed stack is sufficient;
no new platform/AI component selection is required.

Formal workspace wires and the new binding fields are still pending. The first
real MCP profile, hosted skill/hook mapping, untrusted stdio broker compatibility,
runtime/storage tuple, onboarding usability and scale remain unqualified. I-20
and WT-01–WT-18 make those gaps explicit. User value is supported by the stated
workload and analogous patterns; implementation feasibility and product value
are not certified by this report.
