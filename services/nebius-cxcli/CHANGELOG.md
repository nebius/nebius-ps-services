# Changelog

All notable changes to this project are tracked here. This changelog follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- Add `wireguard --install-client PROFILE` to install a device profile, connect
  and enable it at boot on macOS and systemd Linux. Existing manual tunnels
  require confirmation before handoff. Recovery checks native service ownership,
  and healthy repeat runs preserve the connection.

## [nebius-cxcli-v0.2.0] - 2026-12-10

- Preserve ambiguous interrupted-render backups containing Terraform state and
  authenticate native worker controller chains when resuming rootfs activation.

- Interrupted deployments replay their saved generation and backend in a private
  workspace, preserving newer working files, runtime state, and reports.
- In-place Soperator rootfs refresh now requires sealed admission and exact
  population Job, Pod, PVC, and PV evidence. Recovery never infers completion
  from consumers or recreates a failed or missing population Job.
- Node-group abandonment now records creation ownership and rollback checkpoints,
  recovers interrupted configuration publication, limits its saved Terraform plan
  to owned replacement resources, and verifies absence before archival. Migration
  intent and receipt v4 reject unsupported unfinished records without translation.
- Cluster deletion rechecks the approved cluster and PVC scope before resubmitting
  with the original request key when no matching operation was located.
- WireGuard client generation protects both final and temporary credential files
  from Git before writing; tracked paths are rejected even with `--force`.

- Soperator 5 recovery restores the declared scheduling flags of checks that
  survive an unchanged release. The lookup now translates cluster-prefixed
  resource names to logical chart-value keys, preventing bootstrap checks from
  remaining paused after recovery.

- `wireguard --verify-client` on macOS works while a second cxcli VPN is
  connected. Every gateway gives its first client the same tunnel address, so
  two tunnels could share it and the check stopped at "no unique active tunnel
  interface". It now picks the tunnel that carries the client's own routes.

- cxcli recovers by itself when its project service account or sign-in key was
  deleted in Nebius while the local cache still pointed at it. The Nebius SDK
  reports that case as a plain timeout, so every command failed after 60 s with
  "token service did not accept auth public key" and never reached the
  existing key rotation. After such a timeout cxcli now asks IAM whether the
  cached key still exists and rotates it when it is gone. When the service
  account itself had to be created again, cxcli also issues a new Object
  Storage key instead of reusing the deleted account's key, which failed
  `terraform init` with HTTP 403.

- The "Observability delivery" check can now read the Nebius storage backends
  at all. Its requests carried no client name and were rejected with HTTP 403
  before authentication, and the log query omitted the end time the Nebius log
  reader requires (HTTP 400), so the backend evidence was never found and the
  check failed after a full wait. The tracing reader answers in protobuf, which
  the check now decodes instead of reporting "did not return JSON".
- `terraform init` no longer downloads the whole source repository for every
  Git-hosted module. cxcli fetches only the folders that hold the modules, once
  per repository and ref, and serves them to Terraform from a temporary local
  mirror; the rendered module sources are unchanged. For the test bundle this
  cut the module download from about 750 MB to 1.8 MB and the init to a few
  seconds. Commit-ID refs and any mirror failure fall back to Terraform's own
  download.
- A catalog app can opt into Flux Helm drift detection with
  `release.drift_detection: enabled` (or `warn`). Without it Flux reconciles
  only the release itself: an object the chart created, such as a Deployment,
  could be deleted or edited in the cluster and stay that way while the release
  still reported healthy. `cert-manager` is the first chart enabled; each chart
  is switched on only after a live check that it settles without correction
  loops.
- The generated `nebius-deployments.yml` workflow no longer starts a deployment
  run for the two commits `flux bootstrap` pushes into
  `generated/flux/targets/<target>/flux-system/`.
- The generated workflow installs nebius-cxcli from a sparse clone of its own
  folder instead of a pip Git install, which downloaded every file in the
  source repository on each job.
- `create --no-interactive --infra mk8s` and `component add --no-interactive
  infra:mk8s` now write a default `system` node group (two `cpu-d3`
  `4vcpu-16gb` nodes). Previously the cluster had no node group and `validate`
  failed until one was added by hand.
- The managed "Observability delivery" check no longer needs a person's Nebius
  profile. cxcli reads the project's storage backends with the identity it is
  already running as, on a laptop and in a pipeline alike. The Grafana portal
  query path is removed: a live run with a human profile showed the portal has
  only shared internal data sources and none per project, so that path stopped
  every such deployment with "requires one unambiguous project datasource ...
  found 0". Previously a run without a human profile stopped with "requires
  NEBIUS_PROFILE naming a human Nebius CLI profile".
