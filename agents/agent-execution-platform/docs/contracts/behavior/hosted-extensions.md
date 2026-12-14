# Hosted extensions

> Active design revision 2026-11-25. Runtime qualification remains not-run.

## Scope and authority

Effective configuration is **platform controls + mandatory tenant extensions + project
extensions**, constrained by current execution permissions. Tenant identities remain
the owners; project memberships and role assignments determine project authority.
`project.tools.install` (Install tools) permits upload, validation, testing, activation
and upgrades in that project. `project.tools.manage` permits disabling/removing project
installations. `tenant.tools.manage` manages mandatory foundations. Tenant administrators
receive that permission without project conversation or evidence access. Installation
never grants credential administration, production access or action approval authority.

Authorized installation is self-service: no human approval queue or mandatory Git review.
Product Git owns trusted code, supported adapters, platform policies and public first-party
extensions. Application-managed tenant uploads never become public product source.
Private deployment Git retains infrastructure/provider configuration; it does not own
tenant installation state. Existing curated release administration is a platform concern,
not an alternate project installation path.

PostgreSQL owns immutable installation revisions, desired/active heads, receipts,
revocation epochs and audit. Protected artifact storage owns quarantined uploads and
immutable dependency bundles. Kubernetes Secrets retain credential custody. Inherit
definitions and requirements across projects, but bind credentials and destinations
separately in each project. Foundation requests cannot embed project credential or destination IDs; projects resolve those requirements through their own bindings. Tenant administrators see rollout metadata without inheriting
project secrets, evidence, conversations or destinations.

## Inputs and compatibility

| Type | Accepted source and execution |
| --- | --- |
| MCP | Remote endpoint or supported package/server manifest. Prefer Streamable HTTP; supported stdio executes in an isolated integration workload. |
| Skill | Portable SKILL.md with optional scripts, references and assets, uploaded as a directory/ZIP or imported from an exact repository commit. |
| Hook | AEP versioned manifest and script package, executed outside trusted coordinator processes. |
| Plugin | A manifest composing supported MCP, skill and hook components with one installation version; it grants no extra authority. |

Keep the selected MCP **2026-07-28** profile and qualify the exact SDK/server tuple.
Reject unsupported revisions and semantics explicitly, with no compatibility shim.
MCP Registry is a metadata catalog, not a code trust service. Agent Skills `allowed-tools`
is descriptive input, never authorization. Imported host hook formats require an explicit
mapping report; unsupported events, return semantics or components fail validation.

## Installation transaction

The API accepts a scoped source reference and returns a durable ExtensionInstallation
receipt. Source upload uses a bounded authenticated artifact intake owned by C-02;
an upload receipt binds tenant, scope, size and digest. Reusing an artifact ID never
grants cross-project access. Repository imports require an exact commit and an existing
authorized project connection; endpoint imports reject credentials in URLs and enforce
destination policy on every DNS resolution, redirect and connection, including probes.

1. **Upload:** reserve bounded quarantine capacity before bytes are accepted. Apply
   compressed/expanded size, file count, depth and per-file limits before extraction.
2. **Validate:** reject escaping or ambiguous paths, symlinks, devices, nested archives,
   unsupported executable formats, embedded secrets, collisions, dependency cycles and
   unsupported components. Scan content and modes as well as names. Show provenance,
   publisher claims, executable files and requested access separately from verified facts.
3. **Resolve/build:** pin all dependencies and build in isolated jobs with narrow egress,
   no host mounts, no publication credentials and no coordinator service identity. Produce
   immutable digest-bound bundles, inventory and provenance. Fixed qualified execution
   images consume these bundles; do not mutate coordinator images or install dependencies
   at session startup. Arbitrary tenant OCI images are not a baseline requirement.
4. **Test:** separate schema results, MCP discovery, isolated script execution and synthetic
   hook-event results. Use explicitly authorized test destinations and temporary narrow
   credentials where needed. Test success is not production action approval.
5. **Activate:** recheck current installer permission, scope, package digest, dependency
   closure, policy revision, unchanged desired revision, test evidence and eligible project
   bindings. Commit activation receipt, active pointer and rollout outbox atomically using
   expected_revision. Losing permission during installation prevents activation. A signing
   receipt attests identity and validation provenance, not trusted-platform status.

States distinguish uploaded, validating, validated, building, testing, ready_to_activate,
validation_failed, configuration_required, policy_denied, deployment_failed,
installed_unavailable, ready, disabled and revoked. Retries use the original idempotency
identity and reconcile jobs; browser closure never cancels server-side installation.
Failed or incomplete candidates can be disabled/removed with an expected-revision lifecycle command; no successful package build or digest is required for cleanup. Upgrades append a candidate revision while preserving the previous active installation until activation succeeds. Removing retains a tombstone and applicable reservations until cleanup is proven. No component is silently dropped. Human approval of consequential actions remains in
the existing action flow and is unrelated to permission to install.

