# Cloud workspace and unattended-agent research

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Research date: 20 November 2026. Decision: extend AEP from configured-agent Runs
to a persistent user work environment and distinguish Agent Execution from AI
Support Agent. This report informs the [selected design](../behavior/cloud-workspaces-and-automation.md);
it does not establish implementation or runtime qualification.

## Executive summary

The existing architecture already supplies durable workflows, bounded agent
execution, isolated workspaces, governed context/memory and external effects.
The missing product layer is a durable **user workspace**, with accepted work
inputs/specifications, reproducible environments, offline work delegation and
user automations. Adding a permanently running VM would not close those gaps.

Retain the selected stack and owners. Add workspace/specification/automation
domain records; use immutable file manifests and disposable working copies;
use Temporal for waiting and recovery; separate business authorization from
provider credentials; qualify email as a concrete external effect. Make the
two areas explicit in navigation and user journeys while sharing platform
services. Confidence is high in these boundaries, moderate in the proposed
operational targets, and unestablished for the actual runtime/provider profile.

## Source coverage and provenance

**Local project evidence:** current edition 1.36 README/system design, platform,
distributed execution, workflows/effects, human access, hosted extensions,
context/memory, UI, resource, native-delivery, data/API, acceptance and delivery
contracts. The declared public application directory was inspected and is empty;
this workspace contains contract validators/previews, not application services.
No runtime capability or user/consumer absence is inferred from that fact.

**Local pattern evidence:** explicitly supplied design/research, global context
management and project-spec maintenance skills. Their task-state and specification
ownership patterns inform the design; their local hooks, credentials, filesystem
paths and Git lifecycle are not imported into the product.

**External evidence:** primary documentation retrieved from Temporal, Kubernetes,
Nebius, Development Containers, Google, Microsoft, OpenID and OWASP; Anthropic
engineering research supplies implementation experience, not cross-model proof.
Nebius documentation was read through its documentation MCP; Microsoft Graph
through Microsoft Learn. Other sources used bounded search and extraction of
original pages. No generated research report or community anecdote is decisive.
Current documentation was checked; exact runtime versions remain a release gate.

**Skipped:** Slack/Confluence and other organizational systems because no unresolved
organizational fact was needed to decide this product design. No cloud inventory,
credentials, provider account access, paid inference, live sending or deployments
were used. Documentation is not evidence of tenant capacity, permissions or SLA.

## Existing gaps and disposition

| Gap | Local evidence and impact | Selected disposition |
| --- | --- | --- |
| Persistent user workspace | `WorkspaceIdentity` in domain schema describes Pod/containment, while UI calls a Run detail a workspace. No durable user aggregate exists. | New CloudWorkspace; retain distinct sandbox identity. |
| Prompt/upload onboarding | Existing onboarding is project → model → agent → Run. No accepted input/specification lifecycle exists. | Minimal workspace first, progressive prerequisites, both starting journeys, explicit acceptance. |
| Workspace files | Protected artifacts/repositories exist, but no user file manifest/head, sharing or lifecycle contract. | Immutable artifact manifests, CAS integration, private default, bounded uploads/export/deletion. |
| Design-to-delivery truth | Run objective/input/steering exist without paired requirements/design acceptance and traceability. | Revisioned specification bundle, stable IDs, independent readiness/delivery and immutable Run binding. |
| Multi-day continuity | Checkpoints, Temporal and finite tasks already exist; uninterrupted user experience is not defined. | Sustained objective over bounded phases, deterministic context reconstruction and clear recovery state. |
| Offline authority | Current human identity lease expires; refresh tokens do not supply business permission. | Explicit expiring WorkAuthorization and qualified current-principal revalidation; no fabricated session. |
| User schedules | UI explicitly defers schedules; existing schedules concern ingestion/maintenance. | Automation revision, occurrence ledger, time/DST/missed/overlap policy, fresh Run admission. |
| Email | UI explicitly defers email; no sender/recipient/template/receipt product contract. | Qualified native adapter behind existing effects owner; draft, exact review or constrained standing grant. |
| Environment completeness | Runtime isolation/build profiles exist; user-facing task readiness is scattered. | EnvironmentManifest and capability readiness spanning tools, inputs, sources, credentials and validation. |
| Two product areas | General Runs/support already have separate domain meaning but share a flat navigation. | Agent Execution and AI Support Agent switcher with shared settings/services. |
| Formal contract coverage | Current strict RunCreate/API/permissions do not encode the new aggregate or offline authority. | Explicit W-01/W-02 materialization gate; never claim existing schema tests cover the additions. |

## Core concepts