- `migrate node-group` works in a project that also has a WireGuard gateway.
  Its Terraform runs did not pass the gateway's bootstrap binding ("access_bootstrap
  requires the complete public SecretStash bootstrap contract"), and a guard
  refused every apply outside `deploy` next to a gateway. The migration's saved
  plan is now applied only when that exact plan leaves every resource of every
  gateway module unchanged; anything else is still refused. `upgrade
  node-template` now applies a saved plan the same way, so it also works next
  to a gateway. A failed migration attempt could then
  not be resumed ("config.yaml or generated project state differs from the last
  durable operation generation") because the migration's own render dropped the
  provider lock file of the WireGuard access folder; it is now kept.
- `terraform plan` runs are retried up to three times when this machine
  cannot reach the Nebius API at all (DNS lookup failure, connection timeout
  or reset). Planning only reads, so the retry is safe. Previously one such
  blip ended a deployment that then had to be rerun by hand. Answers from the
  API, such as a permission or quota error, are never retried.
- The observability delivery check retries the removal of its own test pod up
  to three times and reports why a removal failed. Previously one failed
  removal, with no reason given, failed an otherwise finished deployment or
  migration ("Observability probe cleanup failed").
- `migrate node-group --abandon --approve` gives up a migration that stopped
  before workloads started moving: it removes the replacement node group from
  the config and from the cloud, keeps the original group, and sets the
  migration record aside as `abandoned-<time>.json` so a new migration of the
  same group can start. Previously the only way out was to move the record and
  edit the config by hand. Once workloads have started moving the migration can
  only be finished with `--execute`.
- `soperator status --verify-observability` reads the storage backend with the
  identity cxcli is already running as. For a cluster without its own telemetry
  settings it used to ask the Nebius CLI for a personal token, which could open
  a browser login or fail in a pipeline.
- `render` keeps the `flux-system/` manifests that `flux bootstrap` committed
  inside a target's generated Flux folder. Previously every render after a
  bootstrap dropped them, so committing the bundle deleted Flux's own files
  from the customer repository.
- A WireGuard gateway created without the wizard (`create --no-interactive` or
  `component add --no-interactive`) is now deployable as written. The catalog
  supplies the platform (`cpu-d3`), preset (`4vcpu-16gb`), image family, a
  40 GiB boot disk and an empty `local_subnets` list; previously these were
  left unset and `validate` failed until they were filled in by hand. The
  wizard offers the same values as prompt defaults.
- `bootstrap-ci` no longer uploads the operator's local SMTP settings to a
  project whose `client_info.notifications.email_enabled` is `false`. It also
  removes SMTP variables and secrets an earlier run stored for such a project.
- Inspecting a Git-hosted Terraform module now fetches one commit of its
  repository once and reuses it for every module from that repository and ref,
  checking out only the top-level folder that holds the modules and downloading
  no other file. Previously each module ran its own `terraform init`, cloning
  the whole repository with full history every time. For the
  `nebius-ps-services` monorepo that took minutes per command on a clean cache
  and filled the disk of a GitHub runner ("No space left on device"), which
  then surfaced as "Bundled component CLI settings file is missing". Sources
  that cannot be fetched this way still use the Terraform probe.
- `validate`, `render` and `validate-generated` no longer fail on a machine
  without `terraform` on `PATH`, such as a clean GitHub runner. The
  compatibility check ran a bare `terraform version` instead of the Terraform
  binary cxcli manages, and stopped with `[Errno 2] No such file or directory:
  'terraform'` or, misleadingly, "Bundled component CLI settings file is
  missing from the installed package". The loader no longer reports unrelated
  missing-file errors as a broken package.
- The generated `nebius-deployments.yml` workflow no longer enables
  `setup-python`'s pip cache. A customer deployments repository has no
  `requirements.txt` or `pyproject.toml`, so every job failed in that step with
  `No file ... matched to [**/requirements.txt or **/pyproject.toml]` before
  cxcli was installed. Its `Install kubectl` step now creates `~/.local/bin`
  first; on a fresh runner that directory is missing and the step failed with
  "install: invalid target". Rerun `bootstrap-ci` to regenerate the workflow.
- **Breaking:** the WireGuard gateway's IAM group is now called the operator
  group. The config key `access.admin_group_id` is renamed to
  `access.operator_group_id`, and the `wireguard-access` Terraform module input
  is renamed the same way. The old name is not accepted anywhere. Behaviour is
  unchanged: members can read the gateway's SSH login key and issue client
  configurations, while VPN users need no membership.
- `create` and `component add` accept `--wireguard-operator-group GROUP_ID`
  (or `infra:wireguard-gw@NAME=GROUP_ID`), so a WireGuard gateway can be added
  with `--no-interactive`. The ID is checked against the tenant and project
  before the config is written.
- `soperator create` accepts `--cluster-name NAME` to name the cluster and its
  target instead of the default `mk8s`; the name is applied to every reference.
- `validate` now reports a Grafana dashboard import whose JSON file is missing,
  not a regular file, changed since it was declared, or has a different UID.
  Previously `validate` passed and `render` failed.
- `flux bootstrap` and the GitHub calls of `bootstrap-ci` retry a GitHub 502,
  503 or 504 up to three times. Authentication, permission and not-found
  errors are not retried.
- `bootstrap-ci` no longer stores the operator's GitHub token as the
  `FLUX_GITHUB_TOKEN` environment secret, and removes that secret from
  environments created by earlier versions. Nothing read it.
- Let `destroy --target` remove a cluster whose shared filesystems are kept.
  The provider reports which nodes mount each filesystem
  (`status.read_write_attachments`); that list changes as nodes come and go,
  and destroy treated it as "Unrelated or identity-changing Terraform drift"
  on the retained filesystems. Attachment lists are now ignored like other
  provider bookkeeping, in the preview and in the final state check; any
  other change to a retained resource still stops the destroy.

- Let `destroy --target` remove a cluster that has a compatibility version-set
  selection. `soperator upgrade` records the selection under
  `compatibility.targets.<cluster>`; destroy removed the cluster row but kept
  the selection, so its own cleaned configuration failed validation with
  "Unknown compatibility target" and nothing could be destroyed. The
  selection is now removed together with the cluster.

- Make an interrupted coordinated Soperator deployment resumable. The campaign
  is admitted against the configuration observed on the cluster before any
  change, but that snapshot lived only in the running process. After a
  failure partway through, every rerun stopped with "Recovery has no
  authoritative source generation", leaving the cluster in Slurm maintenance.
  The snapshot is now saved with the active plan and restored on recovery.

- Deliver the Soperator 4.1.18 monitoring dashboards through the reviewed
  post-Flux path, and refuse an unreviewed dashboard chart at render. The
  official dashboard chart joins a document separator to the next manifest
  (`---apiVersion`), which Flux Helm rejects; the reviewed digest set ended at
  4.1.11, so a 4.1.18 upgrade failed with `InstallFailed` only after the
  cluster campaign had started. Render now checks the frozen template and
  stops with the chart digest when a release with this defect is not reviewed.

- Carry only authored overrides, not the installed release's defaults, into a
  Soperator upgrade. Deploy rebuilds the installed configuration from live
  values, which are the release defaults merged with the overrides; it copied
  the whole observability and kruise blocks back as authored intent. Rendering
  that against a newer release pinned the old release's chart versions, image
  tags and registries, and the release freeze stopped with "upstream
  HelmRelease ... has no unambiguous frozen artifact". The rebuilt
  configuration now subtracts the installed release's verified defaults.

- Stop the deploy planner from scheduling every node group for replacement
  during a Soperator upgrade. It compared the groups read back from the
  provider with the authored ones field by field, so provider-filled defaults
  (the `<cluster>-<key>` name, the cluster subnet, empty or zero members of
  `boot_disk` and `reservation`) looked like hardware changes. The resulting
  "retire" stage had no node groups left and was refused by strict
  validation. Only an authored change of shape or placement now replaces a
  group.

- Move the Soperator chart row to the target release's repository during
  `soperator upgrade`. Upstream moved the umbrella chart from the regional
  registry (4.1.5) to `cr.nebius.cloud` (4.1.18); the upgrade wrote only the
  new version, so its own pre-render validation rejected the row with "must
  use the official upstream OCI repository" before any cluster change. The
  deploy-time comparison against the installed release likewise now uses the
  installed release's repository.
- Let a deploy that changes the Soperator release or node groups compare
  against the installed release. That comparison renders into a staging
  directory and then applied the published-path ownership check to it, so it
  always stopped with "Generated deploy target Flux directory does not match
  its canonical target ownership path".
- Stop a reordered node-group list from blocking a Soperator release or
  node-group change. `soperator profiling install` rewrote `config.yaml` from
  a key-sorted copy, which reordered the node groups and, with them, a
  node-affinity list in the rendered values; the next upgrade then stopped
  with "Current Soperator source cannot be reproduced from observed values and
  storage". Profiling now keeps the authored key order, deploy rebuilds the
  installed configuration in that order, and the comparison treats a label
  selector's `values` as the unordered set Kubernetes defines.
- Resolve `soperator upgrade --to-gpu-stack-preset auto` when Nebius offers a
  floating preset. The provider now returns `nvidia-latest` beside `cuda13.0`;
  automatic selection called that order ambiguous and stopped the documented
  command. It now picks the newest versioned preset and never a floating
  alias; it still refuses when no offered value carries a version.

- Check the real Jail storage objects in Soperator acceptance. The storage
  snapshot always looked for `jail-pvc`, `jail-pv` and DaemonSet `jail-mount`;
  an install whose rootfs lives in active/passive slots has none of them, so
  `acceptance-test smoke --suite slurm` and `benchmark --suite slurm-nccl`
  waited out the readiness timeout and failed although every Slurm check
  passed. It now inspects the active slot's PVC and PV and the adapter mount
  DaemonSet.

- Correlate nodes of cxcli-created Soperator clusters in `soperator discover`.
  Their `nebius.com/node-group` label holds the node-group key (`system`),
  not the provider group name (`<cluster>-system`), so every node matched by
  group ID was then rejected as contradictory and the report ended `partial`
  with exit 1. The key form is now accepted when the group ID matches.

- Let a Soperator install finish its Flux readiness wait. cxcli keeps the
  Soperator namespace HelmRelease suspended on purpose; helm-controller
  acknowledges that patch but publishes no new conditions for a suspended
  release, so the wait read its `Ready` condition as stale, stayed at 50/51
  Ready, and timed out. The wait and the release-graph check now share one
  rule: a release the graph declares suspended keeps its last `Ready`
  condition once the controller has observed the suspension.
- Give fast-profile ordinary-user admission a bounded settle window. The
  check ran once, right after scheduling was restored, and failed a healthy
  install or upgrade when slurmd was still re-registering. It now re-reads
  that transient view for up to three minutes; every other rejection still
  fails immediately.
- Require an MK8s cluster name in `validate`. A project without
  `inputs.cluster.cluster_name` validated and rendered, then failed at the
  Terraform plan.
- Warn in `validate` and `render` when a Soperator project has hand-edited
  node-group scale or shape fields that the profile regenerates, and name the
  profile inputs to change instead. The edits were dropped without notice.
- Explain a deploy that changes the Soperator release or node groups while an
  earlier install or maintenance operation is unfinished. The live partitions
  are still fenced `State=DOWN`, and deploy stopped at "Observe Soperator
  cluster state" with an unrelated fast-readiness partition error. It now says
  to finish the earlier operation with its original configuration first.

- Name the MK8s cluster in non-interactive `soperator create`. The guided
  wizard asks for it, but headless creation left `cluster_name` unset; the
  project validated and rendered, then failed at the Terraform plan. Headless
  creation now defaults it to the cluster instance ID.

- Fix non-interactive `soperator create`, which failed with "Soperator
  admission requires a target and desired stage" because the new source row has
  no rendered target reference yet. Its progress lines also no longer print raw
  console markup such as `[cyan]...[/cyan]`.

- Check MK8s GPU stack compatibility during `validate`. An incompatible
  `gpu_stack_preset` for the selected platform, OS and Kubernetes version
  previously passed validation and rendering and was only reported by the
  deploy preflight.

- Accept the configuration written by `grafana install` in `validate`. Managed
  Grafana runs replicas on the bundled PostgreSQL component, bound at render
  time; the replica rule only recognized an explicit database setting, which
  managed mode forbids, and rejected the project.

- Let `destroy --target` complete for a cluster inside a Terraform-managed VPC.
  Creating or deleting the cluster makes the provider bump the network's
  `resource_version` and `updated_at`; the preview drift check and the final
  remaining-resource comparison now ignore exactly those bookkeeping fields when
  the identity is unchanged. Any authored, identity, unknown or deletion drift
  outside the reviewed inventory still stops the destroy.

- Stop `flux destroy` from leaving a namespace terminating forever. It now
  deletes releases before namespaces and releases VictoriaMetrics operator
  finalizers on resources orphaned by that uninstall, instead of deleting
  everything at once and timing out after 15 minutes.

- Keep observability ingestion reports out of the project generation snapshot,
  like other validation runtime reports. A protected lifecycle such as
  `migrate node-group` otherwise invalidated its own authority check as soon as
  its validation step wrote that report.

- Stop `migrate node-group` from writing a reservation onto CPU replacement
  node groups. The MK8s module accepts reservations only on GPU groups, so CPU
  migrations failed Terraform validation after the config had been rewritten.

- Fix `migrate node-group --execute` failing at its first Terraform stage with
  "Terraform saved plan must be inside the rendered infra directory". Migration
  plans now use the same private location under the rendered infra directory as
  deployment plans.

- Record a target's rendered and imported Grafana dashboards when deployment
  accepts its app baseline. After `grafana import`, later protected lifecycle
  renders such as `migrate node-group` failed permanently with "Ordinary app
  artifacts changed before lifecycle render" because no deploy could refresh it.

- Stop `migrate node-group` from requiring quota for an additional Managed
  Kubernetes cluster. The replacement node group joins the existing cluster, so
  an unset or exhausted cluster-count limit no longer blocks the migration.

- Fix `upgrade node-template`, including `--dry-run`, failing after printing
  its plan with "CompatibilityMatrixOsSummary is not JSON serializable". Nested
  provider compatibility rows are now serialized fully before hashing.

- Let `upgrade helm-chart` proceed for OCI charts installed through Flux. The
  live release version carries a `+<digest>` build suffix that was compared
  literally and rejected as differing from the frozen upgrade source.

- Name the project's own `generated/` bundle in `flux apply` output. The
  applied-from line and the suggested `flux bootstrap` command pointed at a
  private staging copy that is removed when the command ends.

- Prepare existing canonical backend credentials before `flux apply` and
  `upgrade helm-chart` observe their targets. Observation read Terraform outputs
  first and failed with "No valid credential sources found" unless the
  credentials were already exported. Preview mode still never creates them.

- Fix the observability collector handover for bundles with more than one Helm
  repository. It parsed the multi-document `helm-repositories.yaml` as a single
  document and failed the deployment with a YAML stream error.

- Honor `--skip-validation` and `--skip-validations` in the deployment access
  preflight for optional checks. A skipped optional observability check no
  longer still demands the managed Grafana operator profile. Required delivery
  checks on ordinary MK8s targets remain unskippable.

- Report MK8s node groups without an explicit OS or platform during `validate`.
  They previously passed validation and rendering, then failed compatibility
  admission in `validate-generated` and `deploy`.

- Suggest a Kubernetes service CIDR that fits the selected subnet pool when the
  MK8s networking preflight rejects one. The fixed `/20` example could equal
  the rejected value.

- Destroy and retire Tailscale gateways attached to a planned VPC component.
  Retirement required literal network and subnet IDs in the configuration and
  failed with `'subnet_id'`; it now uses the IDs recorded at deployment and
  explains when they cannot be resolved.

- Report an absent lock plainly in `tailscale recover --lock-owner` instead of a
  raw Object Storage `NoSuchKey` error.

- Make `tailscale status`, `doctor`, `auth check`, `policy`, `routes approve`,
  `verify` and `recover` prepare canonical project credentials before reading
  Terraform outputs or Object Storage journals. They previously failed with
  Object Storage credential errors unless another command had exported them.

- Name Tailscale, and its own `tailscale auth configure --ssh-private-key-file`
  setting, when a gateway's management SSH key cannot be selected. The shared
  check previously reported a NAT problem and suggested `--ssh-private-key`,
  which Tailscale deployment does not use.

- Report `nat-gateway unlock` truthfully when no lock exists. It previously
  printed that a matching lock was released even with nothing to release.

- Reactivate NAT routing after a detach on subnets that never had an explicit
  route table. The staged override now passes an unset value instead of an
  empty table ID, which the VPC module rejected during planning.

- Fix NAT gateway first-boot security bootstrap on images where sshd is already
  running. Stopping `ssh.service` for the IPv4-only socket removed `/run/sshd`,
  so the effective-policy check failed until the next login, cloud-init ended in
  error and deployment reported failed SSH/bootstrap readiness. The module's
  guest script now restores the directory before verifying policy.

- Wait for a newly created NAT gateway to accept SSH before its readiness
  check. The first deployment no longer fails while the VM is still booting; the
  bounded port probe sends no credentials, so it cannot consume the guest's
  failed-login limit. `nat-gateway status` keeps its immediate single check.

- Allow a first deployment that creates the VPC and its NAT gateway together.
  The NAT address-space check now accepts provider-computed block controls on a
  private pool that the plan creates without authoring them, and uses the API
  defaults. Unknown CIDRs, pool updates and replacements remain unresolved.

- Refuse `--no-interactive` NAT gateway additions in `create` and
  `component add` before writing anything. NAT routing needs the guided wizard's
  reviewed route snapshots; the previous draft row made `config.yaml` unloadable,
  which blocked later component commands, including removing that row.

- Explain the SSH jump-host lockout guard. Removing the last allowed source CIDR
  now reports that the host refused the change and asks for a replacement CIDR
  first, instead of a generic SSH exit status. Remote output is still withheld.

- Keep `discover` limited to real project configurations. Retained bundle
  generations under a project's private `.nebius-cxcli/` state no longer appear
  as extra deployment matrix entries.

- Let `terraform unlock` clear a stale lock when it is launched through a wrapper
  shell, task runner or CI step. The local active-writer check now ignores the
  command's own ancestor processes and still refuses for any other local
  Terraform or deploy process.

- Normalize terminal styling in create-help assertions while preserving their
  directory and canonical-config contract checks.

- Keep Tailscale onboarding requests and Markdown exports concise: one copyable
  administrator message and a short next step, with complete detail available
  through `--json` and the separate JSON export. Preserve exact access, approval,
  credential-mode and tag-ownership details, literal Markdown and escaped controls.

- Keep deployment recovery identity consistent between terminal and noninteractive
  runs when Soperator is not enabled. Exclude inapplicable Slurm job controls;
  preserve target/validation controls, Soperator policies, historical journals
  and strict native compatibility checks.

- Wait for pinned Tailscale management SSH with a bounded read-only startup
  probe. Distinguish SSH identity failures, cloud-init bootstrap failures and
  guest-operation errors without exposing remote output or retrying enrollment.
  Fix the companion module's SSH runtime-directory setup and forwarding
  persistence; existing VMs retain their original bootstrap and need scoped recovery.

- Accept an existing `config.yaml` in `create` to add components using its saved
  project identity and the shared component-add wizard. Preserve existing settings
  and project files, require supplied identity flags to match, and reject
  creation-only flags and invalid file targets before authentication setup.
  Resolve numeric infrastructure selectors in the displayed wizard order,
  including selectors for named instances.

- Add concise examples for every Tailscale command to `tailscale --help`, ordered
  from project creation through activation, verification and status. Align the
  command table with that workflow and label conditional approval and recovery steps.

- Use authenticated official Ubuntu mirror fallback in the disposable NAT probe
  SSH image, preserving complete integration checks and deployed gateway behavior.

- Fetch the pinned VictoriaLogs Single chart from the vendor's official OCI
  repository to avoid expired HTTPS release redirects; retain version `0.13.9`
  and identical chart content.

- Identify Nsight package downloads with a cxcli user agent so official Ubuntu
  repositories accept admission requests; preserve signed metadata, frozen
  checksums, and cache-only installation.

- Align offline contract and workflow assertions with release qualification,
  shared publisher dependencies and required PR-read permission.

- Require complete, unique current member coverage for Tailscale gateway readiness
  and retain earlier client evidence across progress reports and later failures.
- Handle Tailscale client and OS-route command failures without exposing subprocess
  output: optional verification stays pending, required verification fails deploy,
  and explicit verification returns a readable error. Add offline vendor-response
  fixtures and CLI coverage for verification, status, doctor and authentication.

- Verify exact-commit CI qualification before release publication, retaining
  final tagged package and artifact checks while excluding unrelated CI/Pages.

- Explicitly reject absent static authentication or service-account identity
  during SDK initialization, preserving fail-closed identity checks and type safety.

- Reject native component `bindings` in preconfigured static mode and reject
  FIFO credential paths without waiting for a writer.

- Add explicit preconfigured static authentication for bounded CPU VM trials:
  verify the supplied account/project, reject mixed or renewable identities,
  require an existing backend, and prohibit managed-key issuance, export,
  bootstrap-ci and WireGuard/operator authentication fallback.

- Remove the project-local release script and maintainer README/development procedures; retain the publish-release skill and shared Actions publisher as the release workflow.

- Route releases through the shared Actions coordinator with immutable semver fragments, exact merged-result CI and one reservation for laptop/runner requests. Retire local release prep/tag/push.

- Validate router tags immediately in both Tailscale wizards, retrying missing
  `tag:` prefixes, invalid names and duplicate entries. Report specific config
  errors with examples instead of calling every invalid tag a duplicate.

- Shorten and dim Tailscale wizard guidance, clarify proposed shared tags and
  recommend a work email for the handoff owner. Display the `tailscale-gw` name
  and empty administrator-managed tag-owner defaults while preserving saved values.

- Explain Tailscale SSH management sources, credential custody and request
  ownership in both setup paths. Offer scoped VPN-style all-protocol/all-port
  access for new rules while preserving detailed rules and saved destinations.
  Retry an empty destination checkbox selection instead of accepting the previous scope.
  Clarify that narrowing configuration does not revoke previously applied grants.
- Retry wizard input safely after terminal control sequences or malformed YAML;
  preserve numeric-looking values in comma-separated string lists.

- Add a README Tailscale Install walkthrough covering infrastructure setup,
  administrator onboarding, activation and client verification. Align the table
  of contents and links to the detailed Tailscale guide.

- Rename the public `nat` command group to `nat-gateway` without a compatibility
  alias. Update help and recovery instructions to identify configured
  `infra:nat-gateway` components and their separate provisioning workflow.
  Clarify that reconciliation leaves resources unchanged while updating recovery state.
- Clarify that `grafana install` provides focused shared Grafana setup, saves
  settings, renders, and runs normal whole-project deployment, including other
  pending changes. Contrast configuration-only `component add`.

- Stage NAT SSH integration-fixture trust data and private keys under the
  container runtime owner. Simulate foreign input ownership on every host so
  Linux bind-mount UID regressions reach strict host-key and identity checks.

- Set an explicit TLS 1.2 minimum for NAT, WireGuard, and Tailscale HTTPS probes
  while preserving certificate and hostname verification.

- Block direct Terraform apply while Tailscale gateways remain in state, including
  after removing or disabling their configuration. Resolve linked SecretStash
  credentials for policy commands without changing reviewed policy intent.
- Match managed MK8s project validation and infrastructure readiness to
  `inputs.cluster.parent_id`, retaining the project default when it is omitted.

- Enforce current Tailscale approval during enrollment recovery and route approval
  while preserving safe cleanup. Permit retirement after a draft tailnet changes
  only with durable proof that activation never began. Emit one JSON result from
  noninteractive onboarding configuration and correct journal-version guidance.

- Add infrastructure-first Tailscale onboarding with an exact administrator request, guided approval fingerprint, metadata-only SecretStash custody and SDK-only credential import/read. Bind unfinished enrollment to its original OAuth version, distinguish infrastructure from gateway readiness, and add explicit renewable Kubernetes workload identity without requiring ESO.

- Make Tailscale enrollment resumable through versioned operations, protected
  original keys and authenticated guest receipts. Add exact member/operation
  recovery, fenced unused-key replacement and ambiguous-issuance diagnostics.
  Retire partially provisioned gateways without capacity checks or enrollment,
  with independent key, device and cloud-removal confirmation. Reject older
  journal formats. Live lifecycle/HA qualification remains separate.

- Recheck Tailscale peer health on every VM-replacement retry and permit normal
  management CIDR rule removal without treating it as gateway retirement. Correct
  administrator-key check wording, diagnose incompatible source-build Go versions,
  and align lifecycle test fixtures.

- Add opt-in `tailscale-gw` with two persistent Nebius routers by default and
  customer-owned tailnet configuration. Integrate protected enrollment, exact
  ownership, readiness, staged maintenance and retirement into the ordinary
  lifecycle. Add `tailscale` auth, reviewed policy, route approval, status, doctor,
  client verification, bounded failover and stopped-writer recovery commands.
  Keep Tailscale credentials outside Terraform and preserve strict SSH trust.
  Local qualification is separate from live deployment and failover qualification.

- Fix WireGuard deployment reconciliation for fresh gateways without bootstrap
  clients. Align network-mode CLI help and contract coverage, and resolve type
  checks in the client verification paths.

- Keep WireGuard server and client MTUs within the detected uplink limit and
  persist scoped TCP MSS clamps. Reconcile guest networking without replacing
  the VM, boot disk, address, keys or peers; freeze the original bootstrap payload
  in the owned backend. Add explicit client MTU refresh and private Kubernetes
  verification, including automatic connected-client checks after deployment.

- Fix first WireGuard deployment falsely reporting a concurrent secret change
  when the SDK returns an unset primary version. Resume the recorded version
  without regenerating credentials; preserve idempotency and real conflict checks.

- Ask for each new infrastructure resource name only once during interactive
  `component add`. Reuse the initial answer in the field wizard, including
  WireGuard gateways and nested scalar names, while preserving name editing in
  `create` and fields not already confirmed.

- Replace WireGuard's free-text-only `local_subnets` prompt with live SDK subnet
  choices scoped to the selected project/VPC. Show names, IDs, destination CIDRs
  and shared-pool labels; preserve saved/manual routes and navigation, with no
  automatic new destinations. Initialize both WireGuard SDK authentication paths
  with cxcli's versioned user-agent to prevent the SDK `FutureWarning`.

- Align the full WireGuard wizard with its module and access design: an explicit
  tunnel-only action clears saved destinations; skipping a fresh gateway also
  removes its newly generated access component. Bound generated dependency IDs
  for long gateway names. Reject reserved SSH usernames, fractional/boolean UDP
  ports and invalid default keepalive values before Terraform execution.
  Strict validation now accepts the metadata-only access containers while
  rejecting payload/version fields there; ordinary secrets still require payloads.

- Expose the existing per-target ESO sync choice at the beginning of ordinary
  MysteryBox configuration. Default to No when inactive, support explicit ESO
  activation and namespace selection, preserve unselected targets, and include
  newly enabled ESO in the Apps wizard and component-add summary. Back/quit
  preserves completed work without committing unfinished target setup.

- Show MysteryBox Kubernetes Secret naming and ESO version-policy prompts only
  when an eligible target has synchronization enabled. Preserve selected-ESO
  defaults, explicit sync opt-out, existing metadata and WireGuard isolation;
  standalone secret entry no longer writes sync metadata or claims synchronization.

- Leave ESO selection to the user. Preserve automatic application-secret sync
  for selected ESO targets, honor explicit sync opt-out, and exclude WireGuard
  access containers from generic payload and Kubernetes sync workflows.

- New WireGuard deployments expose a dedicated metadata-only `mysterybox`
  component and exact `access.secretstash_ref` in config. A separate Terraform
  access root owns the containers and narrow IAM; the SDK owns payload versions.
  Include both roots in capture, recovery, validation and output lookup. Retain
  the access root and disabled owner after verified VM destruction; reject old
  SDK-owned generations instead of adopting them. Preserve live IAM group selection.
  Remove personal-key and private-host-key Terraform paths. Gate guest SSH on
  pinned identity, publish verified connection references, support login-key
  rotation/recovery, and retire access before destroy. Client issuance reads
  SecretStash directly without Terraform, Kubernetes or deployer-local keys.
  Align client connection examples and Terraform workflow restrictions with this
  lifecycle. Identify guest HTTP requests with the cxcli user-agent to avoid
  API edge rejection of Python's default urllib client before authorization.

- Preserve infrastructure registries when a component is named `components` or
  `external-clusters`, and handle null observability blocks consistently in
  scoped routing reads and writes.
- Require configuration v2 and remove the top-level `deploy` section. Move cluster
  and VM policy to infrastructure owners, external clusters to
  `infra.external_clusters`, and Soperator lifecycle policy to its application.
  Align create, component changes, validation, rendering, deployment, upgrades,
  status and recovery. No legacy parser or compatibility shim is provided.
- Generate manifest v3 with deployment metadata under `execution`. Reject old
  embedded source and manifest contracts before recovery publication. Finish old
  attempts with their matching CLI, then use full render/deploy to establish the
  new baseline; historical records are preserved.
- Fix NAT route activation rejecting route-only Terraform plans when Nebius
  recomputes subnet metadata and inherited pool defaults. Keep identity, CIDRs,
  configured pool selection, unrelated changes and replacements protected.

### Fixed

- Soperator 5.0.0: `soperator create`, `render` and `deploy` accept the 5.0
  release. The fast Dev/Test profile uses the reviewed check inventory of the
  release generation (4.x or 5.x); NodeSets are bound to their cluster and use
  the native Docker setting; the scripts ConfigMap, checks and waiter are
  addressed by their cluster-prefixed names; the removed security profiles
  operator, its AppArmor profile, the reservation-check CronJob and
  `slurmConfig.topologyPlugin` are no longer rendered; node groups carry the
  `slurm.nebius.ai/nodeset` role label that 5.0 schedules by.
- Soperator 5.0.0 observability: the NCCL profile collector, which needs the
  jail on a host path, is not installed, and the DCGM exporter memory limit
  defaults to 512Mi because the chart's 128Mi is OOM-killed on 8-GPU nodes.
- Soperator 5.0.0 acceptance: check jobs are submitted once into the
  maintenance reservation, because the 5.0 submitter skips reserved nodes; the
  combined GPU-check report is understood; the served `imagePullPolicy` default
  of check containers no longer reads as drift; the 4.x jail-log collector
  repair is not attempted.
- Soperator 5.0.0 Enroot: a DaemonSet loads the same narrow AppArmor profile
  that the removed security profiles operator loaded on 4.x. Without it
  unprivileged users cannot start Enroot containers on Ubuntu 24.04 nodes.
- A refused install resume says why and what to do next.
- Soperator 5.0.0 final verification and status: readiness is compared with the
  cluster-prefixed check names instead of waiting until timeout, the wait
  prints what is pending, a completed check run is recognised by its run id
  when the operator leaves the run name empty, and `soperator status`
  attributes NodeSets by `spec.clusterName`.
- `create` warns when a GPU cluster is saved without an InfiniBand fabric
  because no fabric reports available capacity; previously only deploy said so.
- `deploy` on a cluster without Soperator now refuses to continue when an
  installed app was removed from the config. Chart releases in that bundle did
  not carry the owner mark, so deploy reported success and left the app running.
- `soperator onboard` now saves the worker spool volume, the munge resources and
  the chart name of the ephemeral-storage request. Soperator 5 requires the first
  two, so upgrading an onboarded 4.x cluster to 5.0.0 was refused with "Frozen
  Soperator nodesets chart rejected the configuration". That message now ends
  with Helm's own reason.
- First upgrade of an onboarded Soperator cluster (found live, 4.1.18 to 5.0.0):
  - the installed release is admitted with the cluster's observed storage
    bindings, and the render round trip is skipped while the cluster still runs
    its registered release, which cxcli never rendered;
  - the frozen catalog keeps the MK8s cluster settings for a config that has only
    an onboarded cluster, and that release is left out of compatibility admission;
  - the mid-campaign authority check uses the same external-cluster rule as
    admission instead of requiring `kind` and `ownership` on the config row;
  - onboarding registers the umbrella release that owns the live release graph,
    so the upgrade takes it over instead of rendering a second one;
  - protected storage roles match node-group mount tags prefixed with the
    cluster name (`mk8s-jail`), not only the bare role;
  - onboarding adopts the storage layout of a cluster that already runs on
    cxcli's rootfs slots instead of planning a legacy jail adoption for it,
    including the node selection of its jail volumes, which Kubernetes does not
    allow to change (the storage barrier failed with "error when applying
    patch");
  - the campaign reads the Slurm cluster name from the registered values when
    its starting bundle has no Soperator values.
- Resuming a failed deployment restores the saved working bundle exactly. It
  used to keep rendered Flux files of the new bundle that the saved one did not
  have, and the campaign then refused to resume.
- Soperator upgrade from 4.x to 5.x:
  - The jail root filesystem is replaced. Soperator 5 cannot converge a 4.x
    jail (CUDA 12 to 13) and its config controller waits for a marker only the
    5.x populate job writes, so the upgrade stalled at final readiness. The
    upgrade now populates the spare rootfs slot with the target jail image
    before the release is applied and activates it with the release. Folders
    on persistent mounts are kept; anything else installed in the jail root
    filesystem is not carried over. A cluster that still runs on its original
    jail volume is refused with that reason.
  - Rerunning `soperator upgrade` after a stopped upgrade resumes that upgrade
    from its saved rendered bundle and its original execution options. It used
    to render a new bundle, which left the stopped upgrade (and the cluster's
    maintenance state) without a way back.
  - The final reconcile of an onboarded cluster no longer stops with "Frozen
    native compatibility inputs changed". The published generation carries the
    new jail slot, so the admitted compatibility proof is compared by release
    artifacts instead of by value fingerprints.
  - Node selector values of the health checks are compared as sets, so a
    different order of the same node-group IDs is not a changed proposal.
  - The node inventory validation finds an onboarded GPU node group by the
    label its nodes report (name or ID) and names the failed check.
  - Restoring partitions accepts Slurm's `Exclusive` field in place of the
    `ExclusiveUser`/`ExclusiveTopo` pair that 4.x recorded.
  - Passive health-check evidence is read from the node-local output directory
    that Soperator 5 uses; the upgrade waited two hours for a log that was
    written elsewhere.
  - A health-check script that the 5.x chart renders as a template is expected
    in its rendered form, and the worker probe accepts the 5.x check runner. A
    mismatch used to wait for two hours without saying why.
  - Waits in final readiness name the worker and reason they are pending on;
    the release-graph proof after check acceptance prints its progress.
  - A check that Soperator 5 reports as `Skipped` counts as done; an accepted
    check run that the controller reports as failed stops the upgrade at once.
  - `soperator profiling install` works after an upgrade switched the jail root
    filesystem slot. It builds on the accepted jail state instead of refusing
    with "Profiling requires the locally published accepted jail generation".
  - A managed 4.x to 5.x upgrade no longer stops with "ActiveChecks jail claim
    conflicts with active storage": a health-check jail volume bound to the
    old active rootfs claim moves with the slot switch.
  - Registry reads retry five times with backoff instead of three; two
    registry outages of over ninety seconds stopped live runs in one day.
  - The live inventory read before the protected storage check is retried
    twice, ten seconds apart, and a failure names what could not be read. One
    transient read error used to stop a managed upgrade in final readiness.
  - The OpenKruise release ignores drift in the CA bundle of its CRD
    conversion webhooks while both chart versions are present, so the old
    release does not fight the controller during the upgrade window.
  - An upgrade no longer publishes a new chart source while an unsuspended
    live release still consumes it. Flux upgraded such a release at once, with
    its old values and before maintenance; OpenKruise moved to the new version
    this way. The staged install publishes the source after it suspends the
    release.
  - A managed 4.x to 5.x upgrade no longer fails after the campaign completes
    with "Removed owned resource remains live" for the monitoring dashboards.
    Soperator 5 ships them in a chart whose release adopts the ConfigMaps
    `cxcli` applied for 4.x; a resource a Helm release took over is not
    reported as left behind.
  - `terraform init` is retried up to three times when the provider registry
    or the network is unavailable. One 502 from the registry stopped a live
    upgrade before it had changed anything.
  - Suspending a check writer no longer fails with "the object has been
    modified" when a controller updates the object between the read and the
    patch. The patch is read again and guarded again, up to five times.
  - Rendered Flux files have sorted keys, so a render from `config.yaml` and a
    render from the stored copy of the same configuration are byte-identical
    and share one generation identity.
  - A reviewed passive health-check bundle whose runner has no
    reservation-scoped skip (Soperator 5) is never paused for maintenance.
    The pause wrote a check field that runner rejects, which stops every
    passive check.
  - The operation lock error says when the lock of a stopped operation expires.
  - `soperator status` labels each recorded acceptance with its profile instead
    of printing two lines that could not be told apart.
  - The umbrella chart source is published and observed at the target digest
    before the umbrella release. Applied together, Flux could reconcile the
    new values against the previous release's chart.
  - The security profiles operator release, which 5.0 no longer ships, is an
    accepted removal; its chart object is deleted once unused and the adapter's
    AppArmor profile is deleted while the operator can still finalize it.
  - Nodes that already run are labelled `slurm.nebius.ai/nodeset` in place.
    Node-group templates of existing groups are not changed, because that
    makes Managed Kubernetes replace every node.
  - Values read back from the installed cluster no longer carry what the
    installed release generation generated: fast-profile check switches, the
    4.x login-command binding and the translated NodeSet shape.
  - The OpenKruise drift patch keeps the ignore list 5.0 ships and only
    enforces correction.
  - GPU-check results on Soperator 5 are read from the node that ran the job.
- `soperator upgrade` initialises the Terraform backend when the rendered
  bundle has none, for example after another command republished the bundle.
- An identical Soperator release request is admitted once per command instead
  of pulling and rendering every chart for each render of the same target.
- `soperator profiling install --no-interactive` without a login Secret says
  how to let the command create it.
- Reads from an OCI registry are retried when the connection times out, so one
  TLS handshake timeout no longer fails `render`.
- Committing a project bundle removes the staged generation copies it no
  longer needs instead of keeping one per render.
- A Terraform module variable with `nullable = true` and no default is
  reported as required.
- `deploy` no longer carries an application-removal guard that never ran; the
  live release inventory check remains the guard.
- WireGuard guest networking: a new reconcile request supersedes an unfinished
  earlier one instead of being refused.
- Whole-codebase review fixes:
  - Slurm: a controller that cannot be reached is no longer read as "the job
    is gone", so a held job is not recorded as released.
  - NCCL benchmark: a failed probe for the Kubeflow Training Operator stops
    the run. Before, cleanup could remove an operator the run did not install.
  - Deploy: an unchanged node group keeps its authored settings in the
    observed configuration, and resources with null labels no longer crash
    the WireGuard guards.
  - Observability: a signal with no collector no longer fails deploy with a
    `KeyError`.
  - Soperator: a failed Pod read during the jail copy is retried instead of
    reported as a replaced Pod, a deleted copy Job fails at once, and a
    failed lock acquisition gives the lock back.
  - WireGuard: every gateway lock is released on exit, a missing `wg` binary
    is a handled error, and `--output-dir` keeps an existing `.gitignore`.
  - Security: a token in a Git remote URL is no longer printed, Grafana
    validation requests bypass environment proxies, nested values under a
    sensitive key are redacted in the skip-defaults preview, and module
    sources are escaped in generated Terraform.
  - Smaller fixes: multi-node check detection, cached credentials on an
    unwritable disk, empty Tailscale validation replies, `flux bootstrap`
    timeouts, and dashboards that use the built-in "-- Dashboard --" source.
  - `component remove` (interactive): ticking one app removes that app only.
    Before, every app on the same cluster was removed.
  - `migrate node-group`: Soperator placement reconciliation no longer waits
    30 minutes and fails; a named node group never widens to every Slurm
    node; the printed commands repeat the reviewed GPU cluster and
    reservation options.
  - `destroy`: a delete request the provider never accepted is sent again
    with the same key instead of blocking the destroy; a failed Flux API read
    stops the destroy instead of skipping Flux cleanup; a preview no longer
    leaves a receipt that blocks app changes; the summary lists only what
    existed.
  - Soperator upgrade: rollback scales the source controllers back up; an
    interrupted Slurm gate can be resumed and its nodes restored; drain
    refuses to run when node state cannot be read.
  - NCCL benchmark: a failed run is no longer reported as "skipped" because
    of its own worker pods, and a stale report from an earlier run is removed.
  - Render: Flux bootstrap files are kept by transactional renders, an
    interrupted `generated/` swap is recovered on the next render, a module
    version that is not a valid Git ref is rejected, and plain `http://`
    chart repositories are refused.
  - Credentials: Grafana admin credentials stay on the local tunnel; failure
    details redact more token shapes; a refused WireGuard secret request no
    longer leaves the gateway locked; `tailscale auth configure` keeps the
    enrollment mode unless `--mode` is given.
  - `~/.kube/config` is replaced atomically, and automatic Terraform unlock
    refuses when the local process scan fails or a `terraform destroy` runs.
  - `upgrade node-template` finishes for a node group scaled to zero. Before,
    it waited an hour and then failed verification.
  - Credentials: a credential request the provider refused no longer blocks
    later credential issue for the project, a refused Tailscale secret import
    can be run again, and a runtime auth key replaced by rotation is revoked
    on a later run if the rotation was interrupted.
  - Grafana: deploy can repair an unhealthy Grafana that has declared
    dashboards, and the public URL cxcli writes into the release no longer
    counts as a foreign change.
  - Observability: the scrape freshness check reads when each series was last
    scraped instead of the query time.
  - Wizard: a blank answer leaves an optional choice unset, quitting part-way
    through a node group removes the unfinished entry, and a rejected subnet
    entry no longer extends the planned network.
  - GPU clusters: application admission runs the GPU and network ownership
    check, and a GPU app row of one cluster is no longer taken by another.
  - `nat-gateway refresh-routes` refreshes policies that use the network's
    default route table.
  - `component remove` refuses to remove an app that the observability
    routing would add back, and says which routing setting to change. Before,
    it reported the app as removed although the saved config still had it.
  - `grafana validate --target` checks only dashboards whose datasource the
    target has. Before, a default install with local stores failed on the
    bundled Nebius dashboards. A target with no dashboards is not an error.
  - Soperator: the storage mount watchdog now exits when the mount or its
    receipt is lost; a replay supersession survives a changed Job
    resourceVersion; takeover waits for every fenced writer; a restricted
    secret store allows the notifier namespace; a job name containing
    `word=` no longer breaks job inspection; each acceptance suite reports
    its own duration.
- `destroy --target CLUSTER_ID` now works in a project that also has a WireGuard
  gateway. The preview plan failed because the retained gateway's journaled
  bootstrap binding was not supplied to Terraform, and provider-reported
  assignment status on the retained gateway address, pool and boot disk was
  treated as unrelated drift. Other state changes on retained resources still
  stop the destroy.

- `flux bootstrap` no longer fails with Terraform's `Backend initialization
  required` when run after a completed `deploy`. It now initializes the rendered
  Terraform directory before reading the cluster ID output, as `flux apply` does.

- `destroy` no longer refuses every project that has an enabled WireGuard gateway
  with `WireGuard infrastructure must use render/deploy with protected host
  identities`. Explicit destroy now reaches WireGuard retirement, which retires
  the connection record, verifies the VM is gone and marks the gateway retained.
  Direct Terraform apply on a WireGuard project is still refused.

- `auth --recreate` (and automatic runtime-auth rotation) now revokes the
  replaced service-account authorized key after the new key is cached. The old
  key previously stayed active, so rotating an exposed key did not invalidate it.
  A failed revocation is reported with the key ID to delete manually.

- A coordinated Soperator upgrade no longer stops with `config.yaml or generated project state
  differs from the last durable operation generation` after every stage has reconciled: the
  completion receipt the upgrade writes just before sealing is lifecycle evidence, so it no longer
  counts as project drift, and it is kept with the recovery checkpoint.
- Rerunning an unfinished deployment with different execution options (for example `deploy`
  with its `1h` job wait timeout after `soperator upgrade`, which defaults to `0s`) now stops and
  names the original options instead of starting a second attempt beside the one that still owns
  the maintenance reservation.
- Rerunning a fast Dev/Test Soperator install that was interrupted after Slurm came up (for
  example by a network failure in the closing Terraform plan) no longer fails with
  `Fast readiness worker worker-0 is not schedulable`: the rerun's own maintenance reservation is
  now released before workers are proven schedulable.
- A coordinated Soperator upgrade no longer stops before its final readiness segment with
  `campaign checks target release identity changed`: the final deployment reconcile re-admits the
  same release under the accepted generation's own request, so the campaign now compares the
  release artifacts it froze instead of the admission identity.
- A Soperator upgrade across releases that move a third-party chart to another registry (for
  example `security-profiles-operator` between 4.1.5 and 4.1.18) no longer fails final
  verification with `Removed owned resource remains live: ... HelmRepository/...`: after the new
  release sources are ready, graph-owned chart repositories that no chart references any more are
  deleted.
- A coordinated Soperator upgrade with fresh checks no longer stops while releasing maintenance
  with `Native graph retirement requires active campaign maintenance`: restoring the upstream check
  schedules may read the retirement checkpoint; only writing a retirement still needs active
  maintenance.
- `soperator onboard` completes against a live cluster again. It no longer fails with
  `'dict' object has no attribute 'client_info'` (adoption no longer bootstraps the Terraform
  backend from its scaffold), validates the adopted worker topology with the release defaults render
  adds (including GPU counts stored under the installed `nvidia.com/gpu` resource name), adopts a
  recorded Fast Dev/Test profile so one-GPU workers stay valid, and renders the cluster handoff
  without requiring release compatibility evidence, a desired Kubernetes version, or a rendered
  release values file.
- Reinstalling the same configuration after `destroy` no longer fails final acceptance with
  `Accepted protected PV/PVC identity changed before acceptance`, and a later upgrade no longer
  resumes a checkpoint of the destroyed cluster: `destroy` now retires the local attempt journals
  of the cluster it removed, not only the latest completion report.
- Soperator recovery over an already-installed target release no longer waits forever on
  `required Soperator ActiveChecks are not Available`: Helm leaves an unchanged release alone, so
  cxcli now converges the checks it quiesced back to the schedule flags the owning HelmRelease
  declares before the pre-restore readiness wait.
- Document the minimum Tailscale administrator handoff and the lifecycle steps
  automated through scoped OAuth, keeping company-specific setup outside cxcli.
- Bind administrator Tailscale key IDs before delivery, preserve started enrollment
  after rejected key replacement, and block destroy when any owned gateway is
  omitted from configuration. Validate recovery bindings before retrying issuance.

- Use the shared source-inspection helper for the Soperator onboarding ordering
  test, preventing stale imported line numbers from truncating the inspected
  function while preserving every lock, materialization and persistence check.
- Refresh the WireGuard CLI contract after the SecretStash command/help changes,
  restoring source and installed-wheel verification in `make all`. Align the
  documentation inventory and explicit SSH trust guidance with that lifecycle.
- Update CLI, inventory, schema and SSH error-redaction fixtures for WireGuard's
  required administrator group and lifecycle-owned keys. Keep personal-key
  rejection covered and verify that redaction tests reach the SSH runner.
- Align WireGuard SSH-option help, command modes, and day-2 design guidance with
  direct SecretStash access. Update strict-validation and client fixtures to
  enforce the new group-based access contract without deploy/Terraform fallback.
- Preserve complete SecretStash metadata during primary-version publication and
  accept an omitted resource version without mistaking it for a primary conflict.
- Resume owned secret versions by their recorded operation result, with exact
  parent and active-state checks, instead of depending on unretained labels.
- Compress WireGuard's embedded cloud-init files to fit the Compute user-data
  limit; qualify final size and lossless decoding through native Terraform in CI.
- Keep quota observation read-only even inside an active WireGuard deployment;
  prepare SecretStash and IAM explicitly before the final deployment plan.
- Report direct broad operator-group grants without changing them, and preserve
  exact grant context when provisioning is denied. IAM group selection remains
  live and identity-based, with no fixed group name.
- Reject existing client output before remote peer allocation, protect concurrent
  output writers, and identify the requested client after ambiguous failures.
- Assess retained filesystem quota independently of gateway bootstrap, preserving
  verified storage credit while a new WireGuard gateway has no SecretStash
  references. New gateway resources still require their full quota.
- Preserve WireGuard's journal owner when preparation is retried in the same
  deployment, so pre-effect failures cannot collide with or leak their own lock.
- Use the SDK's membership-specific listing method and response collection when
  provisioning or resuming the gateway service account's group membership.
- Omit unsupported names and labels from IAM membership and permit requests;
  prove ownership through journaled operation/resource IDs and exact specifications.
- Recover a lost membership or permit acknowledgement by resending its frozen public request
  with the original idempotency key under explicit stopped-writer ownership.
  Record definite request rejection before retry; preserve secret-write recovery
  restrictions and report only safe RPC status codes.
- Preserve the first sanitized provisioning error across same-deployment retries,
  so quota preflight cannot replace a permission denial with an ambiguity message.
- Preserve NAT's protected SSH host-identity generation, authenticated Compute
  recovery and atomic trust enrollment. WireGuard uses the separate SecretStash
  lifecycle described above.
- Reject missing or unusable gateway host entries before SSH and client-output
  mutation. Disable inherited trust bypasses and suppress secret-bearing remote
  errors; retain trust files with spaces or literal percent characters.

- Prepare NAT runtime inputs through its read-only preview owner during retained
  quota checks. Credit proven retained WireGuard and NAT address allocations so
  validation and rendering do not count existing public IPs twice. Keep full
  quota requirements for new, replaced or unproven resources, and reject preview
  before interrupted NAT recovery can mutate routes.

- Record executed Nebius API readiness checks for private infrastructure-only
  MK8s targets and require their saved report to pass before deployment succeeds.
  This fixes a successful deployment ending with a failed validation summary.

- Retain prepared NAT host-key inputs across repeated preflights and coordinated
  source/stage planners. Check matching NAT configuration and module identities
  before reusing those inputs, without copying unrelated credentials or recording
  private keys in recovery state. Recover retained identities before interrupted
  route restoration, without generating keys for absent or removed VMs.
- Prepare pinned Ed25519 host identities for fresh NAT gateways before provisioning
  and recover them through authenticated Compute metadata for strict SSH readiness,
  without serial-log enrollment. Keep private keys in protected runtime storage
  and sensitive provisioning state. Preserve existing pins across render and
  retain existing VMs; guest-generated identities continue to require independently
  supplied trust.
- Run NAT egress verification entirely through automated private test VMs and
  strict SSH through the gateway, including no-change deployments. Remove serial
  logging access checks and result collection. Configure temporary host pins and
  client access automatically, bound connection lifetimes and output, sanitize
  provisioning errors, and retain exact cleanup and route restoration.
  Run the isolated real-SSH probe integration fixture in a dedicated CI step
  that requires Docker rather than allowing a skipped test to pass.

- Include retained shared filesystems in source validation and shared quota
  assessment, using the fresh-plan check already used by deployment. An unchanged
  filesystem no longer requires its capacity twice; growth, replacements and
  unresolved evidence retain conservative quota checks.

### Observability workflow

- Default ordinary MK8s to the named Nebius-managed observability choice, with
  in-cluster and disabled alternatives. Align focused `grafana install` defaults,
  collector ownership and target-scoped configuration with the main workflow.
- Separate generic Database-group PostgreSQL from Grafana's database dependency;
  reject implicit old bindings with explicit identity-preserving migration guidance.
- Add a stable OTLP/gRPC trace address, application Pod metric discovery, retained
  inactive collectors and resumable staged handover without competing producers.
- Require temporary workload evidence through each backend and Grafana query path;
  report failures instead of readiness-only success. Managed preflight uses an
  explicit human Nebius CLI profile and performs no portal mutations.
- Preserve per-signal collection opt-outs and saved routes for re-enabling them.
  Explicit managed-mode selection resets custom writes and reserved query sources
  to Nebius defaults. Show Soperator's actual trace gateway, clear stale reports
  before deployment preparation, and include probe cleanup errors in reports.

### NAT gateway refactor

- Remove the normal NAT activation/preparation question. Wizard completion saves
  routing enabled and shows an informational route summary; deployment provisions
  the gateway, verifies readiness, activates routes, then runs enabled tests.
  Explain external attachment delegation before subnet selection. Test opt-out
  still activates routes; explicit YAML routing disable retains operational
  preparation/restoration. No compatibility path or new deployment command.

- Shorten NAT subnet rows by removing ownership annotations while preserving
  exact bindings. Remove `admin_cidrs` and adopt any-source IPv4, non-root
  key-only SSH with fail2ban (3 failures in 10 minutes, 1-hour ban). Select the
  exact client key and verify effective SSH, listener and ban-service readiness
  before cutover. Add isolated Ubuntu service/socket regressions to CI and
  document the detached matching-version upgrade for existing gateways.

- Preserve gateway choices and original workload routes when exact VPC identity
  resolves a saved ID to its managed binding. Reject incomplete VPC inventory,
  and keep the gateway excluded from workload choices across identity refreshes.
- Show eligible existing and planned gateway subnets immediately after VPC
  selection, alongside dedicated creation and refresh. Remove the separate
  create/reuse prompt, preserve creation defaults and valid saved selections,
  and backtrack through displayed steps without changing the configuration format.
- Fix empty workload selections looping through refresh, planned private-only gateway eligibility and route-snapshot loss during backtracking. Prevent component removal from bypassing pending probe cleanup. Bound probe transport with supervised processes so slow responses reach cleanup.
- Refactor the NAT wizard with live/planned network and subnet selectors, local backtracking, create/reuse placement and a 40 GiB new disk default. Give every workload subnet its own preserved-route table. Add default-selected private probes, per-activation restoration and durable cleanup/reconciliation; unavailable trusted SSH or gateway forwarding blocks testing before cutover.

- Use fresh Terraform plan evidence for standalone filesystem quota admission
  during generated deployment preflight. Credit retained storage so unchanged
  reruns do not require its quota twice; preserve growth, new-resource and
  replacement quota checks, and grant no credit for unresolved plan evidence.

- Verify managed CPU-only MK8s deployments without enabled in-cluster features
  through the Nebius SDK, including private-only clusters without local Kubernetes
  access. Check complete provider readiness again at final acceptance, label
  infrastructure evidence explicitly, and retain Kubernetes ownership checks for
  application, GPU, external and locally app-bound targets.

- Preserve the containing Terraform package for local WireGuard, SSH jump-host,
  NFS and NAT gateway modules so their sibling VM dependency initializes without
  a module-package escape error during render provider-lock generation.

- Preserve saved disabled collector rows when backtracking telemetry setup.
  Reconcile WireGuard IP reuse/create choices, validate keepalive as an integer
  from 0 to 65535, and allow resetting an allocation-name override to automatic.

- Default new ordinary MK8s creation/component-add targets to Nebius telemetry
  collection with local Grafana and storage disabled. Separate collection from
  local installation, show regional destinations and trace ingestion guidance,
  and preserve existing targets and dedicated Grafana/Soperator defaults.
- Replace bucket-label YAML entry with guided name/value editing. Show effective
  WireGuard public-IP, keepalive and NAT defaults, explain reuse/return routes,
  and keep automatic public-IP names derived from the gateway name.

- Configure SFS before ordinary MK8s node groups and display shared storage by
  name in each group's attachment checklist. Preselect all eligible filesystems,
  support explicit opt-out and text `none`, and confirm names instead of internal
  keys. Preserve the saved configuration schema and Soperator storage flow.

- Always show Infra then Apps multi-selection in `component add --config` when
  selectors are omitted, with the full field wizard for additions. Preserve
  confirmed choices on backtracking and resolve text IDs, numeric indexes,
  `all` and `none` against selectable components. Retain existing settings,
  target/dependency checks and configuration-only saves.

- Reconcile configured VPC choices with exact Terraform state and live resource
  identities. Show existing managed subnets once, preserve their bindings, and
  block automatic selection when ownership or discovery is unresolved.
  Reject malformed module inventories and prevent filtered discovery results
  from implying resource absence; keep resolution in the VPC module.
- Add per-node-group None, Label, Taint, and Both choices to the generic MK8s
  creation wizard. Persist native labels and taints, validate authored values,
  and show Pod placement examples without modifying workloads.

- Complete infrastructure-only deployments without requiring a cluster target
  during ordinary-app baseline publication. Preserve generation checks and
  explicit target-selection errors. Distinguish absent API watcher coverage
  from failed API access in Terraform progress.

- Strengthen NAT gateway address-space validation with pool-scoped occupancy,
  contiguous CIDR fits and combined fresh-plan demand. Block new reservations
  on insufficient or unresolved capacity while allowing well-formed draft
  saves. Preserve retained-subnet and route-restoration recovery, and verify
  realized gateway range and allocation ownership before activating routes.
  Require positive dedicated-pool evidence, preserve repeated prefix demand,
  and check derived-pool expansion against every affected upstream pool.

- Migrate all Project and Tenant discovery calls directly to IAM v2 before
  their v1 retirement on December 16, 2026. Preserve project-scoped access,
  optional name lookup and paginated choices; reject missing project identities
  and sanitize scope-validation failures. Keep the SDK dependency unchanged
  and retain the supported versions of other services, including AccessKey v2.

- Update the supported uv toolchain to `>=0.13.5,<0.14` and align cxcli CI,
  release, Nsight, and setup guidance so `make all` accepts uv 0.13.5 while
  retaining locked dependencies and hash-constrained wheel builds.
- Refresh Terraform status-test fixtures for NAT state preflight while keeping
  lifecycle guards active, and isolate token-test fixtures from ambient
  credentials and CLI profiles.

- Add the opt-in `nat-gateway` Terraform component and guided CPU-only SDK
  discovery, preferred `cpu-d3` / `4vcpu-16gb`, live quota admission, dedicated
  subnet and preserved routing policies. Deployment stages guest verification
  before cutover and records shared conditional recovery/restoration state.
  Add NAT inspection, route refresh and explicit recovery commands, plus strict
  SSH trust options on deploy. Direct Terraform mutations reject managed NAT.
  Validate provisioning even when routing is disabled, recover interrupted
  attachments from Terraform state, retain exact rendered module identities,
  and finalize retirement after a no-op retry. Preserve indexed configuration
  errors for malformed component rows.
- Update the locked certificate bundle to `certifi 2026.10.19` and development
  tooling to `setuptools 84.1.0`, including their upstream security fixes.

- Align the documentation contract inventory test with the verified profiling
  report destination requirement and feature.

- Normalize shared protected resources on both sides of profiling candidate
  comparison, avoiding false unrelated-application failures after a full render
  while retaining rejection of real application changes.

- Fix deployment preview and application resolution to consume frozen Grafana
  dashboard assets instead of reopening authored paths absent from private
  execution directories. Preserve UID and content/folder hash checks and reject
  missing or altered frozen inputs.

- Publish and reconcile a verified nonsecret Nsight report destination contract
  for automatic course delivery. Bind it to accepted storage and installation
  identity, gate new admissions during changes, preserve report data and
  credentials on reruns, and reject unsafe existing root permissions explicitly.

- Validate setup-uv by repository and full immutable SHA rather than a duplicated
  release hash, retaining exact tool/cache inputs, conditions and setup ordering.
  Dependabot action updates no longer require matching test-only hash edits.

## [nebius-cxcli-v0.1.9] - 2026-10-08

- Keep documentation checks valid after release preparation by checking the
  changelog and its linked detailed release notes together.

- Expand Soperator configuration, installation, upgrades, checks, recovery,
  storage protection, and profiling workflows, with frozen release identities
  and resumable, validated execution.
- Improve Grafana provisioning, dashboard imports, authentication, access
  instructions, and PostgreSQL persistence qualification.
- Harden Terraform, Flux, Helm, MK8s, SSH, secret synchronization, and deployment
  reconciliation, including resource selection and readiness checks.
- Improve CLI progress, diagnostics, command contracts, and operator guides;
  make editable `uv tool` installation the primary README setup path.
- Reduce Grafana import and Kubernetes credential-cache startup overhead while
  preserving authentication, ownership checks, and recovery behavior.
- Strengthen offline tests, Python compatibility, architecture and quality
  checks, installed-wheel verification, and release artifact validation.

The release includes the Python wheel and its pinned component-sources catalog.
See the [complete 0.1.9 change history](https://github.com/nebius/nebius-ps-services/blob/nebius-cxcli-v0.1.9/services/nebius-cxcli/docs/releases/0.1.9.md)
for detailed features, fixes, and operational constraints.

## [nebius-cxcli-v0.1.8] - 2026-03-23

- Fixed the `nebius-cxcli` CI and release workflows to run `nebius_cxcli.release_catalog` checks with the repo `.venv/bin/python` created by `make all`, avoiding bare-runner Python import failures under GitHub Actions.
- Hardened `tests/test_setup_build.py` against ambient GitHub Actions build env leakage so setup/build source-selection and release-ref rewrite tests stay deterministic in CI.

## [nebius-cxcli-v0.1.7] - 2026-03-23

- Removed the standalone `nebius` CLI dependency from MK8s kubeconfig handoff and token retrieval; `deploy`, `flux apply`, `flux bootstrap`, and generated customer workflows now use Nebius SDK-backed exec kubeconfig entries through `nebius-cxcli` itself.
- Generated customer workflows no longer install the standalone `nebius` CLI before Flux bootstrap.
- Aligned the main `nebius-cxcli` CI and release workflows to run the same local `make all` verification contract before wheel verification and release publication.
- Aligned CLI help/doc wording for auth profile/config flags and MK8s handoff behavior with the SDK-based contract.
- Tightened `bootstrap-ci` help/docs so the command and flag contract explicitly matches runtime behavior: target `config.yaml` must already be inside the customer git repo, `--github-repo` is only an auth-bootstrap override, and `--github-token-env` only affects GitHub bootstrap/secrets sync.
- Clarified in help/docs that `--cli-ref` selects the `nebius-cxcli` source ref used by the generated customer workflow, not the branch of the customer target repo; kept the option display aligned with Typer's default `TEXT` metavar.
- Fixed runtime version resolution for source/editable checkouts so `nebius-cxcli` now prefers live `setuptools-scm` git state over a generated `_version.py` cache, and `publish-release.sh --publish` now verifies local runtime version/tag alignment before pushing the release tag.
- Clarified MK8s node-readiness behavior before Flux work: `deploy`, `flux apply`, and `flux bootstrap` now probe first and only announce a wait when nodes are actually not `Ready` yet.
- Kept the local Flux phase under one continuous spinner after MK8s handoff so `deploy`/`flux apply` no longer stop and restart the spinner between cluster reachability, Flux API discovery, manifest apply, and rendered-resource readiness checks.
- Added a non-interactive fallback for those Flux phase updates so GitHub Actions and other non-TTY logs get stable printed phase lines instead of relying on transient spinner frames.

## [nebius-cxcli-v0.1.6] - 2026-03-23

- Simplified `bootstrap-ci` so reruns automatically reconcile the CLI-managed customer workflow to the latest generated contract; `--auth-bootstrap` remains enabled by default and workflow-only runs are now the explicit opt-out via `--no-auth-bootstrap`.
- Added regression coverage that `bootstrap-ci --help` and the command surface keep `--auth-bootstrap` enabled by default.
- Fixed customer-side Terraform plan/apply flows for private repos by persisting rendered tfvars in the generated manifest and recreating ignored `generated/infra/terraform.auto.tfvars.json` from that manifest before Terraform runs, both in CLI-generated bundle commands and generated customer workflows.
- Clarified and tested that `deploy <generated-dir>` remains a local/customer-side bundle operation only and does not auto-run `bootstrap-ci` or mutate GitHub CI workflow/environment state.

## [nebius-cxcli-v0.1.5] - 2026-03-22

- Added PR-side coverage for `bootstrap-ci` workflow generation across both development (`main`) and stable tagged (`nebius-cxcli-v<version>`) default CLI refs.
- Hardened `bootstrap-ci` to fail before writing the customer workflow when GitHub auth-bootstrap prerequisites are missing, and documented `--github-repo` as an override over target-repo auto-detection.
- Added explicit render profiles: generator-side `validate` and `render` now default to portable output, while `--render-profile local-dev` keeps checked-out Terraform module paths for workstation testing.
- Hardened generated-bundle validation and customer workflows with `validate-generated --portable`, so PR/apply pipelines reject non-portable local Terraform module sources before plan/apply.
- Simplified wheel/release packaging to bundle the portable catalog via the build override path instead of rewriting the working-tree root catalog during GitHub Actions builds.
- Aligned the generated customer workflow with the example repo by using a shared Python-version env and compact JSON discovery output for deterministic GitHub Actions matrix handoff.
- Added repo-side coverage that the checked-in local and portable catalogs stay semantically aligned except for Terraform module source addresses.
- Added direct tests for the `validate-sources` CLI command surface and GitHub environment-secret bootstrap helpers so those paths no longer rely only on indirect coverage.

## [nebius-cxcli-v0.1.4] - 2026-03-22

- Fixed packaged/bundled `component_sources.yaml` to always use the portable Git-backed catalog so source installs and customer CI no longer fall back to repo-local Terraform module paths.
- Added `bootstrap-ci --cli-ref` so generated customer workflows can be pinned explicitly to a branch, tag, or commit when validating nebius-cxcli changes end to end.
- Stabilized Flux bootstrap fallback coverage so tests no longer depend on live local `kubectl` state when asserting the bootstrap path.

## [nebius-cxcli-v0.1.3] - 2026-03-21

- Hardened release publishing so tagged wheels use the exact tag version and verify bundled portable component sources through shared release-catalog helpers.
- Limited release catalog ref rewriting to this monorepo's module sources and now fail release validation when external module sources are left on floating refs or local paths.
- Added PR-side coverage for release catalog rendering and wheel verification so release packaging errors are caught before tagging.
- Fixed `publish-release.sh --prep` changelog rewriting so moved release notes preserve Markdownlint-safe blank lines around lists and headings.

## [nebius-cxcli-v0.1.2] - 2026-03-20

- Prepare release `v0.1.2`.

## [nebius-cxcli-v0.1.1] - 2026-03-20

- Split the workflow model into generator-side commands for `config.yaml` and customer-side commands for deploying the rendered `generated/` artifacts.
- Added generated bundle manifests, stricter render reset guardrails, and customer-side validation for portable deployment bundles.
- Hardened local deploy and Flux apply/bootstrap flows with better readiness checks, clearer status output, and safer Flux recovery behavior.
- Aligned release packaging and GitHub workflows so published wheels bundle the rewritten portable release catalog instead of local development sources.

## [nebius-cxcli-v0.1.0] - 2026-02-22

- Initial scaffold for `nebius-cxcli`.
- Added `config.yaml` schema validation and deterministic renderers.
- Added Terraform, Flux, discover, inventory, and email commands.