The current [upload installation](../../development/extension-installation.md)
implements the uploaded instruction-only subset. `validated` means bounded
structural inspection of the exact retained ZIP and external manifest. It has a
canonical package digest, null bundle digest, no runtime evidence and no active
head. A separate `/test` operation qualifies the exact retained ZIP as this
profile's no-transform content bundle. It appends `ready_to_activate`, binds the
raw carrier digest and one immutable scoped evidence record, and records only
the instruction checks performed. MCP discovery, script execution and hook events
are not applicable. Qualification creates no additional object or quota charge.
The original validated/testing receipts remain historical; evidence does not
assert current retention after removal. This subset does not satisfy executable
build/test, activation or effective-publication criteria.

## Effective bundles and updates

Stable identities are namespaced by platform, tenant or project and component ID.
Reject aliases that shadow reserved identities. Projects cannot disable, replace,
reorder or weaken mandatory tenant components. Resolve dependency closure and ordering
deterministically into one immutable EffectiveExtensionBundle per task/session. It binds
tenant foundation revision, project revision, artifacts, policy and project authorization
revision. Names and version labels never substitute for digests. Revocation is checked
at dispatch in addition to the immutable snapshot. EffectiveToolsView pairs that immutable
bundle with current availability, dependency and permitted-usage observations; every status
row must resolve to a component in the same scoped bundle. Status changes do not rewrite
the bundle digest or grant authority.

The trusted context compiler always includes mandatory policy instructions. Optional
skill bodies load progressively. Installed MCP capabilities are available only to eligible
roles under current permissions; installation does not call every tool in every session.
Hooks run only on matching events. Missing mandatory dependencies block the affected
session or operation with an actionable reason. Optional unavailable items show coverage
loss; they cannot satisfy a mandatory dependency.

New sessions use the latest active bundle. Existing sessions finish or reconcile the
current authorized tool, checkpoint, then rebuild context and tool bindings before further
model/tool dispatch. A failed rebuild leaves the session blocked, not on an obsolete bundle.
Revocation immediately fences new dispatch; already admitted effects are reconciled through
their owner. Rollback creates a new activation revision pointing to an eligible prior artifact
and follows the same safe-point adoption. It cannot reset spending, denial or audit history.

## Hooks and executable isolation

AEP events are session-start, before-model, before-tool, after-tool, checkpoint and
session-end. HookManifest version 1 declares event, blocking/observational mode,
entrypoint, dependency bundle, timeout, output/retry/recursion bounds and eligible roles.
Ordered tenant hooks precede project hooks; a project cannot reorder the tenant sequence.
Blocking hooks may deny, request the normal approval flow or add bounded untrusted context.
They cannot grant permission, write canonical task state, mint credentials or prevent
cancellation, fencing and cleanup. Core authorization runs independently before hooks and
again before the actual operation. A later hook cannot undo an earlier denial.

Mandatory blocking-hook failure stops the affected operation. Observational delivery is
durable, idempotent by event and installation revision, retry-bounded and visibly failed
after exhaustion. Hook calls cannot recursively emit unbounded hook events. Cancellation
and cleanup use a trusted bypass of extension execution, never a bypass of authorization.
HookInvocation binds the event, task epoch, activation revision, package/bundle and input digest. HookResult must match that invocation; unknown fields and authority-grant outcomes are rejected. A continue outcome only ends hook processing and still requires current core authorization. SDK RunHooks/AgentHooks remain observational integration points, not the policy engine.

Each manifest binds an `input_schema_digest` and requires mediated-only network,
domain-owner-only effects and reconcile-before-retry. Validate a canonical,
size-bounded event envelope against that schema before execution. Include only
data authorized for the current task/project/audience; inherited tenant hooks
do not grant their administrator access to project content. Hook stdout, added
context and package metadata are untrusted derived input with complete lineage.
No process receives reusable provider credentials, a service-account token or
ambient internet access. Network requests use the existing destination-bound
broker and current tool/source grants; logs follow the same data-custody policy.

The invocation key is event ID + installation revision + hook ID; the input digest is immutable content bound to that key.
Persist it before execution. The invocation also binds an exact hook ID, input schema digest, attempt ID/number, containment identity, resource reservations and deadline. Results match the current attempt ID; a delayed result from a fenced attempt cannot complete its successor. A duplicate result returns its immutable prior
receipt; a different input under the same identity conflicts. Timeouts do not
prove process exit. Before any retry, fence the old attempt, independently prove
its exact containment quiescent, reconcile domain-owned external outcomes, and
recheck event/task epoch, revocation and current bundle/authority. Unknown
termination or external outcome stays pending reconciliation with reservations
held; exhausting the retry/deadline budget marks failed or unresolved, never
successful. Retried observational delivery cannot overlap a prior attempt.
Blocking hooks fail closed when mandatory; optional observational failure cannot
block reserved cancellation or cleanup. No hook directly performs a business
effect; normal approval, idempotency and effect reconciliation remain mandatory.

