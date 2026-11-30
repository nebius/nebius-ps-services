# Whole-system installation and upgrade contract

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative companion to [packaging](packaging-configuration-and-deployment.md). The [deployment catalog](../deployment.json) owns the phase graph and lifecycle units; its [schema](../schemas/deployment.schema.json) checks the recipe. The [compiled plan schema](../schemas/deployment-plan.schema.json) owns resolved instance identities. [Domain schemas](../schemas/domain.schema.json) own InstallationSettings and ReleaseUpgradeEdge. This is the implementation specification; no application installer or Helm chart exists in this workspace.

## Contents

- [Decision and boundaries](#decision-and-boundaries)
- [Package build and installation matrix](#package-build-and-installation-matrix)
- [Typed configuration and compiled plan](#typed-configuration-and-compiled-plan)
  - [Rendered-resource namespace authorization](#rendered-resource-namespace-authorization)
  - [Pre-deployment node-placement binding](#pre-deployment-node-placement-binding)
- [Release graph and execution](#release-graph-and-execution)
- [Readiness, qualification and activation](#readiness-qualification-and-activation)
- [Upgrade and retirement procedure](#upgrade-and-retirement-procedure)
- [Alternatives and design review](#alternatives-and-design-review)
- [/plan handoff](#plan-handoff)
  - [Development-slice integration trials](#development-slice-integration-trials)
- [Capability administration extension](#capability-administration-extension)
- [Initial configuration and candidate verification](#initial-configuration-and-candidate-verification)
- [Bootstrap pull credentials and export queues](#bootstrap-pull-credentials-and-export-queues)
- [Domain schema ownership](#domain-schema-ownership)
- [Identity bootstrap and configuration ownership](#identity-bootstrap-and-configuration-ownership)
- [Coordinator and workspace release closure](#coordinator-and-workspace-release-closure)
- [Workload identity prerequisites](#workload-identity-prerequisites)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)

## Decision and boundaries

Keep the selected Helm + Helmfile + deterministic Python phase runner. The runner validates inputs, resolves exact packages, compiles a plan, executes bounded phases and reconciles interruption. Helm owns explicitly named releases. CNPG, Barman and Strimzi own their declared runtime resources. Temporal owns business workflows, never installation orchestration. Installation, upgrade, verification and activation are deterministic operations; no model selects commands, grants authority or judges a migration successful.

Preserve the fixed application, AI/runtime and observability stacks. This review does not select new frameworks, databases or model hosting. Agent investigation remains bounded agent behavior; inference and embedding retain their existing direct-call or workflow classifications. Existing clusters, storage, ingress, identity and SaaS are supplied prerequisites. Nebius has the same application contract as other providers; its Kubernetes version/CSI/storage behavior and registry capabilities need target-specific qualification. No provider resources are provisioned implicitly.

The desired outcome is one repeatable path from a signed product release plus private configuration to an observed, activated deployment, and one explicit procedure for each permitted upgrade edge. Private configuration supplies deployment facts and references; it cannot inject install scripts, Helmfile templates, plugins or dependencies.

## Package build and installation matrix

| Package boundary | Built and locked where | Consumed by | Installation rule |
| --- | --- | --- | --- |
| Python application wheel | Root pyproject and uv lock; release build produces wheel and source archive | Backend, trusted integrations and deployment tooling where needed | Install into immutable build environments; production Pods do not resolve Python packages. Record wheel and dependency identities in image provenance. |
| Deployment distribution and toolchain | Deployment tooling build, explicit dependency group/lock and exact Helm/Helmfile/plugin binaries | Installer image, invoked from controlled operator/CI environment | Ship a complete tested toolchain; no host global package installation, `helmfile init` or plugin download during apply. A native distribution needs its own complete qualified toolchain closure. |
| Frontend | Frontend package manifest and committed package-manager lock | Frontend image | Build once; inject only allowlisted public runtime settings. Never rebuild per customer. |
| SDK coordinator | Exact Agents SDK, transport, contracts and controller adapter | Controller-created dedicated C-21 Pod per Run/task epoch from the signed runtime-content template | Pin the SDK/dependency closure; resolve signed role content before task launch. No repository commands in this workload. |
| Execution workspace | Separate sandbox image, OS packages and admitted tool binaries | C-20-created C-33 Pods in a ready project execution namespace | No Helm-owned sandbox Pod, coordinator credentials, runtime package manager or floating MCP install. |
| Trusted vendor integration | Integration image plus pinned upstream executable | Dedicated trusted integration workload | Build-time dependency closure; vendor credentials stay in its runtime Secret bindings. |
| Site connector | Narrow connector distribution/image | Explicit Kubernetes site release | Independent site identity, cluster binding and qualified protocol. Non-Kubernetes supervised delivery remains a separate qualification target, not a fictitious Helm release. |
| Temporal authorization assembly | Exact upstream engine source, Go module graph and reviewed authorization module | Official Temporal chart | Retain upstream schema/admin tools; separately qualify every engine/authorization change. |
| Skills, policies, schemas, codecs and evaluation content | Signed public content/library artifacts | Compiler, importer, workers and scoped runner subsets | Verify exact content and required reference closure; no per-role service or chart. Source archives and language lockfiles are build/source evidence, not Pod installation mechanisms. |
| Upstream charts and images | Verified original chart archives and complete image inventory | Separate named releases or explicitly reused operators | Include init, sidecar, hook, exporter, operator-generated and platform-specific images in the release closure. A catalog family is not an exhaustive upstream container inventory. |

The required artifact dependency rows in the catalog establish a minimum first-party closure. Exact build and render inspection adds base images, native libraries, SDK/CLI binaries, certificates, backup sidecars and every chart-generated image. Release validation rejects absent edges or artifacts; it never assumes that a successful image build proves the runtime closure. uv normally synchronizes automatically, so release builds check the lock and use the pinned client's locked, non-editable production installation mode. [uv locking and synchronization](https://docs.astral.sh/uv/concepts/projects/sync/)

Acquire the complete selected release before mutation: verified charts, images or reachable digest-preserving registry mirrors, transitive dependencies, tools, schemas, public verification evidence, private configuration and retained worker/recovery artifacts. An offline bundle describes software availability only; external IdP/model/SaaS functionality still requires its declared connectivity. The installer itself is verified by an independently trusted bootstrap client/key before execution. It does not establish trust by verifying itself with a key downloaded from the same untrusted bundle.

## Typed configuration and compiled plan

`DeploymentProfile.spec.installation` supplies explicit operator install/reuse selections, their namespaces/release names/owners/watch scopes, optional workload selections and Kubernetes site targets. Require CNPG, Barman and certificate bindings; self-hosted telemetry also requires Strimzi. Barman uses the CNPG operator's installation namespace. Watching a database namespace is distinct from residing in that namespace. Existing shared namespaces/operators remain platform-owned. No choice is inferred from an object's presence alone.

The public manifest's `selected_workload_ids` describes the release's available, qualified workload inventory. The private plan's `enabled_workload_ids` is the installation subset derived from the validated configuration. Include every baseline workload; unconfigured ingress/integration routes remain inactive. Add the entire backend bundle for `self_hosted` and none of it for `external`. Resolve Grafana and VictoriaMetrics diagnostic servers independently from actual configured targets. UI/decoder and site gateway/connector selections must have their required partners. Managed remote Grafana provisioning requires its explicit identity and owned asset inventory.

Resolve each application unit namespace through `DeploymentProfile.spec.namespace_bindings`; the workers release uses `control`, and runtime content registration uses `control`; C-02 project-lifecycle owns dynamic execution namespaces. All five static namespace bindings must be valid, distinct Kubernetes namespace names; aliases cannot merge trust zones. Operator namespaces come from installation bindings and site namespaces from their site bindings. Compare actual planned namespaces to those authorities, including retained worker instances; a syntactically valid namespace is insufficient. Runtime-content registers signed workspace content only; the controller-created sandbox belongs to an admitted task in a ready project namespace, never to a release or Job.

The compiler emits a closed plan with:

- Deployment identity, stable cluster binding, candidate release digest, private configuration digest and deployment catalog digest.
- One instance ID per concrete release, operation, content/runtime registration or supplied binding. Each Helm instance includes target cluster, namespace, release name, owner, explicit install/reuse mode and generated values digest.
- Exact family-to-artifact-ID bindings under a verified manifest digest for each instance, plus its configuration digest and explicit worker build identity. Several versions of one family are legal; selecting a family without selecting its exact artifact is not. Retained workers reference their original verified release manifest, images, codec and configuration, not the new release's defaults.
- Expanded instance dependencies and mandatory postconditions. Expand every worker build/authority, diagnostic target and site before validating the graph. A recipe is not a fully compiled Helmfile.
- Normalized rendered object identities `(cluster, API group, kind, namespace, name)` and their single owner; API version is excluded from identity. Compare against typed observed resource UIDs and deployment/owner/instance/release identities before apply; a locally scoped instance name is insufficient. Include chart hooks and cluster-scoped objects in the inventory; separately verify operator-generated ownership and images.
- For an upgrade, the observed predecessor manifest, application data version and complete retained-worker instance snapshots, including original build, release coordinates, artifact/configuration bindings and values digests. Preserve those identities; dependency edges may expand to include the candidate. Check the resulting data version against every retained and binary-rollback manifest's supported interval. These observations must be refreshed under the deployment lock; caller-supplied strings are not proof.
- A site binding ID on every site instance and a one-to-one match with configured Kubernetes sites, including cluster, namespace and release name. An undeclared remote cluster or missing second site fails planning.

Generated Helmfile and values are private derived outputs. Verify their digests immediately before use. Changed configuration, artifact, target identity, ownership or prior state invalidates the plan and requires recompilation; never patch generated output in place. Plan schema success does not authorize an operation. Reuse entries are readiness/ownership checks and are omitted from mutating Helmfile releases. An existing release collision fails; do not use take-ownership or force replacement to make installation succeed.

The native [deployment validator — excluded source artifact](../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) checks structural closure, graph ordering, required artifact edges, exact instance bindings, normalized resource collisions, backend selection and declared upgrade eligibility. Its fixtures use synthetic manifests and representative object identities. Actual signature verification, configuration compilation, rendering, live ownership observation and qualification remain implementation work.

### Rendered-resource namespace authorization

Validate every nonempty rendered resource namespace against its lifecycle owner.
Ordinary releases, workers, migration Jobs and site releases use their bound
instance namespace. Foundation and credential units may target only declared
application namespaces; bootstrap pull credentials target only declared operator
namespaces. Operator output is bounded by its installation namespace and explicitly
resolved application watch namespaces. Unknown watch references reject the plan.
These are namespace ceilings, not permission to create arbitrary objects, copy
credentials or broaden RBAC; exact owner, purpose, consumer and object checks still
apply. Cross-namespace chart output outside those bounds requires a reviewed
contract amendment before rendering or apply.

The compiler must resolve Kubernetes/custom-resource scope from pinned schemas and
qualified API discovery, reject an omitted namespace for a namespaced kind, and
verify explicit ownership of each cluster-scoped identity. The static metadata
checker cannot infer every kind's scope and does not certify an empty namespace.
P-29/P-41 trials must include an empty-namespace Deployment, a foreign namespace,
legitimate foundation/credential output and qualified operator/cluster-scoped output.
No passing metadata fixture substitutes for actual render, discovery or ownership
verification.

### Pre-deployment node-placement binding

The platform owner plans `core-services` and `task-runners` before creating the
cluster, using the [fixed placement contract](operations-ha-and-recovery.md#node-groups-and-workload-placement).
I-00 subsequently verifies actual Node labels/taints, allocatable resources,
required add-ons, storage and supported admission APIs. Node-group creation and
metadata reconciliation remain platform-owned and are not installer stages.

The fixed placement constants belong to qualified release charts, supported
operator resource settings and C-20's runtime template. They introduce no
`DeploymentProfile` or `InstallationSettings` field. The compiler inventories
every Pod-producing path and rejects missing or contradictory placement. Do not
patch generated values/Pods to repair a missing contract. Reuse-mode platform
components are checked through their owner; no silent takeover is permitted.
Admission enforcement and positive/negative P-12 trials precede task activation.
The selected profile's finite CPU/memory/storage requests must survive rendering,
mutation and allowed updates. Four-core tasks on 16-vCPU workers are an
illustrative profile only; any changed request, preset or co-located runtime
requires a fresh per-node capacity proof.

## Release graph and execution

The existing I-00–I-10 phases remain the outer order. Within a phase, the typed graph establishes dependencies: certificates and CNPG precede Barman; Barman/credentials precede database resources; schema operations precede Temporal; Temporal bootstrap precedes core services; configuration import precedes worker admission; runtime registration precedes independent verification and activation. Kafka precedes Tempo; Grafana metadata PostgreSQL precedes Grafana. Optional nodes add their own prerequisites without installing unrelated backends.

The phase runner executes only the approved mutating subgraph and checks reused prerequisites independently. Do not implement partial updates with raw Helmfile selectors: selection can omit prerequisites, while transitive inclusion can mutate shared dependencies. Produce the exact closed apply set and preserve already-satisfied dependency evidence. Helmfile `needs` orders Helm actions; the runner's postconditions additionally cover CRDs, plugin registration, SQL/schema state and worker polling. [Helmfile dependency behavior](https://helmfile.readthedocs.io/en/latest/releases/)

| Boundary | Required implementation |
| --- | --- |
| Foundation bootstrap | The installer owns the minimal coordination namespace/Lease/receipt resources; the foundation chart excludes those objects and owns the remaining approved application namespaces and quotas. Shared operator namespaces are separately platform-owned. Preserve namespaces on application uninstall. |
| Workload prerequisites | Each chart owns its own service accounts, RBAC, network allowances and Services. A migration operation's chart creates its narrow prerequisites before its Job. Default-deny policy must allow the explicitly needed DNS, API, database, webhook and exporter paths before declaring readiness. |
| Upstream adapters | Ship reviewed mappings for each exact chart version: external credentials, image digests, CRD owner, bundled dependencies, schema/bootstrap hooks, probes and persistence. Disable chart-owned database creation/migrations, sample dependencies and duplicate collectors where the phase runner owns them. Render and inspect the result. |
| Temporal schema ownership | Explicit Jobs alone create/upgrade persistence and visibility schemas. Disable the pinned Temporal chart's schema-management/database-creation paths; verify no competing hook/Job is rendered. Current upstream values use datastore schema-management controls, but the release adapter must verify the selected version instead of copying keys from another release. [Temporal values](https://github.com/temporalio/helm-charts/blob/main/charts/temporal/values.yaml) |
| Operator/CRD ownership | Wait for established CRDs, conversion/webhook readiness, watch scope and plugin certificates before CR creation. Apply upgrades through the operator owner's qualified procedure. Helm's `crds/` directory does not perform ordinary CRD upgrades/deletion. [Helm CRDs](https://helm.sh/docs/chart_best_practices/custom_resource_definitions/) |
| Lifecycle operations | Use an immutable Job release per operation/attempt, with operation ID derived from deployment, intent, artifact/configuration identity and migration checksum. A retry keeps the logical operation ID but creates a new bounded attempt only after reconciling the prior one. Never upgrade an existing Job's immutable Pod template or rerun a completed import/migration blindly. |
| Completion and retention | Check Job completion and authoritative SQL/API postconditions. Persist protected bounded receipts before cleaning Jobs; ambiguous outcomes stop dependent work. Helm hook completion/cleanup is not the application ledger. Hook resources have a distinct lifecycle. [Helm hooks](https://helm.sh/docs/topics/charts_hooks/) |
| Toolchain behavior | Pin one qualified Helm major/minor, Helmfile and plugin set per release. Test exact wait/timeout/failure options. Helm 4 renamed `--atomic` to `--rollback-on-failure` and changed wait semantics; do not assume flags or behavior from a different major. No automatic whole-stack failure rollback or client fallback. [Helm 4 overview](https://helm.sh/docs/overview/) |
| Concurrency and restart | Hold the deployment lock, stop new mutations on loss, and fence/quiesce earlier Helm processes and Jobs before takeover. Database locks and operation receipts protect nontransactional cross-system effects. A site target has its own explicit scope and coordination boundary. |

Install plan/render checks use only verified local artifacts and schemas. A read-only live plan may inspect declared target metadata; a server dry-run can invoke admission webhooks and is not automatically an offline or non-intervening test. The release build supplies locked dependency archives; apply does not update repositories, resolve versions or execute customer Helmfile hooks.

## Readiness, qualification and activation

Distinguish three outcomes: installed resources, verified enabled capabilities, and activated business intake. A failed required database, migration, credential, authorization or recovery prerequisite prevents activation. Optional integrations have explicit disabled/degraded status. Missing or invalid telemetry bindings fail configuration validation, but a temporary remote sink outage produces degraded telemetry with bounded queues and an independent warning. It does not install storage, fail application liveness or block ordinary case admission.

Three-signal export/query canaries remain mandatory release/profile qualification evidence. During site installation, attempt them with finite deadlines and record passed or degraded status; do not turn the transient availability of an already-qualified remote sink into a new core-service gate. A previously unqualified mapping/profile cannot be labeled qualified because the endpoint is unavailable. Audit, effects, protected evidence durability and required independent operational monitoring retain their own gates. The verification Job distinguishes core failures from telemetry degradation and never reports an unobserved canary as passed.

## Upgrade and retirement procedure

The target manifest contains typed `ReleaseUpgradeEdge` records. The target is the containing signed manifest, avoiding a self-hash cycle. Each edge names the exact predecessor digest and application data version, target data version, ordered changed units, migration checksums, compatible retained build manifests or a drain requirement, rollback policy and qualification evidence. A data-version interval alone does not permit an upgrade. An empty edge list supports fresh installation only.

1. Read the actual deployed identities, schema ledgers, active worker builds and pending operations. Verify an exact supported edge, complete artifact availability, backup/restore evidence, keys and maintenance capacity. Reject guessed jumps.
2. Classify changes. An ordinary application update leaves unchanged database/operator pins alone. A dependency change uses its separate qualified procedure and exact source/target versions, including all affected shared consumers. Follow Temporal's server/schema sequence and PostgreSQL/CNPG's separate data lifecycle; a Helm chart version is not the database version. [Temporal upgrades](https://docs.temporal.io/self-hosted-guide/upgrade-server)
3. Test the exact edge in staging with retained workflow histories and pending Activities. For coexistence, every active build must be in the explicit compatible set. Otherwise stop new admissions, drain or execute an independently designed fenced migration before crossing the incompatible boundary. Schema changes do not create permanent legacy API/flag aliases.
4. Apply single-writer schema steps and unchanged-resource preconditions, then start the candidate workers on every queue. Keep the desired composition as the union of candidate and retained builds. Do not let Helmfile prune an old worker because its build disappeared from the candidate configuration.
5. Verify routing, authoritative postconditions and finite shutdown behavior; progressively route new work and activate the reviewed revision. Existing workflow/build and task artifact pins remain intact.
6. Retire old workers only after workflow reachability, retries, schedules, retention/recovery references and data compatibility permit it. Removing an optional backend, site or provisioning binding is a separate retirement plan, not implicit `installed: false` deletion. Drain or explicitly quarantine destination-bound telemetry queues before volume retirement.

`binary_only` rollback means the previous qualified binaries/configuration may operate against the current data, subject to current denials and active-build routing. It never runs a down-migration or rewinds an external effect. `forward_only` and `restore_reconcile` prohibit automatic Helm rollback. Restore is an isolated, authorized multi-store recovery procedure with current denial history, key custody and reconciliation of external effects. Never enable Helm automatic rollback on a stateful/schema-changing release without a specifically qualified safe edge.

Application uninstall disables admission, drains/fences tasks and workers, then removes only reviewed `drain_then_remove` releases in reverse dependency order. Retain foundation namespaces, database/operator/backup resources, Temporal state, Secrets, keys, protected receipts and recovery artifacts. Queue-bearing collectors require an authorized drain/disposition first. Do not use blanket Helmfile destroy, namespace deletion or a chart keep-annotation as the data-retention guarantee. Database, PVC and object lifecycle preservation is tested at its actual owner.

## Alternatives and design review

The baseline prose-only composition leaves implementation teams to invent release identities and upgrade edges. The selected typed graph adds reviewable configuration and validators while preserving the existing stack. Manual pinned Helm commands are the simpler alternative for disposable development, but omit repeatable ownership, recovery and activation controls. An umbrella chart simplifies initial invocation while coupling stateful deletion/rollback; continuous GitOps introduces a second controller and requires an explicit ownership transfer. Revisit the latter only for a concrete customer requirement and equivalent safety evidence.

The architecture review emphasized one resource owner, complete dependency closure, bounded resumability, live-build retention, separation of desired and active configuration, and honest readiness. Local documentation is the project authority. Scoped public Slack and Confluence searches found no matching project-specific installation decision; unrelated results were not used. Official upstream sources establish vendor behavior, and the contracts state product decisions. Runtime versions, native execution, chart conformance, registry behavior, capacity and restore performance remain unqualified.

## /plan handoff

Implement in the future public application repository using the existing proposed layout and W-01–W-08 delivery slices. The current workspace supplies contracts and validation only; no unrelated repository or live environment was changed.

1. **Compiler and artifact closure:** implement `deployment/config`, `deployment/artifacts` and `deployment/plan` against InstallationSettings, the deployment catalog and compiled plan schema. Resolve exact locks, signed manifests, private configuration, operator modes, site targets and retained builds. Add deterministic input/plan/render fixtures, secret/path rejection and cross-catalog closure checks before any apply support.
2. **Build and chart adapters:** implement the image/distribution targets and six baseline chart families under `deploy/charts`; qualify upstream adapters under `deploy/releases`. Reuse vendor charts before introducing an evidence-backed exception. Add strict values schemas, stable selectors, Secret references, chart image inventory and exact dependency locks. Build once and test anonymous digest/signature retrieval through the selected registry.
3. **First vertical integration slice:** implement `deployment/phases` and `deployment/ledger`; the application integration harness deploys the implemented foundation/operator/credentials/database/migration/API and telemetry components on a known-good disposable existing cluster. Exercise their actual phase handlers and prove one authenticated durable admitted/pending request. Record fixture setup separately from the product-owned operations being tested. This is scoped component/integration evidence, not an incomplete complete-release installation or activation. Add Temporal and service workflow/effects in W-02, then agent tasks in W-04.
4. **Upgrade and interruption slice:** implement edge checks and immutable operation attempts in `deployment/upgrade`; inject lock loss, interrupted migration/Helm calls, wrong ownership, unavailable artifact and incompatible worker history. Replay from an independently proven checkpoint; keep contaminated trial evidence separate. Prove current and retained builds coexist or drain as declared, then verify eligible rollback and forward repair.
5. **Optional and lifecycle slice:** add enabled diagnostic targets, Kubernetes sites, managed remote Grafana and the explicit complete self-hosted bundle. Exercise external-mode exclusion, shared-operator reuse, backend retirement, queue drain, credential reload and uninstall preservation. Qualify non-Kubernetes connector delivery separately before offering it.
6. **Release qualification and operations:** bind supported Kubernetes/Helm/Helmfile/tool/plugin and upstream versions, measured sizing, recovery objectives and all acceptance evidence. Publish the signed complete release only after those gates. Keep documentation and runtime qualification status separate.

Validation in the application repository includes lock consistency, image/embedded-tool smoke tests, strict `helm lint`, local `helm template` for supported APIs/profiles, bundled schema validation, object/image ownership inventory, secret/history scans, disposable install/upgrade trials and independent restore/uninstall postconditions. Use `helm dependency build` only with a reviewed existing lock and verified archives; build-time dependency updates are a distinct workflow. No such chart or runtime checks can run against this design-only workspace.

Update the future README's prerequisites → plan → apply → verify → activate journey, installation/configuration/upgrades/recovery guides and CHANGELOG Unreleased entry alongside executable behavior. In this workspace, maintain the canonical design, contract index, acceptance/compatibility catalogs and validation report; also maintain the existing root README. No CHANGELOG exists in this design workspace. Exact deployment commands/options are finalized and tested with the implementation, not presented here as working commands.

### Development-slice integration trials

Phases 1–7 use integration-test setup in the future application repository's test support. The harness is not a shipped deployment mode or an additional runtime authority. It directly assembles a declared component test fixture from implemented images, chart templates and installer phase handlers; it does not pass an incomplete release manifest or compiled product plan through production validation. Full baseline closure remains mandatory for those product artifacts. An explicit development operating profile also retains that closure; it is not permission to omit unfinished components.

Before a live trial, declare the nonproduction target and isolated resource footprint, accountable operator, finite duration/resource limits, exact source/image/chart/configuration identities, implemented component set, complete dependencies, identity/credential references and synthetic external targets. Verify the supplied target and resource ownership before setup; no production configuration, credentials or real customer intake belongs to these fixtures. Setup and cleanup are separately recorded, scoped to fixture-owned resources and preserve independently owned platform resources. Use the existing supplied-cluster contract; this harness does not provision the platform.

The harness may initialize prerequisite configuration/identity records as declared fixture setup, but must not manufacture successful product import, activation or verification receipts. It exercises the same implemented authentication, authorization, RLS, admission, budgets, effect ledger and fencing code as the product; no runtime test flag, hidden endpoint or alternate database path bypasses those checks. Unimplemented routes and integrations remain unavailable. W-01 needs no ConfigurationVerificationGrant: the test authenticates normally to the implemented API and independently verifies a durable admitted/pending request, without claiming workflow completion. W-02 adds the real Temporal/service workflow and its authority boundaries. Synthetic external services can prove explicitly scoped loss/retry handling, not vendor integration qualification.

Freeze the product-owned transition and oracle before the trial. Calling an installer phase handler can prove that handler's observed postconditions; manually preparing its expected output cannot. Fixture initialization is not evidence of configuration import or activation. Preserve all later acceptance obligations, especially X-36/X-37. W-08 complete installation/activation trials begin at a declared known-good checkpoint before the transition being claimed, with prior writers fenced and fixture setup restricted to allowed prerequisites; earlier preloaded Dev state cannot satisfy those gates. No production manifest/plan validator, activation capability or release gate is weakened by these trials.

## Capability administration extension

See the [capability contract](capability-registration-and-configuration.md) for typed admitted definitions, administrator-only configuration APIs, credential-bound fixed probes, Git review publishers, ordered lifecycle activation and current revocation fences. These reuse this component’s existing authority and credential/recovery rules. Agent-facing tools never include administration operations.

## Initial configuration and candidate verification

Initial desired-state import is a lifecycle operation under the deployment lock. Independently verify the repository/environment binding, exact protected head/configuration tree, review policy evidence, signed release/configuration and full dependency closure. Normalize `ConfigurationReviewEvidence` for both application-published and direct-Git reviews. Direct-Git configuration does not fabricate an administration draft or publication receipt; an application-created receipt remains additional provenance. Review status must be approved and match the exact committed bytes before import. Initial import inserts desired generation 1 with compare-and-set against absence. Subsequent imports prove ancestry and CAS the prior desired generation. A protected-head event is only a reconciliation hint.

`ConfigurationActivation.expected_active_digest` is null only when the authoritative environment has no active revision. Null means exact absence, never a wildcard or reset request. Otherwise the exact current digest is required. Concurrent initialization, delayed jobs and different bytes at one generation conflict; successful same-generation replay returns the original receipt after current authorization. Recheck desired commit/digest/generation, review evidence, lock and recovery generation at activation. No fabricated zero digest or legacy initialization path exists.

I-07 imports a staged candidate while ordinary admission remains closed on first install. On upgrades, ordinary tasks keep the old active configuration. I-09 receives a protected lifecycle-issued `ConfigurationVerificationGrant` binding verification/trial ID, deployment/environment, exact candidate release/configuration and desired generation, fixture manifest, synthetic tenant/target allowlists, finite budget/expiry, lock and recovery generation. This is a bounded alternative admission context for the existing controller and gateways, not a second runtime or relaxed policy. Only the authenticated verification workload may request synthetic tasks against it; browser, Slack and ordinary runner requests cannot select a staged candidate. Every child, model/tool call, effect and result retains the verification ID and candidate identity through its protected task/owner record.

All ordinary schema, authorization, source, denial, effect, budget and independent verification rules still apply. Test effects use only explicitly approved synthetic destinations; results cannot publish customer outcomes or enter production memory. Missing capability qualification keeps that capability disabled; a grant does not waive production gates. Cancel, expiry, lock loss, supersession or activation fences the grant, stops new calls and reconciles already admitted effects. I-10 resolves ConfigurationVerificationEvidence by verification_id and checks exact grant/candidate/trial/fixture identities, observed target/tenant subsets, succeeded status, quiescent cleanup, timestamps, current deployment lock/recovery generation and current desired revision/review policy. A caller-supplied verification ID alone proves nothing. Successful replay returns its existing activation receipt before applying fresh-candidate expiry checks, after confirming current authorization and exact already-active identity; an expired grant never admits new work. I-10 consumes this independent verification evidence only after cleanup is controlled. No old-active test result can qualify a new candidate. X-36/X-37 require fresh-install, upgrade, race and rejection trials.

## Bootstrap pull credentials and export queues

After I-01 establishes the coordination lock and approved namespace ownership, `bootstrap-pull-credentials` imports or verifies only explicitly declared image-pull Secrets in the actual operator Pod namespaces. Operator releases depend on this unit; Kubernetes requires each [pull Secret in the Pod namespace](https://kubernetes.io/docs/tasks/configure-pod-container/pull-image-private-registry/). Shared namespaces require their owner's supplied bindings; the product cannot adopt or overwrite unrelated Secrets. No service OAuth/API/database credentials are moved into this narrow bootstrap unit; they remain I-03. Secret values are protected runtime output, never Helm values/history or compiled-plan content. Installer-host chart/image acquisition uses separately supplied protected credentials before cluster mutation; a Kubernetes imagePullSecret cannot authenticate that external client.

`otel-export` uses the qualified upstream chart's `mode: statefulset`; the [official chart](https://opentelemetry.io/docs/platforms/kubernetes/helm/collector/) documents this mode. Render verification must establish stable replica identity, a distinct persistent claim and queue directory per replica, exclusive writer/reattachment ownership and bounded drain/shutdown behavior. Catalog identity alone is not rendered proof. Sharing one writable queue volume across replicas or rendering a Deployment fails qualification. X-38 covers these prerequisites; OBS failure/revocation rules continue to govern queue replay and discard.

## Domain schema ownership

Install/upgrade targets application-schema, knowledge-schema and memory-schema independently, under distinct migration identities/locks/checksum ledgers. One schema distribution may contain all three sets. A data-version-changing release lists all affected domain jobs before serving and retains their separate compatibility evidence; absence of a migration is explicit, not inferred from Application success. Physical cluster backup/PITR remains shared when databases share C-05. Restore cannot reopen a domain before its denial journal and cross-domain dependencies reconcile. No installation or migration is executed by this documentation update.

## Identity bootstrap and configuration ownership

DeploymentProfile requires `human_access` with a product permission-catalog digest, approved provider host policy, a maximum identity age no greater than 3600 seconds and a protected bootstrap Secret reference (null after qualified enrollment). Before opening administrative ingress, the privileged installation lifecycle performs the protected local-operator password/MFA enrollment ceremony, consumes its one-time authority and verifies independent recovery. Missing enrollment keeps administration unavailable; it never opens anonymous tenant creation. Fresh installation requires bootstrap material; upgrades cannot recreate a consumed bootstrap identity or reset live roles/provider heads.

Tenant identity/federation is runtime application_db data under HUMAN-ACCESS, not a desired Git section. The compiler rejects global `ServiceBinding.kind=oidc`; provider endpoints/callbacks derive from allowed policy and immutable directory identity. A tightening of deployment trust fences incompatible connections. Restore/rollback preserves live identity heads and the independent denial tail. This replaces unimplemented specifications in place without compatibility aliases or production data migration claims. Actual populated deployments require explicit owner-controlled migration qualification before applying an incompatible release. [Human access](human-access-and-federation.md).

## Coordinator and workspace release closure

Edition 1.17 uses aep-agent-runner in the workers release for trusted C-21 coordination and aep-task-sandbox for controller-created C-33 execution. Freeze exact SDK/OpenAI/Pydantic/MCP dependencies and coordinator adapters separately from workspace OS/tool/containment artifacts. Both digests participate in the release compatibility closure. Drain old coordinator leases across retained worker builds; new replicas cannot deserialize old RunState or renew its approval authority. Restored workspace artifacts remain controller-owned. New topology resource fit and both images require qualification before release.

## Workload identity prerequisites

The compiler validates the private nonsecret
`DeploymentProfile.spec.workload_identity_bindings` inventory of generic
`WorkloadIdentityBinding` records. Resolve each qualified adapter ID, exact
config-schema digest, consumer, environment/project/purpose and binding
generation. The optional [Nebius adapter](nebius-workload-identity.md) additionally
validates its provider payload, source, target account, namespace, issuer
eligibility, trust, permissions and qualification evidence. Service bindings
select only a registered adapter with a matching destination kind/purpose;
unknown or mismatched references fail planning. The inventory participates in
the configuration digest and rendered consumer identity closure.

IAM resources are externally supplied or managed by the declared SDK bootstrap
owner, never both. Bootstrap uses independent authority; Helm does not create
cloud trusts/permits and the runtime cannot grant itself access. Readback precedes
consumer activation. Charts explicitly disable ambient KSA automount and project
the approved federation token into trusted consumers only. Retained worker and
recovery paths preserve current denial fences. No key-based rollback or ambient
credential fallback is permitted.

## Distributed Run and extension alignment

Tenant/project extensions use application-managed self-service installation, not the deployment installer or Git publisher. Tenant updates rebuild at safe checkpoints; revocation fences immediately; rollback appends an eligible activation revision. Platform release upgrades retain their existing qualification gates.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.