A durable workspace is a user-owned collection of versioned inputs, work and
results. A Run is one finite objective execution. A sandbox is a replaceable
execution environment. An automation is an admitted rule that can create Runs.
A specification is accepted product intent; a checkpoint is execution progress;
memory is selected reusable information. Conflating these creates ambiguous
ownership and makes recovery unsafe.

“Available around the clock” describes service operation and recoverable work,
not continuous model inference or one immortal process. Waiting for a schedule,
approval or rate-limit recovery should not consume a running sandbox. Continued
work still has deadlines, resource ceilings, revocation and human intervention.

## Architecture and internal mechanics

Temporal Schedules provide calendar/interval specifications, overlap, catch-up,
pause and backfill controls. Their service defaults are not suitable product
defaults by implication. Deleting a schedule does not cancel executions it
started. AEP therefore needs its own domain activation/occurrence receipts and
explicit UI controls around the existing workflow owner. [Temporal Schedules](https://docs.temporal.io/evaluate/features/schedules),
[Python schedule lifecycle](https://docs.temporal.io/develop/python/workflows/schedules)

Temporal Continue-As-New starts a fresh history with the same Workflow ID and
a new execution Run ID. Python guidance requires message handlers to finish
before the main workflow performs the transition. AEP must preserve its own
semantic Run/occurrence IDs, deadlines, grants and accumulated spend across it;
Temporal history rollover is not permission or budget renewal. [Python Continue-As-New](https://docs.temporal.io/develop/python/workflows/continue-as-new)

Anthropic's long-running harness work uses explicit progress, feature criteria,
environment startup and verification to improve continuity across context
windows. Its managed-agent work separates durable session, execution harness
and sandbox interfaces. These support AEP's separation of durable state and
replaceable execution, but do not prove that a specific harness or multi-agent
configuration improves AEP's selected models. Evaluate against representative
tasks rather than copying a vendor loop. [Long-running harnesses](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents),
[Stable managed-agent interfaces](https://www.anthropic.com/research/managed-agents)

Kubernetes ReadWriteOnce means one node and can permit multiple Pods on that
node. Access modes generally do not enforce write protection; ReadWriteOncePod
has separate CSI requirements. AEP therefore needs isolated copies and fenced
manifest/repository integration, not a PVC access mode as its concurrency or
authorization control. [Persistent volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)

Nebius documents disk-backed CSI volumes attached to one node and shared
filesystems for access across nodes. These are available storage building blocks,
not proof of AEP's containment, snapshot consistency or recovery behavior. Keep
immutable protected object artifacts authoritative and qualify the selected
scratch-volume profile with gVisor and node-failure recovery. Do not assume S3
mount semantics are a general-purpose POSIX development disk. [Nebius disk CSI](https://docs.nebius.com/kubernetes/storage/disk-over-csi),
[Nebius filesystem CSI](https://docs.nebius.com/kubernetes/storage/filesystem-over-csi)

Development Containers describe lifecycle commands and environment settings,
including privileged/capability options. AEP can import a reviewed subset into
its environment manifest, but must reject host setup, arbitrary privileges,
host mounts and reusable secret interpolation. Familiar configuration does not
make untrusted setup safe. [Development Container reference](https://containers.dev/implementors/json_reference/)

## Design principles and behavior classes

| Capability | Smallest sufficient behavior | Reason and owner |
| --- | --- | --- |
| Workspace lifecycle, imports, manifests and sharing | Deterministic code | Known constraints, CAS and authorization; API/artifact owners |
| Single document extraction/classification or email wording | Direct model call when needed | Bounded input/output; no autonomous tools or send authority |
| Source ingestion, spec validation/acceptance, schedule admission, email send/reconciliation | Deterministic workflow, with explicit model steps where useful | Application knows transitions; Temporal/domain/effects owners enforce them |
| Research, iterative design, dynamic coding/investigation | Bounded agent | Next useful action depends on observations; C-21 uses existing admitted tools |
| Independent coding/research workers | Conditional bounded agents with deterministic admission/integration | Only when independent scope, isolation or measured benefit justifies them |
| Outcome verification and authority | Deterministic decision over independent evidence; bounded model review may advise | Model confidence cannot grant permission or mark delivery verified |

The fixed React/FastAPI/PostgreSQL/Temporal/OpenAI Agents SDK composition is
retained. No application or AI stack reselection is needed. The agent-subsystem
design changes workloads, authority and state contracts, not inference providers
or the SDK loop. New domain modules reuse existing components; no new scheduler,
vector store, peer-agent mesh or workspace microservice is justified.

## Use cases, advantages and disadvantages

The design supports research and writing, recurring reports/email, document-led
software delivery and bounded authorized operational work. Users can return to
the same files and accepted decisions, inspect progress and stop work without
keeping their laptop connected. Shared controls make the support area a domain
application over the same execution capabilities.

The cost is explicit lifecycle, grants, file versioning and recovery machinery.
Cold environment creation adds latency; immutable objects require retention and
garbage collection; directory freshness and external effects can block unattended
work. One durable workspace is not a guarantee that every desktop package or
external service will work. The supported capability catalog must say what is
qualified and what needs setup.

## Operational considerations

Email authorization has two separate layers. Google documents offline access
for obtaining refresh tokens; OpenID Connect defines consent requirements for
offline access. That enables provider token renewal, not indefinite AEP task
authority or evidence that a user still has current project rights. Work grants
must be finite, revocable and revalidated through a qualified identity path.
[Google server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server),
[OpenID offline access](https://openid.net/specs/openid-connect-core-1_0.html#OfflineAccess)

Gmail's send method can use the `gmail.send` scope and returns a Message on
success. Graph's least-privileged send permission is Mail.Send and its success
response is 202 with no response body; acceptance does not establish completed
processing/delivery. AEP must qualify each provider's reconciliation capabilities
and show outcome unknown when it cannot resolve a submission. Neither cited
send interface documents an AEP-compatible exactly-once guarantee.
[Gmail send](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send),
[Graph sendMail](https://learn.microsoft.com/en-us/graph/api/user-sendmail?view=graph-rest-1.0)

Upload handling must account for parser exploits, active content, archive
expansion and storage exhaustion. Agent tooling also needs least privilege,
input isolation, constrained effects and adversarial tests. These reinforce the
existing AEP security boundaries; scanning or model guardrails alone are not
authorization. [OWASP file uploads](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html),
[OWASP agent security](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)

Measure separate durable-storage, active-compute, model and external-action
costs. Retain uncertain reservations, bound occurrence backlogs and apply tenant
fairness. Freeze actual latency/recovery/load profiles before qualification;
vendor examples do not supply AEP SLO measurements.

## Limitations and unresolved evidence

- No application implementation, live provider send, identity-revocation,
  72-hour continuation, actual disaster recovery or scale trial was performed.
- Current edition 1.36 wire schemas/API do not contain the new workspace,
  specification, delegation or automation records. Their exact generation and
  strict positive/negative fixtures are mandatory before dependent implementation.
- The selected first email provider, approved offline identity mechanism,
  exact environment/tool versions and measured capacity are release inputs.
- AEP's gap/fold and latest-only schedule policies are product decisions.
  Temporal provides schedule mechanisms; the selected adapter and time-zone data
  must demonstrate those semantics, including revision/overlap races.
- Provider acceptance is not recipient delivery. Minimal send scope may not
  support reconciliation, and scope expansion cannot be silent.
- The existing restricted builder, provider compatibility and single-cluster
  availability gates remain open. This design does not supersede them.

## Alternatives

| Option | Benefit | Cost/risk | Decision and revisit |
| --- | --- | --- | --- |
| Keep current agent/Run UI | Smallest change; existing safety contracts | No durable user workspace, spec journey or user automation | Baseline rejected for the requested experience |
| Permanent VM/desktop per user | Familiar mutable environment; arbitrary tooling easier | Drift, secret exposure, idle cost, weak multi-agent integration; still needs durable business state | Rejected baseline; reconsider only for a concrete qualified desktop-only workload |
| Persistent logical workspace with isolated execution | Durable files/intent, bounded compute, existing owners reused | Manifest/spec/delegation lifecycle and cold-start complexity | Selected |
| Files plus manual Runs; schedules later | Simpler initial vertical slice and safer rollout | Does not deliver the full recurring-work requirement | Valid delivery stage only; cannot close all requirements |
| Replace runtime with hosted vendor agents | Less runtime infrastructure to operate | Provider/data/authority coupling; does not eliminate AEP governance or domain ownership | Not selected; requires a separate fixed-stack decision and qualification |

## Recommendations

Implement the workspace/upload/specification slice first, then background
continuation, then schedules with draft-only outputs, then a qualified email
adapter and bounded standing sends. Prove each vertical journey and preserve
support behavior. Do not postpone offline authorization, effect reconciliation
or file isolation until a final hardening phase. Use the named acceptance gates
and [implementation handoff](../reviews/cloud-workspaces-design-2026-11-20.md).

## References

Inline links above identify the original pages supporting each claim. The
shared evidence index adds E34 for this dated research. Product choices,
proposed limits and acceptance targets are labeled as AEP decisions; they are
not represented as vendor guarantees.
