# Git repositories, builds, and artifact publication

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative edition 1.34. AEP owns one workflow: **agent → installed skill →
repository workspace → build/test → authorized publication → verified result**.
General project Runs require no support case. Agents and builds execute in AEP;
agents running in GitHub Actions are outside this product design, including its
roadmap. Existing provider-required checks remain authoritative external evidence;
observing them does not select an external execution backend.

This contract extends [connections](administration-and-connections.md),
[repository integration](distributed-agent-runs.md#repository-transaction),
[execution containment](task-permissions-and-sandboxing.md), and the existing
[effects owner](workflows-and-effects.md). [Research](../research/git-and-registry-integrations-2026-11-09.md)
records vendor evidence. [Native profiles](../native-integrations.json),
[schemas](../schemas/domain.schema.json), [API](../openapi.json),
[protocols](../protocols.json), and [acceptance](../acceptance.json) are normative.
Repository draft registration and exact historical review are implemented as
components. Provider, builder and runtime qualification remains not-run. Synthetic
fixtures and previews do not activate any capability.

## Contents

- [Product journey and ownership](#product-journey-and-ownership)
- [Typed services and provider capability boundaries](#typed-services-and-provider-capability-boundaries)
- [Authentication, identity and endpoint policy](#authentication-identity-and-endpoint-policy)
- [Repository and destination contracts](#repository-and-destination-contracts)
- [Build contract and isolated inputs](#build-contract-and-isolated-inputs)
- [Skills and release execution](#skills-and-release-execution)
- [Publication, reconciliation and disclosure](#publication-reconciliation-and-disclosure)
- [Delivery and acceptance](#delivery-and-acceptance)

## Product journey and ownership

Within an explicit tenant/project, an authorized administrator registers a service,
selects a supported authentication profile, enrolls credentials through the existing
write-only route, verifies identity/resources, and activates the exact binding.
Repository and artifact destination registrations resolve those connections.
Users attach installed eligible skills to an agent, then start a Run naming the
repository and desired result. The Run shows source commit, build status, permission
blockers, destination visibility, immutable artifact references and receipts.

The [repository workspace amendment](repository-workspaces.md) specifies project
registration in the WebUI, explicit Run repository selection, private task
clones/worktrees and branches, independent verification and fenced aggregation.
Its selected Run input/manifest/checkout API amendment must be materialized before
the journey is exposed; current `RunCreate` has no repository-selection field.
Repository preparation uses trusted staging, not credentials inside agent shells.
The [current research](../research/repository-workspaces-2026-12-05.md) distinguishes
local worktree patterns from cloud clone/sandbox patterns and their limits.

| Responsibility | Existing owner |
| --- | --- |
| Project UI, registration and current human grants | C-12 UI / C-13 API |
| Connection metadata, credential generations and provider requests | C-24 integration gateway and existing credential lifecycle |
| Run progression, release steps and recovery | Temporal/workers, C-20 controller and application PostgreSQL |
| Agent reasoning and admitted tool calls | C-21 SDK runtime |
| Repository edits, tests, image builds and chart packaging | C-33 isolated execution, independently supervised by C-20 |
| Action assessment, approval and external writes | Existing effects gateway and registered action templates |
| Input/output bytes and provenance | Existing protected artifact storage; project-authorized references in application_db |

No new model, workflow engine, credential database, CI platform or general remote
shell is introduced. Registration, authentication, scheduling, authorization and
publication are deterministic. The agent chooses and performs admitted engineering
work using skills; its prose, a skill manifest or a successful build grants no rights.

## Typed services and provider capability boundaries

`ServiceTarget` identifies an admitted definition by `kind` and `definition_id`.
Kinds are `mcp`, `git`, `provider_api`, `oci_registry`, `helm_repository`, and
`model_provider`. CredentialConnection and ProviderAuthenticationProfile use this
one target representation. The model variant preserves the existing model facade
and its explicit tenant-owned credential exception; all new native connections are
project-owned. The retired top-level connection/authentication-profile `server_id`
field is rejected. MCP server IDs elsewhere remain MCP identities.

ConnectionCreate retains `integration_profile_id`: it resolves an IntegrationProfile
only for MCP, a NativeIntegrationProfile for the four native kinds, or the existing
model provider profile for models. IntegrationProfile, MCP discovery and tool-schema
qualification remain MCP-specific. Native operations are typed first-party tools,
not fictitious MCP servers. Native profile, authentication target, connection,
destination, environment and resource bindings must agree before activation or use.

Generic Git HTTPS/SSH provides protocol operations without assuming hosting APIs.
PR/MR creation, review status, protected merge, tag protection, release creation and
release assets are independently qualified provider-API capabilities. GitHub,
GitLab and Bitbucket profiles declare offering/version and supported operations;
Cloud support does not prove an enterprise/self-hosted edition. Other Git hosts use
generic transport until their additional APIs are qualified. No arbitrary API URL,
shell command or credential-helper plugin is accepted as a native operation.

## Authentication, identity and endpoint policy

| Service | Supported design profile and constraints |
| --- | --- |
| Public Git | Explicit anonymous HTTPS read; no credential lookup or fallback from failed authenticated access. |
| Authenticated Git HTTPS | Scoped token/basic-user-token, provider app installation or qualified OAuth. A generic “API key” is mapped by the provider profile; it is not a Git protocol. |
| Git SSH | `ssh_key` / `ssh_private_key`; dedicated protected key, declared username, approved host/port and out-of-band verified host-key fingerprint set. No agent forwarding, trust-on-first-use or disabled host verification. |
| GitHub | Prefer App installations narrowed to selected repositories and permissions. PAT/OAuth and SSH profiles remain explicit alternatives. Repository App authority does not imply GHCR access. |
| GitLab | Project token where supported; separate repository/API/registry scopes. Deploy tokens support repository read and registry operations, not repository push; deploy keys do not supply API access. |
| Bitbucket | Repository access token, scoped API token, OAuth or SSH according to the qualified offering. Do not introduce retired Cloud app passwords. |
| OCI registry | Explicit anonymous reads or scoped basic/bearer/robot/service-account credentials; cloud token exchange only through a qualified provider profile. Registry pull, push and cluster image-pull/bootstrap credentials are distinct purposes. |
| Classic Helm | Anonymous or authenticated HTTPS discovery/download; a separately qualified upload adapter owns writes. Initial adapter: ChartMuseum. |

Use existing immutable Secret generations, scope verification, renewal serialization,
disconnect fences and recovery denial journal. Active SSH connections require a
promoted Secret and verification just like active token connections. Private keys,
tokens and OAuth grants never enter model context, source, URLs, command arguments,
logs, workflow history, browser persistence, build caches or C-33. Encrypted SSH
keys are unsupported in the initial profile unless a separate qualified protected
passphrase mechanism is supplied; never guess or silently strip encryption.

Verify TLS with approved trust roots; private CAs are reviewed configuration, not an
insecure-skip switch. Bind endpoint, DNS resolution, port, redirects and registry
token realm/service to the approved destination policy on every connection. Reject
credential-bearing URLs and unapproved private/link-local/metadata destinations.
Private reachability must use a qualified existing network route; this feature
does not provision tunnels. Submodule, LFS, chart dependency, Dockerfile frontend,
remote ADD and base-image destinations require independent input admission.

Successful authentication proves only its observed identity/resources. Current
project rights, connection grants, task authority, purpose and output audience still
intersect at every fetch, build admission, verification and publication. Credentials
or principal reuse across providers/projects is never inferred from matching names.

## Repository and destination contracts

Project routes expose `/native-integration-profiles`, `/repositories` and
`/artifact-destinations` with list/create/get, `/revisions`, and separate
`/verify`, `/activate`, `/disable` and `/revoke` commands. Revision and lifecycle
commands compare `expected_revision`; revision returns the resource to draft,
invalidates verification and fences new work. Verification uses the existing
durable AdminOperation owner/status route and stores evidence bound to canonical
configuration, endpoint policy, resource identity and credential generations.
Native operation receipts identify resource kind and revision. Activation requires
current independent review and successful matching proof; callers cannot upload a
successful result or set an active state. Disabling a resource preserves receipts
and reconciliation obligations. Metadata changes cannot redirect an admitted build.

Create a project/environment-scoped native profile draft first, with a nullable
connection reference. Enroll the existing CredentialConnection against its reserved
profile identity, then revise the profile with that connection and verify both.
An active profile requires the same target/auth/resource scope and an admitted
adapter definition whose operations form the capability ceiling. This ordering
avoids requiring an already-active credential to register a draft.

The existing project configuration-change/submit-review/publication workflow carries
`CapabilitySelection.native_resource_revisions`: NativeResourceReviewBinding entries
with project/environment, resource kind/ID, revision and canonical configuration
digest. An omitted or empty list authorizes no native resource. The trusted compiler
resolves each immutable revision; native changes classify as integration settings and
credential bindings, requiring both existing category grants. No secret is serialized.
The existing ConfigurationReviewEvidence records the approved project commit and
candidate digest. Activation resolves its exact reviewed native entry and records
`configuration_review_evidence_ref`; `qualification_evidence_ref` separately proves
provider compatibility and cannot substitute for that review. New revision, credential
generation or review-policy change invalidates the applicable proof. There is no
new human-approval service or caller-written approval receipt.

The native-profile compiler writes `DeploymentProfile.spec.native_resource_reviews`
as closed `NativeResourceReviewDeclaration` entries containing the exact binding
and complete nonsecret Create configuration. Its digest covers canonical
configuration bytes, excluding identity/lifecycle overlays. Entries have a stable
tenant/project/environment/kind/ID order and unique identities; compilation replaces
only the selected project/environment scope. An empty selection removes that
scope, preserving unrelated declarations. The collection is bounded to 100 entries
and the complete payload to 1 MiB with the existing strict JSON limits. Repository
bindings use the same compiler and review-evidence membership owner, with their
four-field Create configuration and server-derived immutable environment scope.
Artifact destinations use the same owner with their exact five-field Create
configuration and immutable stored environment. The closed discriminator rejects
configuration from another kind. Draft visibility and conflict-control values are
intent; all three destination evidence references remain null. OCI image/chart
drafts require a reserved undisconnected oci_registry connection; classic Helm
requires helm_repository and release assets require provider_api. The connection
must belong to the authenticated project. Resource metadata remains unresolved;
this admission neither joins a local RepositoryBinding nor qualifies providers.
Verification, activation and publication remain separate unavailable operations.
The internal reader checks both current management grants, reads exact immutable
revisions and rechecks session authority before returning an unsigned candidate.
Historical revisions remain reviewable after a head change, draft disablement or
connection disconnection;
this makes no current applicability claim. Existing original-input signature
verification retains the declarations without adding publication or activation.

The private current-base compiler obtains deployment, environment and database
identity from original installation custody. It locks the desired head, checks
the expected generation and retained import/recovery scope, then reads exact
three-kind draft history under both current project management grants. It checks
authority after waits and through transaction exit. The complete unsigned payload
stays within the trusted operator workflow, preserving unrelated project and
deployment content. The returned head, generation, import digest and source commit
identify an observation; later publication requires a fresh current review and CAS.
No HTTP disclosure, credential enrollment, provider qualification or activation
follows from compilation. See the [current native review guide](../../development/current-native-review.md).

RepositoryBinding fixes tenant/project/environment, transport connection, canonical
repository resource, allowed refs, optional independently authorized provider-API
connection, and current revision. GitHub/GitLab private configuration publication
bindings remain a different domain. Repository registration supplies no source grant.
Freeze exact commit, write claims and target preconditions using REPOSITORY-INTEGRATION;
retain private worktrees, independent verification, quiescence and fenced integration.
Reject arbitrary Git configuration, hooks, filters, executable helpers and mutable
shared refs. No force push or default-branch/protection bypass is introduced.

ArtifactDestination fixes a connection, exact repository/namespace, artifact kind,
visibility and qualified conflict-control evidence. `public` describes intended
disclosure, never infers it from an anonymous GET or a provider default. Separate
`project.repositories.read`, `.write`, `.merge`, `project.builds.execute`,
`project.artifacts.read`, `.publish`, and `project.releases.publish` grants supplement
connection/credential administration and existing task/effects checks. Built-in
administration roles do not silently receive publication rights. Grant these through
explicit project group roles. Generic registry upload never permits deletion,
visibility changes, repository creation or tag replacement.

OCI images and charts share distribution transport but retain their own media-type
and validation profiles. A Helm OCI destination is the repository base; Helm infers
chart basename and SemVer from the packaged chart. Store the resulting exact reference
and manifest digest. Classic repositories expose index.yaml and chart archives;
downloads validate every URL and archive bound. ChartMuseum owns initial upload and
index maintenance. Generic static index writers and other server-specific upload
adapters remain unavailable until separately specified and qualified. AEP never
assumes a universal classic-Helm push API or overwrites index.yaml wholesale.

## Build contract and isolated inputs

BuildRequest names an existing Run, RepositoryBinding, exact source commit, installed
skill revision, immutable input manifest, qualified builder profile and existing
resource profile. The server resolves and freezes the complete source/toolchain/input
closure and policy digest. A client-supplied digest is not proof of authorized bytes.
The controller reserves CPU, RAM, scratch/PVC, PIDs, output bytes and wall time in
the existing resource ledger before launch. Per-build and project/fleet concurrency
are finite signed deployment inputs; the 10,000-agent target is not build capacity.

Trusted fetch operations stage authorized Git objects, base images and declared
dependencies as immutable inputs. Initial builds are network-disabled after staging;
unresolved dependencies fail preparation with a specific blocker. The exact qualified
BuildKit profile must prove consumption of these inputs, including pinned Dockerfile
frontends, without remote resolution. No authenticated package-manager proxy, generic
download endpoint, SSH socket forwarding or build secret mount is part of this scope.
Use task-private caches only; later cache sharing needs independent confidentiality,
integrity, entitlement and revocation qualification.

BuildKit image builds use the separate [BuildExecutionProfile](portable-execution-profiles.md): sandbox-local root and explicitly admitted capabilities inside the exact qualified gVisor boundary, OCI output, offline staged inputs and publishing disabled. Ordinary C-33 execution retains SandboxExecutionProfile's non-root, drop-all and no-escalation controls. Neither profile permits host privilege, host namespaces/mounts/sockets, credentials, shared builders or ordinary-container fallback. Helm validation/rendering/packaging uses ordinary SandboxExecutionProfile. Any image-build dependency requires a separate explicitly admitted oci_image operation; chart packaging cannot silently select native-builder privileges. I-13/Q-AEP-BUILDS and NBUILD qualification remain mandatory before image-build activation.

The builder and publication designs are selected; exact-profile qualification remains not-run. Incompatibility disables that exact profile and records a bounded qualification failure; it never authorizes relaxing host isolation or switching runtime/provider. Freeze the separate BuildExecutionProfile and PublicationDestinationProfile during W-01 planning, then execute their W-04/W-06/W-08 qualification campaigns. Earlier restricted-rootless research is historical evidence, superseded by the explicit sandbox-local builder decision.

BuildRecord freezes the canonical request digest, toolchain digest and policy
digest after resolving authorized bytes. BuildResult must match those exact digests;
its artifact kind must also match the admitted request and destination.
BuildResult records source, frozen input/skill/policy identities, task execution
epoch, artifact descriptors, provenance and independent verification evidence. Only
the controller/verifier writes results; users cannot POST a successful result.
Transition a BuildRecord to `verified` only with a nonempty `result_id` referencing
that build's independently verified BuildResult. Persist the state and result
reference atomically; nonterminal builds may have no result yet. A result ID alone
does not prove the cross-record identity, artifact or verification predicates.
Protected artifacts include logs, layers, chart defaults, SBOMs and provenance.
Apply policy-required vulnerability, secret, licensing and signing checks through
pinned qualified tools. Signing keys remain outside the build; a signature attests
its declared provenance and does not establish safety or disclosure permission.

Final release builds run from the exact release source, including the actual
method-specific merge result where merging is required. A changed source commit,
input closure, skill or policy invalidates prior final-build evidence. Never label
a PR-head build as a merge-result build or rebuild during a publication retry.

## Skills and release execution

Admit skill packages with their complete digest-pinned dependency closure and an
explicit AEP host capability manifest. Preserve explicit-only invocation and the
setup/prep/publish/complete boundaries of publish-image, publish-helm and
publish-release. Missing or incompatible dependencies block the operation before
effects; installation cannot grant credentials, target scope or approval authority.

HostedPublishingSkillManifest version 1 binds the ExtensionInstallation revision,
package digest, complete dependency bundle digest and exact typed tool requirements.
Store it as a protected immutable Artifact referenced by installation evidence;
promotion verifies the complete closure and the explicit-only/AEP/typed-credentials
contract. BuildRecord and BuildResult pin its digest. No self-declared host manifest
can promote an incompatible script or authorize a tool.

The existing desktop skills are requirements and adaptation inputs, not qualified
AEP implementations. Their direct authenticated Git/gh/Docker/Helm operations,
desktop credential stores, filesystem checkpoints, nested host-specific receipts and
GitHub Actions publication steps cannot execute unchanged. Future hosted adaptations
use typed repository, build, action, registry and release tools. Ordinary local edits,
tests and packaging remain isolated. Release progress and deadlines belong to the
existing PostgreSQL/Temporal owners, never task-local checkpoint files.

| Skill | AEP binding |
| --- | --- |
| publish-image | Frozen source and build contract → AEP image build → verified OCI output → authorized registry effect → digest/alias readback. |
| publish-helm | Frozen chart and admitted dependencies → lint/render/package → OCI or qualified classic upload → package-byte and digest verification. |
| publish-release | Reviewed repository result → protected merge if requested → exact annotated tag → AEP-produced assets → qualified provider release API and downloaded-byte verification. |

Retain create-pr/review-pr/merge-pr and container workflow requirements through
qualified hosted equivalents, without bypassing independent review or provider
protections. Provider-specific release capabilities begin with GitHub; GitLab and
Bitbucket remain capability-qualified independently. Observing existing required CI
checks is permitted, but AEP does not dispatch an external build/publish backend.
An existing automatic publisher for the same release destination blocks activation
until its ownership conflict is explicitly resolved; never silently disable it.

NativeReleaseManifest version 1 is an immutable protected artifact, normalized and
verified by the controller before any release step. It binds Run/project, repository
revision, provider connection generation, final source commit, exact annotated tag
object and bytes, independent review/required-check snapshot, build result, provider
release key, version, visibility, notes bytes, complete asset/destination/publication
closure and hosted skill manifest. Tag peeling must yield the final source; tag/ref
syntax and object digest are independently checked. Every asset resolves the same
verified source/build and intent; asset names and publication IDs are unique.

The [native template catalog](../native-integrations.json) maps branch/review/merge
operations to existing RepositoryIntegration records, artifact writes to
PublicationIntent, and tag/release/asset steps to NativeReleaseManifest. Existing
ActionProposal scalar parameters contain only protected record IDs and digests
(plus publication_id for one asset), never arbitrary provider commands or JSON
strings. The effects owner resolves those records, hashes their canonical content
into the proposal, verifies ownership and current permissions, and rejects missing,
extra or changed template arguments. Each step uses its own existing effect receipt;
ArtifactPublication records each uploaded asset. Temporal retains the ordered step
references and reconciles provider release identity/remote asset IDs on resume.
There is no second approval ledger, atomic release promise or automatic rollback.

Typed inspect_repository, inspect_review and inspect_release capabilities cover
bounded reads of source, branch/tag protection, required checks, reviews and provider
release/assets. They require the corresponding explicit repository/artifact read
grant and provider read scopes. Each write adapter also performs bounded trusted
precondition/readback suboperations under those verified scopes; it cannot substitute
a caller-provided observation or poll an arbitrary host. Generic Git inspection
does not acquire provider review/release APIs.

## Publication, reconciliation and disclosure

PublicationIntent binds the server-verified BuildResult, artifact ID and digest,
destination revision, exact version, source commit and existing action_id. The effects
owner checks its registered template, complete immutable argument digest, current
scope, expected target state, approval and deadline. Public publication also checks
complete output-closure disclosure evidence; private access is not public release
authority. Reuse matching current approvals; only uncovered scope deltas require new
approval. Project registration and successful tests never approve effects.

Serialize per destination/reference using the existing fenced effects owner. Require
qualified server-enforced immutability or conditional creation for immutable versions;
absence preflight plus unconditional push is insufficient against external writers.
Readback cannot undo an overwrite. If the provider cannot enforce the promised
conflict behavior, that operation remains unavailable. Mutable aliases such as
`latest`, `stable` and `edge`,
force pushes, existing-version replacement and deletion are outside the initial path.

Upload only the approved bytes. Record each destination/artifact/alias independently;
no atomic multi-registry or multi-repository release is promised. Receipts distinguish
pending, submitted, verified, conflict, partial, unknown, failed and canceled.
Verification compares actual remote manifest/package/asset bytes and identities to
the frozen intent, including all intended aliases. Anonymous pull is required only
for an explicitly public destination; authenticated verification remains mandatory
for private artifacts. Scanner success does not prove privacy or licensing rights.

On uncertain upload/tag/release creation, preserve the effect and reservation, prove
prior writer quiescence and reconcile authoritative remote state before retry. A
generic 404, failed login or eventual search absence is not proof of non-commit.
Retries never allocate another release identity or rebuild different bytes. Disconnect
and cancellation fence new dispatch, but do not erase already submitted effects.
Rollback disables future use or selects a new eligible configuration revision; it
does not automatically delete or rewrite externally published artifacts.

Audit metadata records current actor/task, scope, revisions, effect and artifact
digests, decision and result without secrets or unrestricted logs. Observe queue age,
build resource use, verification failures, expiring credentials, conflicts and unknown
effects. Apply existing artifact retention and denial recovery; unfinished effects
retain protected evidence until reconciled. The integration owner handles provider
failures; the controller handles containment/capacity; the effects owner handles
uncertain writes and current authorization.

## Delivery and acceptance

Keep W-01–W-08. Land contracts/permission foundations, connection/fetch journeys
and qualified isolated builds before skill-driven repository writes, final-source
build verification and publication. Exercise restart/concurrency/security at each
owned boundary and close the complete matrix in W-08. Readiness inputs I-12–I-14 freeze
provider tuples, builder feasibility, skill bindings and publication conflict proof.
GRA-01–GRA-16 and Q-GIT-CONNECTIONS/Q-AEP-BUILDS/Q-ARTIFACT-PUBLICATION cover the
provider matrix, hostile inputs, credential lifecycle, permission separation,
source/build binding, budget exhaustion, cancellation/restart, racing external writers,
partial/unknown effects, privacy and skill journeys. All remain not-run.

The preview uses synthetic metadata only and cannot accept secrets or contact hosts.
Contract predicates test supplied observations; they do not implement authentication,
containment, cryptography or network enforcement. Actual application acceptance needs
independent authoritative evidence at each declared boundary.

| Existing package | Native delivery contribution |
| --- | --- |
| W-01 | Strict targets/resources, project permissions and effect/source binding contracts; GRA-01. |
| W-02 | Durable commands, existing effects ledger, safe receipt polling and integration/build observability foundations. |
| W-03 | Reuse artifact/source entitlements and complete output lineage; no automatic repository indexing or retrieval permission. |
| W-04 | Register/verify/activate connections, isolated checkout and skill dependency admission; qualify build containment before enabling builds; GRA-02–GRA-07. GRA-04/GRA-05 remote-write and full publishing-skill clauses remain inherited by W-06. |
| W-05 | Preserve memory/source entitlement and revocation rules for derived repository context; never store credentials or private build content as unrestricted memory. |
| W-06 | Skill-driven edits, branch/PR/MR/merge operations, final-source builds, publication and user-facing recovery; GRA-08–GRA-15 plus inherited GRA-04/GRA-05 write/publishing clauses under W-06-C-GRA. |
| W-07 | Confirm native credentials, unverified outputs and cross-project private bytes never enter shared caches; reuse existing cache qualification. |
| W-08 | Complete provider/skill journeys, revocation, concurrency, isolation and operational acceptance; GRA-16. |