Uploaded scripts and hooks run in the qualified untrusted-code boundary with finite CPU,
memory, scratch, process, network, time and output bounds. Namespace separation and ordinary
containers alone do not prove isolation from hostile code. Project credentials are injected
only to the authorized adapter and destination, never into general hook/model context.
Sandbox escape, secret leakage and resource exhaustion qualification gate executable use.

## User experience and delivery

Tenant **Foundation** shows mandatory components, versions, health, affected project counts,
rollout and audit. Project **Tools** has Effective, Project-installed, Inherited and Activity
views; inherited rows explain the lock. Actions reflect current RBAC with reasons.
The five-step wizard is source, inspect, access, test and install. Show exact scope and
effective changes before activation and a durable receipt afterward. Rollouts show impacted
session counts and checkpoint adoption without exposing project content to tenant governors.

Project **Runs** offers Investigate an AI platform issue and Start a project run, with
paginated groups/tasks, queue and bottleneck counts, budgets, repository validation/conflicts,
partial results, steering/cancellation/action approval and per-task extension versions.
Use accessible keyboard controls, live status announcements and responsive layouts. Do not
render 10,000 graph nodes at once. The [preview — excluded source artifact](../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) is synthetic;
backend persistence, isolation and fleet behavior require the [acceptance gates](../acceptance.json).

W-04 delivers the qualified C-33 containment foundation and RM-05/RM-06 before
TP-14, WI-05 and EX-03 exercise untrusted execution. W-06 then delivers the full
self-service installation, lifecycle and user experience. A package may validate
metadata before that foundation exists, but it cannot execute uploaded code or
mark hostile-execution acceptance passed.

## Human IAM and inherited foundations

Project inventory/detail uses `project.tools.read`; install and lifecycle grants remain separate. A Tool Administrator receives read/install/manage without credential or case rights. Mandatory tenant definitions never transfer project credentials, destinations, source rights or execution authority. Activation rechecks the installer and current eligible bindings; signing or a successful hook cannot grant permission. See [IAM](identity-and-access-management.md#administration-and-credential-separation).

## Hosted publishing skills

[Native delivery](git-repositories-and-artifact-registries.md#skills-and-release-execution)
defines AEP bindings for publish-image, publish-helm and publish-release. Preserve
explicit-only invocation, dependency closure, exact source and verification rules.
Desktop credential access, filesystem authority and GitHub Actions execution are
not hosted adapters. Qualify the complete adapted closure before activation; current
skill sources remain unchanged. Installation grants no repository, merge, build,
publication or disclosure authority.

## Workspace skill adaptation

The [workspace environment contract](cloud-workspaces-and-automation.md#environment-and-capability-readiness) adapts context-management and specification-maintenance patterns as platform-owned services plus reviewed procedures. Imported skills, repository instructions and documents grant no privilege, activate no local hook automatically and cannot publish accepted specs or extend background authority. Supported environment metadata compiles to the existing admitted C-33 execution path.

## Workspace selection and execution placement — edition 1.38

The [workspace tool contract](workspace-tools-and-sandboxes.md) composes this
installation lifecycle with workspace selection and agent attachments. Installation
scopes stay tenant/project; workspace selection adds no authority tier. Optional
roots use explicit workspace/agent/attachment intersection plus reviewed dependency
closure. Personal connections are checked for each execution principal, never
shared by workspace membership. Remote MCP stays behind the governed adapter;
uploaded stdio packages use separately admitted untrusted integration containment,
while reviewed vendor credential adapters retain their separately trusted workload.
No transport choice promotes uploaded code to trusted code. Exact binding adoption,
revocation and UI readiness rules are owned by the new semantic contract.

## Agent-editor entry and return — edition 1.41

Use the same project installation operations from agent creation and later edits.
The [authoring journey](workspace-tools-and-sandboxes.md#connecting-tools-during-creation-and-afterward)
persists AgentToolSetupContext using the principal-scoped agent `tool-setup`
GET/PUT operations before opening this owner and returns to explicit selection.
The installed reference is the exact ID/revision/package digest returned by
ExtensionInstallation; it is checked against current project inventory.
Setup-record CAS and agent-selection CAS are distinct, and neither is an installer. No workspace is created for authoring. `AgentToolComponentSelection`
expresses connectionless or connected components, operations and target scope;
AgentConnectionBinding carries only protected connection metadata. Installation
activation supplies availability, not agent selection, account consent or effect
authority. CAS failure after installation leaves installed-not-selected; never
uninstall the shared package as compensation. Current revocation still fences
pinned Runs. Source files encountered during work never auto-install themselves.
