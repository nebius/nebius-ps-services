# Changelog

All notable changes to this project are tracked here. This changelog follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and uses
[Semantic Versioning](https://semver.org/) with Git tags as the source of truth.

## How to use this file

- Add changes under the `Unreleased` heading as they land.
- Newer releases go above older ones; do not reorder entries within a release.

## [Unreleased]

## [nebius-vpngw-v0.9.5] - 2026-12-30

### Fixed

- Omit the operator YAML from a support bundle and report partial evidence
  when the scanner cannot identify a valid source range for every scalar.
  Continue masking duplicate and aliased credentials in the other files.
- Keep completed standby replacement approvals out of later interrupted
  applies. Only the original unfinished replacement can reuse its approval.
- Check for a renewed DHCP link-local route even when it arrives during a
  Static tunnel probe. Allow a brief writer lock handoff and verify the
  current owner's route receipt before cleanup during path recovery.
  Bound both standby forwarding checks by the same deadline and recheck
  all safety conditions before acting on the result.
- Finish failed-standby replacement against the approved successor VM while
  rechecking security groups on both members. A pending command that cannot
  confirm its previously verified HA runtime now reports the specific block.
- Keep uncertain repair requests pending after a rejected replay. Verify the
  target VM before clearing HA operation receipts. Pin the original HA boot
  image and disk request across retries and refuse unverified same-name disks.
- Fix repair of a stopped gateway that needs network isolation. Retain the
  complete Compute read when attaching and restoring security groups so
  both updates preserve unrelated VM settings.
- Distinguish initial SSH reachability timeouts from later gateway bootstrap
  timeouts in apply failure reports. Replacement still requires a separate
  approved plan and evidence that only the standby failed.
- Report failed HA SSH trust preflight in both text and JSON recovery guidance,
  including explicit replacement approvals. Keep a more specific host key
  failure when the SSH client identified it.
- Keep IPsec and BGP running during fresh HA standby provisioning when the
  underlay setup service has finished and has no pending work. Stop it under
  the routing lock before package installation.
- Warn that an HA migration can interrupt traffic before standby provisioning.
  A retained route or completed standby replacement cannot establish connectivity.
- Keep a new lifecycle approval separate from the saved command when
  resuming a deployment after a standby bootstrap timeout.
- Show the exact migration, recovery or failed passive replacement digest
  in the HA text preview, with a separate disruption digest when required.
- Resume an interrupted rolling HA transfer when the verified standby has
  taken ownership. Reject an unassigned address or inconsistent NIC aliases.
- Explain how to resume an interrupted pair when the manifest, operator
  profiles or agent wheel differ from the saved deployment.
- Reject a changed operation ID during polling without raising the same
  exception again when gRPC releases the call.
- Report `provisioning-observation-changed` when live state diverges from
  the saved HA provisioning checkpoint. Show how to investigate before retrying.
- Keep accepted HA deletions and alias updates pending until the operation,
  target and cloud state all match. Check retired VMs and disks by ID and name.
- Prevent replay of an uncertain cloud write after upgrade when the SDK may
  have replaced the original key. Recover lost route creations from exact
  provider history without a second submission. Apply the same retry
  safeguards to HA provisioning, route changes, controller operations and
  interrupted ordinary and HA deletions.
- Recover interrupted route-table restores through the original VPC operation.
  Regenerate missing rollback JSON with `add-routes-local --export-rollback`.
- Reuse accepted boot disks on restart and recognize delayed public allocation
  creation through the typed Nebius error category.
- Verify staged replacement security groups through the typed VPC service.
  Reject mismatched allocation operations, malformed operation results and
  incomplete quota identities. Keep provider request labels separate from
  accepted-operation receipts during repair.
- Resume an interrupted failed-passive replacement with its current approval.
  Verify the full replacement history before completing the original HA apply.
  Report SSH bootstrap identity changes and direct operators to resume pending
  staged replacements before destroying HA gateways.
- Complete peer-rotation continuation without changing the verified-release
  receipts recorded during preparation. Freshly activate both members and use
  the current command's verified progress to resume interrupted activation.
- Let manual BGP failback wait for backup convergence until the original
  deadline. Require two fresh healthy samples before reporting success.
- Keep the original reserved private addresses through repeated staged HA
  replacements. Verify the exact ownership receipts before cleanup.
- Reuse a request key during recovery and issue a fresh one for a new
  provisioning or route creation attempt on the same resource.
- Keep `failover vm` and `failback vm` JSON output parseable by sending
  authentication and other progress to stderr and emitting records without
  terminal formatting, including already-owner and failed-wait outcomes.
- Restore the prior subnet route table with `add-routes-local --rollback-file`.
  VPNGW checks the private JSON against the completed swap journal and the
  current subnet revision, preserving fields omitted from the SDK JSON.
- Check temporary replacement candidates by physical name, operation labels
  and the recorded boot disk after a lost create reply. Ordinary commands
  still reject pending replacement members.
- Consolidate Nebius SDK access behind one credential-aware factory
  (`NebiusClient.open`) with direct `compute`, `vpc`, `iam` and `operations`
  services. Services return minimal immutable VPNGW values and prepared
  mutation requests. SDK translation, serialization and exceptions stay inside
  `nebius_vpngw.nebius`, and typed provider and adapter errors replace raw SDK
  classification in features. Workflows keep their read budgets, and journal
  bytes and accepted-operation replay are unchanged. The raw SDK handoffs
  (`client.sdk`, `client.cloud`, `ClientServices`, `CloudServices.over`) and the
  feature-side provider classifiers and request helpers are removed. The source
  audit now also rejects aliased and indirect registry or codec access. Add a
  runnable client example.
- Wait for successful gateway-subnet creation before reading the new subnet.
  Keep support-bundle route evidence bounded to one explicitly marked page,
  while operational route discovery follows every page.

## [nebius-vpngw-v0.9.4] - 2026-12-29

### Added

- Change BGP preference with `prefer tunnel NAME` while keeping permitted
  backup advertisements. Use `prefer tunnel --reset [--connection NAME]`
  to restore configured roles. Status reports the saved preference separately
  from exclusive selection and the observed forwarding path. Failback now
  restores any saved preference. The peer still controls the return path.
- Select the preferred or backup BGP tunnel explicitly with `failover tunnel`
  on Single-VM and VM-HA gateways. Other paths on that connection retain
  their sessions and stop advertising local prefixes. Repeating a named
  selection verifies the live routes and policy without reloading FRR.

## [nebius-vpngw-v0.9.3] - 2026-12-28

### Fixed

- Restore normal BGP policy before verifying manual tunnel failback on
  Single-VM and HA gateways. A healthy backup can carry traffic while the
  preferred peer waits for advertisements. Report the installed path for
  each destination. Thanks to [Jeffrey Kwong (@jkwong888)](https://github.com/jkwong888)
  for the [original implementation and regression tests](https://github.com/nebius/nebius-ps-services/pull/315)
  for [#335](https://github.com/nebius/nebius-ps-services/issues/335).

## [nebius-vpngw-v0.9.2] - 2026-12-27

### Fixed

- Publish the promoted HA owner's final label while both guests are locked.
  Verify the new Compute revision before unlock and avoid a second update
  to the serving owner during completion.
- Preserve the HA package repair limit across both member replacements and
  operator handoffs. Check the retained owner's exact apply lock before
  package work and record runtime release separately for each guest.
- Delete a temporary replacement address only after confirming it is
  unassigned, including when a load balancer could hold it. Thanks to
  [Jeffrey Kwong (@jkwong888)](https://github.com/jkwong888) for
  [#342](https://github.com/nebius/nebius-ps-services/pull/342).

## [nebius-vpngw-v0.9.1] - 2026-12-27

### Fixed

- Verify the current HA owner and route receipt before and after the forwarding
  probe when a failed stop remains in the history of a completed automatic
  failover. Keep recovery checks strict.
- Verify the installed BGP writer can preserve detached route receipts before
  a table swap, on resume and when handing back route ownership.
- Keep exact route ownership in portable replacement bundles. Recheck subnet
  assignments and the candidate next hop before stopping the source and
  submitting or replaying route changes.
- Preserve the actual SSH primary group name and ID, including when the group
  differs from the username. Reject conflicting guest ownership.
- Use successful per-instance operation history when direct lookup is unavailable.
  Recover a lost private create only with matching request, VM, disk and address
  evidence. Leave ambiguous creates pending without another submission.
- Carry ordinary static private allocation receipts across successive replacements.
  Verify exact detached IDs through teardown even after the VM disappears.
- Check rollback directory access and subnet JSON before route-table swaps. Write private
  rollback files beside relative and absolute configs, including when the
  service reports the subnet's immutable default region.
- Keep creation records for owned routes on fully detached rollback tables
  so VM replacement can distinguish them from external routes. Block retirement
  and replacement plans if an unselected subnet takes over a detached table. Require
  `add-routes-local` if rollback leaves the BGP writer bound to the wrong table.
- Use names for authorized keys file owners in replacement cloud-init so
  candidates can accept the original operators' SSH keys.
- Verify the selected HA package before creating a replacement. Keep
  ordinary candidates passive while staging their approved configuration.
  Resume private Compute operations without requiring a route request.
- Recognize a detached public IP when Compute omits the interface's address
  object. Resume from the settled detach without resubmitting it.
- Reserve a static private next hop for ordinary replacement candidates and
  verify it before cutover. Require the completed replacement receipts before
  including that allocation in teardown.
- Keep the operator roster and access lock through software repair so
  later enrollment and replacement can verify the retained SSH keys.
- Block `destroy` while replacement is pending so it cannot delete the
  source and leave a running candidate outside the verified teardown.
- Recognize detached source private IPs at teardown after HA replacement.
  Require the matching completed lifecycle and original allocation identities.
- Reconcile accepted HA operations with the exact cloud resource. On a
  resumed VM creation, verify the attached disk and addresses directly
  before recording completion.
- Preserve the retained member's apply lock during replacement and verify the same
  operation ID through activation and release on both members.
- Complete package activation before unlocking an HA replacement pair so
  the former owner can restart as a standby after promotion.
- Scope package reservations to each member replacement so a candidate
  cannot inherit the previous VM's package transport through its hostname.
- Preserve verified release records during peer-rotation continuation.
  A retry now checks which members restarted under the continuation itself.
- Wait for a newly created pair endpoint's public address and resume from its
  recorded allocation if publication is delayed.
- Reject manual BGP targets without verified destination coverage before
  suspending the working policy.
- Let `restart-tunnel` wait up to five seconds for ordinary routing work
  before validating the request. Keep the original restart deadline.
- Reject unrelated migration and recovery approvals on an active HA gateway,
  including when an ordinary apply would report no changes.

## [nebius-vpngw-v0.9.0] - 2026-12-18

- Require Nebius Python SDK 0.3.101 or later in the 0.3 series so installed
  gateways and local tests can read VPC subnet pools and redistributed route types.
- Summarize gateway features, customer responsibilities, and support limits
  at the top of the README.
- Add optional `gateway_group.additional_workload_project_ids` for explicit
  shared-VPC workload selection. Empty/omitted values preserve existing YAML
  fingerprints and project-only selection. Require explicit VPC identity and
  authenticated same-tenant/common-region validation before network mutations;
  opt-in `validate-config` checks cloud identity while ordinary validation stays
  offline. Region proof correlates resource IDs with default-region lookups.
  `apply` and `apply --repair` classify rejected workload scope as a configuration
  error with corrective guidance before any mutation.
- Support same-region pairs with two explicit distinct VPC IDs.
- Limit universal private-table conversion to cross-project opt-in. Preserve
  ordinary selected-only custom-table sharing and no-route-delta behavior;
  plain VM-HA may retain a singleton default table. Full VPC consumer safety
  checks and enforced-routing isolation remain mandatory.
- Retire vpngw-owned routes from a source table left with no consumers after a
  conversion (the table and unowned routes are kept); `--swap-route-table` never
  retires. Redistributed routes are never copied or retired.
- Check route-table and route quota before approval and refuse before any effect
  with typed causes `route-table-quota` and `route-quota` (unreadable quota does
  not refuse; dry-run shows the lines), fresh provisioning included. Execution
  failures add `subnet-update-permission` and `private-copy-incomplete` (a copy
  without the source's redistributed routes is not attached yet); created copies
  stay unused and the next `apply` resumes. Document `ignore_changes` on workload
  `route_table_id` for Terraform.
- In cross-project mode, apply one non-default table per subnet to VM-HA.
  A VM-HA target on a table another subnet uses gets a private copy, made while traffic flows and attached inside the existing
  coordinated stopped-pair window together with the new route binding. A subnet
  is attached only once its copy holds the source's redistributed routes,
  checked before any writer stops. After ACTIVE, vpngw's routes are retired from
  a source table no subnet uses any more (`source-retirement-incomplete` if that
  cannot finish; forwarding is unchanged). Dry-run and approval list each
  conversion, each source table, the subnets the conversion needs permission to
  update and the quota lines, and a short quota refuses before approval. A quota
  rejection while the copies are created and a denied subnet attachment are typed
  (`route-table-quota`, `route-quota`, `subnet-update-permission`) and the next
  `apply` resumes; a denied attachment leaves the pair stopped until then, so grant
  subnet update permission first, in each subnet's own project (the review names
  it). The owner's BGP route changes while traffic flows (and the allocation
  revision they advance) do not refuse the conversion. A later activating `apply` (with a configuration or
  release change), not an unchanged one, retries a failed retirement.
- Name each VM-HA private route table copy per conversion (the subnet's exact
  revision is part of the name), so a subnet moved back to its source table, for
  example by Terraform reverting `route_table_id`, gets a new copy instead of
  failing on the earlier copy's name. A copy name the gateway project already
  uses, in any mode, now fails with the typed cause `route-table-name-taken`
  naming the table (for example a copy left by an interrupted `apply` from
  another workstation); remove the unused table and the next `apply` resumes.
- Skip the five-minute `fix-routes` cycle on a VM-HA member while a standby
  restoration or auto-healing transaction is active, as for a held writer lock,
  instead of failing the service after a failover.
- Keep a VM-HA approval valid when the live owner's BGP routes change between
  `apply --dry-run` and `apply`. Previously a single BGP flap, a prefix
  withdrawn and relearned under a new route id, made the digest stale with
  `approval-mismatch`, for conversions and for any other VM-HA apply.
  The migration, recovery and missing standby replacement approvals, and
  automatic upgrade admission, now leave out the owner's BGP routes and the
  shared allocation revision they advance. The apply still plans and copies
  the routes it observes. Any other route or resource change still requires a
  fresh preview. Upgrading: a VM-HA preview from an earlier release no longer
  matches, so preview again; a VM-HA apply interrupted under an earlier
  release may refuse to resume with this one, so finish it with the release
  that started it before upgrading.
- Apply a VM-HA route-scope removal whose old route table still holds routes.
  The review read that retained table to check for lingering managed routes
  and bound its routes into the approval, but the apply's reread skipped it, so
  any route there, even default egress, stopped the apply with
  `approval-state-changed`. The approval now leaves retained tables out; the
  apply rereads the same tables and refuses if a managed route appeared there
  since the review.
- Select opted-in workload projects in the same tenant and region in every mode.
  The CLI verifies both project parents through IAM before admitting a subnet
  attached to the gateway VPC and covered by `gateway.local_prefixes`. A different
  tenant or unreadable project stops admission. Redeploy installations of the
  unreleased cross-project lab build. Route tables, the gateway subnet and
  every other managed object must still belong to `project_id`; a selected subnet
  on another project's route table refuses before any change with
  `foreign-route-table`. Attaching the subnet to its private copy is the only
  change in its project. The VM-HA controller now proves each route target from
  its route table's subnet list. If another subnet starts using that table,
  the controller refuses the route write. On a VPC with subnets of
  other projects, ordinary route changes wait until every gateway runs this
  release (`cross-project-agent-required`); `apply` upgrades the gateways first.
  Running gateways and pending commands from before this change keep matching
  until the reviewed `apply`. `list-routes-local` lists those subnets too, and
  destroy restores enforced routes for them. VM-HA selection now uses the same
  rule as ordinary routing on a VPC shared with other projects: subnets that
  share a name no longer hide each other's CIDRs, and a subnet of another project
  named like the gateway subnet can be selected. The next `apply` may therefore
  change a VM-HA deployment's workload subnets there; review its dry run, and
  narrow `gateway.local_prefixes` to keep a subnet out. The support bundle exports
  the workload routes of a VM-HA target whose subnet is in another project and
  records that subnet, which it never exports, as `not-applicable`, so the bundle
  is not `partial` for it.
- Keep the support bundle's text view of a gateway's firewall ruleset when
  `nft -j list ruleset` prints more than 64 KiB on its single line (a gateway
  with a few hundred rules): the view is the parsed ruleset, indented, so the
  bundle is no longer `partial` for it. The same applies to any JSON probe.
- Fix Single-VM BGP route reconciliation that stopped for good after a lost
  reply. When the agent's 4-second tick timed out a route creation the platform
  had accepted, the next tick's resend was answered `ALREADY_EXISTS`, recorded
  as a terminal rejection, and no further route was created. vpngw now settles
  such a creation from the route's own operation history (the exact recorded
  request, completed successfully) before resending anything, and recovers a
  creation an earlier release already recorded as rejected. A tick also spends
  one route-inventory observation per change instead of three, so more changes
  fit in it. While the agent has an unfinished route change, `apply` now refuses
  with `runtime-routes-pending` instead of an unknown failure; rerun it once the
  agent has finished.
- Fix enabling enforced routing on a Single-VM gateway whose workload subnet
  already uses a vpngw private route table. `apply` failed with an unknown
  failure before any change: the new private copy reused the first copy's name,
  and route table names are unique per project. Each private copy is now named
  from its source table and the subnet's revision, which also covers
  `--swap-route-table` and a subnet moved back to its original table. Existing
  tables keep their names. A gateway whose `apply` already failed this way
  recovers on its next `apply` with this release: after you review the
  predecessor retirement, the refused plan is archived (the cloud created
  nothing for it) and the fresh plan names the copy anew.
- Keep the VM-HA owner forwarding through BGP-learned route changes (#307). The
  active owner now publishes a withdrawn or newly learned prefix in place
  (withdrawal still after three consistent absence observations) instead of
  sitting in `local-evidence-unknown`. A failed in-place refresh keeps
  forwarding, releases its pending operation so an operator `apply` is still
  admitted, and retries with backoff, also when the failure left a recorded
  route change unfinished (the retry or the apply finishes it instead of the
  owner fencing itself). An accepted route creation remains pending even if
  its BGP prefix disappears and the previous desired route set returns;
  an older receipt cannot hide it from recovery. The agent journal logs the failure and
  `status` reports degraded routing with `apply` as the action. An agent reload
  whose readiness drops again during the reload now defers instead of crashing,
  and a restarted agent no longer fences an owner its controller still holds.
  `promotion_committed` is true again once an in-place refresh by the same owner
  in the same ownership epoch completes; it reads false only while the refresh
  is in flight. When the members disagree, a BGP change is deferred instead of
  fencing the owner, and the agent journal and `status` report degraded routing
  with `apply` as the action. A relearned prefix is published again even when
  the deleted route was one the deployment approved for adoption: an approved
  route that no longer exists is skipped instead of refusing every refresh and
  promotion.

## [nebius-vpngw-v0.8.0] - 2026-12-03

- Stop the VM-HA warm-standby rearm service from holding the rearm lock for
  cloud reads every second when it has nothing to do (#305). With the standby
  Running, or with a receipt the peer's ownership has superseded, each pass
  still made three provider reads and rewrote its checkpoint and status, so the
  tunnel runtime, transfer effects, restoration completion and promotion receipt
  commit, which try that lock once, skipped about half their passes. These
  outcomes are now remembered:
  - A new receipt, checkpoint, peer binding, restoration or auto-healing record,
    retry request or accepted Start still acts on the next pass.
  - The owner re-reads every 30 seconds while the standby's last heartbeat is
    at most 5 seconds old, or older than the 30-second auto-healing window.
  - Between 5 and 30 seconds, while auto-healing could still restart a stopped
    standby, it re-reads on every pass as before, so that restart keeps its
    timing.
  - Cached Running passes read fresh accepted heartbeat evidence through one
    retained store reader, avoiding repeated directory fsyncs under the lock.
  - A transfer effect deferred because the lock is busy is now logged as a
    `writer-busy` VM-HA effect event.

- Refine VM-HA DHCP-renewal readiness for BGP-only owners, warm standbys and
  promotion (#253). Overlapping configured, learned or retained workload
  prefixes, including defaults, require proven effective-route equivalence;
  actual covering VPN routes, ambiguous or selector-specific defaults, and
  changed final route evidence remain fail-closed. Static/mixed pairs and cold
  standby retain strict rejection. Existing fencing, destination protection,
  cleanup ownership and observational status classifications are preserved.

- Accept the former owner's planned reboot before its first rolling-upgrade
  package submission. Recheck unchanged package and dependency evidence after
  verified restoration and writer fencing; preserve previously admitted work
  and continue to reject every other predecessor change.

- Refresh strict SSH authority after a rolling upgrade's planned Compute
  transfer and standby restoration. Retain exact lifecycle identities and host
  keys, rebind prepared authority on resume, and share one restoration deadline
  across cloud discovery, identity verification and guest readiness. This avoids
  waiting on stale pre-transfer Compute revisions after the pair has recovered.

- Explain, and usually ride out, another package manager's in-flight dpkg work
  during gateway package inspection. About 15 minutes after boot the Nebius
  observability-agent updater upgrades its package. If `apply` inspected a
  gateway in that window, `dpkg --audit` was non-empty and `apply` failed with an
  unexplained `unknown-failure`. Inspection now re-checks for up to 30 seconds
  within its existing budget, bounds each retry observation, and reads a fresh
  package snapshot after the audit is clean. Work that
  persists refuses before any change with the retryable
  `guest-package-work-in-progress` cause, naming the member and advising a retry
  after the other package manager finishes. `apply` still never plans over package
  work it does not own.
- Name the gateway's closed error code when a guest failure has no specific
  recovery advice, instead of only "no success is confirmed" and
  `unknown-failure`.

- Fix Single-VM BGP route reconciliation that could stop making progress. When
  the agent resumed a route plan, it re-observed the whole route inventory twice
  for every request already verified, so each resumed tick cost more than the
  last. Once about two requests were verified, the tick's 4-second budget expired
  before the next request, the plan stayed pending, and `apply` refused while it
  waited. A resume now re-proves all verified effects once and continues with the
  next request; every new request is still admitted against a fresh observation.

- Re-check the VM-HA shared-allocation cloud owner before the first apply lock,
  writer stop, or owner-adoption declaration of a coordinated stopped-pair
  `apply`. A failover that lands after the activation proof now refuses with
  the typed `apply-owner-changed` cause before any fencing effect, instead of
  locking both members and declaring the former owner. While only staging has
  completed, the refusal records a validated owner refresh so a plain rerun
  re-plans against the current owner rather than stopping at
  `checkpoint-binding-changed`.

- Fix VM-HA `apply` failing with "VM HA route inventory is unavailable" when a
  route table retained from an earlier `local_prefixes` scope has since been
  deleted. The paged route listing wraps the SDK's typed `NOT_FOUND`, so the
  intended skip never ran; it now looks through that wrapping. Every other
  route-listing failure, including untyped ones, still fails closed.

- Make pair unit fixtures independent of operator SSH keys and terminal colors.

- Report exhausted HA health checks as failed. When initial verification fails
  before deployment effects, omit the warning that changes may have started;
  retain that warning after an effect owner has begun work.
- Recover ordinary BGP route reconciliation when a withdrawal's response is lost
  and the prefix returns. Settle only the exact submitted deletion of an absent
  route through its original idempotency key, then recreate current coverage;
  retain withdrawal admission for present routes and unsubmitted requests.
- Allow unchanged pair reapply after standalone regional repair retires the old
  apply journal. Use the freshly verified unchanged result for pair coordination;
  keep transaction barriers for commands with effects and block failed verification.
- Clarify pair help and documentation: creation writes two regional YAMLs plus
  a JSON pair manifest and private recovery files. Explain endpoint binding,
  per-region apply, confirmed repair and status after completed pair deployment,
  separate authentication and unchanged saved pair intent. Explain that HA
  repair rebuilds managed certificates and runtime state while retaining the YAML.
- Exclude pair network execution, settlement and endpoint publication from
  overlapping standalone apply/repair using the canonical regional writer locks.
  Reload reviewed inputs under lock and fail fast on contention with regional
  retry guidance; keep read-only status available.
- Keep the original regional apply failure when follow-up inspection fails;
  retain pending recovery state without starting another deployment.
- Show complete `create-config`, `apply` and `status` examples in `pair --help`.
- Fix ordinary tunnel status and request admission using the bounded process
  runner's supported arguments. Status waits up to five seconds for brief routing
  lock contention while retaining exact authority and operation checks.
- Preserve regional diagnostic codes and corrective guidance when pair inspection
  or network preparation fails, while keeping raw provider errors hidden.
- Add a two-command regional pair journey: `pair create-config --name NAME`
  guides shared offline configuration into a private `./NAME/` directory, then
  `pair apply NAME/pair.json` reviews networking and both deployment plans,
  prepares endpoints, deploys concurrently and verifies peering/route coverage.
- Generate inline matching PSKs, persist complete confirmed generation for exact
  interrupted-publication recovery, and exclude generated contents from Git.
  Preserve two-seed generation, explicit output paths and ordinary wizard behavior.
- Bind combined approvals to planner/type, profiles, configuration and artifact;
  dispatch canonical HA approval through its HA owner. Reconcile network requests
  with native operation receipts and retain regional resources after partial failure.
  Keep advanced preparation, observational preview/status and explicit digests.
- Report workload traffic as not tested. Scoped live command checks passed for
  Static/BGP with symmetric Single/Single and HA/HA deployments, including normal
  resume after an HA BGP Compute-read timeout. Workload traffic, induced failover,
  mixed topologies and all-owner qualification remain separate from these checks
  and local simulated-cloud verification.

- Use APT's native mirror selection in the disposable native and historical
  package fixtures, with official Ubuntu mirrors, bounded connection waits and
  strict index-update failures. Retain package signatures, version/hash checks,
  product deadlines and the complete qualification matrix.

## [nebius-vpngw-v0.7.2] - 2026-11-29

- Upgrade healthy retained VM-HA pairs with a rolling release transition: plain
  `apply` upgrades and verifies the standby in place while the owner keeps
  forwarding, performs one planned coordinated failover as the only traffic
  interruption, waits for automatic restoration of the former owner and
  upgrades it in place, leaving ownership on the newly upgraded member with no
  automatic fail-back. Eligibility requires a release-only change (unchanged
  configuration generation), matching heartbeat wire capability, healthy
  cross-pinned managed mTLS, enabled two-member standby auto-healing and a
  healthy owner/standby baseline; anything else keeps the coordinated
  stopped-pair upgrade and the plan states why. Divergent post-install
  generation digests complete through a disclosed coordinated tail, and
  interrupted rolling transitions resume with their original artifact. New
  typed causes `rolling-transfer-incomplete` and `rolling-restoration-incomplete`
  carry resume guidance.
- Make `apply --repair` a true clean-slate reinstall: after archiving state, the
  guest worker purges exactly the product-exclusive strongSwan and FRR packages
  behind an `apt-get purge` simulation that aborts (typed cause
  `repair_purge_blocked`) on any removal outside the declared set, then installs
  the frozen closure onto fresh configuration files. Shared infrastructure such
  as nftables and the Python packaging tools is reinstalled, never removed.
  Repair archives and payloads are pruned to the current and one previous
  operation, the confirmation names the uninstall-and-reinstall scope, and
  repair records each member's verified release in the lifecycle.
- Let the admitted owner supersede a settled (no longer running) package worker
  generation with its current bootstrap instead of reporting
  `repair-worker-blocked` forever: a repair interrupted by a worker-code defect
  can now be resumed by a fixed CLI. A live worker, a non-retry start and an
  on-disk bootstrap that differs without supersession still refuse. Durable
  effects stay exactly-once in the guest operation journal and every generation
  starts a fresh transport, so no receipt crosses bootstrap sources; the
  superseded generation's transport is archived under the worker's history for
  audit. A finished worker's completed receipt stays readable to an owner whose
  bootstrap has moved on (readback executes nothing), and an orphaned bootstrap
  left by an interrupted first submission, before any transport existed, is
  replaced instead of refused. The stored bootstrap is read without following
  symlinks. The repair journal likewise lets a successor generation re-declare
  a merely started effect (no receipt on either side) whose request a code
  repair changed, such as a corrected purge set; accepted, settled and complete
  effects stay immutable.
- Fix fresh VM-HA reprovision after destroy on a deployment with enforced-routing
  history: the destroyed deployment's local route journals are history, not
  authority. Verified destruction now retires (archives) the HA table journal
  and the ordinary route journal, and a repeated destroy of an
  already-destroyed gateway retires journals an older release left live. The
  enforced observation additionally ignores a saved journal when the attached
  lifecycle is destroyed. Previously the fresh plan resurrected the historical
  private-table mapping and the retained shared allocation — exactly the
  crossed reprovision authority the lifecycle validator refuses — and the
  refusal rendered as an unknown failure.
- Let destroy retire a retained apply admission whose creation receipt never
  published: an apply interrupted after member creation but before package
  preparation left an admission that destruction could not retire, failing
  terminal verification forever. When the lifecycle's execution, artifact,
  manifest and approval bindings prove the advancement happened under exactly
  that admission, the created lineage is the terminal members' bound Compute
  identities and their proven absence completes retirement; every other
  missing or changed receipt still refuses.
- Reject a pinned agent wheel whose package sources differ from the running
  CLI with the typed cause `agent-wheel-source-mismatch` and its corrective
  action, instead of an unknown failure.
- Route every failed VM-HA convergence result through the bounded recovery
  advisor so sanitized typed diagnostic codes render their reason and
  corrective action instead of an unknown failure; unmatched codes keep the
  unknown-failure fallback and pending observations keep their
  observation-unavailable guidance.
- Surface a typed cause when ordinary apply or route planning finds no workload
  subnet covered by `gateway.local_prefixes` (`no-covered-workload-subnets`,
  with the corrective action), instead of an unknown failure; a fresh pair
  deployment previewed before its workload subnets exist now says exactly what
  to create. Remove a duplicated gateway-subnet verification (and its repeated
  log line) when a requested external IP resolves an existing allocation.
- Record each member's verified installed release in a durable
  `runtime-release-record` lifecycle binding written after that member's
  installation verifies, by the rolling, coordinated and repair paths alike, so
  interrupted or failed upgrades leave a truthful per-member record; the apply
  plan impact now reads it (falling back to the transaction-start manifests).
- Adopt managed route-scope changes through plain `apply`: a new workload subnet
  under `gateway.local_prefixes` (or a removed subnet whose route table holds no
  managed routes) plans an explicit `adopt-managed-route-scope` effect behind
  interactive approval — never auto-admitted — and the approved transaction
  carries the adopted targets so the owner reconciles routes in them. Resume and
  corrective paths keep the typed `managed-route-scope-changed` refusal. The
  settled enforced-table snapshot and committed-policy readers now tolerate an
  explicitly adopted target set instead of failing with a crossed-authority or
  resume-the-declaration error, the unchanged-apply probe treats unprovable
  convergence evidence as "not unchanged" instead of an opaque failure, and the
  enforced-recovery escape no longer masks ACTIVE-state drift. Known limit,
  documented in the README: deleting a covered subnet degrades the members to
  their fail-closed guard until the retirement apply (or repair) rebinds them;
  a read-side route-target-unavailable degrade path is a tracked follow-up.
- Flag release drift in running services: `status` marks a member
  `(restart pending)` when an active product service started before the
  installed release or the running VM-HA agent reports a different release
  (additive `agent_release` status field), closing the "identity loaded by
  running services" blind spot the footer previously disclaimed.
- Persist the exact automatic-failover trigger to a durable
  `failover-trigger.json` beside the controller state, collected by support
  bundles, in addition to the `[VM-HA-DECISION]` journal record.
- Add an optional `enforced_routing.enabled` flag defaulting to true. A disabled
  block keeps full structural validation, compiles to no enforcement, and normal
  `apply` retires installed enforcement through the same proven-predecessor
  restoration as removing the block, while the YAML keeps the declaration for
  later re-enablement. The `create-config` wizard asks whether to enable
  enforcement now and emits `enabled: false` when activation is declined;
  `validate-config` reports exact field errors for the flag and still validates
  a disabled block's structure.
- Settle repair cloud operations from their listed terminal status and read only
  operations that are still pending, ending minutes-long "stopping retained
  gateways" stalls on long-lived deployments. Report member-scoped settlement,
  stop and retirement progress, stop members with the serving owner last, and
  give the stopped-isolation verification its own phase label.
- Preserve the guest cause of package-preparation failures: the worker journals
  its output, persists a root-only failure log beside its durable record, and
  returns a typed code with the exception class and a bounded sanitized detail
  that apply and repair surface instead of "the cause is unknown".
- Identify gateway members consistently as node id plus zero-based index across
  apply, repair and package failures; recovery causes cover the worker failure
  code with an actionable next step. Pre-adoption clean break: the
  `package-preparation-failed-member-N` reason codes now use the zero-based
  member index (0/1), and worker failure records written by this release carry
  typed `error`/`detail` evidence that older CLIs reject after a downgrade.
- Report a specific `managed-route-scope-changed` cause with corrective actions
  when unapproved workload-subnet drift blocks a resume or corrective path,
  instead of an unknown failure with unrelated SSH-trust guidance.
- Name each retained member's recorded installed release in the VM-HA apply
  plan impact and state the upgrade's traffic impact before approval: the
  rolling legs and single failover interruption, or the stopped-pair
  interruption with the reason a rolling upgrade is unavailable.
- Record the exact automatic-failover trigger durably: the standby journals a
  `nebius-vpngw/vm-ha-decision-event-v1` record at suspicion start and at
  automatic stop admission, naming one specific trigger (peer transport stale,
  owner authority stale, owner health sample stale, owner identity mismatch,
  cloud attachment drift, owner path transfer, or owner appears fresh for a
  planned transfer) with bounded boolean/age evidence including fallback
  readiness.
- Document configuring enforced routing in an existing YAML, including BGP
  default-route filters, independent SSH management access, and the normal
  validate, preview, apply and verification workflow with generic examples.
- Keep historical-package qualification within the verifier's archive limits by
  storing detailed case diagnostics separately from the complete matrix report.
  Retain all cases, repeats and diagnostics.
- Make the status "restart pending" detection observe real systemd state: the
  per-service query now reads `ActiveState` and `ExecMainStartTimestamp` as
  key=value pairs with unix-format timestamps (verified against a live
  gateway) instead of a property name systemd does not expose, which left the
  warning silently inert.
- Observe route tables the retained lifecycle still binds even when
  `gateway.local_prefixes` no longer selects their subnets, so the route-scope
  removal guard can actually refuse lingering managed routes; the refusal now
  applies to managed routes only (authority-labelled or next-hopping the
  shared allocation), never to customer-owned routes, and a deleted table has
  nothing left to linger.
- Keep a verified destruction finishable when a route journal an older release
  left behind is unreadable or foreign: destroy warns and completes instead of
  wedging terminally, while the next apply still fails closed on the same
  journal. A valid journal whose archive target is blocked still fails closed
  (`RetirementBlocked`), because the next apply would accept that journal.
  Receipt-less created-command retirement additionally refuses when a bound
  member identity conflicts with the terminal member record.
- Resume an interrupted rolling coordinated tail correctly: the resume
  validator admits the shared heartbeat-preparation frontier under the tail
  marker, the activation loop skips already-completed activations instead of
  re-submitting a freshly timestamped verified-release record (which wedged
  the rerun), and the resume-path restoration wait surfaces the documented
  `rolling-restoration-incomplete` cause instead of a generic verification
  failure.
- Gate VM-HA logical manifests on the canonical enforcement intent so a
  disabled `enforced_routing` block stays retired even on load paths that skip
  schema validation, and keep the repair cold-stop ordering fallback effective
  for Nebius SDK errors.
- Enforce rolling/coordinated mode exclusion at write time: a marker-bearing
  transaction refuses coordinated stopped-pair effects and standby-replacement
  ownership keys outside the disclosed tail (and vice versa), and a
  non-retained recovery (member loss, approved recreate, planned replacement)
  retires the rolling marker through an evidence-backed, validated
  supersession (`rolling-upgrade-superseded-<n>`) before any coordinated
  effect. Without that evidence the typed cause `rolling-transition-pinned`
  explains how to resume.
- Make the rolling leg entry a fencing protocol: an unlocked pre-lock probe
  proves the target is passive under the expected owner, a post-lock verify
  releases the just-installed lock and refuses with the typed
  `rolling-target-promoted` cause when the target was promoted (forwarding
  resumes immediately), and a validated marker role refresh
  (`rolling-roles-refreshed-<n>`, admitted only before any leg or transfer
  effect) swaps the planned legs instead of wedging reruns. The dead
  `already_released` probe is gone; leg re-entry stays an idempotent re-fence.
- Keep the rolling cloud-drift tolerance out of the disclosed coordinated
  tail: the fenced stopped pair compares cloud state strictly, while
  marker-bearing transactions keep tolerating controller-owned movement
  (ownership, member power states, aliases, managed routes), because rolling
  effects never refresh the trusted observation and every resume after the
  transfer legitimately differs from it. A configuration-generation change
  (including provably stale policy digests) now fails fast to the coordinated
  path before the admission's baseline waits instead of stalling them to
  their timeouts, and SSH transport timeouts degrade to the documented
  fallbacks instead of crashing the apply.
- Move the rolling execution orchestration from the CLI into
  `deploy/rolling_executor.py` with injected CLI collaborators, giving the
  legs, transfer and admission a unit-test seam (behavior unchanged).
- Widen receipt-less created-command retirement on a bound-vs-member identity
  conflict (an interrupted replacement overlay) to the union of both candidate
  identities — each still proven absent — instead of refusing terminally on a
  destroyed gateway.
- Keep guest package-worker failures sanitized: journald records only the
  closed failure code and exception type (the full traceback stays in the
  root-only 0600 `failure.log`, now written through a no-follow descriptor),
  and the repair journal's started-effect re-declaration requires explicit
  supersession intent, recording each displaced request digest in a bounded
  owner-only `effects-displaced.json` audit beside the journal.
- Observe retained route tables for scope drift only on an ACTIVE lifecycle,
  keeping transient enforced-table transition observations byte-stable, and
  pin the Nebius VPC NextHop variant set (allocation/default-egress only) with
  a canary test so an SDK upgrade revisits the managed-route markers.

## [nebius-vpngw-v0.7.1] - 2026-11-24

- Preserve interrupted stop-only HA handoff recovery before a package receipt
  exists, while continuing to reject unsafe saved receipt files. Stream the
  standalone route-projection test through stdin to respect Linux argument limits.
- Require learned and native routes for enforced-only BGP readiness, and permit
  ordinary recreation after a completed enforced HA destroy. Recover exactly
  bound legacy blocked Start operations without requiring newer result files.
  Ignore malformed optional diagnostics, reject malformed revalidation evidence,
  and persist retry spacing before submission so interruption cannot bypass it.
- Remove the systemd ordering cycle between physical-route preparation, FRR and
  network-online readiness. Wait directly for networkd readiness while retaining
  HA boot fencing and route verification before routing services start.
- Revalidate standby restoration against current ownership without rewriting
  promotion receipts, independent of preferred-active role. Observe accepted
  Compute starts before stale restoration guards and retain terminal outcomes.
- Preserve a five-minute transient Start retry window with five-second spacing,
  stable operation identity and a separate standby-readiness deadline.
  Persist retry intent and delay safely across interruption, and retain the first
  transient failure and exact recovery bindings in sanitized support bundles.
- Convert older recovery state during normal apply upgrades and preserve unknown
  history for explicit operator recovery through the same workflow. Include
  sanitized recovery diagnostics and v0.6.9/v0.7.0 upgrade fixtures.
  Resume observation when a pre-existing Start succeeds, and durably retire the
  completed apply recovery transaction.

- Add optional per-connection `enforced_routing` with explicit workload source
  subnets and destination CIDRs, including Internet defaults. Normal `apply`
  owns guest policy routing, persistent drop protection and private cloud-table
  cutover; BGP uses exact advertised prefixes and static routing uses declared
  destinations. Keep gateway transport on its physical Internet route. The
  configuration wizard defaults to No, and policy removal restores only proven
  displaced routes. Preserve ordinary routes for unselected sources when finite
  destinations appear in both ordinary and enforced intent; recover HA table
  preparation across provider allocation revision changes and lost route replies.
  Reconcile the same receipt-owned revision when activation resumes an interrupted
  preparation, before rebuilding the runtime binding.
  Retire predecessor guest-ledger targets under the stopped-writer cutover barrier,
  preserving unchanged targets and the cloud transaction's cleanup history.
  Permit later routing changes after receipt-proven completed HA restoration,
  retaining historical records while rejecting unfinished or foreign authority.
  Resume pending activation after proven configuration completion without
  restarting healthy services. Bound owner verification by meaningful controller
  progress, a two-minute stall window and a five-minute operation limit.
  Order selected destinations by prefix length and reject broader table routes
  after an explicit finite route withdraws, including when a VPN default remains.
  Keep resumed activation payloads stable after private-table cutover and validate
  HA route health against each source subnet’s committed enforcement policy.
  Report private table creation and subnet attachment changes in HA apply impact.
  Verify native BGP nexthop objects against the exact tunnel path and retire
  obsolete routes by their observed nexthop ID.
  Retire obsolete routes across routing-mode and tunnel-path changes even when
  destinations are unchanged, preserving successor routes and checking native
  postconditions before committing the new ownership record.
  Admit fresh enforced routing when recreating a destroyed gateway only against
  its new approved observation and workload target identities.
  Share canonical BGP import bindings with passive readiness so enforced
  connections do not trigger repeated materialization and FRR restarts.
  Normalize FRR's within-clause statement ordering when comparing import policy,
  preserving exact clause boundaries, actions, filters and neighbor bindings.
  Retire interrupted creation commands after verified destroy using their exact
  retained package-publication and member identities.
  Document ordinary BGP behavior after enforcement removal and route-table quota
  headroom for candidate copies and retained tables.
  Clarify that customer-side HA return routes must follow the active peer;
  preferred stale static routes can override an otherwise correct BGP path.
  Carry the confirmed repair deployment scope into pending enforced-table
  preparation and cutover, retaining exact receipts and stopped-writer checks.
  Include enforced-only Static destinations in cold tunnel preparation and
  readiness without publishing ordinary routes for unselected subnets.
  Keep Static backup native proof budgets separate from fresh cloud ownership
  checks, preventing valid slow ownership reads from masking a reachable backup.
  Restore kernel destination protection during fenced Static candidate preparation
  so a restarted standby can pass route admission before forwarding is enabled.
  Separate tunnel-authority observation from full route-proof collection so
  slow redundant cloud reads cannot indefinitely expire healthy backup confirmations;
  retain fresh authority gates and full controller/heartbeat evidence.
  Take the first fresh post-activation Static verification sample immediately,
  preserving the fixed deadline and requiring a second later sample, so routine
  writer contention does not unnecessarily roll back a healthy backup.
  Sample native controller readiness after cloud route-proof collection, avoiding
  stale health decisions when routing hygiene recovers or deteriorates during
  those reads. Preserve strict Static APIPA checks and reject unknown evidence.

- Document live-checked Security Group requirements for SSH, IKE/NAT-T, optional
  ICMP ping and private HA TCP 9443, including source scopes, workload/egress
  prerequisites and private-IP routing. Keep BGP inside the tunnel and require
  coordinated HA attachment updates; distinguish NAT-T from native ESP and
  inbound echo requests from stateful echo replies.

## [nebius-vpngw-v0.7.0] - 2026-11-21

- Avoid unnecessary active BGP VM-HA self-fencing during DHCP renewal when
  fresh native evidence proves the DHCP broad APIPA route cannot divert any
  configured peer or VPN workload. Keep passive, promotion, static, mixed-mode,
  table-220, underlay, destination-protection and cloud ownership checks strict.
  Give periodic HA cleanup a bounded writer-lock handoff window so ordinary
  controller observations do not discard a maintenance cycle after only 100 ms.

- Preserve safe cutover failure guidance through planned failover/failback CLI
  error handling, while keeping arbitrary exception details redacted. Identify
  routing-safety failures with closed component diagnostics, without blocking
  independent health collection on controller journal output or changing fences.

- Identify the failed repair preflight check and distinguish typed operator,
  provider, runtime-credential and SSH authentication failures from provider
  permission or availability errors. Preserve redaction and all admission checks.
  Present normal apply as a recommendation, allow direct confirmed repair, and
  avoid repeating the same repair retry command as a numbered recovery step.
  Share concise default-No confirmation wording across ordinary, VM-HA and
  regional repair, retaining exact target, rebuild, retention and outage details.

- Diagnose an ordinary apply approval that no longer matches required work or
  its pending command as `approval-state-changed`, with a retry command that
  omits the rejected digest. Preserve the existing fail-closed approval checks.

- Preserve existing cloud route authority during HA BGP/Static mode changes.
  Replace the route before committing its new kind, and retain the predecessor
  kind when replacement rolls back or resumes after interruption.

- Reuse explicitly selected, unattached passive public allocations during HA
  provisioning and exact-ID resume, including allocations with operator-chosen
  names. Preserve strict project, subnet, address, state, and attachment checks.

- Inspect unmatched installed packages without executing their agent. Older agents
  can ignore a verification flag and start a daemon; ordinary upgrade now waits
  until package files match the selected artifact before invoking runtime proof.
- Preserve a failed saved route-state validation as a specific inspection
  diagnosis. Conversion may offer the existing separately confirmed repair path
  for that condition, without accepting obsolete state or repairing unknown errors.
- Let ordinary repair reuse an existing operator host-key pin bound to the exact
  retained VM when ordinary inspection stopped before publishing managed trust.
  Missing pins and changed retained identities remain blocked.
- Run ordinary upgrade and exact local verification inside `apply --convert-to-ha`
  before BGP or Static HA preparation. Keep one release artifact, separate ordinary
  and HA approvals, and the original owner for interrupted conversions. Only a
  diagnosed local software failure can offer separately confirmed repair, followed
  by ordinary verification; workload traffic remains an independent test.
- Keep resumed HA package verification outside the completed status-read budget.
  The existing guest owner may finish verification without replaying package
  installation; unknown verification still leaves the original operation pending
  and cannot consume a repair attempt or confirm success.
- Retire an ordinary BGP withdrawal plan when current evidence no longer permits
  withdrawal and no cloud operation or verified effect exists. Archive the unused
  plan and preserve route ownership so it cannot permanently block HA conversion;
  retain all existing operation receipts for reconciliation.
- Classify ordinary-to-HA handoff import and execution failures even during
  streamed bundle loading. Preserve missing-response outcomes and bounded guest
  exit evidence instead of reporting an operator interruption; keep raw guest
  stderr private.

- Increase the shared APT metadata-refresh maximum from 120 to 180 seconds while
  respecting shorter enclosing deadlines and reserving ten seconds for cleanup.
  Distinguish refresh timeout, request expiry and clear repository failures using
  bounded, private diagnostics. Unwind repair subprocesses and temporary metadata
  on ALRM/TERM/HUP. Preserve package staging before gateway shutdown, authenticated
  repositories, frozen archive reuse and durable installation-worker lifetimes.
  Protect subprocess startup and process-identity registration from cancellation,
  and apply the preparation budget to Python projection and complete HA corrective
  package checks, including the final observation.
- Keep ordinary operation storage private during retained-VM repair so route
  handoff can proceed after rebuilding a predecessor without an operation journal.
- Prepare private workload route tables for Single-VM BGP even when the initial
  learned-prefix set is empty, allowing the runtime route handoff to complete.
- Align ordinary Static routing guidance with the shared preferred-path selector
  and responder-ready alternatives, including the static configuration example.
- Ignore generated HA conversion locators alongside other local lifecycle state.
- Admit the exact product-owned underlay dependency during ordinary updates,
  preserving environment identity and rejection of unknown management dependencies.
- Fix fresh ordinary deployment rejecting its own runtime journal as guest
  identity drift. Preserve fail-closed admission for unknown installations and
  compare installed release evidence independently during quiescence.

- Replace verbose `status --packet-details` counters with gateway-grouped delta
  tables, visible zero-error thresholds, green PASS and yellow WARN results,
  conservative incomplete/idle/cold-standby handling, and independent gateway
  sequence checks. Preserve all metrics on narrow terminals and in no-color output.
- Separate mTLS credentials from the TCP 9443 peer channel. Use the native
  current-boot freshness verdict instead of comparing monotonic heartbeat time
  with wall time, fixing false Unverified results in status and support bundles.
  Show concise status and colored connection failures without direction, timestamps
  or age in table cells; retain direction in support-bundle diagnostics. Preserve
  malformed-status rejection and direct native reads.

- Recover HA Static traffic after thirty seconds of confirmed selected-path loss,
  with fresh backup probes, scoped cleanup, bounded retries and recovery diagnostics.
  Preserve configured probe sources on any assigned local interface and reset
  other connections' loss evidence on healthy or unknown observations during
  pending work. Resume Compute stop polling without relaxing the stopped-owner fence.
- Supply the declared active data-plane mode in the native owner-recovery fixture,
  preserving the production recovery authority check, and allow its full admission
  and verification windows within the fixture timeout.

## [nebius-vpngw-v0.6.9] - 2026-11-18

- Rebuild managed networking before route admission during Single/HA activation
  and full repair, using the shared path for Static and BGP configurations.
- Preserve persistent physical-route ownership across repair while discarding
  prior readiness. Recover ownership only from the exact active repair archive,
  verify retained files before Netplan effects, and guard the underlay service
  during reconstruction. Conflicting or missing ownership fails closed.
- Retain exact settled predecessor boot protection across repair succession,
  including confirmed successors that have not installed their own guards. Clean
  up partially created quarantine resources using their exact creation receipts.
- Include underlay services and ordering files in the shared Single/HA package
  inventory so apply and repair cannot incorrectly retire required networking assets.
- Align composed HA, native tunnel, and strongSwan test fixtures with the current
  runtime-binding and networking-preparation contracts, including refusal of
  externally changed managed Netplan files. Include the ownership reader in the frozen-binary
  bootstrap fixture so packaged repair transport is tested in isolation.
- Further live validation for v0.6.9 is waived by explicit operator decision.
  Earlier HA/BGP repair and unchanged apply succeeded, but the sustained traffic
  check observed intermittent packet loss with an unresolved cause. Clean upgrade
  from a healthy v0.6.7 baseline and other live modes remain unqualified.

## [nebius-vpngw-v0.6.8] - 2026-11-18

- Establish native BGP fixtures with the real startup table-220 cleanup before
  asserting active readiness; retain the product's routing-hygiene checks.

- Declare deployment admission and physical-underlay prerequisites in the native
  BGP namespace fixtures; retain separate real DHCP/networkd qualification.

- Include the original operator YAML in support-bundle v4 with targeted secret
  and public-address replacements, preserving comments, formatting and unknown
  fields. Correlate public addresses through per-bundle aliases across evidence;
  retain non-public addresses and other operational context. Fix nested tunnel
  PSK literal protection and record source changes and safe snapshot omissions.
- Persist local workload, HA-peer and IPsec transport routes through the verified
  DHCP router on supported Ubuntu/networkd gateways. Preserve these routes across
  renewal, restart and normal apply; replace blanket local-route deletion with
  exact ownership checks and repair.
- Admit ordinary RFC1918 remote summaries that strictly contain local ranges,
  retaining exact-prefix, contained-prefix and default-route exclusions. Gate
  runtime and workstation cloud effects on deployment-owned routing admission
  and settle exact predecessor route operations before package activation.
- Include sanitized underlay and routing-admission evidence in support bundles.
- Reject network reconfiguration when unmanaged IPv4/IPv6 routes or policy rules
  could be removed, including non-main tables and routes without an interface.
- Recognize underscore, hyphen and camelCase credential names in source YAML
  snapshots while preserving reference metadata and bounded text redaction.
- Release v0.6.8 waives live validation by explicit operator decision. Local and
  required CI checks remain required; earlier incomplete live coverage and
  unexplained packet loss remain limitations, not successful qualification.

## [nebius-vpngw-v0.6.7] - 2026-11-17

- Complete guarded HA asset retirement under the writer locks and retain pending
  removals across exact corrective release successors. Reject changed ownership
  evidence before replacing the predecessor journal.
- Exclude derived peer-channel observations from successful guest-probe counts
  when a support-bundle member is unreachable.
- Show animated repair progress immediately after confirmation, with the current
  stage, member, elapsed time and bounded worker/access wait updates. Preserve
  plain redirected output, one JSON result and interrupted-repair continuation.
  Share the repair display with canonical HA activation progress.
- Share the complete HA package predecessor contract between CLI approval and
  guest admission, fixing false guarded-install failures from omitted asset
  retirement evidence. Retain safe worker failure codes and prevent transport
  generation changes from consuming repeated unchanged automatic repairs.
- Reduce unit-test time by reusing real private-key parsing within individual
  enrollment/recovery tests and advancing a virtual clock through route-read
  retries. Preserve fresh keys, changed-input validation, production behavior,
  test selection and failure/recovery assertions. Document the exact benchmark
  selection and distinguish recorded snapshot evidence from later checks.
- Confirm support-bundle creation without routine bounded-history warnings;
  retain exact limits in the archive and warn for other collection gaps.
  Decode journal byte-array messages before redaction and project firewall
  rules independently within existing size limits to avoid false omissions.
- Clarify HA peer failure persistence as ten failed send attempts, including
  retries; distinguish healthy, failed and unknown activation peer checks while
  retaining historical diagnostics and the existing 30/300-second member limits.
- Show per-member activation wait conditions, elapsed/remaining allowance and
  total verification time, preserving quiet noninteractive and JSON output.
- Compare installed gateway releases before apply effects, including repair and
  replacement, while preserving exact interrupted package recovery.
- Admit settled initial-activation release successors and retire obsolete
  wheel-owned assets using frozen ownership evidence and existing fencing.
- Show release alignment and distinct operator SSH/peer mTLS observations in
  status; render healthy labels consistently in green.
- Retain typed safe checkpoint diagnostics in support bundles and clarify
  incomplete evidence and automatic, non-exhaustive credential redaction.
- Preserve the native gateway freshness verdict in archived peer-channel
  observations across log-collection delays while rejecting stale snapshots.
- Preserve fixed asset-retirement failure predicates in support bundles without
  exporting arbitrary error details.

- Keep installed wheel and frozen-binary help checks independent of terminal
  styling, with forced-color regression coverage.

## [nebius-vpngw-v0.6.6] - 2026-11-16

### Changed

- Make ordinary and HA apply resolve the installed CLI's exact deployment artifact
  automatically, with frozen editable builds, bundled standalone wheels and a
  verified release manifest. Retain immutable artifacts by digest.
- Admit bounded package upgrades through new operation identities after settling
  interrupted predecessors; retain original artifact pins and require review for
  expanded effects. Release changes do not require full repair.

- Rename `collect-logs` to `support-bundle` without a compatibility alias.
- Emit support-bundle schema v3 with durable coverage counts, typed journal
  error context, boot/invocation chronology, cloud-init stages, five resource
  intervals, pressure/OOM facts, managed listeners and disk/inode observations.
- Generate an offline summary, evidence index, bounded timeline and analysis
  guide from final retained evidence. Collection completeness does not imply
  gateway health or diagnostic sufficiency. Retain redacted ordinary journal and
  command text with explicit privacy limits.

### Fixed

- Redact quoted multiline command-line credentials across journal entries and
  stream reads, including multiple credential fields on the same line.
- Stop redacted text streams after an oversized line so discarded credential
  openers cannot expose later multiline content; report journal text limits.
- Preserve buffered startup stderr when sudo or Python exits during SSH upload,
  distinguish missing Python from sudo denial, and retain upload timeout causes.
- Use the latest classified peer-channel failure for the early activation gate.
- Show persistent peer failures and connectivity guidance during interrupted
  apply without replacing the exact operation's recovery action.
- Allow aggregate public status up to 90 seconds of the remaining support-bundle
  budget; preserve the five-minute total, guest-probe limits and archive reserve.
- Preserve multiline journal redaction across equal timestamps and clock rollback.
- Bound artifact provenance lookup to an isolated 30-second worker so stalled
  builds or downloads do not consume the live collector's overall deadline.
- Retain redacted SSH startup diagnostics on timeout and malformed output.
- Preserve IPsec child-SA counters when VICI returns an existing child name,
  instead of failing the collector with a duplicate-name exception.
- Drain SSH diagnostic output through EOF before accepting exit status, retaining
  completed records and avoiding premature stream-completion failures.
- Reuse normalized SSH key paths and existing operator identity for support
  collection, with stage-specific failure reporting and explicit guest coverage.
- Capture public status output, service status, host commands and bounded fixed
  log tails; retain completed evidence on timeout and rebuild text/report references
  after archive trimming.
- Preserve SSH across repair-owned reboots by archiving exact obsolete
  product-owned SSH ingress dependencies before replacing the ingress service.
  Preserve customer SSH configuration and reject modified product dependencies.
- Clarify the recovery order: normal apply, accessible-VM software repair, then
  an explicitly confirmed last-resort VM rebuild using destroy and fresh apply.
- Let fresh apply enroll managed SSH identities after verified destruction when
  retired private host keys are unavailable, with fresh absence checks and
  interruption-safe publication. Preserve explicit operator trust overrides.
- Convert exact legacy SSH receipts during apply with current VM/lifecycle proof
  and strict host verification; retain separate authenticated changed-key recovery.
- Preserve specific SSH failures and omit YAML-derived project/region selectors
  from recovery commands while retaining explicit overrides.

- Preserve validated package-worker digests and exact service names in support
  bundles, including prepared workers with no requests yet.
- Preserve journal omission accounting through projection and archive limits;
  retain failure landmarks ahead of routine historical events.
- Retain separately labelled first/latest apply failures, paired interface
  traffic/error/drop counters and exact package-request states in support bundles.
- Preserve exact activation predicates, cloud route next hops, source timestamps
  and omission counts in support bundles. Mark structural and journal limits,
  prioritize every gateway's current facts, and retain newest journal evidence
  during bounded collection and archive trimming.
- Prioritize unfinished package workers over terminal history and report bounded
  worker-history coverage instead of silently omitting older active operations.
- Include route-fix timer state and operating-system versions in support evidence.
- Allow fenced VM-HA activation verification five minutes per member before
  reporting operation-timeout, so slow post-repair convergence on small VM
  presets no longer aborts the apply mid-transaction; expired verification still
  leaves only exact-operation locked state that the same command resumes.
- Report an interrupted apply-owned managed-mTLS transaction in `status` as
  `managed-mtls-apply-interrupted` with a resume-the-apply action instead of the
  misleading `managed-mtls-transaction-conflict`, which now marks only foreign
  transactions.
- Run the required build during explicit release qualification and keep optional
  manual campaigns outside that mode; verify release lint through its required
  exact-commit qualification evidence.
- Identify the failed per-member HA activation predicate and retain the first
  failure through later timeouts. Expected apply fencing is no longer presented
  as the initiating activation failure; readiness and recovery checks remain.
- Explain selected deployment wheel versus installed CLI identity in
  `artifact-changed` recovery guidance and recommend evidence collection.

- Let proven zero-SPI kernel acquisition placeholders expire after scoped trap
  and policy teardown. These placeholders no longer block tunnel restoration,
  and cleanup never emits an SPI-based deletion for them.
- Batch static tunnel route activation under bounded ownership admission so
  repeated full authority observations per prefix cannot exhaust restoration.
  Retain native IKE recovery when replay proves policy and routes already restored.

### Added

- Add bounded `support-bundle` collection into a private ZIP with safe projections,
  redacted logs, artifact provenance and per-source completeness evidence.
  Existing gateways need no upgrade. Credentials and raw configuration are excluded;
  operational identifiers and unrecognized log text remain private evidence.
- Include this diagnostic capability in the explicitly approved v0.6.6 patch
  release exception to the usual minor-version policy for new capabilities.

- Verify exact-commit CI qualification before release publication, retaining
  final tagged package and artifact checks while excluding unrelated CI/Pages.

- Classify failed VM-HA peer heartbeat sends (timeout, refused, unreachable,
  tls, protocol) and publish peer send health additively in the agent status
  heartbeat section; `status` reports a persistently blocked peer endpoint as
  `peer-heartbeat-endpoint-unreachable` with the owning security-group fix
  (VM-to-VM TCP 9443) and failed peer TLS trust as `peer-heartbeat-tls-failure`
  with managed-mTLS guidance. Support bundles retain the new typed fields.
- Prove the peer heartbeat channel in a bounded `verify-peer-channel-node-N`
  gate before fenced activation verification, so a provably blocked endpoint
  fails the apply in seconds with its classified cause; a merely slow channel
  still falls through to the full fenced verification window. Document VM-to-VM
  TCP 9443 as a customer-owned security-group prerequisite.

## [nebius-vpngw-v0.6.5] - 2026-11-15

- Size the native qualification suite budget for its expanded case set and retain
  per-phase timings without changing individual recovery deadlines.
- Recheck shared dependency consumers before every full-repair Python install
  and resumed checkpoint, using the rebuilt distro parser independently of
  damaged local packages.

### Changed

- Refresh retained package handoffs and their checkpoint verifiers after approved
  HA Compute changes. Preserve operation receipts, exact member identity and SSH
  pins while avoiding stale pre-conversion resource revisions.
- Preserve known member-specific package-preparation reasons through nested HA
  recovery errors, including text/JSON repair guidance and pending observations.
- Preserve exit code 130 and interruption guidance when the inner deployment
  engine is interrupted during consolidated HA apply.
- Allow fresh apply after destroy to replace a completed guest selection only
  after verifying a new creation and clean guest state. Preserve its archived
  evidence and continue to reject unfinished or conflicting selections.
- Distinguish unavailable provider identity checks, timeouts, DNS errors and
  denied access from invalid runtime credentials. Unknown SDK failures retain
  an unknown-cause diagnostic and conditional repair guidance. Failed HA dry-runs
  no longer report that convergence effects may have started.
- Initialize canonical HA lock storage during approved Single-to-HA handoff,
  before package verification needs it. Preserve stopped-writer checks and
  reject unsafe directories or previously started controller state; activation
  retains ownership of certificates and checkpoints.
- Consolidate HA creation, reconciliation, verification and safe standby recovery
  under `apply`; remove the public `vm-ha` command without an alias. Add
  `--convert-to-ha`, conversion-only `--output`/`--force`, `--rotate-mtls`,
  `--standby-auto-healing`, and exact `--approve` support. Protected conversion
  provenance makes repeats using the original or generated YAML idempotent.
- Preserve one apply lock and terminal result, effective project/region selectors,
  early Single/HA repair admission, conditional repair guidance and separate local
  convergence/connectivity evidence. HA details are optional in the existing
  apply JSON result.

- Keep advisory VM-HA controller phase updates independent of heartbeat network
  sends, so publication cannot unnecessarily delay local-repair confirmation.
  Preserve draining and sample invalidation around dataplane health transitions
  and shutdown, along with the original repair and fencing deadlines.

- Prioritize HA component-repair verification over competing tunnel-selection
  observations. Keep two fresh confirmations, the original five-second deadline
  and its fencing reserve, preventing duplicate checks from needlessly forcing
  an otherwise recovered owner to fail over.

- Retry recognized temporary SSH status-read failures during same-owner HA
  preparation within its existing deadline. Recheck both members and exact
  ownership, retain immediate authentication and identity failures, and report
  unverified preparation clearly without retrying transfer requests.

- Apply the existing strictly-below-1% measured packet-loss criterion to new
  passive-VM restoration trials. Keep independent serving-owner, allocation,
  route and forwarding checks, complete phase observations, and earlier failed
  verdicts. Runtime behavior and separately scoped native zero-loss tests are
  unchanged.

- Let repair wait for normal service-manager shutdown within its existing guest
  request deadline. Preserve process, job and descendant checks so unresolved
  writers still prevent reconstruction.

- Allow missing-standby replacement after completed repair. Preserve repair
  receipts for activation authorization without comparing them to cloud resource
  identities. Continue rejecting changed serving VMs, disks, allocations and
  routes before replacement.

- Preserve the final VM-HA health-verification reason in text and JSON failures,
  with the immediate status/resume action and applicable `apply --repair`
  guidance, instead of reporting an unknown convergence error.

- Refresh the independent HA rearm controller's exact managed peer identity
  after standby replacement without restarting a capable serving owner. Reject
  changed peer fields and unresolved cloud operations before adopting a new
  Compute identity. Older owners require the existing approved upgrade path.

- Allow an approved missing-standby replacement after completed corrective
  recovery. Validate the replacement through its exact lifecycle transition,
  retaining prior recovery history and rejecting changed owner or audit bindings.
- Reobserve temporarily unavailable HA materialization within the original
  observation deadline. A busy routing writer no longer causes an immediate
  unclassified activation failure; persistent uncertainty stays pending with
  resume and repair guidance, without consuming a corrective attempt.
- Recognize ordinary ownership labels on an exact approved HA migration route.
  Recheck its identity, revision, allocation and target before planning; preserve
  rejection of foreign routes, changed predecessors and conflicting HA labels.
- Preserve verified ordinary route ownership during HA repair after interrupted
  conversion. Settle original route operations and persist their exact receipts
  in the new HA lifecycle before activation; retain writer exclusion and reject
  changed or foreign routes.
- Replan an empty HA route action when initial BGP readiness advances during
  verification. Keep the action pending without a completion receipt, then
  recheck current ownership and approved migration routes before effects.
  Preserve foreign-route conflicts and the existing operation deadline.
- Start native reauthentication traffic checks only after both replacement IKE
  sessions have authenticated and installed their expected ESP CHILD SAs. Keep
  the existing acquisition deadline and strict packet-loss assertions.
- Supply hardened HA lifecycle evidence during repair SSH admission for retained
  ordinary members after interrupted conversion. Preserve exact host identity
  and pins, and explain missing or changed authority before confirmation.
- Allow confirmed full repair to retire an interrupted HA package worker that
  is provably idle while holding deployment exclusion. Preserve original worker
  evidence and require exact process identity, settled requests and no executing
  children before releasing it. Keep active work intact and report unresolved
  ownership or process-control prerequisites with repair guidance.

- Preserve private managed certificate storage during ordinary repair so a later
  HA conversion can bootstrap its node identities. Retain writer-lock inodes,
  reject unsafe ownership and concurrent writers, and report certificate-storage
  permission failures with the applicable repair command.

- Resume interrupted ordinary-to-HA migrations without regenerating an already
  verified SSH provenance receipt after approved Compute changes. Preserve exact
  published pins, selected private identities, and current VM/lifecycle checks.
  Reattach unfinished package handoffs to their original reserved workers even
  when SSH publication is already complete, retaining the active lifecycle
  approval when subsequent Compute progress changes the preview digest.
  Explain genuine SSH bootstrap and package reservation conflicts with a specific
  reason, immediate action and conditional repair guidance.

- Keep the standby rearm service running when a Compute or allocation read
  fails, including a missing standby. Report a sanitized blocked reason and
  leave remaining recovery authority unchanged without submitting another Start.
  Completed operation settlement remains completed.

- Explain exhausted HA activation recovery and unchanged-correction refusals in
  `apply`, JSON results and regional child reports, with same-context
  repair guidance. Preserve the three-attempt limit and retained-operation
  authority even when the original failure was a timeout.

- Remove the project-local release script and maintainer README procedures; use the publish-release skill as the sole release entry point. Preserve shared Actions release ownership and move dispatch regressions into the skill suite.

### Added

- Reobserve regional barrier files that change during publication within the
  existing deadline, preserving exact invocation and receipt checks instead of
  failing a healthy child on a transient file read.
- Reject daemon or startup-configuration changes during policy loading after a
  restart, including retries following a failed passive reload. Keep forwarding
  fenced and do not publish successful materialization from raced runtime state.
- Retire an HA apply that failed before publishing its fresh lifecycle after
  verified destruction, matching its exact terminal checkpoint and uncreated
  members. Keep package, attachment and unfinished child authority checks.
- Start a clean HA deployment after verified destruction without carrying the old
  runtime apply-lock cycle or ordinary-route handoff into the new lifecycle.
  Keep exact retained public allocation checks and predecessor history.
- Keep recognized HTTP 52x gateway read failures inside the existing HA
  observation deadline instead of immediately restarting the controller and
  triggering failover. Preserve permanent and unclassified error handling,
  exact route ownership checks, and uncertain mutation reconciliation.
- Keep repair advice compatible with the CLI after an ordinary `apply --sa`
  failure: omit `--sa` from repair commands, explain the operator authentication
  prerequisite, and retain it for ordinary resume and fresh apply.
- Adapt selected reliability improvements identified in PR #250 by `jkwong888`:
  retry exact transient HA cloud reads within one deadline, preserve original
  promotion receipt timestamps on retry, and recover committed transfer cleanup
  without repeating effects or granting new restoration authority.
- Preserve BGP sessions during proven unchanged mixed BGP/Static passive
  materialization. Bind daemon reuse to private process and configuration evidence,
  avoid unnecessary netplan application, and require exact Static responder and
  session absence. Candidate Static preparation cannot be satisfied by BGP SAs.
- Require and verify both independent heartbeat modules in admitted HA wheels,
  including their archive records and correspondence to the selected CLI source.
  Include the cloud reader's canonical pagination dependency in streamed recovery
  so admission still works without a usable installed package.

- Bind the approved HA package parent before staging and guest reservation,
  and reject mutation of a reserved package plan. Keep ordinary route creation
  receipts out of cloud-resource identity comparisons while retaining route
  ownership validation. These fixes cover ordinary-to-HA conversion and resume.
- Use the remaining IAM observation deadline for delayed authorized-key readback,
  including reuse and planning, without replaying creation or accepting foreign
  keys. Preserve bounded route-handoff failure categories through shared recovery
  guidance. Add two-runtime reverse-failover regression coverage with separate
  durable ledgers and peer-created route successors.

- Include canonical route-plan and conversion readers in streamed admission so
  interrupted route transactions remain verifiable before package installation.
  Stream the selected route-owner lock implementation when inspecting older
  guests, with source-integrity checks and bounded stdin framing. Preserve
  deadline, concurrent-writer and exact route-ownership checks.

- Observe an accepted standby recovery through stable two-member authority
  before preparing its remaining VM-HA policy plan. Avoid treating normal Start
  completion as changed approval authority. Preserve strict locked rechecks;
  actual authority drift includes specific next-action and repair guidance.

- Keep observing an acknowledged standby rearm when Compute still reports
  Stopped but exact recovery progress is available. Preserve the original Start
  identity and deadline; report unavailable or expired observation as pending
  with resume and conditional repair guidance.

- Share sanitized `apply` recovery details across installed and module
  entry points, parsing, JSON and pair-child results. Preserve native exit codes,
  effective selectors and the authoritative converted HA configuration. Require
  established retained-VM ownership before offering conditional destroy/fresh-apply
  guidance for failed repair; destruction is always an explicit operator action.
  Preserve classified regional package causes and member identities without raw
  child exception text. Retain known dependency and guest failure predicates
  through preparation wrappers, with blocker-specific repair prerequisites.
  Classify malformed YAML, encoding, mapping, schema and file-read failures
  consistently before either command reaches deployment.
  Include repair guidance for conversion prerequisites, keep untrusted or
  unpublished candidates out of repair targets, and preserve distinct permission
  repair and conversion resume targets. Honor case-insensitive VM-HA JSON output
  on early parser failures as well as parsed commands.
  Report retained repair worker observation expiry as pending and blocked workers
  with specific reconciliation guidance, preserving their repair resume command
  without suggesting destruction.
  Replacement failure advice selects the canonical saved recovery bundle and
  preserves configuration, project and region instead of printing a second,
  incomplete resume command.
  For predecessor-settlement errors, explain that confirmed repair handles
  retirement itself; retain VM-ownership and accepted-request prerequisites
  without requiring a separate ordinary apply first.
- Reuse immutable dependency preparation within an invocation while refreshing
  authority and host observations. Observe semantic controller progress beyond
  the normal interruption target, reporting pending operations with resume advice.
- Admit reviewed ordinary successors after unused or completed child work is
  proven settled. Archive predecessor evidence, preserve route ownership and
  transfer held reservations without releasing runtime writers. Fresh deployment
  approval remains separate; dry-run and declined approval have no effects.
  Also admit retirement of a verified partial route plan; remaining
  unsubmitted route requests are never executed. Exclude all six local owners
  during ordinary and HA predecessor retirement.
  Reconcile lost VPN route acknowledgements under separate settlement approval,
  using original provider identities and independent readback without executing
  the obsolete suffix. Require the retained runtime-writer reservation and keep
  partial route-table conversion authority with its infrastructure owner.
  Add the corresponding reuse-only HA pre-host retirement path with completed
  prerequisite proof, fresh credential reuse intent and lifecycle archival.
  Retire untouched HA and ordinary provisioning plans only after excluding
  every child writer and proving no child authorization or package reservation
  was published; preserve completed historical owners and require fresh approval.
  Add separately approved settlement for changed HA generations after completed
  package work at a host-only activation checkpoint. Prove installed predecessor
  content, stop exact writers, archive worker and owner evidence, then require
  fresh deployment approval before changing generation locks or adoption receipts.
  Validate the exact predecessor or approved successor generation lock through
  the canonical reader; an absent generation is never a wildcard. Preserve an
  ended guest response as an unknown request outcome with resume and repair
  guidance instead of reporting an operator interruption.
  Keep corrective and settlement SSH reads within the existing operation budget
  while native package locks are busy, and refuse submission after its deadline.
  Add separately approved credential-only predecessor settlement. Reconcile
  submitted IAM requests with their original identities, retain the selected key,
  pair interrupted local key metadata, and archive the verified partial graph
  before requiring fresh approval for its remaining desired actions.
  Settle ordinary infrastructure prefixes before any VM creation request, with
  independent VM-absence and prerequisite checks. Preserve creation receipts and
  require the newly approved plan to reuse every retained resource, including
  exact unattached boot disks; never execute the obsolete remainder.
  Settle submitted ordinary Security Group updates using their original requests,
  full Compute readback and exact guest identity before separately retiring the
  parent. Retain SSH pins and untouched member updates. Archive conclusively
  rejected single-attempt requests only after independent no-effect proof.
  Add separately approved attachment-only HA settlement for the retained
  generation. Verify original guest gates, ownership continuity and allocation
  ownership; release the owner gate before the standby lock and verify HA health.
  Reject uncertain owner requests with revision or specification drift before
  replay, preserving both members' exact prepared ownership continuity.
  Preserve release receipts across interruptions and require new plan approval.
  Admit combined HA commands only after their preceding runtime and prerequisite
  owners are independently verified complete. Recheck installed package bytes,
  dependencies, assets and native worker completion before releasing guest gates.
  Preserve lifecycle recovery for combined commands whose attachment stage has
  not started, including interrupted upgrade recovery with unused attachments.
  Keep partial VM creation, route-table conversion and changed-generation
  attachment work blocked where owner settlement cannot be proven.
  Final-candidate live qualification remains incomplete.

- Add confirmed `apply --repair` and `pair apply --repair` to reconstruct the
  managed software stack on retained Ubuntu gateway VMs. Repair replaces native
  and Python packages even at the same version, resets obsolete product state,
  and resumes through independent boot inhibition and retained-resource receipts.
  It retains VM, disk, IP and SSH identities, requires no manual digest, and does
  not support `--dry-run`. HA BGP and the complete live release qualification
  matrix remain required before release.
  Preserve failed cloud receipts while allowing fresh confirmed retry requests;
  restore and remove preceding repair quarantine before a changed-release rebuild.
  Inhibit the observed HA non-owner first and verify timer quiescence using its
  native activation properties rather than service-only PID and cgroup fields.
  Keep exact SSH identity valid across repair-owned Compute updates and admit
  stopped ordinary gateways without requiring SSH before their isolated boot.
  Retry transient SSH negotiation failures during boot readiness without hiding
  identity, authentication or guest admission errors.
  Preserve typed transport failures across the shared SSH request boundary so
  boot-time socket timeouts receive the same bounded retry.
  Verify repair guards against systemd's canonical owned service identity when
  an installed strongSwan alias is retained during interrupted-work settlement.
  Include the complete independent repair bootstrap source in standalone builds.
  Create every private repair storage directory with private permissions and
  recover readable, safely owned archive directories during guest succession.
  Bind HA activation to its canonical operation identity derived from the repair
  execution and confirmed intent, preserving exact lock and startup authority.
  Recreate deployed service units and helper scripts from the selected wheel,
  using the normal deployment asset catalog, and verify their bytes and modes
  before allowing activation.
  Tolerate malformed transaction fields in obsolete lifecycle journals while
  preserving settlement of recognizable accepted cloud operations.
  Wait for an active guest package writer when resuming an interrupted repair;
  temporary deployment-lock contention is distinct from failed verification.
  Settle ordinary route-table copies without treating copied default or unrelated
  routes as gateway-owned routes or requiring a gateway instance index for them.
  Admit the canonical repair boot guard during ordinary activation after checking
  its exact files, repair identity and effective service startup conditions.
  Stream that verifier independently of the installed gateway package.
  Repair has no overall outage limit; retain bounded individual requests and
  resumable work. Document explicit destroy then same-YAML apply as the last
  resort for irrecoverable VM-local failures, with teardown qualification pending.
  Accept empty or already settled ordinary route ledgers during reconstruction.
  Preflight the controller dependency resolver only when new resolution is needed;
  retained staged or installed repair work resumes without it.
  Integrate repair settlement into explicit destroy: fence exact Compute targets
  without guest SSH, clean only receipt-owned quarantine, and retire repair state
  after verified destruction. Resume interrupted retirement with the original
  destruction plan, preserve completed repair history after supported VM
  replacement, and retain native resource authority across lifecycle reset.
  Recover retired standby-disk ownership from connected native repair history
  when planning explicit destruction. Preserve exact deployment and provider
  checks without restoring obsolete runtime state or adopting disks by name.
  Offer explicit destroy and same-YAML apply guidance for retained-VM blockers;
  never delete automatically or promise replacement fixes external dependencies.

### Fixed

- Allow host-only recovery and changed-intent replanning after a completed
  standby replacement. Validate and retain connected ownership history without
  treating it as active replacement work; keep incomplete history, identity
  drift and unfinished replacement blocked with actionable repair guidance.
- Preserve exact standby-replacement ownership through subsequent normal apply
  transactions. Keep prior disks discoverable for explicit destruction after
  repair, without replaying old actions or adopting resources by name. Reject
  successors that remove or change the recorded ownership.
- Stop maintenance timers and their workers before the HA controller during
  changed-intent settlement. Prevent scheduled route maintenance from cancelling
  the accepted controller stop through FRR/strongSwan dependencies; preserve
  original service receipts, writer exclusion and separate successor approval.

- Defer the ordinary route timer to repair completion while its verified repair
  guard remains active. Start and verify it after releasing that guard, avoiding
  a final-verification failure caused by repair's own startup inhibition.

- Restore the repair package-start policy before planning ordinary activation.
  Keep service startup inhibited until activation and preserve a resumed ordinary
  transaction's own policy, avoiding rejection of repair's own policy change.

- Report unavailable signed Ubuntu repository metadata as a package-source
  prerequisite, with DNS and outbound-access guidance, instead of a generic
  repair verification-receipt failure. Repository authentication remains required.

- Scope apply package checks to current and proposed VPNGW dependencies, keeping
  shared-consumer conflict checks immediately before installation. Preserve
  specific preparation causes and recovery guidance through VM-HA convergence.
  Keep package-start policy payloads in protected guest rollback state and use
  digest-only identities in deployment plans. Remove unused CLI impersonation
  from managed HA credential reconciliation; keep the selected operator
  authentication through provisioning and independently verify runtime keys.

- Wait within a bounded observation window for positively identified transient
  systemd work, refreshing the complete observation and rejecting late results.
  A healthy verified VM-HA no-op accepts a surplus approval token. Interactive
  recovery derives its engine approval from the one confirmed current plan.
  Report changed interrupted activation intent before presenting an exact-resume
  plan or modifying credentials, with explicit repair guidance.

- Keep kernel policy identities consistent between trap acquisition and direct
  IPsec initiation when peers narrow traffic selectors. Reserve a separate
  dynamic allocation range, preserve rekey and reauthentication overlap, and
  refuse to load connections after an unproven strongSwan restart.

- Recover managed credential enrollment from temporarily empty authorized-key
  readback after successful creation. Bound fresh reads by one observation
  deadline, retain the original operation and selected key on interruption,
  and reject conflicting identity without repeating IAM mutations.

- Preserve the original HA local repair deadline during subsequent verification.
  Bound nested tunnel, cloud and local reads to its remaining allowance and
  physically fence forwarding before ordinary teardown can wait for a lock.
  Retain the consumed attempt, the one-second fencing reserve and strict cloud
  ownership gates; completed repairs do not inherit an expired deadline.

- Recover ordinary activation from brief routing-lock contention during initial
  inspection and runtime route handoff. Wait within existing deadlines, refresh
  inspection evidence and admit each handoff effect once. Preserve nonblocking
  periodic writers, exclusive operation guards and unknown-outcome refusal.

- Preserve fresh HA heartbeat readiness when the controller retires an already
  confirmed repair record after sixty healthy seconds. Validate checkpoint state
  before excluding completed bookkeeping from the sample identity; retain exact
  pending-effect, unconfirmed-repair, ownership and fencing guards.

- Resume accepted cloud operations through their originating Nebius service,
  preventing generic endpoint errors from blocking provisioning and replacement.
  Bind HA operation reads to Compute or VPC Route and reject mismatched identities.
  Preserve original receipts, idempotency, private bootstrap data and repair limits.

- Keep unknown candidate health pending during tunnel selection instead of
  restoring a failed path while probe health is still stabilizing. Confirmed
  failure still selects fallback, and the original request expiry still bounds
  waiting and cleanup for Static and BGP.

- Include native verification time in tunnel-selection deadlines. A slow
  Static or BGP observation cannot complete an expired selection; the same
  operation restores policy without renewing its deadline.

- Publish accepted HA peer heartbeats and their replay boundary under one store
  lock, preventing transient missing policy evidence during successful receive.
  Preserve exact identity, sequence, freshness and interrupted-write refusal.
  Retain the running receiver's replay floor across failed publication, later
  peer reboots and replay-file loss without accepting incomplete publication.

- Correct native BGP restart qualification to verify normal-policy restoration
  after request expiry, with explicit delayed-request coverage. Keep the
  original product deadline and process limit; bound cleanup observation
  separately and reject pending cleanup or late selection success.
  Distinguish native completion from delayed readback, with regression coverage
  that retains the original completion deadline.
  Start delayed-readback coverage at durable admission before the first effect,
  avoiding a redundant fixture policy application and rewind within that deadline.

- Preserve the action-owned HA boot guard during routine active status
  publication, so bounded daemon recovery retains the exact identity proof.
  Exercise the service-loop publication in both unit and native crash coverage.
  Align standalone native reload fixtures with the canonical proof callbacks,
  complete guard identity and managed XFRM interface prerequisites.

- Remove exactly scoped kernel SAs and policies forgotten by a crashed HA
  daemon before the existing bounded configuration reload. Preserve surviving
  sessions, rekey overlaps, passive fencing and the original repair allowance;
  incomplete evidence, changed authority or deadline expiry prevent loading.
  Recheck cloud authority before reload and retain the consumed passive attempt
  when its work deadline expires with forwarding independently proved fenced.
  Revoke lower-precedence traps before negotiated policies and SAs, reject
  changed cleanup plans, and preserve completed-attempt receipts at deadline
  expiry. Cover Static and BGP crash reload in the native qualification lane.

- Accept unchanged current-format checkpoints in package qualification without
  requiring a conversion receipt that the product correctly does not create.
  Keep checkpoint validation and conversion-evidence checks strict. Refresh the
  frozen four-release package matrix to include the published 0.6.4 predecessor.
  Verify unchanged service assets across an interrupted wheel install, including
  predecessors whose assets already match the candidate, instead of assuming
  that every upgrade must change their bytes. Keep the interruption-hook unit
  fixture aligned with the composed observer and its asset receipt.

- Persist paired regional apply outcomes and readiness as plain JSON values.
  Preserve failed and pending child reports without a secondary journal-type
  error; keep exact child receipts and the existing resume authority.

- Preserve an exact current-boot local passive intent during corrective HA
  recovery, using the same admission checks as upgrade recovery. Keep the
  original checkpoint and operation for controller replay under the current
  fence; competing, stale or foreign controller work remains blocked.

- Keep installed-source fingerprint limits separate from authority-record limits
  in HA recovery inspection, so a larger CLI module cannot block recovery.
  Configuration and journal limits and no-symlink checks remain enforced.

- Allow guarded corrective HA apply after completed package installation fails
  during member activation, before owner release. Bind a fresh package proposal
  to the exact prior journals, preserve their original phases, and reserve the
  successor before replacing the native transaction. Keep package exclusion,
  current fencing, exact new locks and interruption-safe replay; partial package
  or release work and foreign predecessors remain blocked.
  Restore the original operator startup policy after successful activation,
  without retaining temporary package inhibition as permanent policy.

- Admit later HA activation with validated, completed standby-restoration history.
  Preserve the history and exact promotion-receipt proof, bind it to the installed
  cluster, allocation and member pair, and retain current lock, configuration and
  boot-fence checks. Active, blocked, malformed and foreign restoration evidence
  still prevents activation; no history deletion or repair-budget reset is used.

- Defer HA tunnel work when its authority read is unavailable, preserving pending
  intent and repair budgets. The main controller still obtains fresh ownership
  evidence and retains its fail-closed handling of unavailable authority.

## [nebius-vpngw-v0.6.4] - 2026-11-09

### Fixed

- Preserve bounded, value-free package-staging diagnostics in historical upgrade
  test failures without changing the product transport or retrying its effects.
  Retain native-service CI reports and logs with separate artifacts per attempt.
- Verify paired HA readiness against the exact installed configuration rendered
  with validated lifecycle and credential bindings. Keep both-member identity,
  ownership and encrypted-route checks mandatory.
- Refuse a rejected HA owner attachment retry during planning when its prepared
  revision or specification changed. Preserve existing inhibition and receipts;
  unchanged-owner and nonowner request recovery remain available.

- Bind Python package checkpoints to the complete admitted manifest, including
  HA parent and command approval. A new operation no longer reuses a stale
  completed checkpoint after an intervening same-wheel installation changes
  pip provenance. Preserve exact metadata checks, same-operation continuation,
  immutable previous checkpoints and existing repair limits. Focused Static/BGP
  recovery and restoration trials plus native package checks cover this repair.
  Final traffic uses an explicitly authorized campaign-only UDP allowance;
  Static's original strict failure is preserved and normal criteria are unchanged.

- Preserve uncertain HA activation outcomes when SSH returns an empty, truncated
  or invalid reply, EOF, or no exit status. Read back exact completion before any
  correction; classify unreadable inspections as pending without spending a
  repair attempt. Preserve guest refusals and separate first/latest diagnostics.
  Persist verified initial completion after exact readback, retaining fresh
  checks on resume and unchanged corrective-attempt accounting.

- Prepare exact SSH client authentication and both approved package plans before
  parallel HA package workers start. This removes a captured macOS deadlock
  between worker-side key-validation subprocess creation and command-owned gRPC
  reads. Reject changed prepared identities without lazy key discovery; retain
  fresh cloud evidence, host-key pins, fencing and package repair accounting.

- Allow a guarded repaired-artifact preview to plan its new package closure
  without reusing the failed artifact's reservation or lifecycle resume parent.
  Preserve the prior command
  history, exact same-artifact resume, native pending-work checks and separate
  disruption approval before any successor effects.

- Recover classified transient HA Compute authority reads within the same
  operation and a cumulative authentication, dispatch, Compute and SSH deadline.
  Preserve mandatory identity and fencing checks, command-thread SDK ownership,
  existing cloud receipts and the separate three-repair allowance. Report missing
  authority as pending in `apply` and `vm-ha`; distinguish unknown completion
  from a proven local fault and retain first and latest diagnostics separately.
  Accepted package work remains supervised beyond observation deadlines.
  Preserve interrupted owner-unlock continuation from exact current-boot fencing
  and healthy native state without restarting services or rewriting configuration.

- Honor the exact operator SSH override in network readiness, bootstrap health,
  and existing HA member preflight when no bootstrap public key is configured.
  Do not combine the selected identity with the original local private-key path.

- Allow exact owned Python caches to refresh their timestamp headers between
  package staging and installation. Preserve source/code/permission checks and
  immutable recovery checkpoints so safe HA activation is not blocked by a
  normal cache regeneration.
- Recognize completed Python package checkpoints after verified owned caches
  regenerate from unchanged target source. Validate executable code even for
  exact recorded cache bytes; preserve foreign-file refusal and avoid reinstalling
  completed distributions or refreshing their checkpoints.

- Retire obsolete pending HA apply admission after verified destruction, including
  exact absent targets from an earlier incarnation. Preserve command, reservation,
  diagnostic, and recovery history so same-config recreation cannot inherit an old
  package worker; unresolved child effects remain blocked.

- Continue an approved HA package phase that authoritative observation proves
  was never submitted, including interrupted apply and partial pair preparation.
  Preserve exact admission, peer fencing, writer exclusion and the shared repair
  allowance; unknown state and unchanged failed repairs remain blocked.

- Make projected and installed Python package permissions independent of the
  observer's file-creation mask. Use the same child-only mask for pip staging
  and installation while preserving exact verification and protected state.

- Treat both HA activation progress and normal-upgrade traffic interruption as
  120-second soft targets. Report measured overruns separately; elapsed time
  alone does not fail qualification or cancel admitted work. Preserve earlier
  trial outcomes under their original criteria and retain correctness, fencing,
  steady-state loss and workload evidence requirements.

- Bind historical product-wheel interruption to the canonical offline installation
  of the exact product wheel. Exclude dependency and projection installs, and
  report expected versus observed process exits when injection is missed.

- Retire obsolete Python distribution metadata directories during exact package
  installation and restoration. Reject foreign directory contents before mutation,
  preserve shared import directories, and require obsolete metadata absence before
  accepting a completed installation. Persist recreated directory entries during
  interrupted-install recovery.

- Repair unit regressions after activation recovery and prerequisite composition:
  align capability and artifact checks, isolate ordinary rotation fixtures, and
  prove cancellation reaches confirmation. Restore actionable controller-evidence
  diagnostics and the ordinary rotation availability note without extending that
  assurance to prerequisite upgrades.

- Continue safely recoverable HA package failures through the existing exact
  transaction: supervise admitted phases independently of SSH, retain inhibition
  on disconnect, and reattach before any later activation. Use phase-aware offline
  native package continuation and prospective Python file checkpoints, including
  verified generated bytecode. Unknown/shared files and changed authority block.
- Share three corrective attempts across both members, conversion and composed
  recovery entrypoints. Treat 120 seconds as a soft progress target; never cancel
  or overlap accepted package work because of elapsed time. Retain current-boot
  fencing, independent prepared-state verification and native observation bounds.
- Preserve artifact-recovery admission after its owner capability changes and
  resume conversion after publication or a lost completion reply. Unsupported
  recovery policy versions fail explicitly before effects.
- Compose capability prerequisite upgrades with `vm-ha --rotate-mtls` and
  `--standby-auto-healing enabled` under one approval and writer lock. Bind
  continuation to the completed prerequisite, exact rotation intent and policy
  predecessor. Generic apply remains blocked inside an inhibited rotation.

- Allow exact VM-HA destruction after a corrective upgrade. Retained corrective
  authority history no longer causes the lifecycle validator to reject a valid
  destroy transaction; predecessor and resource identity checks remain enforced.

- Make native BGP coverage qualification assert the same complete readiness
  sample that satisfied its expected route condition. Ignore unknown and
  unrelated transitional evidence, retain full owner-driver diagnostics, and
  preserve the original observation and subprocess deadlines.

- Show later activation observations alongside the preserved first failure in
  text diagnostics, so an initial lock observation does not hide the later blocker.
  Distinguish well-formed status awaiting convergence from malformed evidence.

- Resume a completed same-operation HA writer stop through fresh fenced native
  readback instead of waiting for the stopped controller's status acknowledgement.
  Preserve exact configuration, boot, locks and pending controller intent; an
  uncertain stop or conflicting writer still blocks package continuation.
- Retain an initial activation failure when a later observation is unavailable.
  Report package timeout boundaries and preserve typed pending or blocked
  authority errors through command diagnostics without replaying package work.

- Let the owner-authorized BGP origination phase install missing destination
  protection while forwarding is fenced. Preserve initial and replay authority
  checks and require successful protection installation before advertisements.

- Distinguish unavailable Compute authority observations from confirmed identity
  drift during HA SSH preflight. Preserve the first typed read failure through
  package and apply diagnostics while retaining fresh identity checks and fencing.

- Read the controller's nested origination readiness evidence at the paired
  BGP startup barrier. Accept an authorized originating owner before remote
  routes converge; reject missing, malformed or false readiness evidence.

- Preserve the first guarded HA package step and a safe error category through
  CLI wrappers, JSON reports and apply journals. Retain member identification
  without exposing remote exception text or changing execution, deadlines,
  retries, fencing or activation authority.

- Verify effective VM-HA workload route-table attachments, including inherited
  default tables with exact network identity and exclusive subnet consumption.
  Reject stale effective attachments even when the configured table still matches;
  missing cloud evidence cannot authorize routing.

- Add `pair create-config`, `pair apply` and `pair status` over the existing
  deployment owners, with private persistent credentials, reciprocal Static/BGP
  paths for every owner combination, and distinct regional ASNs. Prepare both
  regional networks before endpoint binding, and coordinate both child preparation
  and owner-unlock phases before convergence waits. Bind interrupted work to its
  original artifact and preserve workload connectivity as unknown until measured.
  Reuse the exact composed credential approval for unattended regional children;
  preserve the first readiness failure and tolerate atomic progress updates.
  Discard seed probes tied to replaced tunnel names when generating new paths.
  Persist optional `--profile-a` and `--profile-b` operator profiles with pair
  intent and select each for every regional command. Explicit profiles exclude
  inherited access tokens; missing credentials fail through ordinary auth owners.

- Share health-based Static selection across Single-VM and VM-HA, retain
  responder-ready owner alternatives, reject ambiguous destination ownership,
  and require 60 seconds of continuous preferred-path health for automatic
  tunnel failback. Preserve manual overrides, recovery budgets and protected
  destinations when evidence is unknown or no usable path remains.
  During fenced activation, temporarily unload unselected paths to remove stale
  kernel objects before restoring responder readiness. Loaded responder
  configuration alone does not prove that kernel SAs belong to the current daemon.
  Honor configured encrypted probe targets during preferred-path recovery;
  managed peers need not answer a synthetic inner tunnel address. Preserve
  probe hysteresis, authority checks and backup workload routes. Move the
  pre-adoption HA probe field to shared `gateway.tunnel_probes`, with one
  validator and runtime path for Single-VM and HA.
  Align the operator matrix and routing reference with shared Static/BGP
  selection; remove obsolete cold-owner, neighbor-shutdown and symmetric-routing
  guarantees while retaining historical verification records.

- Add an explicit owner-authorized, forwarding-fenced BGP origination phase.
  Preserve ownership, required-prefix, encrypted-route and independent cloud
  readback gates. Retain the first activation failure and distinguish unavailable
  policy evidence from malformed configuration. The historical customer cause
  remains unproven.
  Unavailable passive import-policy evidence blocks origination preparation.
  Reconcile failed saved BGP selections during fenced origination, then revoke
  and prepare changed policy through the controller before forwarding resumes.
  Preserve the operation identity and original recovery deadline.

- Extend the existing Single-VM agent with bounded BGP route reconciliation and
  three complete absence observations before owned-route withdrawal. Publish an
  exact runtime binding, recover existing credentials through pinned authenticated
  access, and coordinate apply, manual routes and replacement through durable
  guest reservations. Replacement also enrolls a first runtime writer for older
  Single-VM BGP sources and preserves exact credential recovery after enrollment.
  Fresh provisioning reports workload connectivity as unknown. Retain withdrawn
  BGP destinations in plaintext-drop protection while ending their optional
  routing obligations; explicit required prefixes and unknown-evidence gates
  remain enforced.

- Reserve an installed ordinary route writer before ordinary-to-HA package
  handoff and reject unsettled cloud operations before conversion. Carry exact
  creation receipts into the HA approval so hashed ordinary route names retain
  ownership only while their full cloud snapshot matches. Keep migration
  and Single-VM qualification separate from installed-writer replacement
  regression coverage. Complete the writer retirement under the HA activation
  lock, and compose ordinary route publication after verified HA removal.
  Cardinality changes also retire runtime ownership durably while retaining
  credentials and route receipts for a later reviewed Single-VM handoff.

- Select native and historical package qualification with `--topology
  ha|ordinary|all`, defaulting to `all`, and account explicitly for expected cases.
  Retain full transition diagnostics for passed and failed restart trials without
  enlarging the original recovery window; retrieve reports through the running container because `docker cp`
  cannot read the fixture's tmpfs. Complete HA, Single-VM, mixed-topology and
  migration qualification as separate gates in the full release campaign. Enforce the selected container
  platform, bounded CPU/memory/process use and private, non-overwritten evidence.
  Record immutable image, dependency and collected-case identities before trials.

- Accept release wheels whose packaged README exceeds 256 KiB while retaining
  a bounded metadata read and exact content-record checks. Exercise the built
  wheel through the same VM-HA artifact validator used by `apply`.

- Bound the retained HA writer-stop result wait while draining both SSH output
  streams; close the exact connection if command acknowledgement stalls.
  Keep uncertain remote outcomes fenced. Bound status fetches and
  polling sleeps by the remaining verification deadline and reject late success.
  Traffic interruption and total upgrade duration remain separate measurements.

- Preserve the serving HA owner's forwarding during Security Group attachment
  updates while inhibiting the passive member and concurrent ownership changes.
  Resume interrupted inhibition release from exact receipts without repeating
  cloud writes or masking a failed health check with reinhibition errors.
  Bind an attachment-only Compute revision advance to an exact prepared spec
  transition on both members, preserving established route and rearm authority
  without restarting VPN services. Reject unrelated spec changes and revision
  gaps; retain raw revisions for cloud writes and ownership-transfer fencing.
  Validate current-boot continuity against the controller's published
  `guard_boot_id`; reject missing or stale guard evidence. Exercise the real
  status publisher and emitted guest preparation script in regression tests.

- Repeat every historical container package preparation with the same saved
  request and independently verify identical payloads, dependencies and assets,
  retained recovery authority and startup inhibition. Record permitted execution
  metadata changes; mutation-free full-apply checks remain on live VMs.

- Initialize canonical writer lock storage before package preparation on fresh
  and replacement HA members. Preserve startup inhibition, reject unsafe state
  directories and existing startup evidence, and leave identity and checkpoint
  creation to their activation owners.

- Reuse published default SSH host keys during read-only HA enrollment validation
  without requiring an environment override. Reject missing or mismatched keys
  without generating or replacing an identity.

- Keep fresh HA disruption approvals stable across preview and execution by
  binding planned SSH key generation to its deployment scope and targets.
  Continue binding existing SSH identities to their exact trust receipts.

- Reuse verified predecessor images in the historical package matrix while
  starting a fresh container for each case. Bind image IDs to authentic source
  wheel hashes and recheck installed files and dependency inventories before
  fixture setup.

- Poll controller-owned HA passive materialization every second under a
  60-second monotonic deadline, including observation time. Keep the readiness
  predicate and all activation and forwarding gates unchanged.

- Normalize the effective region before computing HA generation identities,
  keeping unchanged apply and its nested status inspection consistent. Defer
  tunnel processing while apply owns the generation transition, preventing a
  recursive rearm-lock failure during controller startup.

- Shorten retained HA package preparation by overlapping the two member installs
  only after both exact locks, quiescence and stopped-writer fences are proven.
  Isolate transports, serialize shared SSH-agent authentication and settle both
  workers before activation or failure. Reverify staged artifacts without
  retransmitting identical wheel bytes; publish the current full manifest.

- Keep fresh SSH cloud and lifecycle evidence checks on the owning command
  thread during parallel HA package preparation. This prevents concurrent use
  of the shared synchronous cloud client from stranding an upgrade before
  activation. Preserve per-connection identity validation and drain both workers
  on errors or interruption, including interruption during queue handoff.

- Admit the exact agent service ordering installed by releases 0.6.0-0.6.3
  during ordinary and HA package migration to charon-systemd. Keep unknown
  administrator overrides blocked, and exercise the same predecessor admission
  in the historical container lane.

- Compose fresh HA, SingleVM-to-HA migration and missing-standby replacement
  with command-bound credential and SSH prerequisites. Preserve original member
  creation receipts and selected package hashes across interrupted applies;
  archive predecessor command authority when starting a replacement.

- Split upgrade qualification into authentic historical package trials in
  isolated Ubuntu 24.04 containers and latest-stable live upgrades across
  SingleVM/VM-HA Static/BGP. Package trials do not establish connectivity,
  forwarding, unchanged full applies, or upgrade traffic interruption.

- Add command-bound managed credential enrollment receipts for HA prerequisites.
  Preserve selected keys, exact IAM requests and operation identities across lost
  replies and interrupted local publication. Keep keys and tokens out of journals;
  reject replaced identities and grants outside the reviewed project scope.

- Preserve SDK-unknown Compute specification fields when recovering attachment
  and replacement updates. Reconstruct only the original approved request and
  reject changed opaque fields without journaling private bootstrap data.

- Preserve full approved route requests through private-table copying and lost
  replies, including cloud fields unknown to the installed SDK. Validate the
  readable review against the binary request and retain original subnet revisions.

- Preserve default egress routes during reviewed private route-table copies.
  Distinguish their next hop from allocation-backed VPN routes, reject incomplete
  next hops, and retain shared-table and unrelated-subnet protection.

- Compare provisioning readbacks using documented subnet/allocation defaults and resource
  intent. Preserve exact cloud request bytes and update revisions while ignoring
  only provider revision and update-time bookkeeping in observation snapshots.
  Changed specifications, labels, ownership and unknown fields remain blocking.

- Compose fresh ordinary provisioning into the reviewed `apply` transaction.
  Bind SSH publication, exact cloud creation receipts, new-guest package selection
  and managed routes to the same command. Resume the original keys, image,
  requests and package closure; stage every member before activation.

- Stage every ordinary member's exact native and Python payloads before the
  first guest activation. Reject unapproved or changed artifacts and inexact
  staging receipts; unchanged apply skips staging entirely.

- Resume an interrupted SSH trust publication only from its original or exact
  intended receipt and known-hosts bytes. Preserve the selected private host
  identities and reject unrelated changes at either file boundary.

- Distinguish stale ordinary apply observations, local runtime drift, and failed
  verification receipts with closed diagnostic codes. Arbitrary guest exceptions
  and command output remain excluded from customer-facing errors.

- Preserve complete network metadata and specifications when extending the
  gateway address pool or attaching its route table. Require an exact project
  identity and positive resource revision; retain labels and newer API fields.
  Share pure subnet and Compute request builders with provisioning planning.

- Observe short ordinary maintenance jobs through bounded settlement during
  attachment access verification. Preserve the original deadline and pending-operation
  checks without cancelling jobs or restarting services; stream the same observer
  when inspecting older guest packages.

- Refresh pinned SSH cloud evidence after a settled Security Group update.
  Require exact full-request readback and unchanged host keys and targets before
  verifying access; reject unrelated or concurrent Compute changes.
  Preserve newer API metadata fields during exact request reconstruction, including
  replay after a lost submission reply, without changing the approved request hash.

- Defer new gateway SSH host-key persistence until explicit trust publication.
  Planning uses ephemeral candidates with stable generation-intent approval;
  publication preserves the exact chosen key and rejects conflicting writers.

- Show ordinary apply route scope before approval: configured BGP peers,
  destination restrictions, prefix limits, local/VPC exclusions, and exact
  route-table copies and subnet reassignments.

- Start ordinary route maintenance only after native upgrade verification releases
  package inhibition, avoiding a false activation failure from systemd's timer guard.

- Fix ordinary apply route planning for schema-validated Static and BGP modes,
  preserving per-connection overrides of the default routing mode.

- Include retained-pair peer preparation and continuation in the durable apply
  envelope. Verify repeated preparation without native or journal mutations;
  retain distinct prepared and ACTIVE receipts, exact original package intent
  and the reviewed continuation identity across interrupted metadata writes.

- Add reviewed attachment request successors after a proven no-effect cloud
  rejection. Preserve the original command and HA inhibition, archive the rejected
  request, and require a new approval and exact resource proof before dispatch.
  Record mutation submissions explicitly and disable hidden transport retries so
  rejection after an uncertain replay cannot be mistaken for no effects.

- Verify an already preferred HA tunnel selection without suspending or
  reactivating native sessions. Preserve two-observation health confirmation,
  current active-owner authority and the original recovery budget.

- Add optional `apply --output-format json`, separating configuration, runtime,
  authority and connectivity evidence from command outcome. Preserve text output
  and exit codes; retain unknown health and inhibition on incomplete execution.
  Project current command receipts without reusing historical completion.

- Retain ordinary gateway package manifests before the first guest effect.
  Resume the approved native and Python package set after an early interruption;
  finished guest receipts verify without downloading or reinstalling dependencies.

- Preserve approved HA package manifests before the first lifecycle checkpoint.
  Resume early interruption with the exact lifecycle operation, native package
  plan and hash-verified dependency wheels, without resolving new versions.
  Reject conflicting native receipts and changed lifecycle authority.

- Compose retained HA runtime and attachment apply under one durable command.
  Resume attachment failure after activation without repeating runtime work.
  Give each new repair its own execution identity and cloud request keys.
  Preserve reviewed corrective and upgrade-artifact recovery through archived
  parent successors; only unused attachment preludes can follow a new artifact.

- Record successful peer-rotation preparation with fresh passive guard evidence.
  Permit retained HA pairs to continue through normally approved apply, preserving
  preparation history and exact continuation authority across interruption.
  Require attachment reconciliation before peer preparation.

- Bind HA attachment-only apply to its original command scope before the child
  starts. Settle a lost final reply from completed child receipts and fresh
  readback; prevent attachment approval from authorizing new HA runtime work.

- Include staged VM replacement in the apply command envelope, with fresh
  terminal service and cleanup verification. Resume older copies of the same
  recovery bundle using compatible newer local receipts, reject conflicting
  histories, and archive prior state before importing newer progress. Completed
  HA resume verifies the validated lifecycle before restoring a missing sidecar;
  repeated completion checks do not rerun cloud or guest effects.

- Include owned VPC routes in existing ordinary gateway apply. Share exact route
  creation receipts, preserved BGP destination intent and bounded cloud operations
  with `add-routes-local` and VM replacement. Preserve matching external routes
  without adoption. Copy default/shared tables before exact subnet attachment;
  retain source tables and unrelated routes. Summarization verifies new coverage
  before retiring specifics, and swap rollback files use post-cutover revisions.
  Resume lost table, route and attachment replies without duplicate effects.

- Allow an admitted corrective HA artifact to replace an attachment prelude only
  when it has no operations, locks or guest effects. Archive the exact predecessor
  and bind the new artifact and unchanged attachment scope to fresh approval.

- Persist ordinary apply's original per-step effect scope before guest and
  attachment changes. Resume unattempted members and exact child operations
  without allowing pending attachment approval to authorize new guest repairs.
  Retain terminal cloud rejection/failure separately from uncertain requests;
  refresh attachment boot evidence only after current identity and guard checks.
  HA no-op checks distinguish local convergence from remote coverage loss while
  preserving promotion, maintenance and configuration-writer gates.

- Rename `gateway_group.initial_security_group_ids` to `security_group_ids` and
  make attachments desired state. `apply` reconciles multiple groups on existing
  VMs, removes explicit attachments when omitted or empty, and uses the same
  policy for creation, replacement and standby recovery. Preview and approval
  include attachment changes; interrupted operations retain receipts for resume.
  Attachment-only updates preserve VPN services; status reports cloud drift and
  unknown evidence. Customer group objects and rules remain unmanaged.

- Verify kernel teardown when suspending a Static connection after daemon loss,
  preparing its owner, or materializing a cold standby.
  Remove only exactly scoped orphan SAs and policies, preserve unrelated
  connections, and require complete readback before activating another path.
  An unchanged persisted selection cannot bypass cleanup; ownership observations
  and native commands share the bounded activation-cleanup deadline.

- Keep deferred component repair bound to retained route authority instead of
  requiring the live path health it is repairing. Retire pending mutations when
  their local defect disappears without renewing the attempt; mixed native
  observations remain unknown and cannot grant configuration-writer readiness.

- Detect missing daemon credentials even when connection definitions survived or
  were reloaded. Use one bounded VICI session for configuration identifiers,
  defer tunnel selection during local defects, and load complete policy before
  initiating changed paths. Secret values never enter the observation inventory.

- Restore authorized IPsec configuration after a fast automatic daemon restart
  through the existing bounded ordinary/HA recovery owner. Require complete
  connection evidence, exact current private policy and writer/ownership checks;
  preserve cold/suspended tunnels and avoid restarting healthy daemons or FRR.

- Remove advisory service/BGP/ping waits from fenced HA activation; retain exact
  materialization, runtime, heartbeat and owner-release checks. Ignore private
  corrective lifecycle history alongside the existing lifecycle sidecar.

- Keep fenced Static owner preparation observable before promotion. Separate
  native health collection from standby loader admission so the prepared owner
  configuration cannot deadlock activation or authorize a cold-standby reload.

- Recognize an accepted standby recovery while maintenance policy is still
  disabled. A rearm writer race no longer causes the CLI to time out after
  restoring the standby; exact approval, policy and member bindings remain
  required before completing the enabled-policy transaction. An interrupted
  client resumes that transaction before cleaning up the completed recovery.

- Allow the complete native modernization lane to build, run and clean up within
  CI, while preserving its existing test and product-operation deadlines.

- Prevent daemon restarts from recreating the table-220 policy rule. Disable
  separate table registration alongside automatic route installation, keeping
  standby routing readiness independent of the next route-timer run.

- Use the public schema's BGP defaults when rendering partial configuration:
  six-second hold time, two-second keepalive, and graceful restart disabled.
  Explicit customer settings remain authoritative.
  Retained BGP routes through disconnected, unknown or ambiguous next hops
  cannot count as usable destination coverage.

- Restore a warm standby's eligible BGP configuration after daemon auto-restart
  through bounded controller repair. Bind persisted repair authority to active
  or passive mode, retain the passive forwarding fence, and convert supported
  older checkpoints through normal `apply`. Cold Static paths stay inactive.

- Canonicalize native BGP host-route destinations before forwarding-protection
  admission. Linux's suffix-free host routes now match their exact `/32` intent;
  unknown or ambiguous destination ownership still retains the global fence.

- Keep agent reconciliation deferred through recovery verification. Share the
  controller and agent writer-readiness states so a retained forwarding path
  cannot trigger an early reload that fences an otherwise recovering owner.

- Connect retained route authority to the production HA controller, allowing
  bounded daemon configuration recovery without premature forwarding fencing.
  Changed route ownership or publication still blocks local repair.

- Resolve migration packages against fresh authenticated APT metadata in an
  isolated temporary workspace, preventing obsolete cached versions from
  blocking staging. Preserve system indexes, suppress update hooks, and retain
  offline exact-artifact resume after inhibition.

- Add guarded corrective-artifact recovery through normal `apply` after both HA
  package operations complete and release fails. Archive prior lifecycle and
  guest journals, reserve fresh locks under durable startup inhibition, retain
  resource/credential identity, and repeat canonical activation. Incomplete
  package work still requires the original approved artifact.
- Resolve retained strongSwan aliases to systemd's primary job identity before
  journaling stops. Resume interrupted HA stops only after native job and process
  settlement, and preserve readable journal evidence across repeated resumes.
- Bind corrective activation to the approved cloud snapshot. Share canonical
  apply-lock encoding across reservation and installation; equivalent JSON is
  accepted only after complete authority and secure-file validation.
- Archive an exact retained owner-adoption declaration before a corrective
  operation replaces it under the current lock, forwarding fence and quiescence
  proof. Changed ownership or generation remains rejected.
- Modernize Ubuntu 24.04 gateways through normal `apply`: replace Starter with
  `charon-systemd`, pin the upstream VICI client to 6.0.3, and share bounded typed
  observations across services, streamed probes and the frozen CLI.
- Keep native DPD/rekey/reconnection authoritative for eligible connections.
  Persist one 30-second required-coverage recovery episode; path expiry alone
  cannot fence or transfer a healthy owner. Heartbeat v6 separates authority,
  local service health and destination coverage. Add persistent drop-only VPN
  destination protection while retaining healthy forwarding.
- Stage exact OS/Python artifacts before disruption and retain durable startup
  inhibition across interrupted package work. Resume the same approved apply
  operation, preserving identities, startup policies and existing HA fences.
  Re-publishing inhibition preserves an interrupted native package subphase;
  other phases return to inhibited state and lose activation authority.
  Final-artifact live upgrade, traffic and historical-version qualification remain
  release gates; local/native fixture results do not establish the 120-second claim.
- Preserve completed checkpoint-conversion and standby-replacement receipts
  across subsequent approved upgrades. Historical receipts remain audit evidence;
  current-generation locks and current-boot fences still govern recovery.
- Normalize native hexadecimal XFRM interface IDs before checking forwarding
  protection. Valid Ubuntu interfaces no longer block activation; incorrect or
  malformed identities still retain the forwarding fence.

- Promote single-VM to active/passive VM-HA migration into a dedicated README
  walkthrough, including ordinary SSH enrollment, peer preparation, separate
  candidate/deployment approvals, digest selection, verification and recovery.

- Raise normal steady-state packet-loss acceptance from strictly below 0.2% to
  strictly below 1% per tested direction. Exactly 1% fails; use exact packet
  counts and complete declared windows. This supersedes the temporary
  qualification exception while preserving original measurements, historical
  verdicts, and all non-loss acceptance gates.

- Add a README recovery and replacement guide covering workflow selection,
  preview-generated approval digests, failed-passive replacement, interrupted
  migration and staged replacement resume, boot-disk rescue limits, and verification.

- Fix VM-HA route reconciliation deadlocking after a second ownership change (a
  second automatic failover, or `failback vm`) when ownership returns to a VM
  that was previously the owner. On promotion, adopt routes whose published
  cloud authority labels prove this cluster owns them, so a re-promoted member
  can reconcile a route the peer authored while it was demoted instead of
  fencing on "route mutation lacks exact durable management authority". Only
  routes matching this exact cluster's authority are adopted, after the existing
  promotion fence (former owner Stopped, shared allocation confirmed).

## [nebius-vpngw-v0.6.3] - 2026-11-04

- Keep HA safety CI selectors aligned with the retained-identity regression and
  verify that every explicitly selected safety test exists.

- Validate final replacement cloud-init for every ordinary/HA member during
  inspection and again before preparation effects, including resume. Oversized
  preserved SSH authorization cannot reserve a source or create candidate resources.

- Require setuptools 84.1.0 or newer for development and isolated builds, and
  refresh the locked version to fix GHSA-xmj3-9gf7-h52w (Dependabot alert #109).
- Recover interrupted first-start HA activation by quiescing reboot-started
  management writers under exact creation authority before acquiring their locks.
- Reject restart readiness that finishes validation after its deadline. Treat
  unavailable enabled ping probes as unknown and show unknown health/counters
  accurately; remove fixed recovery-time claims from restart guidance.

- Validate both GCP creation/rotation keys before deleting existing peer resources;
  reject invalid or unknown required pending keys without replacing retained secrets.
- Bind HA suspicion timers to the observing boot in checkpoint v5. Convert supported
  predecessors only through guarded coordinated apply, with exact crash-replay
  receipts and current-runtime activation; keep runtime decoding v5-only.
- Require exact installed ESP CHILD state and XFRM IDs for tunnel health. Unknown
  IPsec/BGP observations hold recovery and counters; confirmed health clears them.
- Stream the shared single-submit restart helper, use target-scaled deadlines and
  one guest lock through BGP restoration, and reject incomplete remote results.

- Fix staged replacement and resume rejecting their own apply-writer lock.
  Retain coordinator serialization and the replacement journal lock; cover
  ordinary and HA entrypoints with real-lock regressions.

- Reject operator enrollment when the same customer-restricted key uses tabs or
  repeated spaces between its fields. Reject fresh ordinary member provisioning
  without a matching bootstrap public key, including additions during HA removal
  and when `--ssh-identity` bypasses the original laptop's public-key path. Validate
  the selected operator against the configured bootstrap key for fresh HA as well.
- Treat retained ACTIVE HA members as existing hosts during staged `--recreate-gw`
  preflight, so an additional operator does not need the original operator's
  local key. Preserve fresh-host bootstrap checks and replacement fencing.

- Replace delete-first VM recreation with a staged, journalled ordinary/HA workflow:
  prepare an inactive candidate with desired customer Security Groups and full operator
  authorization, fence the exact source before address transfer, verify service,
  and retire only exact resources with proven boot-disk ownership. Preserve public
  and shared addresses; report changed primary private addresses and affected routes.
  Add `apply --resume-replacement PATH` for recovery after the prior writer stops.
  Temporary capacity and HA cutover interruption are explicit in the plan.
- Harden interrupted replacement operation replay, HA unlock recovery, private
  key selector reads and candidate boot forwarding. Block ordinary tunnel commands
  while a logical gateway binding is pending; resolve their management addresses
  from current Compute inventory. Replacement remains locally tested; live cloud
  cutover qualification is not claimed.

- Repair full-source review findings with focused regression coverage:
  preserve indentless external-IP YAML sequences during network preparation;
  require exact tunnel and BGP peer identities in restart/status results;
  recover interrupted HA activation using the observed owner after failover;
  journal system-package installation after handoff admission; and coalesce
  reload signals outside the agent's routing-lock critical section.
- Preserve accepted CIDR spelling while comparing canonical HA prefixes and
  detecting equivalent per-instance APIPA networks. Keep required environment
  variables unresolved when optional placeholders reuse their names.
- Reuse GCP router tunnel addresses through the correct peer/interface mapping,
  retain BGP priority zero, and redact malformed private PSK-source YAML from
  helper errors.

- Remove the unreleased SSH source-CIDR option, public-IP discovery and product-owned
  SSH source filtering. Customers configure Nebius Security Groups; optional
  `gateway_group.security_group_ids` reconciles existing customer attachments.
  VPN peer filtering, pinned SSH authentication and fresh-login checks remain.
- Add `access add-operator` with encrypted local Ed25519 generation or public-key
  import, automatic public-key installation on every running member, fresh login
  verification, private file-location output and same-key retries after partial
  enrollment. Root `--ssh-identity` selects an exact operator identity independently
  of shared YAML bootstrap paths.
- Retain ordinary GCP tunnel PSKs before creation, independently for each tunnel;
  use protected credential/connection files and descriptor-based gcloud secret
  delivery instead of printing secrets or putting them in process arguments.

- Preserve the failing member and safe reason when post-recovery package
  verification fails. Avoid an unbound-local error that masked the original
  failure; retain the existing apply locks, guards and resume guidance.

- Record final ordinary-VM upgrade/reboot and HA replacement/resume, failover
  and API-impairment qualification, including fixture cleanup and restoration.
  Retain the unresolved 1.25% Static steady-loss failure; passing repetitions
  do not establish release readiness or a packet-loss cause. Distinguish historical
  checkpoints and subsequent source-only fixes from that tested artifact.

- Clarify that optional tunnel probes support Static routing only and that
  native IPsec/BGP/route readiness cannot establish end-to-end availability.
  Preserve independent workload testing and the observed blackhole limitation
  in the qualification report.

- Check deployment reachability through authenticated SSH instead of requiring
  public ICMP replies. Preserve the selected management user, strict host-key
  verification, bootstrap gates and existing deadline so gateways behind
  customer firewalls that block ping can still upgrade through `apply`.

- Keep complete native serving evidence healthy during an active BGP tunnel
  policy transition. Compare fresh exports with the current operation's scoped
  normal or previous policy while activation catches up with durable intent.
  During failed-request restoration, also recognize the exact requested policy
  until normal policy is restored; reject paths outside the affected connection.
  Keep requested-policy completion, passive readiness, unknown-path rejection
  and the existing failover timers and cloud fencing unchanged.

- Preserve early UFW startup in fresh bootstrap and in-place ordinary/HA
  upgrades. Remove the product override's circular late-networking dependency
  that could leave enabled saved firewall policy without running chains after
  reboot. Reject unknown override contents before replacing the file; retain
  saved rules and HA forwarding fences.

- Use the selected dependency installer for fresh and recovery HA packages as
  well as normal upgrades. Replace pip-owned predecessors through their records
  instead of overlaying them, preventing duplicate gateway version metadata from
  blocking the next `apply`; retain safe apt dependency shadowing.

- Preserve verified owner observation when the non-owner Compute is absent,
  requiring stable allocation and exact running local NIC ownership. Report the
  missing peer as unknown so absence never supplies takeover fencing authority.
- Resolve the current mTLS peer from its exact managed transaction during trust
  overlap, avoiding ambiguous identity after repeated standby replacement while
  preserving keys, trust anchors and persisted formats.
- Extend guarded replacement artifact recovery to the exact activated but
  unverified standby checkpoint and an independently fenced owner. Preserve
  completed effects and matching acknowledged policy; reject later release or
  publication steps and retain all stop, source and cloud ownership barriers.
  Serialize the admitted acknowledged policy only when it exactly matches the
  existing activation history and immutable journal binding. Accept a retained
  failed service label only after the current stop and guard succeed and process,
  job and forwarding checks prove quiescence; preserve the original failure log.

- Fix normal retained-pair upgrades after completed standby replacement. Keep
  policy adoption and original-policy persistence scoped to the current replacement
  transaction so a later upgrade cannot fail while looking for a historical cycle.

- Add digest-bound repaired-artifact recovery through normal `apply` for an exact
  interrupted, fenced existing-pair upgrade. Preserve resource and credential
  identities, prior artifact and effect history; verify both installed package
  postconditions before canonical activation. Require customer upgrade
  qualification to measure no more than two minutes of traffic interruption.
  Share the recovery journal with SSH trust checks so each authorized durable
  transition remains verifiable without accepting unrelated lifecycle drift.
  Re-prove prepared recovery's stopped writers and exact packages before
  activation instead of awaiting an acknowledgement from a stopped controller.
  Keep mutable controller and mTLS transaction progress out of the host identity
  fingerprint, while rejecting competing work and re-proving fences on resume.

- Keep HA passive materialization and both active reload paths from writing
  ordinary persistent sysctls. Stop route-maintenance timers and maintenance
  services with the upgrade barrier so their dependencies cannot restart writers.
- Verify upgrade shutdown from the current stop, forwarding guard, and process/job
  postconditions, allowing recovery after a historical failed service stop without
  clearing its failure history or accepting a failed current guard.
- Reject conflicting package metadata within one installation prefix before
  dependency planning can select versions and interrupt a gateway. Preserve
  normal package shadowing across separate apt and pip installation prefixes.
- Persist forwarding-off boot policy for HA gateways and reconcile existing
  product sysctl files behind the forwarding guard before controller activation.
  Reject unmanaged conflicting forwarding writers; preserve ordinary gateway
  behavior and guarded reentry after HA deactivation.
- Preserve bounded, identity-free apply phase and typed cause diagnostics across
  recovery and CLI exception boundaries. Report unsatisfied standby-replacement
  readiness predicates without changing acknowledgement, retry or success gates.
- Record the approved temporary final-qualification threshold of strictly below
  1% steady packet loss in each direction without three additional reduction
  attempts. Preserve original strict verdicts and all other qualification gates.

- Repair replacement adoption of canonical generation-rebound auto-healing policies
  and persist their original lineage for interrupted policy reproof. Add an exact,
  approval-bound recovery for an already-created, unverified replacement: fence
  both hosts before installing a repaired artifact, preserve resources and audit
  history, and resume the original transaction. Explicitly run the forwarding
  guard when stopping a controller that has never started.

- Keep generated gateway cloud-init within the 32 KiB limit by compressing bundled
  scripts with cloud-init's native encoding. Validate final enrolled user data
  before provisioning, preserving pinned SSH identity and script permissions.

- Bound missing-standby replacement planning across controller credential preflight.
  Wait only for an exact guarded owner with explicit pending identity proof;
  reject unknown, failed, changed or late evidence before any replacement effect.

- Fix repeated VM-HA replacement cycles at decimal boundaries such as 9→10→11
  and 99→100. Lifecycle reads, cloud effect guards and cleanup inventory now
  share one canonical counter grammar, preserving exact member/resource identity
  and append-only history across interrupted replacement and resume.

- Fix missing-standby replacement after a completed apply: bind its reviewed
  artifact before the first durable write, preserve predecessor artifact identity
  as audit history, and reject artifact changes during interrupted replacement.
- Drain VM-HA writers and dependent service jobs in one irreversible systemd stop
  transaction before package replacement. Reject late dependency restarts and
  verify inactive services, absent processes/jobs and the current-boot guard.
- Decouple VM-HA heartbeat publication and bounded local health collection from
  cloud observation and effects (issue #238). Add strict v5 challenge/echo freshness,
  serving-path evidence, atomic receive snapshots and cumulative observation
  deadlines. Recheck and durably cancel only uncommitted automatic Stop actions;
  retain strict fencing and reconcile accepted or uncertain operations.
- Coordinate two-member wire upgrades through inhibition, writer quiescence and
  verified guards before package replacement. Require reciprocal v5 proof before
  release, preserve security/operation journals, and reject one-member wire changes.
  Add cloud-delay, freshness, shutdown, cancellation and interrupted-upgrade tests.
- Restart the complete guarded controller after an observation or worker failure;
  never retry ownership decisions with a permanently stopped heartbeat publisher.
  Live deadline-exhaustion testing exposed that lifecycle error. Wait for the exact
  apply inhibition acknowledgement before controller shutdown, avoiding an immediate
  verification race without weakening quiescence checks.
  Persist artifact intent before bootstrap reads and establish the complete
  upgrade barrier on markerless retained-pair resume, so early cloud failures
  remain recoverable without permitting package writes ahead of inhibition.
- Preserve fresh service liveness when tunnel selection or path checkpoints change,
  while invalidating path readiness. Recheck service age and boot/configuration
  identity at send admission so Static recovery keeps its original bounded grace
  without extending deadlines or suppressing genuine forwarding failure.
  Require independent receiver-side challenge proof for service-only recovery.
  Report owner redundancy from fresh standby path evidence and owner-local cloud
  truth, avoiding false terminal CLI failures during ordinary standby cloud reads.
- Preserve independently verified BGP forwarding health while a tunnel-selection
  operation is pending. The prior blanket invalidation could provoke VM takeover
  during healthy BGP policy convergence. Static retains its existing bounded
  service-only recovery; BGP gains no grace or timeout extension. Add composed
  and native-observer regressions for healthy, unknown and failed paths.

- Treat malformed BGP summary containers as unknown tunnel health instead of
  allowing an observer exception to reach the HA controller. Add real-observer
  regression cases and clarify HA versus ordinary BGP target selection in CLI
  help and operator documentation. These alignment corrections have local
  regression coverage; the previously qualified native/live candidate predates
  this observer and help-text delta.
- Bind HA tunnel status to the complete current owner authority, including
  cluster and incarnation. Keep probe coverage validation consistent with
  accepted CIDR spelling, and treat malformed BGP state observations as unknown.
  These corrections have focused regression coverage and are included in the
  restart-recovery candidate; targeted live trials do not repeat every edge case.
- Repair HA BGP restart recovery by preparing durable selection while fenced,
  preserving passive deny-all exports until canonical owner activation, and
  requiring active route/export verification before tunnel completion. Release
  confirmed failed overrides, block unknown selected-path evidence, and recheck
  preferred coverage for failback without extending request deadlines. Refresh
  stale passive import preferences through the existing checkpointed controller
  transition, so retained failed-peer routes cannot block recovery. Cold Static
  readiness never bypasses uncertain BGP policy. Add composed crash regressions
  and native activate/verify/release/failed-peer restart coverage with exports
  enabled and disabled; no additional SingleVM migration is required.
- Qualify the restart repair with 3,186 local tests, two additional crash replay
  tests, and the complete 86-test native Linux/systemd/strongSwan/FRR lane.
  Targeted live BGP tunnel command cycles and pending-operation restarts passed
  on both owners, including automatic VM promotion, strict Compute fencing and
  standby recovery. Same-owner replay is proven in the native lane. Seven steady
  traffic windows met the conditional under-1% exception, with maximum loss of
  0.50%; upgrade and VM-transition loss remain separate. A shorter Static smoke
  passed backup selection, normal package refresh with selection persistence,
  and public failback on the same candidate, with exact installed-file checks
  on both members; it added no workload traffic window.
- Verify ongoing manual BGP overrides against actual received, selected and
  advertised routes. Release confirmed failed coverage even when the peer stays
  Established; keep unknown evidence fail-closed. Add observer and CLI boundary
  regressions. This correction is included in the restart-recovery candidate;
  its route-withdrawal fixture proof remains distinct from live restart proof.
- Include the composed late Static loss and recovery-exhaustion regressions in
  the CI safety lane, and document the native FRR/HA fixture's proof boundaries.
- Count complete healthy backup coverage toward the existing owner-repair
  recovery and sixty-second reset, even while a redundant BGP peer remains down.
  Preserve two fresh recovery observations and every repair deadline, readiness
  and fencing gate.
- Accept the controller's ready `degraded-path` state in the canonical routing
  writer guard, so ordinary agent reload after BGP recovery preserves forwarding
  through the healthy backup. Keep current-boot, guard and readiness checks strict.
- Preserve exact HA cloud-route receipts during confirmed BGP path loss and use
  the existing five-second repair budget to clear only the failed BGP session
  when a complete healthy backup is available. Keep healthy tunnels running,
  release failed manual overrides before repair, and retain strict readiness
  and fencing checks.

- Write HA BGP tunnel policy through the existing group-writable FRR file,
  preserving its ownership and permissions inside the controller's systemd
  sandbox. Avoid temporary-file creation that could crash the owner and trigger
  VM failover. Add a regression under the production capability restrictions.
- Reuse controller observations during tunnel work without duplicating cloud
  reads. Issue #238 moves heartbeat publication onto an independent cadence
  while retaining exact evidence binding, peer freshness and fencing limits.
- Admit confirmed Static tunnel recovery before committing generic VM repair when
  a path fails between health observations. Recheck authority before effects and
  retain the single persisted 30-second recovery deadline.
- Reject managed HA route-scope changes before apply effects. Add explicit,
  digest-bound recovery for an interrupted pre-host reapply after proving retained
  cloud and installed host identities, preserving journal lineage and normal
  non-owner-first activation.
- Keep HA Static preparation inside the controller filesystem sandbox by applying
  runtime XFRM settings without rewriting persistent bootstrap sysctl configuration.
- Wait for transient HA controller writer contention during tunnel request
  admission, preserving serialization and exact authority checks.
- Accept concurrent scoped IKE teardown only after fresh SA evidence proves
  absence, so an already-deleted SA does not abort a healthy Static switch.
- Serialize HA agent reloads with tunnel operations and track configured settings
  separately from operational selection, avoiding daemon restarts during switching.
- Retain exact fenced VM transfer proof while completion receipt publication waits
  for the writer lock, preventing a healthy failover or failback from fencing itself
  on the following controller tick. Keep fresh Compute and allocation checks.
- Treat null HA destination lists as unspecified coverage, preserving native
  routing and reporting switching unavailable instead of failing policy rendering.

- Add controller-owned HA Static automatic tunnel recovery and HA Static/BGP
  manual tunnel failover/failback on the current owner. Keep Static alternatives
  cold, preserve native BGP backups, verify import/export policy, and persist
  selections and operation progress across unchanged apply and service restart.
- Bound Static recovery to one persisted 30-second episode, including local
  fencing, with exact owner/configuration binding and optional scoped probes.
  Expose selection and recovery status without changing the VM status contract.
- Require both HA members to support connection tunnel selection after the
  supported non-owner-first upgrade. Preserve ordinary SingleVM behavior and
  in-place upgrades without an additional configuration migration.
- Treat established, confirmed-down and unknown BGP peers distinctly when proving
  HA export readiness; a down redundant peer no longer invalidates healthy coverage.
- Qualify native packet paths with isolated Linux, strongSwan and FRR 10.5 tests.
  Include matching FRR reload tools in the disposable systemd fixture.
  Cover Static switching in mixed deployments while preserving an unrelated
  BGP session, received/exported routes and traffic under both owner bindings.
  An earlier candidate passed 3,087 unit tests, 28 native tunnel tests and all six
  genuine 0.6.0–0.6.2 SingleVM host upgrades, including unchanged reapply,
  interrupted apply and automatic reboot recovery in both modes. Two complete
  live Static and BGP failover/failback cycles passed under the temporary loss
  criterion. Keep Static's earlier full-cycle artifact distinct from its verified
  final-candidate refresh and selection persistence. Preserve failed/incomplete
  trial evidence. A fresh complete live replay of the earlier pre-host recovery
  sequence remains unverified.
- Clarify that controller restart preserves selection while ownership authority
  is unchanged. Mandatory startup fencing can trigger existing automatic VM
  takeover, which resets selection on the new owner.
- Record the temporary live qualification loss exception in REQ-025: after three
  bounded reduction attempts, accept below 1% in each direction until withdrawn
  when loss is the sole remaining issue. Retain 0.2% as the normal target and
  preserve every other acceptance gate and original trial verdict.

- Install configured VPN peer ingress policy through cloud-init before the first
  SSH push. Deny empty peer sets and require a fresh authenticated connection after
  activation. Keep in-place upgrades bound to the reviewed artifact and existing
  VPN configuration.
- Replace whole-firewall resets with a validated atomic product-owned nftables policy,
  preserving customer/UFW rules and HA fencing. Security groups remain customer-owned.
- Keep expected missing-policy probes out of ordinary apply's failed-command ledger.
  Preserve HA no-op SSH verification failures and reconcile only confirmed policy
  drift; malformed gateway blocks report the required-source validation error.
- Use UFW's complete source/destination syntax for the ESP permit so native
  gateway upgrades can finish firewall reconciliation. Validate packaged permits
  with the real UFW parser in the isolated Linux lane.
- Resume interrupted HA passive materialization before retiring prior-generation
  adoption records. Keep exact fencing and old proof intact while the controller
  checkpoints the local safety action for the installed generation; preserve
  strict runtime identity checks and reject other pending effects.

- Define product packet-loss acceptance as strictly below 0.2% per tested direction,
  without a fixed ten-minute observation requirement. Preserve declared sample scope,
  original trial evidence and separate BGP/HA, outage and compatibility checks.

- Wait for a guarded maintenance timer job to settle during ordinary apply's
  final verification, then recheck the complete runtime proof within the existing
  deadline. Preserve ownership and fail closed on drift or unavailable evidence.
- Prevent healthy tunnel restarts caused by similarly named IKE connections or
  overlapping negotiations; use exact connection identity and all matching SAs.
- Keep planned HA transfers observing an exact pending ownership self-fence when
  the current guard is already blocked. Preserve request binding, fencing,
  success criteria and the existing fixed deadline.

- Prevent repeated IPsec session replacement after overlapping authenticated
  negotiations. Preserve native INITIAL_CONTACT handling and startup initiation;
  recover closed active tunnels on demand while keeping inert HA rendering inactive.
- Add BGP and static compatibility fixtures generated by the verified original
  0.6.0 release wheel, covering nonempty saved state and tunnel identity.
- Fix automatic VM-HA restoration after a reverse takeover across configuration
  generations: retire exact completed authorization before its old promotion
  receipt so the new transfer can arm and restore the former owner. Preserve
  policy, fencing, public interfaces and persisted formats; add safe transition
  diagnostics and crash, identity, I/O and expired-heartbeat regressions.
- Install configured tunnel host firewall permits before interfaces exist and
  repair kernel-only rule loss from saved UFW policy in its original order.
  Preserve existing configuration, unrelated firewall policy and HA fencing;
  require real-UFW packet regressions in the isolated systemd CI lane.
- Align CI regression assertions with validated post-merge dispatch, retaining
  the lint dependency and one wheel build per ordinary or manual execution lane.

## [nebius-vpngw-v0.6.2] - 2026-10-08

- Report VM-HA package-preparation failures with the failed member and a safe
  reason instead of only a generic banner. Preserve existing lock handling,
  approval behavior, and regular single-VM apply; omit raw SSH and exception
  details. Cover SSH authentication, transport and early connection closure,
  preserve diagnostics through `vm-ha` convergence and recovery, and retain
  specific migration handoff package rejections.
- Report missing ordinary replay-window wheels as actionable apply errors and
  stale selected wheels as apply errors or VM-HA artifact prerequisites,
  preserving strict admission and partial-convergence
  reporting. Disable CLI traceback locals explicitly to avoid exposing configuration
  on supported Typer versions. Document rebuilding prebuilt HA wheels after source edits.
- Restrict wheel-test staging to package build inputs so ignored operator
  configurations and stale package metadata are not copied into test artifacts.
- Fix VM-HA generation changes orphaning completed restoration state by
  retiring it before its promotion receipt. Recover interrupted retirement
  only under exact fenced ownership, preserving strict receipt validation
  and refusing active, foreign or changed-owner restoration state. Apply-only
  admission permits fencing exact completed residue so recovery remains reachable.
- Add optional per-tunnel `replay_window` (strict integers 32–1024), wizard
  input, ordinary/HA propagation and selected-agent capability checks. Omitted
  settings retain existing configuration, rendering and inheritance behavior.
- Add a compact, read-only three-second packet-health observation to `status`,
  with effective receive windows and distinct late/duplicate/integrity errors.
  `--packet-details` shows scoped counter deltas; partial samples and rekeys
  remain explicit without changing HA readiness or status exit behavior.
  Bound captured SSH output while streaming and discard unused stderr.
- Require `cryptography>=50.0.0,<51.0.0` and lock 50.0.1 to fix
  CVE-2026-69247 (Dependabot alert #44), preventing runtime and development
  installs from selecting the affected releases.

## [nebius-vpngw-v0.6.1] - 2026-09-09

- Separate strongSwan secret output from ordinary file rendering, preserving
  atomic mode-`0600` writes and in-memory previews with explicit regression coverage.
- Fixed ordinary apply rejecting multiple static tunnels sharing a remote prefix.
  Verification preserves the existing last-enabled-tunnel route selection, rejects
  stale routes on superseded interfaces, and distinguishes kernel-connected inner
  subnets. Route writing, historical ownership, recovery formats and HA are unchanged.
- Fixed `apply` showing a traceback for missing configuration environment
  variables. Ordinary and HA admission now reports the missing names and a
  same-shell setup hint, then exits nonzero before locks or deployment work.
- Fixed bootstrap health reporting an inactive agent as running. The message
  now requires an exact successful `active` service result.
- Quoted the validated management SSH key in ordinary and HA cloud-init so
  YAML-sensitive comments cannot alter its type or contents. The existing
  pre-provisioning single-key authentication contract is preserved.
- Fixed `vm-ha` rejecting the exact managed SSH trust import required by its
  ordinary-to-HA migration plan. Migration now includes that publication in the
  existing digest approval and apply revalidation; unrelated trust repairs and
  destructive plans retain their explicit prerequisites.
- Stabilized migration approval across dry-run, replanning and execution when
  the absent standby needs a generated SSH identity. Approval binds retained
  trust and scoped generation intent; dry-run stays read-only and execution
  still publishes and verifies exact host pins.
- Fixed migration's final intent check dropping the approved ordinary handoff
  evidence from its digest. The guarded reservation and fresh cloud observation
  now compose the same approval state; real cloud drift still blocks migration.
- Fixed ordinary reapply rejecting inactive optional URL dependencies in installed
  package metadata. Environment and extra markers are evaluated before the URL
  policy; active URL dependencies still require a separately built wheel set.
- Fixed ordinary first apply rejecting a freshly bootstrapped gateway. Planning
  admits a process-free management restart wait for an approved, journaled stop,
  and verifies absent optional FRR failure handlers through systemd metadata.
  Executable handlers and unresolved jobs remain blocking. Agent services wait
  for the first resolved configuration before starting.
- Fixed existing gateways with missing boot-disk evidence being classified as
  new VMs. Ordinary and HA planning now inspect the exact attached disk, preserve
  valid renamed disks, and stop before deployment on missing or inexact evidence.
- Fixed ordinary SSH deployment exceeding Linux's single-argument limit after
  adding route ownership checks. The complete runner and request now use bounded
  stdin transport within the existing remote deadline.
- Fixed approved ordinary retries getting stuck after verification was saved but
  the final reply was lost. Each active mutating operation now publishes its own
  retirement binding before completion; read-only unchanged checks remain inert.
- Fixed ordinary static routes left behind when tunnels are removed, disabled,
  reordered or changed to BGP. Preview and existing disruption approval now bind
  exact historical ownership and route removals; cleanup precedes interface reuse.
  Durable operation evidence preserves interrupted updates and later absence
  verification. Existing public configuration, last-applied state and operation
  journal formats remain compatible; interfaces and unrelated routes are preserved.
- Fixed ordinary command completion to require bounded leader and descendant
  settlement before retiring its operation evidence. Uncertain process identity
  or surviving writers keep the guard unresolved.
- Ordinary verification now rejects stale routes on configured static tunnel
  interfaces. Routing cleanup skips flushing an already empty table 220, avoiding
  a false failure when only its policy rule remains.

- Fixed ordinary-to-HA migration rejecting its own approved handoff. Package
  verification now separates stable predecessors from runtime admission, and
  interrupted handoffs resume under their actual ordinary or HA owner.
- Added approved package repair for the retained host of an unfinished HA
  conversion, including damaged product imports. Exact locks, raw effect evidence,
  durable startup exclusion and an independent cold guard preserve existing HA
  authority. Retries cover completed writes, first startup and lost replies;
  completed handoffs do not impose repair locks on healthy gateways.

- Fixed raw gRPC allocation lookup serialization for the supported Nebius SDK
  `>=0.3.18,<0.4.0` range (issue #190).
- Fixed FRR bootstrap account ordering and required-step error propagation for
  newly created VMs. Failed provisioning, incomplete targets, and readiness or
  deployment failures now prevent apply success (reviewed from PR #179).
- Added compatible in-place apply planning, exact disruption approval, preserved
  compatible dependencies, and verification without deployment effects for
  healthy unchanged gateways. Existing HA lifecycle and fencing owners remain
  authoritative; previous-release agents can take the approved upgrade path.
- Ordinary apply now uses a bounded serialized transaction and exact agent
  confirmation after required local checks, with partial-progress failure reports.
  Added correct firewall interface naming for XFRM links with a parent suffix.
- Fixed selected dependency upgrades over distro packages without uninstall
  records, while retaining normal replacement of pip-owned versions. HA
  replacement planning no longer binds new Compute to a retired guest's state.
- Fixed ordinary timeout admission with a durable operation journal, typed
  systemd job tracking, networkd convergence checks, and guarded management/CLI
  writers. Uncertain work blocks further mutations until settlement and fresh
  approval; no automatic replay, rollback, or reboot is introduced.
- Preserved previous-release upgrades with management quiescence, persistent
  startup admission, ordinary service dependency variants, and a guarded handoff
  to existing HA authority. Added real Ubuntu systemd/networkd PR and release gates.

## [nebius-vpngw-v0.6.0] - 2026-09-03

- Restored reproducible Python 3.12 installs by bounding Click before its 8.4
  rendering changes, Typer before its 0.26 Click-vendoring change, and the
  Nebius SDK before its 0.4 generated-API replacement. CI semantic CLI
  assertions now normalize captured terminal styling and use a stable terminal
  height, and VM-HA TLS contexts expose their existing TLS 1.2 minimum directly
  at construction for static security analysis.
- Fixed post-promotion VM-HA restoration for an exact already-running,
  alias-free standby. The rearm service now adopts the committed authorization
  without issuing a Compute start, rejects foreign same-receipt checkpoint
  identity, and the controller serializes terminal restoration completion or
  blocking through the shared rearm writer lock.
- Fixed planned VM failover/failback terminal verification retaining a cloud
  reader after its authenticated SDK owner had already closed. The public
  transfer command now owns one manager lifetime across preparation, cutover,
  and restored-standby proof; terminal cloud reads remain independent and
  fail-closed within the existing phase deadlines.
- Fixed idempotent `prep-network` verification for public allocations already
  assigned to their exact intended gateway VM/NIC. Nebius reports these stable
  attachments as `ASSIGNED`, while unassigned reservations remain `ALLOCATED`;
  inconsistent state/assignment pairs and foreign attachments still fail
  closed.
- Fixed managed VM-HA credential enrollment when Nebius rereads an omitted
  authorized-key expiry as a present zero-valued protobuf timestamp. Only the
  exact zero sentinel is accepted as non-expiring; every nonzero expiry still
  fails closed, and crash-resume retains the already verified IAM identity and
  pending private key without creating a replacement.
- Stopped steady-state VM-HA apply from rereading the ordinary gateway SSH
  predecessor after the migration lifecycle is `ACTIVE`. The ordinary receipt
  remains bounded to provisioning and activation; subsequent applies use the
  already-published VM-HA receipt and retain exact Compute reproof.
- Reduced serial unit-test feedback without changing production timing or
  weakening selection, existing assertions, or isolation. Four tests covering
  asset selection, allocation release, and allocation identity now record exact
  retry calls or stub an unrelated SDK lookup instead of waiting through
  production pacing. Their five-sample
  median fell from 28.59 seconds to 0.46 seconds; one complete instrumented
  2,256-test run fell from 51.48 seconds to 23.51 seconds with identical
  passing outcomes.
- Completed fail-closed Nebius collection discovery across every public command
  path. One bounded paginator now buffers all SDK or raw-stub pages, preserves
  request scope and VM-HA retry options, and rejects malformed responses,
  non-string or cyclic tokens, page-bound exhaustion, duplicate stable IDs,
  and provider failure without returning partial data. Configured VM, disk,
  allocation, subnet, network, and route-table discovery uses exact lookups
  with parent/name/ID validation and typed `NOT_FOUND` absence. `status` reports
  unavailable route evidence instead of an empty table, while preparation,
  apply, ordinary route reconciliation, destroy, IAM, and VM-HA transfer paths
  cannot authorize later effects from an incomplete inventory. The CLI,
  configuration, and persisted-state contracts are unchanged.
- Preserved installed ordinary gateways while making managed SSH trust usable
  for immediate VM-HA conversion. Actual ordinary `apply` now serializes per
  project/gateway and can enroll one unchanged pre-branch VM exactly once via
  stable Ed25519 H1/cloud/H2 observation, pinned client authentication, guest
  identity correlation, and final Compute reproof; dry-run stays write-free
  and exits nonzero when enrollment is required. Exact configured client-key
  selection disables unrelated agent/default keys and password fallback.
  Authority-bearing v2 receipts record the bounded exception, and `vm-ha`
  requires the ordinary receipt before candidate or allocation effects, then
  imports its exact pin, predecessor digest, and current Compute binding into
  the approval-bound HA receipt. Ordinary pushes no longer stage or install
  VM-HA systemd/firewall assets.
- Isolated unit-test writer locks per test process so pytest-xdist workers do
  not contend over reused fixture identities, and ignored generated destroy
  lifecycle receipts and write locks alongside the existing VM-HA state files.
- Made VM-HA runtime credentials fully managed by `apply`. Both wizards and
  public YAML now omit credential paths and show one derived operator location
  under `~/.config/nebius-vpngw/credentials/<project>/<gateway>/`. After the
  exact plan is approved, apply creates or reuses one product-labeled
  `<gateway>-vm-ha` service account/group and one non-expiring RSA-4096/RS256
  authorized key, publishes a crash-resumable mode-`0600` credential source,
  and installs separate identity-bound copies on both members. Read-only
  planning now binds each IAM create/reuse action and reused resource identity;
  reuse cannot add a missing grant, generated SDK operations are awaited to
  terminal completion, source drift is rejected before IAM effects, and
  interrupted one-file cleanup residues resume safely. VM-HA rejects
  `--sa`, active lifecycle identity drift fails closed without rotation, and
  destroy retains the managed local and IAM state.
- Fixed managed VM-HA credential inspection under CLI federation profiles.
  IAM preflight now preserves an explicitly supplied `NEBIUS_IAM_TOKEN` and
  otherwise uses the same renewable, bounded CLI-token bearer as gateway cloud
  discovery. Explicit-token commands no longer require a local CLI config when
  no profile endpoint needs resolving, and an explicit endpoint is passed
  directly to the SDK. Selected profiles still supply endpoint context, while
  the shared renewable bearer now serializes refreshes safely across threads
  and event loops. The supported SDK range is bounded to the versions covered
  by these authentication regressions.
- Fixed read-only VM-HA `status` and `vm-ha` use of the deployment-wide managed
  SSH receipt. Managed trust is now resolved once for the complete member set
  and shared by the member probes, while an explicit known-hosts override keeps
  per-member failure isolation. No trust enrollment, cloud mutation, or guest
  mutation was added to either command.
- Clarified the interactive `create-config` subnet prompt so it states that
  `prefix_length` controls only auto-creation when CIDR is blank and the named
  subnet is absent, while an explicit CIDR's embedded prefix is authoritative.
- Fixed interactive `vm-ha` conversion appearing to hang at configuration
  resolution. The resolve spinner now stops before the first blocking wizard
  prompt, and a separately confirmed passive-IP preparation uses its own
  progress phase without changing the existing cloud or publication boundary.
- Render the normal initial `apply` message `SSH not ready yet` with the
  terminal's default foreground instead of error-red styling while retaining
  red output for an actual bootstrap timeout.
- Fixed ordinary `apply` failing after successful VM creation when a reusable
  public address carried a stale SSH pin. Fresh ordinary gateways now receive a
  product-owned, pre-pinned Ed25519 server identity through cloud-init;
  retained identity mismatches still fail immediately, while ordinary SSH
  transport/bootstrap readiness continues to use the existing bounded wait.
  Apply publishes deployment trust before Compute mutation, and later status,
  route, restart, failover, and failback consumers reuse it without modifying
  operator-owned `known_hosts` files. Explicit trust overrides remain
  highest-precedence and fail closed. Recreate preserves or recovers the exact
  original product identity, every retained trust source is rebound to the
  current Compute object before use, and bootstrap probes honor the configured
  management username.
- Fixed checkpointed ordinary-to-VM-HA conversion across SSH, passive recovery,
  and route cutover. The retained active now uses exact product provisioning
  identity instead of a potentially stale general `known_hosts` address pin,
  strict SSH evidence is refreshed after product-owned Compute changes, passive
  replacement is offered only after a recorded asymmetric bootstrap timeout,
  and an exact approved ordinary route receives HA authority labels only after
  its verified shared-allocation successor exists. The reconciliation mutation
  now consumes the migration ledger adopted in that same controller cycle, so
  a clean first attempt does not depend on a prior failed retry.
- Added `-c` as the consistent short spelling of `--local-config-file` on every
  operational command. `create-config CONFIG_FILE` and
  `validate-config CONFIG_FILE` remain positional, and no root configuration
  option was added.
- Made the guided `create-config` flow provider-neutral with `site-1`/`generic`
  defaults, routing-before-ASN prompts, and hidden hybrid PSK input that stores
  uppercase names as `${NAME}` or other valid input as a literal without
  rendering secret bytes. `prep-network` now supports TTY-default
  `--interactive/--no-interactive` reuse of eligible subnet-bound public
  allocations, completes partial IP matrices, reuses exact-name subnets with
  creation-only prefix settings, verifies or safely repairs the default-egress
  route, publishes YAML through a mode-`0600` fingerprint guard, and fails
  closed on shared/conflicting network state or incomplete postconditions.
- Fixed `status` and `list-routes-local` gateway discovery when the configured
  VM is not present on the first Compute instance-list page. Both commands now
  query the exact configured VM names, treat only a typed `NOT_FOUND` response
  as absence, and fail with a sanitized error when discovery is ambiguous.
- Fixed VM-HA `destroy` planning when a canonical product route from an
  ordinary lifecycle still targets an exact lifecycle-bound private
  allocation. Complete HA labels or the exact unlabeled product name and next
  hop now establish route ownership; partial/conflicting labels and foreign
  identities remain blocking. Destroy no longer depends on guest/controller
  readiness or a successful stop: exact non-stopped Compute deletion is proved
  as the fence before route cleanup. Exact current, replacement, and retired
  lifecycle Compute identities are included. Terminally failed predecessor
  cloud operations release their checkpoint for a fresh inventory, unsupported
  operation lookup replays the exact durable idempotency key, and a reported
  failure after an effect is accepted only when the exact postcondition is
  already true. A destroy-owned terminal failure whose resource remains is
  durably superseded with sequence-qualified attempt history instead of being
  resumed forever. Failures now render closed phase-specific destroy reason
  codes instead of the generic controller condition.
- Replaced the ordinary-only best-effort `destroy` loop with one topology-aware,
  identity-bound workflow for ordinary and VM-HA gateways. Destroy now holds the
  canonical writer lock, checkpoints accepted cloud operations, stops members,
  deletes managed routes, Compute, boot disks, and private allocations in
  dependency order, and commits success only after two agreeing absence reads.
  Public allocations, VPC/subnet/route-table containers, foreign routes, peer
  and IAM resources, local configuration, and receipts remain preserved.
  Interrupted runs resume without resubmission, same-name replacements and
  foreign allocation references or reassignment fail closed, VM HA records
  explicit `DESTROYED` state, and later apply starts a clean provisioning
  transaction. Terminal verification now also proves that every retained public
  allocation is stably detached and ready for same-config apply. Clean
  reprovision carries and reproves only those exact retained public IDs, so it
  also works when `external_ips` is omitted; regression coverage follows the
  VM-HA lifecycle from `DESTROYED` back to `ACTIVE` without mutating the config
  or inheriting deleted cloud identities.
- Fix standby-replacement readiness polling to make one final exact owner-state
  observation at the wait deadline, avoiding a false timeout when the serving
  owner completes its guarded local recovery during the last SSH probe.
- Fix missing-standby activation when the retained owner has the exact
  deterministic initial enabled auto-healing decision but no surviving peer
  acknowledgement. The fresh replacement may acknowledge only that default
  decision, then the command runs the canonical two-member enabled transaction
  before releasing replacement inhibition. Interrupted prepare or commit phases
  resume only that deterministic successor transaction; any nondefault
  unacknowledged owner decision remains blocked.
- Fixed interrupted missing-standby recovery when an older apply-owner adoption
  left a terminal restoration authorization bound to the prior promotion
  receipt. The exact guarded pending-inhibition checkpoint now forces the
  current owner artifact, retires only a structurally valid same-authority
  terminal record under the existing writer lock, and resumes before any disk
  or Compute creation. After a capability refresh, the exact authoritative
  owner can now replay only its local dataplane preparation, route
  reconciliation, and forwarding restoration behind the replacement
  inhibition; ownership-changing actions remain fenced. Its bounded controller
  acknowledgement spans one complete cloud-read deadline and retry. Active,
  malformed, or foreign restoration state still fails closed.
- Fixed interrupted VM-HA convergence so activation reuses the final service
  assets installed from the exact approval-bound wheel instead of requiring or
  consuming volatile `/tmp` copies. The peer-firewall helper now runs from its
  verified final path, and activation materializes the UFW lock from the final
  tmpfiles policy before refreshing services.
- Fixed apply-owner adoption so an exact terminal standby-restoration
  authorization is durably retired before its promotion receipt is replaced.
  Active or invalid restoration authority now fails closed with the prior
  receipt preserved instead of leaving healthy auto-healing projected blocked.
- Added idempotent `vm-ha` recovery for one authoritatively absent ACTIVE-
  lifecycle non-owner. Interactive text mode now asks one default-No creation
  confirmation and completes the replacement in the same invocation; JSON,
  noninteractive, and dry-run output retain the exact
  `active-standby-replacement` digest and `--approve` automation contract.
  VM-HA-owned convergence uses the `vm-ha-required` classification. The
  command persists approval before effects, proves an
  exact cloud-missing member identity before ignoring any stale configured IP,
  and does not SSH-probe that absent member while planning replacement. It then
  proves an owner-preserving operation-bound transfer inhibition after fresh
  authority revalidation, creates a configured-name Compute with a fresh cycle-qualified
  boot disk, binds lost-ack adoption to accepted cloud-operation resource IDs,
  preserves all old disks and serving network authority, releases inhibition
  through a durable idempotent receipt, and resumes the same transaction after
  interruption. A live-peer-capable serving owner is not reinstalled or
  restarted: only the replacement standby is installed and activated, managed
  mTLS supplies its new Compute identity live, and the owner runtime binding is
  published atomically. Older owners select a distinct combined upgrade,
  restart, and replacement approval that truthfully reports possible traffic
  interruption. Controller acknowledgement of replacement inhibition now uses
  a bounded typed poll and reports the resumable
  `standby-replacement-inhibition-not-ready` checkpoint on timeout.
  VM-HA result impact also reports the additive `resource_creation` dimension.
  When the absent member's product-managed private SSH key is also gone, the
  same approval now binds and checkpoints a retry-stable managed identity
  rotation before any cloud creation; explicit operator trust/key paths remain
  immutable, and checkpointed rotation retries now retain the typed
  `replacement-ssh-identity-unavailable` prerequisite instead of collapsing to
  a generic trust or convergence failure. Their next action now distinguishes
  operator-source drift from loss of the exact managed trust predecessor.
  Persisted replacement planning also retains the prior ACTIVE allocation and
  route runtime authority through its `PROVISIONING` checkpoint for the exact
  serving-owner capability preflight, instead of collapsing to a generic
  convergence failure before cloud creation. A pre-capability interrupted
  inhibition intent can now be rewound only when no guarded or accepted cloud
  operation and no replacement disk or Compute creation exists, allowing the
  required owner refresh to precede idempotent inhibition replay. An exact
  current owner may also replay controller-owned local dataplane preparation,
  route reconciliation, and forwarding restoration while that replacement
  inhibition is present, but only with current ownership, readiness,
  generation, and unlocked-writer proof; ownership-changing effects remain
  inhibited. The live-peer capability advances canonically to v4 and the
  owner-refresh checkpoint to v5 so an interrupted older
  inhibition can admit only its exact owner/route/controller cycle, journal the
  new approved owner refresh, and install the fixed agent before cloud creation.
  Replacement activation now preserves the retained owner's exact acknowledged
  enabled standby auto-healing transaction instead of leaving the fresh member
  on an independent default transaction. The v4 agent admits only a
  default-initialized replacement under a present exact apply lock, the exact
  pending apply-owned mTLS transaction, and separately matching rotation
  inhibition, adopts before VM-HA control services start, and re-proves durable
  agreement before releasing replacement inhibition. Exact package preparation
  now installs service assets from the approval-bound wheel, and staged activation
  reuses that descriptor without rebuilding or uploading different bytes. Policy
  agreement is established before the replacement completes. Later retained-pair
  upgrades preserve the committed policy without reentering replacement adoption;
  unrelated policy conflicts remain blocked.
  Plain `apply` performs no
  unapproved replacement and directs the operator to `vm-ha` without claiming
  that an approval digest was already displayed. SSH identity prerequisites
  remain distinct from authentication failures.
- Hardened internal VM-HA restoration authority by preserving the existing v1
  promotion-receipt digest exactly while recomputing and reproving the durable
  receipt/authorization binding at commit and on every later authorization
  load. Tampered, missing, malformed, unreadable, or foreign receipt evidence
  now fails closed; apply-owner adoption remains excluded. Every production
  `VMManager` owner now closes its reused Nebius SDK deterministically without
  leaking cleanup details or masking command failures. Local, pull-request,
  and release Ruff checks now share the canonical `src tests misc` roots.
- Consolidated explicit managed-mTLS rotation under the canonical
  `vm-ha --rotate-mtls` action. The pre-adoption `set-vm-ha-mtls` command is
  removed without an alias, and candidate conversion, force, standby-policy,
  explicit-region, and JSON modes fail before rotation inspection or effects.
  Dry-run, exact digest approval, passive-first inhibition, human output,
  progress, capability admission, and resumable recovery remain unchanged.
- Fixed long-running `apply` authentication so an explicitly supplied IAM token
  is bound directly to every Nebius SDK client, while tokenless apply uses an
  SDK-native bearer backed by bounded, non-interactive current-profile CLI
  token acquisition. The bearer ignores ambient IAM tokens and performs at
  most one forced refresh after an unauthenticated response. Change analysis,
  provisioning, and strict VM-HA postcondition observations now reuse one SDK;
  typed authentication failures remain fail-closed, redacted, and distinct
  from member absence.
- Fixed `vm-ha --standby-auto-healing enabled|disabled` after completed
  standby recovery so cleanup is an internal prerequisite for either requested
  state instead of requiring an enable-first operator loop. The CLI validates
  and clears every present exact member-local completed recovery backed by
  either fresh two-member agreement or both committed records' durable
  acknowledgement, rereads the unchanged policy, and then reports the
  same-state result or completes the opposite-state transaction. Each clear is
  compare-and-clear bound to its complete recovery-record digest, and a
  combined plan binds the pre-cleanup authority, exact recovery digest set, and
  ordered effects before any mutation. Missing or conflicting proof remains
  blocked, and a stale approval cannot clear a newer recovery observation.
  After an exact terminal two-member transaction, the CLI now waits read-only
  for the public peer-heartbeat projection only while its sole divergence is
  the stale policy-invalid classification under the exact owner and frozen
  cloud observation digest; it validates that authority before accepting even
  a terminal sample and never replays the policy write.
  Human output now distinguishes already enabled, already disabled, enabled
  successfully, and disabled successfully while JSON v1 retains its bounded
  action codes. The canonical private mutation request remains v3 and the
  installed capability is v4, while persisted policy/status formats remain unchanged; older
  agents fail the capability preflight with no mixed-version fallback.
- Added the committed standby auto-healing state to the VM-HA `status` footer
  after Identity. Disabled maintenance now prints the exact shell-quoted
  config-bound `vm-ha --standby-auto-healing enabled` command on a standalone
  non-ellipsizing line, so it remains copy/pasteable at narrow terminal widths;
  enabled keeps Action at `none`, while transitional, blocked, and unknown
  evidence remains conservative. Other config-bearing actions are shell-parsed
  before replacing the complete path token with `<file>`, including paths with
  spaces or apostrophes. In disabled maintenance, the second-column
  `maintenance` and `disabled` values now render red while verified identity,
  details, and Action retain their existing presentation.
- Fixed planned VM-HA failover/failback falsely reporting a safe operation
  failure when a terminal SSH, agent-status, or cloud read was transiently
  unavailable or when the exact current-request controller entered its safe
  ownership-reproof sequence. Read-only terminal observations now follow only
  that closed lineage within fixed independent 300-second preparation,
  600-second cutover, and 300-second restoration budgets; progress cannot reset
  or extend a deadline. Persistent loss or reproof exits nonzero as an
  unverified cutover outcome or unverified standby restoration, preserves
  stable JSON request output, and directs the operator to `status` before
  retrying. Permanent, malformed, foreign, and contradictory evidence remains
  immediately fail-closed.
- Fixed interactive `vm-ha` progress so nested Rich spinner transitions no
  longer restore raw apply/provider output to the terminal. Routine analysis,
  VM-manager, SSH-push, per-member readiness, and package-preparation chatter
  stays behind the façade capture; both-member config-push readiness and exact
  package preparation each finish as one concise green row, and the approved
  transaction uses completed-state wording.
- Fixed `vm-ha` exact active-non-owner status so it observes the existing
  controller-owned forwarding fence instead of stopping at ambiguous state.
  The CLI recognizes only the exact `blocked:disable-active` operation targeting
  that reporting non-owner, gains no mutation authority, and stops with
  controller-journal guidance if bounded observation makes no progress.
- Changed `vm-ha` apply-plan review to publish one digest-bound typed impact that
  separates destructive changes from possible VPN traffic interruption. Plans
  explicitly classified as non-destructive and traffic-neutral now execute
  through the existing lock/replan/verification path without a second prompt;
  risky or unknown plans retain exact approval and default-No interaction. The
  artifact standby recovery warning now says VPN traffic may be briefly
  interrupted while the serving owner is upgraded and that no gateway VM or
  disk is deleted.
- Fixed `vm-ha` planning with a missing, ambiguous, stale, invalid, or changing
  agent wheel so the command reports a typed external prerequisite and exact
  rebuild or selection action instead of the generic convergence failure and
  misleading gateway-journal guidance. Approval now verifies wheel metadata,
  `RECORD`, the real capability entry point, file identity, and digest;
  same-byte path replacement is rejected. Artifact validation remains
  read-only, redacted, and fail-closed before any lock or remote effect. A later
  artifact change reports that convergence effects may have started and directs
  the next idempotent run to resume from durable checkpoints.
- Fixed planned VM-HA failover/failback cutovers immediately reporting standby
  restoration failure after a long transfer refreshed the latest agreement
  certificate. The latest agreement is now admission-only after arming; rearm,
  status, and retry share the durable authorization-to-policy predicate, and
  only automatic failover may use the exact prepared-disable predecessor race.
  Fixed runtimes advertise `vm-ha-standby-restoration-v2`, v1-only artifacts
  are rejected before approval, the persisted authorization v1 format remains
  readable, and public rearm status uses closed reason codes instead of raw
  exception text, including maintenance-policy recovery admission failures.
- Fixed the recurring post-failover/failback deadlock where the serving owner
  was reachable but lacked the current standby-restoration capability while
  the alias-free non-owner was safely Stopped. `vm-ha` now admits only that
  exact ACTIVE topology, binds one existing capability-bearing wheel SHA-256
  into its public approval, upgrades and reproves the owner, delegates the
  start to the existing owner-side rearm writer, installs the identical
  artifact on the restored standby, and resumes canonical non-owner-first
  apply. The exact legacy `peer-policy-unavailable` blocked projection is now
  recognized as the causal stopped-peer condition, while disabled, changing,
  invalid, or otherwise blocked policy remains fail-closed. Route, allocation,
  forwarding, identity, or writer drift and ordinary all-member SSH validation
  are unchanged.
- Hardened VM-HA agent preparation so apply no longer accepts package-version
  parity as artifact proof. Planning selects exactly one existing local wheel
  without building or deleting files, binds its SHA-256 into the v2 approval
  domain and additive `approval.artifact_sha256` field, and re-hashes the same
  file before execution. The wheel is uploaded through an isolated mode-0700
  staging directory under its valid wheel basename, verified before install,
  and accepted only when a fresh installed-agent capability probe advertises
  standby restoration. VM-HA convergence refuses installed-package fallback
  and ambiguous wheel sets.
- Fixed same-version VM-HA runtime skew so `vm-ha` cannot report healthy and
  planned failover/failback cannot publish a request unless the installed
  controllers advertise the transfer-bound standby-restoration capability.
  Missing support is now apply-owned drift, and private standby-policy recovery
  requires the same fixed capability before mutation.
- Fixed interrupted explicit standby-policy recovery after the non-owner
  Compute already reached `Running`. `vm-ha --standby-auto-healing enabled`
  now accepts only the exact current-owner `completed` recovery checkpoint,
  issues a fresh current-authority approval, and binds the target's current
  Compute state into that plan. A Running or transitional target resumes
  without another start; a currently Stopped target plans a new owner-side
  re-arm and one exact start request before readiness, peer initialization,
  agreement, and cleanup. An owner rearm writer-lock race now resumes only
  after the exact approval-bound recovery advances instead of falsely failing
  while the accepted start completes asynchronously. A bare `vm-ha` remains
  observation-only but now classifies invalid policy as maintenance policy and
  points to the explicit enabled recovery instead of generic journal
  inspection.
- Fixed post-failover and post-failback redundancy restoration so an enabled
  cluster no longer depends on the deliberately stopped peer keeping a
  30-second policy heartbeat fresh. The controller now captures a strict
  replay-bound two-member agreement, arms it before the first transfer effect,
  commits it only after the exact promotion receipt, and lets the sole rearm
  writer consume it for the same former owner. Rearm uses one idempotent start
  identity across five bounded retryable or ambiguous submissions, blocks
  permanent or exhausted work, waits independently for fresh standby evidence,
  and logs transitions without resource identities. Planned transfer timeouts
  leave durable background recovery running; `vm-ha` remains the role-neutral
  conversion and exact blocked-recovery facade under committed enabled policy.
  Planned promotion commit now fails closed and retains transfer lineage when
  the exact restoration authorization is unavailable; active restoration is
  reported as transitioning, while a safely blocked restoration is degraded
  instead of being mislabeled as an invalid standby policy.
- Fixed an owner-side rearm race during approved standby-policy recovery. If
  the rearm service consumes the exact single-use recovery under its writer
  lock before the CLI submits the explicit retry, a transient busy/ambiguous
  retry result no longer causes a false terminal failure. The CLI continues
  only with both the exact consumed/completed recovery and matching current-
  owner `starting`/`running` evidence; every missing, stale, blocked, or foreign
  state remains fail-closed.
- Fixed automatic VM-HA transfer effects repeatedly failing before the Nebius
  Compute mutation because colon-delimited controller operation IDs were sent
  unchanged as provider idempotency keys. The sole SDK metadata boundary now
  deterministically encodes provider-invalid IDs as lowercase SHA-256 while
  preserving the original checkpoint and accepted-operation identity; already
  valid keys and absent-key behavior remain unchanged. Effect-started automatic
  transfer lineage now also resumes after apply fencing retires an unsafe
  pending action, instead of being stranded by healthy-peer suppression. When
  the requested owner is already correct but its standby is safely Stopped,
  planned transfer preparation now uses the canonical owner-side rearm path and
  returns a request-free no-op only after exact redundancy reproof. Planned
  transfer preparation and remote-agent failures now cross one closed CLI
  boundary that suppresses raw tracebacks and provider output while retaining
  bounded operator guidance in both text and JSON invocations.
- Fixed repeated planned VM-HA failover/failback after the first durable effect.
  An exact same-direction invocation now reuses the unchanged initiating request
  and resumes observation with its original progress fingerprint instead of
  failing as a second request. Request publication and first-effect lineage are
  serialized by the existing writer lock, and transfer dispatch revalidates the
  typed intent under that lock before accepting an effect; missing, later,
  conflicting, automatic, stale, malformed, or foreign evidence remains
  fail-closed.
- Simplified a healthy human-readable `vm-ha` result to one terminal headline
  after progress. The stable JSON result still carries the complete passive
  verification scope and explicit `failover_tested=false` evidence.
- Fixed direct VM-HA `apply` timeout handling. Known Nebius SDK retry
  announcements no longer print tracebacks, and a final typed
  `DEADLINE_EXCEEDED` now exits with concise `vm-ha` recovery guidance without
  changing the bounded SDK retry policy or ordinary non-HA behavior.
- Fixed VM-HA activation when an upgraded agent encounters an authenticated
  advisory heartbeat written in the previous private schema. Apply now records
  an exact generation-bound cache reset while retaining the monotonic replay
  boundary; the new controller consumes it after the old process stops, so a
  late cache rewrite cannot survive activation. Initialization returns a local
  commit receipt without consulting unrelated peer or recovery projections.
  Future failures identify the closed step and cause class without exposing
  remote output.
- Fixed VM-HA `apply` so it installs and verifies the current agent package on
  both members non-owner-first before the first exact-generation lock invokes
  current private admission checks. Existing gateways running the previous
  package no longer reject a newly added lock-time check before `apply` reaches
  package deployment; a partial package failure attempts no new lock,
  preserves any pre-existing locks, and activates neither staged configuration.
- Added a durable two-member standby auto-healing maintenance policy to
  `vm-ha` through `--standby-auto-healing enabled|disabled`. New activations
  explicitly default to enabled; changes use a private v2 predecessor-bound
  transaction with a deterministic coordinator, a separately authority-bound
  approval digest, default-No confirmation, accepted-start quiescence, and
  terminal peer-agreement checks. Re-enabling can recover a maintenance-stopped
  standby from exact owner evidence: the owner persists a single-use intent and
  the existing rearm service remains the sole Compute-start writer before the
  normal two-member transaction completes. An explicit approved `enabled`
  recovery can also break the apply/rearm deadlock when the exact owner policy
  record is missing: it binds idempotent owner and restored-peer initialization
  to the same predicted generation transaction and never treats missing state
  as ordinary start authority. Apply, removal, and mTLS admission
  now mutually exclude prepared policy or active recovery state under the same
  node-local writer lock. Disabled policy leaves the rearm service enabled but
  inhibits ordinary standby starts and planned failover/failback while
  preserving automatic owner-loss failover and all promotion fencing. Apply and
  replacement preserve/rebind the committed choice, removal clears it after the
  existing barrier, and missing, stale, corrupt, transitioning, or split
  evidence fails closed. Ordinary status now
  reports peer-acknowledged disablement as yellow `MAINTENANCE`, removes the
  public `Rearm` summary row, and keeps `Redundancy`, `Identity`, and `Action`.
  The tunnel table now uses mode-neutral `Uptime`: BGP session uptime with IPsec
  fallback for BGP, and IPsec SA uptime for Static. Probe failures render `-`
  there, and unavailable or malformed BGP uptime evidence preserves the IPsec
  fallback instead of inventing zero uptime. After later exact VM-HA readiness
  evidence, status may rerun only the identical failed tunnel or service probe
  once. Tunnel errors clear only with recognizable established-SA evidence;
  empty, no-SA, connecting-only, or malformed output remains visible. A
  terminal enabled invocation also retries exact idempotent cleanup when an
  earlier completed recovery clear was interrupted.
- Fixed region precedence so `vm-ha`, `apply`, `prep-network`, `status`, and
  `destroy` carry one effective Nebius region through plan construction, SDK
  clients, service-account context, and VM-HA SSH trust. An explicit
  `--region` now replaces both retained in-memory region fields before
  placeholder expansion, while generated VM-HA candidates persist both keys
  consistently. An unresolved selected authority fails before authentication
  or cloud effects instead of falling through to a lower-priority region. All
  five command help pages now publish the same precedence contract, and
  `prep-network` uses the shared raw-override loader path.
- Fixed `restart-tunnel` on VM-HA-enabled gateways so it exits `1` with one
  topology-first stderr line before the loading banner, authentication, SSH,
  or subprocess execution, without a usage panel, generic error wrapper, or
  traceback. The guidance now states that recovery is controller-owned, points
  to `status` for health inspection, and limits `apply` to configuration
  convergence. Ordinary Static IPsec restart and ordinary BGP IPsec-plus-neighbor
  reset behavior remain unchanged. Its help now explicitly identifies regular
  gateways (non-HA) as the only supported topology.
- Fixed unsupported `failover tunnel` and `failback tunnel` invocations so
  ordinary Static routing and VM-HA-enabled gateways receive concise,
  action-specific stderr guidance and exit `1` before authentication or SSH,
  without a loading banner, generic error wrapper, usage panel, or traceback.
  Every VM-HA routing mode now gets the same topology-first message, which
  explains that the matching VM command transfers VM ownership only and does
  not select a tunnel. Command help and operator documentation now identify
  tunnel transfer as an ordinary-BGP-only path override and accurately describe
  its owning-instance FRR behavior. The help now labels both transfer commands
  as available only on regular gateways (non-HA) using BGP, not Static routing.
- Fixed `vm-ha --rotate-mtls` so its failover/rearm inhibition is no longer
  interpreted as a dataplane-fencing apply lock. A healthy owner now remains
  forwarding while the passive-first overlap-trust rotation runs; independent
  cloud-ownership safety fencing is unchanged. Transfer dispatch and rotation
  inhibition now share a node-local lock with an exact controller-quiescence
  barrier, and pre-prepare drift releases inhibition instead of stranding
  recovery. The command now starts with a concise availability note, shows a
  compact plan and exact approval digest without raw preview/result JSON, and
  uses an interactive spinner with one terminal result row. It also verifies
  both installed agents and their running controller processes advertise the
  split rotation-quiescence contract before plan approval or inhibition, so a
  stale or restart-skewed member fails safely with `apply` guidance instead of
  timing out after confirmation.
- Added one idempotent top-level `vm-ha` command for ordinary-to-HA conversion,
  journaled apply/resume, bounded controller observation, apply-owned drift
  convergence, and exact non-owner rearm. It preserves ordinary input, emits a
  stable passive-current-state JSON result, binds material effects to an exact
  approval digest, reclassifies under the existing writer lock, and requires
  two agreeing fresh terminal observations. It never drills failover, resets
  controller repair, invents trust or credentials, or recreates an absent
  active-lifecycle member by name; unsafe and external cases return sanitized
  owner-specific guidance. It is now the only public VM-HA conversion,
  convergence, verification, and standby-rearm entry point. Public region
  selection uses `--region` on `vm-ha`, `apply`, `prep-network`, `status`, and
  `destroy`, with CLI override precedence over `gateway_group.region` and
  top-level `region_id`. Alignment hardening prevents
  `--force` from reaching a conflicting candidate, binds the approved plan
  inside the executing apply engine, suppresses raw apply/provider diagnostics,
  and routes a verified `REMOVED` tombstone back through canonical provisioning.
  Interactive text runs now review an approvable exact plan and continue in the
  same invocation only after a default-No confirmation; refusal performs no
  mutation and remains exit `3`. Sanitized stderr progress now reports each
  authoritative healing, VM-HA control-service, wait, and verification phase
  while JSON stdout remains one stable result document. Each phase now leaves
  one terminal row with a green success check or a fully red failure x, and
  bounded waits use an animated interactive spinner instead of a literal
  ellipsis and rewrite that active row instead of appending poll lines. Known
  retriable Nebius SDK diagnostics no longer print raw tracebacks through the
  spinner, while final provider exceptions retain sanitized failure handling.
  Required activation failures preserve a bounded sanitized command class and
  exit result, and apply-owned activation exits now retain convergence and
  service-journal guidance instead of being misclassified as authentication
  failures.
- Fixed a VM-HA activation crash loop caused by a manual transfer request being
  accepted after a contradictory durable transfer lineage had already started.
  New requests now fail before publication, while upgraded controllers retire
  only an exact conflict proven to be later than the authoritative lineage.
  The guard, controller, and health monitor now preserve their shared systemd
  runtime directory across stop/restart cycles, preventing a controller crash
  from transiently making the guard's routing lock read-only.
- Fixed planned VM-HA failover/failback observation when the guarded
  controller transiently reports `controller-step-failed`. The CLI now stays
  attached through an exact current-request `effect-failed` transition only
  while the controller checkpoint still owns that same pending operation,
  reports that forwarding remains fenced, and retains the existing bounded
  deadline and terminal ownership/redundancy proof. Missing, foreign,
  malformed, or mismatched retry evidence still fails immediately with safe
  status and controller-journal guidance; no CLI-side effect retry, service
  restart, rearm, schema, or fencing change was added.
- Bound VM-HA credential-file authentication to one exact Nebius service
  account, authorized key, project, source, and digest. Apply authenticates the
  managed source with a bounded forced-renewal `whoami()` before lifecycle,
  cloud, SSH, or gateway mutation and rejects staging drift. The
  immutable runtime, operation, staging, and lifecycle records carry only
  non-secret IDs and digests. Each controller startup now revalidates its
  canonical installed bundle and exact current-start identity before cloud or
  forwarding effects. Only a recent preflight from the same systemd invocation
  is consumable once; a restart, direct controller launch, or rearm process
  proves identity online again. Installed payload reads are bounded and every
  startup invalidates stale verified status before parsing. Public status
  exposes only a closed safe state and reason. Active lifecycle identity drift
  blocks without compatibility adoption, account rebinding, or key rotation.
  Interrupted `ACTIVATING` retries now compare lifecycle credential bindings
  with the already authenticated apply credentials instead of a cloud-only
  observation, so exact identities resume while credential drift still blocks.
- Fixed automatic VM-HA takeover after the configured-passive member had
  become owner and was then stopped externally. Either exact non-owner can now
  detect current-owner loss and enter the same suspicion, stopped-owner,
  detach, attach, ownership-confirmation, route, forwarding, and standby-rearm
  workflow. Planned failover/failback remain role-bound, and no automatic
  transfer occurs while the current owner is healthy. The last accepted mTLS
  heartbeat is now checksum-persisted behind its anti-replay boundary and
  reloaded after controller restart as stale parity evidence only. Its peer
  boot and sequence must exactly match the replay high-water mark, so a crash
  between replay and heartbeat persistence discards the older cache and blocks
  transfer until fresh exact parity arrives rather than restart-looping or
  reusing stale evidence.
- Fixed false planned VM-HA standby-restoration timeouts by giving preparation,
  request-to-cutover observation, and post-cutover restoration independent
  bounded deadlines while preserving one total elapsed clock in user output.
  Failover and failback now show rearm/Compute restoration phases even when
  detailed cutover progress is unavailable, and partial-completion errors
  report cutover, restoration, and total time separately. Rearm publishes its
  durable `starting` checkpoint/status before the synchronous Compute start.
  The controller now owns its runtime directory through shutdown and enters
  its guarded readiness boundary before `network-online.target`, removing the
  observed FRR/network ordering cycle without weakening
  guard/controller-before-FRR safety.
- Added exact, presentation-only phase reporting for planned VM-HA failover and
  failback. The agent binds a bounded private transition history to the current
  request, transfer lineage, checkpoint, boot, generation, allocation, and
  controller postconditions; the CLI reports new stop, shared-IP, ownership,
  VPN, route, forwarding, and rearm phases immediately and repeats them about
  every five seconds. Missing or invalid progress retains the existing coarse
  fallback, including after fine evidence disappears, and cannot affect
  transfer authority. Added a standalone exact-identity strict-SSH one-way 5 Hz
  diagnostic probe under `misc/`; it rejects remote and ping runtime errors
  without partial evidence and never drives or gates the product transfer.
- Changed planned VM-HA `failover vm` and `failback vm` to default to concise
  human-readable text without raw request or no-op JSON. Automation can opt in
  to the former sorted records with `--output-format json`; invalid formats are
  rejected before authentication or effects. Progress now uses the exact
  `elapsed, cutting over...` and `elapsed, restoring standby...` forms without
  parentheses or a trailing single period.
- Fixed planned VM-HA transfer completion so `failover vm` and `failback vm`
  report safe cutover and standby restoration as separate timed phases and
  print terminal success only after both gateway Computes are `Running`, the
  former owner is alias-free and freshly standby-ready, and final cloud and
  agent observations remain stable. A blocked or timed-out rearm now reports
  safe partial completion and the supported `vm-ha` retry instead of a
  false full success. Definite Compute-start failure remains durably blocked
  without terminating the long-running owner reconciler, same-owner no-op
  requires healthy redundancy, and `status` now shows an identity-free
  `Redundancy`/`Rearm`/`Action` summary below its unchanged member table.
- Fixed planned VM-HA failback and failover when the non-owner retained an
  otherwise exact promotion receipt from the prior deployed generation. The
  controller now retires that receipt only at the first explicit, still-exact
  pre-transfer effect, then records current-generation lineage before stopping
  the former owner; foreign, malformed, already-started, or topology-drifting
  cases remain fail-closed. Both VM transfer commands now stay attached until
  a committed promotion, exact active status, route receipt, stopped former
  owner, and independently stable cloud ownership are proven. Explicit
  `--output-format json` preserves the request record on stdout, while
  role-specific start, five-second elapsed progress, failure, and terminal
  success messages are emitted on stderr.
- Fixed VM-HA apply when the retained current owner is still active as its
  exact-generation apply lock arrives. The lock now fences that owner before
  passive materialization, retires an obsolete autonomous local-repair attempt,
  and keeps both members locked until the existing owner-first release path.
- Fixed `status` so every configured tunnel remains visible when StrongSwan
  reports no active IPsec security association for all or part of a gateway's
  configuration. The primary table preserves configured tunnel name, role,
  gateway, and peer while reporting unobserved tunnels as `IPsec` `NONE`;
  unexpected runtime-only tunnels are appended, and only a VM with no
  configured or runtime tunnels receives `No configured tunnels`.
- Added static-only explicit VM-HA convergence to `add-routes-local` without
  creating a second route writer. The command now verifies the controller
  capability on both installed members, requires the exact quiescent ACTIVE
  generation and stable owner/allocation authority, and waits up to 120 seconds
  for the autonomous controller's route receipt plus an independent VPC
  postcondition. It never submits a repair request or mutates controller-owned
  routes directly. Exact-prefix foreign occupancy blocks safely, while unequal
  overlaps such as a foreign `/32` inside a managed `/24` remain untouched.
- Fixed static VM-HA route convergence when controller-owned routes retain
  unrelated customer labels. The observer now requires the complete exact
  authority-label subset without rejecting metadata the controller preserves.
- Fixed static `list-routes-remote` status for IPv4 host routes. Linux may
  render an installed `/32` destination without its prefix length; route
  observation now compares canonical IPv4 networks, so that equivalent kernel
  entry is reported as installed while genuinely absent prefixes remain
  missing.
- Added `apply --prepare-vm-ha-peer-rotation` as the successful,
  provider-neutral checkpoint for IPsec peer credential changes across static,
  BGP, and schema-valid mixed VM-HA configurations. It stages and activates the
  exact generation while leaving both members passively fenced and locked;
  peer mutation remains operator or provider-adapter owned, and ordinary apply
  remains the only path that unlocks the owner, proves mode-appropriate route
  readiness, and enables forwarding. The narrower GCP Classic adapter still
  requires a complete retained graph and exact two-member GCP/static topology,
  revalidates resource identity after confirmation, and removes every planned
  route after a post-mutation failure unless absence is proven.
- Fixed static-only VM-HA activation when FRR reports its valid no-peer BGP
  summary as an empty object. The controller now treats only that exact shape
  as an empty configured-peer set, so cold owner tunnel preparation can run
  instead of timing out behind an all-false readiness projection; other
  incomplete FRR summary shapes remain fail-closed.
- Fixed VM-HA apply so an unset `VPNGW_SSH_HOST_KEYS_DIR` uses the owner-only
  `~/.ssh/nebius-vpngw/host-keys/<gateway-group>/<scope-sha256>` hierarchy. The
  complete deployment scope isolates same-named gateways. Actual apply creates
  that default and atomically prepares missing Ed25519 server keys only for
  genuinely fresh members; dry-run stays write-free, filesystem errors stay
  sanitized, explicit directories stay operator-owned, and retained members
  still require original matching trust evidence before cloud mutation.
  Recreation against a managed receipt or explicit exact pin now fails without
  persisting a mismatching replacement key. `create-config` remains a
  secret-free YAML authoring command; topology-aware key preparation stays in
  `apply`. Existing deployments can now migrate an exact retained-member
  Ed25519 pin from a safely snapshotted, read-only `~/.ssh/known_hosts` entry;
  when public trust or original private material is still missing, apply can
  recover the exact current or lifecycle-bound legacy product identity from
  persisted Compute cloud-init before strict SSH verification and managed
  publication. Static and BGP modes share the same recovery path.
- Updated `list-routes-local` to label explicit VM-HA gateway headings from
  the same stable owner snapshot used by its advertisement audit. The current
  owner is shown as green `ACTIVE`, the other member as `STANDBY`, and
  unavailable or changing authority as `UNKNOWN`; configured tunnel roles and
  non-VM-HA output remain unchanged.
- Added explicit, secret-safe GCP Classic tunnel credential rotation for the
  isolated static VM-HA fixture. The helper can read exactly two named PSKs
  from a private mode-`0600` VPNGW YAML, deletes only the planned static routes
  and tunnels when `--rotate-existing-tunnels` is supplied, recreates both
  tunnels before restoring routes, and retains ordinary create-only behavior
  plus all addresses, target gateways, and forwarding rules. Missing retained
  infrastructure and private-config topology drift now fail before mutation.
- Fixed the standalone PyInstaller binary entry point so the frozen CLI starts
  outside normal package execution. The integration build now runs the actual
  binary and inspects its archive for the route-maintenance service and timer.
- Fixed recurring VM-HA standby routing drift by making the five-minute route
  owner current-boot and role aware. Exact active authority retains the full
  reconciler; a forwarding-fenced passive member can remove only table 220 and
  the broad APIPA route, while stale or blocked authority cannot mutate routes.
  Passive readiness, heartbeat/status evidence, and read-only routing health
  now fail closed on rule-backed or route-only table 220 state and broad APIPA
  drift without changing public CLI, configuration, or persisted schemas.
  Exact token matching prevents unrelated priority-220 or table-2200 rules
  from being reported or removed, and status directs this drift to the periodic
  owner or supported apply path rather than the non-repairing rearm workflow.
  Linux systems where a successfully flushed table 220 no longer exists are
  now recognized through a fail-closed all-table JSON read instead of rejecting
  the clean state because a direct missing-table query returns nonzero.
- Added a per-deployment VM-HA SSH trust store under
  `~/.ssh/nebius-vpngw/<scope-sha256>/`. Actual `apply` can safely create,
  repair, or migrate its public-only exact member pins from retained host-key
  material or a validated explicit override; dry-run, status, routes,
  transfers, and mTLS operations remain read-only. Stable hostname aliases
  survive management-address changes, explicit overrides remain strict, and no
  path uses network-only enrollment or disabled verification. The general user
  file is now consulted only as a
  bounded read-only migration source and never becomes canonical or writable.
  SSH protects operator management, while mTLS protects
  member-to-member HA heartbeat and readiness evidence. Alignment also restored
  stable-identity binding for route and removal SSH, rejects conflicting or
  raced retained host-key evidence, and keeps the generated projection usable
  by older address-based releases.
- Migrated setuptools-scm tag matching to its supported nested configuration
  and made source-checkout version discovery reuse that canonical project
  configuration without writing version files. Local tests and builds no longer
  emit the deprecated `tag_regex` warning, while tag and version semantics stay
  unchanged.
- Fixed command ordering and applicability failures with Typer releases that
  vendor Click. The custom order hook now type-checks across the supported Typer
  range, and unsupported topology, mode, or flag combinations retain their
  sanitized nonzero CLI errors through Typer's public exception boundary.

- Aligned every public CLI leaf and option with ordinary versus explicit VM-HA
  topology and static versus BGP routing. `add-routes-local` now preserves
  direct VPC route management only for ordinary gateways; VM-HA BGP skips
  member-primary route mutation and repairs only exact advertisement drift,
  while VM-HA static directs reconciliation to `apply`. BGP workflows verify a
  read-only installed-agent capability contract before route mutation, route
  and repair failures exit nonzero without a completion banner, and static
  route discovery now includes enabled per-tunnel prefixes. Direct tunnel
  restart/failover/failback and destroy reject VM HA before external effects,
  tunnel failover/failback reject static mode, and the exact 18-leaf flag/alias
  and four-mode applicability matrix is regression-tested. Mixed ordinary
  static/BGP deployments now inspect FRR only on gateways that own BGP policy;
  VM-HA route operations freeze the same exact per-member SSH host pins as the
  lifecycle paths before authentication, and transport or unexpected SDK
  failures cross one sanitized typed route boundary.

- Fixed VM-HA BGP export safety by applying an explicit outbound allow-list or
  deny-all route-map to every enabled peer, verifying owner/passive Adj-RIB-Out
  parity before readiness, and completing passive firewall/routing hygiene
  before its materialization receipt. `list-routes-local` is now strictly
  read-only and reports owner-aware `MATCH`/`DRIFT`/`UNKNOWN`; explicit route
  mutators never reload on incomplete evidence or changing HA authority.
  Runtime parity now omits disabled tunnels while still inspecting disabled-only
  BGP configurations for stale live peers, detects unexpected live peers, and
  verifies route-only table 220 cleanup. Failed FRR activation is not persisted
  as applied, mixed-time audit evidence becomes `UNKNOWN`, and explicit repair
  reconciles only the installed config under an exact lock-held
  owner/allocation/generation plus target-member epoch tuple. It also rejects
  concurrent apply or mTLS writer inhibition and holds both the apply/rearm and
  mTLS writer locks through authority validation and rendering instead of
  remotely overwriting the deployed config.
- Fixed fresh VM-HA passive materialization so exact deny-all safety no longer
  depends on every BGP session already being established. The transition now
  requires the exact live peer set, an empty Adj-RIB-Out for each established
  peer, and exclusive running-config bindings to the deny-all route-map; audit
  and readiness remain unknown until all expected peers establish.
- Fixed current-owner restart materialization when a prior durable route
  receipt exists. Receipt revalidation now projects as unproven while the
  guarded local data plane is unavailable, allowing passive materialization to
  run before the receipt is revalidated; promotion remains blocked meanwhile.
- Fixed repeated passive transitions in the same boot and generation so the
  controller cannot accept an earlier materialization receipt while a requested
  agent reload is still changing FRR. The prior handoff is durably invalidated
  first, and controller evidence begins only after a newly written receipt and
  routing-lock handoff.
- Separated exact BGP export convergence from the short agent-materialization
  poll. Owner activation now retains its forwarding fence while allowing up to
  one bounded minute for FRR sessions and Adj-RIB-Out to converge after reload.
  The controller's resolved VM-HA projection now also retains
  `gateway.local_prefixes`, so its expected per-peer export manifest matches
  the full configuration used by the active renderer. Terminal mismatch
  diagnostics report aggregate peer and prefix counts without exposing their
  values.
- Fixed `list-routes-local` with current Nebius Python SDK releases by using
  public package-facade VPC clients instead of removed generated protobuf
  modules. Local route output now follows every allocation, subnet, network,
  and route page before rendering, while `list-routes-remote` retains its
  owning-gateway and connection-peer scoping.
- Simplified `status` presentation without weakening its evidence checks. The
  primary VPN table now omits the redundant `Traffic State` column and folds
  complete tunnel names instead of ellipsizing them; runtime differences stay
  visible in `Traffic Override`. Explicit VM HA now renders one four-column
  `Gateway`/`Role`/`mTLS`/`Ready` table, reports the authoritative owner as
  `active`, the non-owner as `standby`, and unproven ownership as `unknown`
  without appending configured role preference. It colors good states green and
  all other states red and keeps the aggregate classification in the table title.
- Fixed misleading `apply` progress around gateway-network and existing-VM
  discovery. Optional `gateway_group.network_id` discovery is now reported
  once during provisioning while VM-HA still performs every authoritative cloud
  reread, and existing instances are described as recreation candidates only when
  `--recreate-gw` is actually active.
- Fixed `add-routes-local` progress when live BGP advertisements already match
  the current YAML. The no-op path now reports only its completed audit and
  success instead of listing skipped repair work; proven drift reports two
  conditional repair phases for reconciliation and post-repair verification.
  BGP route discovery failures now abort before partial VPC route reconciliation
  and report sanitized errors instead of copying remote diagnostics.
- Fixed interrupted VM-HA activation when an obsolete local route-ledger
  identity is already absent from cloud state. Apply now retires it only after
  target revalidation and two identical route reads, scopes status authority to
  exact current-cluster labels, and projects live writer/guard state instead of
  a stale successful snapshot. Current Nebius subnet status pools are also read
  without triggering the deprecated CIDR accessor.
- Fixed VM-HA agent package preparation so the uploaded artifact retains its
  valid wheel filename during remote installation. This lets `apply` install
  the managed-mTLS helper and reconcile its cryptography/CFFI dependencies
  before beginning identity enrollment.
- Fixed fenced VM-HA generation changes on a previously promoted owner. Apply
  now writes one exact lock-bound owner-adoption declaration, the agent combines
  it with independent cloud ownership before establishing continuity, and the
  normal route and forwarding gates replace it with generation-current terminal
  evidence. Malformed, foreign, mismatched, or orphaned declarations still
  block safely.
- Replaced operator-supplied VM-HA PKI with product-managed direct-pinned
  mutual TLS. Each VM generates and retains its own fixed-profile self-signed
  ECDSA identity; only public leaf receipts cross exact-pinned SSH. `apply`
  bootstraps identities, leaves healthy pairs unchanged, and replaces only a
  fenced member. The new digest-approved `vm-ha --rotate-mtls` action performs a
  resumable passive-first two-member rotation with controller/rearm inhibition,
  three fresh authenticated observations, exact pruning, and no scheduled
  renewal. Status reports only each member's closed mTLS health state; epochs,
  fingerprints, phase, and inhibition stay internal. VM-HA YAML contains no
  runtime credential path; apply owns internal node-local credential
  references, and the unreleased operator-PKI shape and heartbeat-v1 protocol
  have no compatibility reader.
- Fixed explicit VM-HA status SSH diagnostics and route-authority reporting.
  Every probe now uses the configured management user and key, exact host pins
  are isolated per member without permissive fallback, and missing trust is
  reported as `ssh-trust-unavailable` instead of making both controllers
  unknown. Cloud authority now distinguishes route-target, managed-record,
  prefix-set, and shared-allocation next-hop drift and emits a reason-specific
  apply repair action. `vm-ha` delegates exact standby restoration to the
  internal start-only writer and does not grant that writer trust, generation,
  local-route, cloud-route, allocation, firewall, or forwarding authority.
- Removed the unpublished `vm-ha-recover` command and its duplicate private
  agent flag. Ordinary `status` now owns the single VM-HA status surface with
  one concise, identity-safe four-column table and two configured-member rows.
  It uses cloud and lifecycle authority for ownership, validates controller
  evidence, and reports healthy, degraded, transitioning, blocked, or unknown
  state without mutation or inline recovery guidance.
  Read-only status now accepts unresolved tunnel-PSK environment references
  while retaining strict operational placeholders, agent-generation
  self-consistency, two-member parity, and non-secret policy-digest checks.
- Consolidated manual traffic-transfer commands under resource subcommands.
  Migrate `vm-ha-failover` to `failover vm`, `vm-ha-failback` to
  `failback vm`, flat `failover [TUNNEL_NAME]` to
  `failover tunnel [TUNNEL_NAME]`, and flat `failback [TUNNEL_NAME]` to
  `failback tunnel [TUNNEL_NAME]`. The four old paths are removed without
  aliases; leaf options, VM-HA fencing and ownership checks, request schemas,
  and tunnel behavior are unchanged. Bare `failover` and `failback` show group
  help and perform no operation.
- Aligned the public CLI help with the configuration and VM-HA workflows. The
  top-level help now includes a safe quick-start sequence, and every public
  command help page includes practical, command-specific invocation examples
  without changing flags, behavior, confirmations, approvals, or fencing.
- Added `vm-ha` for guided conversion of a supported ordinary
  single-VM config into a new explicit two-member VM-HA candidate. The
  two-phase wizard preserves the raw source and environment references,
  derives passive-member tunnel counterparts, can separately reserve only the
  deterministic passive public allocation, stops without a draft while peer
  setup is pending, and conditionally publishes a complete mode-`0600`
  credential-path-free candidate without clobbering a racing writer. The later
  exactly approved `apply` owns managed runtime credential enrollment before
  continuing through the migration workflow.
  Existing `create-config`, `prep-network`, `validate-config`, and `apply`
  contracts remain available and unchanged.
- Added a schema-backed `create-config` wizard for interactive terminals, with
  typed guidance, help/back/quit controls, BGP and static connection flows,
  explicit default-disabled VM-HA setup, PSK environment references, redacted
  review, and atomic publication. Non-TTY and `--no-interactive` invocations
  retain the existing commented template, while `--interactive` forces the
  wizard. The wizard can optionally run network preparation after a separate
  default-No cloud-effect confirmation; the supported `prep-network` command
  remains available and both entry points share one internal preparation path.
- Fixed Classic GCP VM-HA creation ordering so both paths finish their missing
  address, gateway, forwarding-rule, and tunnel mutations before any new
  static route is created. Compatible partial graphs remain idempotently
  resumable and no retained resource is deleted.
- Hardened VM-HA pre-mutation validation: stale persisted status from an older
  boot is projected as ownerless and blocked even after the current guard is
  installed; managed TLS identities must pass fixed-profile validity, exact
  DNS and URI identity, local key match, direct peer-pin verification, and
  bidirectional authenticated transport checks; rendered secret-bearing VM-HA
  configuration is uploaded only through a private, cleaned staging directory;
  and the Classic GCP helper rejects non-Premium addresses or forwarding rules
  and non-`EXTERNAL` forwarding schemes before resolving secrets or creating
  resources.
- Added isolated static-only VM HA for GCP Classic VPN. Static passive members
  remain Compute-warm but terminate their IKE SAs; after the former owner is
  `Stopped` and the shared allocation is confirmed on the candidate, one
  checkpointed preparation action establishes that candidate's tunnel while
  forwarding remains fenced. A dedicated `--classic-vm-ha-peer` helper creates
  two one-to-one Classic gateways, tunnels, and explicit-priority routes with
  secret-safe PSK transport and no Cloud Router or BGP resources. Existing BGP
  warm-standby behavior and mixed-connection configuration validity are
  unchanged. Apply and restart recovery also let an already-authoritative
  configured active owner prepare its static tunnel and routes without
  manufacturing automatic-transfer lineage. A promoted configured-passive
  owner may perform the same owner-only recovery only when an exact terminal
  promotion receipt matches the unchanged cloud ownership epoch.
- Fixed live static-HA recovery and status defects. VM-HA status now compares
  persisted guard evidence with the machine's actual current boot before
  reporting owner, forwarding, or standby readiness; interrupted apply no
  longer reinterprets an already-committed promoted owner as a new automatic
  transfer; and CLI status reports a tunnel-cold standby with zero IKE SAs as
  `No tunnels` instead of a parse failure.
- Completed isolated non-production Classic static-HA acceptance for initial
  steady state, planned failover/rearm, planned failback/rearm, and automatic
  failover/rearm. Each transfer observed the former Compute owner `Stopped`,
  exact candidate ownership before tunnel preparation, route reconciliation
  before forwarding, one owner-aligned Classic IKE SA, complete retained GCP
  resources, successful workload request/reply traffic, and an unchanged
  healthy four-tunnel BGP-only fixture. All review resources remain deployed.
- Fixed two VM-HA activation and planned-transfer admission defects found during
  live parity validation. Restoring forwarding on an already-authoritative
  current owner no longer fabricates transfer lineage, and a fresh passive
  standby is now validated by its fenced current-boot guard without requiring
  an active-owner controller-ready boot marker. Also documented that the
  supported role-neutral GCP warm-standby topology requires owner-following BGP
  routes; configured-role Classic VPN static-route priorities cannot safely be
  mixed into that topology.
- Fixed the remaining VM-HA warm-standby correctness gaps. Repeating a planned
  transfer to the exact healthy owner is now a request-free no-op; retained
  Compute-start journals are compare-cleared only after exact terminal success;
  explicit retry authority is consumed before one logical attempt; apply,
  removal, retry submission, and rearm share one stable-inode `fcntl` writer
  lock that survives deactivation; planned preparation bounds Compute polling,
  pinned SSH, and every fresh standby read under one deadline; and unchanged
  heartbeat v1 semantics now allow exact passive readiness to satisfy the
  owner-side redundancy panel. Planned status samples now enforce the complete
  runtime binding, and HA removal gates and drains both members before either
  deactivation, checkpoints that barrier, and resumes partial teardown without
  contacting an already-deactivated agent. Ambiguous evidence still fails
  closed.
- Refactored VM-HA promotion around typed, sticky planned-failover,
  planned-failback, and automatic-failover lineage plus a terminal promotion
  receipt. An independent start-only systemd reconciler now automatically
  restores the exact stopped former owner as an alias-free warm standby after
  commitment, while role-neutral `vm-ha` submits explicit retry intent
  through the exact owner. Planned failover and failback share the same
  stopped/starting/running preparation and fresh `standby_ready` gate; status
  adds a resource-identity-free redundancy panel and phase durations. Public
  VM and tunnel transfer behavior, role-bound transfer requests, heartbeat v1,
  lifecycle v4, checkpoint v4, strict former-owner `Stopped` fencing, and
  explicit-only failback remain unchanged. Standby evidence at least 10 seconds old now
  fails closed instead of remaining ready indefinitely on the same boot.
- Added the planned VM ownership transfer now exposed as `failover vm`.
  It submits strict configured-passive intent only after a read-only exact
  active-owner lifecycle and cloud preflight, while the existing controller
  retains all generation, readiness, former-Compute `Stopped`, allocation
  re-read, route, and forwarding gates. Tunnel-level `failover tunnel` and VM
  `failback vm` retain their established behavior.
- Added bounded repair-before-promote behavior for VM HA. A fresh unhealthy
  owner receives one persisted five-second local repair attempt with the final
  second reserved for a direct forwarding fence; redundant BGP neighbor loss
  remains forwarding only with complete required-prefix/XFRM coverage. VM-HA
  tunnel monitoring is observer-only, status exposes the secret-free attempt,
  checkpoint v4 migrates v1-v3 state, and the existing authoritative
  former-Compute `Stopped` requirement remains unchanged before allocation,
  route, or forwarding transfer.
- Fixed manual VM-HA failback after a real promotion leaves the
  configured-active request target stopped. The shared planned-transfer
  preparation now asks the independent owner-side rearm reconciler to start
  only that exact alias-free target, waits for pinned SSH and fresh passive
  readiness, and re-reads exact cloud ownership before submitting the existing
  fenced controller request. No operator CLI path starts Compute directly.
- Completed authorized non-production VM-HA acceptance with independent cloud,
  host, route, log, and real workload-VM evidence for steady state, BGP
  automatic failover, supported manual failback, Classic-VPN static failover,
  passive cold reboot, and final active/passive convergence. The retained test
  configuration uses only environment-backed PSK references.
- Fixed the VM-HA standby boot race where systemd could report StrongSwan
  active before VICI accepted requests. The blocked guard now stops and proves
  inactive only the exact active StrongSwan unit when connection unloading is
  unavailable, and VICI readiness requires a live Unix-socket connection
  rather than a stale pathname.
- Fixed fresh VM-HA member SSH enrollment by proving the selected mode-`0600`
  management private key matches the configured public key before cloud
  mutation, validating the rendered `sshd` configuration, activating either
  Ubuntu's socket-based or a service-based SSH model, and requiring a live
  port-22 listener before cloud-init completes.
- Added strict current-SDK recovery for VM-HA cloud effects: exact typed
  operation-lookup `UNIMPLEMENTED` resubmits only the same idempotent mutation
  and requires the same operation ID, while exact typed allocation
  `ALREADY_EXISTS` requires a complete exact-name resource reread. Completed
  lifecycle effects and pre-Compute allocation bindings now replay without
  reopening consumed guards or weakening resource-specific postconditions.
- Added `--psk-source-config` to the explicit GCP VM-HA fixture so one private,
  regular, mode-`0600` VPNGW config can supply exactly four existing PSKs,
  bound to the exact connection and tunnel names independent of YAML order,
  without placing them in process arguments, child environments, output, or
  temporary files.
- Replaced the nonfunctional legacy Service Account IAM scaffold with the
  current generated Nebius SDK clients and supported CLI impersonation. For
  ordinary gateways, explicit `apply --sa` enforces one dedicated same-name group, sole
  service-account membership, exactly one project `editor` permit, bounded
  secret-safe token capture, and fail-closed behavior with no ambient-credential
  fallback. VM-HA rejects this option and uses its deterministic managed
  runtime identity.
- Added an explicit, backward-compatible GCP two-member VM-HA peer mode with
  one regional HA VPN gateway, mirrored two-IP external peer resources, four
  tunnels/interfaces/BGP peers, member-grouped advertised priorities,
  secret-reference-only output and anonymous-descriptor secret delivery,
  bounded gcloud calls, collision-safe names, fail-closed read errors, exact
  IKEv2 and resource-shape validation, and read-only status/dry-run behavior.
  Legacy GCP status no longer starts browser login or changes the active
  gcloud project. Generated VM-HA lifecycle and writer-lock files are ignored
  as local control-plane state.
- Reduced local unit-test feedback time without changing production behavior,
  test selection, or assertions: the VM-HA crash-replay matrix no longer waits
  through listener-startup pacing outside that fixture's contract, while the
  dedicated retry test still verifies the exact production delay schedule.
  Five comparable 682-test runs improved from a 4.07-second to a 2.80-second
  median locally. A current 1,284-test remeasurement also removed a test-only
  two-second SDK operation polling delay while preserving the real waiter and
  request assertions; five comparable serial runs improved from an 8.98-second
  to a 7.03-second median.
- Hardened the existing Python project without changing its supported package,
  CLI, configuration, persistence, or release contracts: source-checkout
  `git describe` fallback now has a finite timeout, focused tests bind the
  established Python/entrypoint/SCM/Makefile contract, and standard local
  coverage, tox, and nox artifacts are ignored.
- Kept accepted VM-HA cloud-operation receipts durable when the SDK reports a
  terminal failure, so recovery cannot treat an unsuccessful operation as
  completed, and exposed the supported `apply --sa` option in CLI help.

- Made interrupted VM-HA activation resume from the exact v4 `ACTIVATING`
  lifecycle without re-entering provisioning, after stable cloud, member,
  allocation, route-target, and runtime-binding validation. Managed route
  replacement now uses a backward-readable v2 mutation journal containing the
  exact rollback snapshot, phase, and accepted Nebius operation; restart
  resumes delete, create, or restore by operation identity, and terminal create
  failure restores and verifies the original route before reporting failure.
- Hardened opt-in VM-HA crash and drift recovery with lifecycle v4 path-level
  cloud-effect guards, persisted accepted SDK operations and bounded HA-only
  waits, controller checkpoint-v2 transfer continuity with conservative v1
  reproof, typed stale-versus-foreign activation status, and exact final
  `ACTIVE` persistence recovery that restores and verifies the passive then
  active exact-operation apply locks when the lifecycle remains at
  `ACTIVATING`. Compute-create postconditions now reject unrelated aliases or
  substituted disk, allocation, NIC, project, and subnet identities, and all
  HA observation calls use the bounded SDK policy. V2/v3 lifecycle records and v1
  controller checkpoints remain readable, ordinary non-HA behavior is
  unchanged, and pull-request CI now runs the canonical all-source mypy gate.
- Made the first ordinary-to-VM-HA migration additive with post-provision
  activation checkpoints: `apply`
  retains the configured active VM and its disk, NIC, primary private address,
  public address, and unrelated aliases; provisions only the passive; and uses
  one movable secondary private alias as the HA address. The migration now has
  a read-only `--dry-run`, exact desired/current-state
  `--approve-vm-ha-migration DIGEST` approval, domain-separated
  `--recover-vm-ha-migration DIGEST`, a fsynced and CAS-protected v3 lifecycle
  transaction with mutation-time v2 successors, checkpointed replay-stable
  provisioning, strict allocation and member identity validation,
  passive-first staging, node/generation-bound apply locks, timeout-safe route
  reconciliation, pinned exact-status verification, and `ACTIVE` written only
  after active-first/passive-last unlock proof. Ordinary omitted/disabled HA
  apply performs no speculative HA discovery or SSH deactivation.
- Selected every `tests/integration` module in the integration test lane,
  including the composed VM-HA failover and runtime tests.
- Selected both complete composed VM-HA runtime and failover suites in the
  ordinary pull-request safety lane instead of leaving crash-replay and
  transition-ordering cases to manual integration runs.
- Fixed HA-to-ordinary apply ordering so both former HA members are discovered
  independently of the new instance count using the requested service account
  before any operator-authenticated cloud read, failing before discovery rather
  than falling back to ambient credentials when its token is unavailable,
  pinned and identity-rechecked, deactivated and verified (including
  retired-node services), and only then allowed to enter ordinary provisioning.
- Fixed the VM-HA clean-node bootstrap cycle by moving both initial owners
  through a non-forwarding passive materialization state, verifying that
  current-boot postcondition during passive-first activation, and reserving
  forwarding, firewall, cloud, and VPC route effects for exact active authority.
  VM-HA apply also rejects missing or unusable pinned SSH host trust before cloud mutation.
  Fresh members now receive prevalidated unencrypted private host keys matching
  their exact pins, while retained members are identity-verified before any
  mutation without requiring operator retention of server private keys. All
  VM-HA SSH paths consume one protected policy snapshot, and cloud-init
  enrollment fails before resource mutation when its structural anchors drift.
- Added explicit, default-disabled two-node VM-level active/passive HA with
  immutable generation and credential staging, authenticated peer state,
  authoritative stopped-owner and shared-secondary-alias fencing, owner-gated static
  and BGP route reconciliation, cold-start forwarding guards, durable recovery,
  status, and fenced manual failback while preserving omitted and disabled
  non-HA behavior. Deterministic offline two-node tests cover negative fencing
  and readiness gates plus restart after every takeover effect; live readiness
  remains a separately authorized validation boundary.
- Added concise static and BGP example configurations and clarified the subnet
  and route-table resources created by `prep-network`.

## [nebius-vpngw-v0.5.9] - 2026-07-07

- Added an ESP4 readiness preflight for new gateway VMs and a
  `misc/fix-vpngw-esp4.sh` repair helper for existing gateways affected by
  Ubuntu Dirty Frag module-block mitigations.
- Added a project mypy check and fixed current static typing errors in the
  VPN gateway source tree.
- Fixed local and release wheel builds by declaring the `vcs-versioning`
  provider required for the configured `semver-pep440` version scheme.
- Fixed release workflow artifact glob resolution so actionlint/shellcheck
  validation does not depend on unsafe word splitting.
- Fixed route command SSH handling so `add-routes-local` BGP route discovery and
  `list-routes-remote` gateway queries honor configured SSH user and private key
  settings.

## [nebius-vpngw-v0.5.8] - 2026-04-15

- Fixed explicit `gateway_group.external_ips` reuse for pre-created public IP allocations:
  - `apply` and `prep-network` now resolve existing public allocations by the requested IP in the current project before attempting to create a new one
  - explicit-IP runs now fail fast when the found allocation is still attached to another resource instead of warning and continuing
  - stale CLI-owned allocation names no longer silently override a different requested IP from YAML
  - removed cross-subnet public-allocation migration attempts; Nebius marks public allocation `subnet_id`, `cidr`, and `pool_id` immutable, so explicit-IP runs now require the allocation to already belong to the target gateway subnet
- Aligned CI/release wheel builds with the local `Makefile` build path so GitHub Actions suppresses the known transient `GlobalOverrides` warning during `python -m build --wheel --no-isolation`.

## [nebius-vpngw-v0.5.7] - 2026-04-08

- Fixed `add-routes-local` safety checks and output:
  - skip remote prefixes that overlap the target network's private pools before
    the Nebius API rejects them
  - sanitize inherited subnet status CIDRs against explicit CIDRs owned by
    other subnets before matching route-table targets, to avoid the Nebius
    inherited-pool display/API status bug
  - only treat an existing route as satisfied when the destination CIDR also
    points to the expected gateway allocation
  - when rerunning without `--summarize`, prune broader `vpngw-*` summaries
    after the exact desired routes under them are confirmed installed, so the
    command does not leave both summarized and exact managed routes behind
  - report connection-scoped BGP route counts instead of the raw FRR table size
- Added `add-routes-local --swap-route-table`:
  - builds a fresh custom route table per selected subnet
  - copies preserved non-`vpngw-*` routes from the currently attached table
  - rebuilds managed VPN routes from the current YAML before cutover
  - validates the replacement table before reattaching the subnet
  - requires explicit confirmation and writes rollback spec files plus exact
    `nebius vpc subnet update --file ...` rollback commands
  - updated live CLI `--help` text so operators see the validation-before-cutover
    and rollback-command behavior directly in `add-routes-local --help`
  - ignores local `.nebius-vpngw-rollbacks/` recovery artifacts and trims the
    confirmation warning to the traffic-impact/rollback guidance
- Clarified the `add-routes-local --summarize` documentation in `README.md`
  and `doc/design.md` with plainer wording and concrete CIDR examples so the
  exact merge behavior is easier to understand.

## [nebius-vpngw-v0.5.6] - 2026-04-07

- Fixed BGP route scoping for multi-connection gateways: `list-routes-remote`
  now shows only the selected connection's learned paths on the owning gateway
  VM instead of repeating the full FRR table for every connection, and
  `add-routes-local` now filters learned paths to that connection's tunnel
  peers before deriving Nebius VPC routes.
- Added `add-routes-local --summarize` for exact prefix collapsing per gateway
  next-hop allocation so large remote route sets can reduce Nebius route-table
  entry count without inventing broader supernets.
- Updated versioning configuration to the current `setuptools-scm`
  `semver-pep440` scheme and aligned runtime resolution/tests so `make all`
  no longer emits the renamed-scheme deprecation warning.
- Fixed multi-VM advertised-route labeling in `list-routes-local`: BGP peers are
  now matched to connections/tunnels using both peer IP and owning gateway VM,
  so reused APIPA ranges on different instances no longer cross-label output.
- Added regression coverage for representative multi-connection topologies,
  including the example 3-site single-VM and 3-site three-VM YAML layouts plus
  the explicit tunnel-selection behavior of `failover`/`failback`.
- Clarified live CLI `--help` text for multi-connection operation so
  `list-routes-remote`, `restart-tunnel`, `failover`, and `failback` now
  describe owning-VM scoping and when explicit tunnel selection is required.
- Aligned the `vpngw` GitHub Actions workflows with the service release path:
  CI now self-validates `vpngw` workflow YAML and exercises the wheel-build
  regression test before release publication, and both workflows use explicit
  Bash defaults for consistency with the monorepo pattern.

## [nebius-vpngw-v0.5.5] - 2026-03-31

- Added regression coverage proving `publish-release.sh --prep` remains
  idempotent for unreleased versions: reruns for the same version now stay
  no-op once `Unreleased` is empty and the tag has not been created.

- Fixed `publish-release.sh --prep` changelog formatting so moving
  `Unreleased` notes into a dated release section preserves a blank line before
  the next `##` heading, keeping the file markdownlint-safe in editors.

- Changed `publish-release.sh --prep` to fail before editing `CHANGELOG.md` if
  the target tag already exists locally or on `origin`, so duplicate release
  preparation for an already-published version stops immediately.
- Fixed source-checkout runtime version fallback for release tagging without
  `setuptools-scm` installed: `nebius_vpngw.__version__` now derives from
  `git describe` before consulting a generated `_version.py`, so
  `publish-release.sh --publish` no longer rejects a fresh exact tag because of
  a stale local dev-version cache.

- Fixed `add-routes-local` for pinned multi-VM topologies: remote prefixes are
  now routed through the gateway VM that owns each connection, and BGP route
  discovery is scoped to the owning VM(s) instead of querying every gateway VM.
- Fixed `restart-tunnel <name>` for multi-VM topologies: it now targets only
  the gateway VM that owns the selected tunnel, fails fast when the tunnel name
  is unknown, and has regression coverage alongside the existing manual
  `failover`/`failback` command paths.
- Simplified manual `failover` and `failback` tunnel selection: both commands
  now take the tunnel name as an optional positional argument instead of
  `--tunnel-failover` / `--tunnel-failback`, which matches `restart-tunnel` and
  relies on schema-enforced global tunnel-name uniqueness.
- Clarified manual failover semantics in both UX and docs: `failover` now
  explicitly remains an operational override that preserves configured YAML
  roles, and `status` now reports configured role separately from current
  traffic state with a `Traffic Override` panel when runtime behavior differs
  from the configured active/passive preference.
- Aligned `publish-release.sh --prep` with the shared release-template behavior:
  it now requires a named branch and auto-configures `origin/<current-branch>`
  as upstream on the first push instead of failing with Git's default upstream
  error.
- Tightened local release gating in `publish-release.sh`: the clean-worktree
  check now includes untracked files, and `--publish` now fails before tagging
  if the target release section exists but is empty.

- Pinned `Pygments>=2.20.0,<3.0.0` directly in project metadata and refreshed
  `uv.lock` so runtime installs, dev/test environments, and generated wheel
  metadata no longer permit the vulnerable transitive version.
- Fixed `apply` agent deployment for wheel-based installs: when a fresh local build is unavailable,
  SSH push now falls back to the originally installed wheel recorded in pip
  `direct_url.json` (including direct GitHub release URLs and local wheel files)
  instead of requiring `python -m build`.
- Cleaned up version packaging/runtime wiring: source checkouts now pass the
  non-deprecated nested `scm.git.describe_command` config to `setuptools-scm`,
  and wheel builds now use a package-local `version_file` so release artifacts
  no longer include a duplicate repo-relative `_version.py`.
- Changed the local developer `make build`/`make all` path to reuse the prepared
  project virtualenv (`python -m build --wheel --no-isolation`), which avoids
  noisy isolated-build `vcs_versioning` warnings while keeping local artifacts
  deterministic.
- Fixed runtime version resolution for source/editable checkouts so `nebius-vpngw` now prefers live `setuptools-scm` git state over a generated `_version.py` cache, and `publish-release.sh --publish` now verifies local runtime version/tag alignment before pushing the release tag.
- Clarified BFD documentation and comments: support is now described as vendor/platform specific, the template/README no longer imply generic cloud-VPN support, and the misleading GCP HA VPN BFD note was removed.
- Added concise Nebius Managed Kubernetes routing guidance covering `gateway.local_prefixes`, Pod-vs-ClusterIP expectations, and the common Cilium routing/masquerade defaults operators should account for over VPN.

## [nebius-vpngw-v0.5.4] - 2026-03-16

- Tightened multi-connection validation and template guidance: tunnel names must now be globally unique, APIPA tunnel ranges and BGP inner IPs must be unique per gateway instance, and the generated config/docs now clarify the supported multi-site active/passive workflow.
- Improved `status` for multi-connection gateways: `Carrying Traffic` is now computed per connection, and live FRR multipath across overlapping prefixes is surfaced as an `ECMP Warning` that names the prefix and the active tunnels carrying it.

## [nebius-vpngw-v0.5.3] - 2026-03-10

- Made the output path optional for `create-from-peer-config`; when omitted, the generated config now defaults to `./nebius-vpngw.config.yaml`.
- Added `--local-config-file` as an output-file alias for `create-from-peer-config`, with fail-fast validation if it conflicts with the positional output path.

## [nebius-vpngw-v0.5.2] - 2026-03-08

- Expanded the pytest-based test suite, split unit/integration coverage, centralized test config in `pyproject.toml`, and added `Makefile` targets plus service-scoped CI.
- Hardened operational CLI commands: `restart-tunnel` now performs a full IPsec and matching-BGP reset, and `failover`/`failback` were tightened and validated against the active/passive HA flow.
- Improved route management for Nebius workload subnets that inherit parent network pools, and added live BGP advertisement reconciliation so route commands reflect the current YAML instead of stale FRR state.
- Switched releases to the monorepo service pattern: `publish-release.sh` now handles prep/tagging, `vpngw-ci.yml` is PR/manual only, and `vpngw-release.yml` is the dedicated tag-driven GitHub Release workflow for `nebius-vpngw-v*`.

## [nebius-vpngw-v0.5.1] - 2026-02-04

- Fail fast when `--local-config-file` is provided but the config path does not exist.
- Fail fast for `list-routes-local` when gateway VMs are missing, and avoid traceback leaks on route listing errors.
- Inline `inner_cidr` `/30` guidance in the generated config template.
- Added `prep-network` command to create `vpngw-subnet`, reserve public IPs, and write them into `gateway_group.external_ips` (or allocate requested IPs when provided).
- `prep-network` now waits briefly and retries when a requested IP is still releasing.
- Status now uses BGP session uptime (from `show bgp summary`) when available.

## [nebius-vpngw-v0.4.9] - 2026-02-02

- Updated the release tagging to the prefixed format so tags include the app name (e.g., nebius-vpngw-v0.4.9), matching the multi-project release style.

## [v0.4.8] - 2026-01-20

- Adjusted SSH deploy to avoid rebuilding wheels for pipx/release installs and to prefer local release wheels when applying.
- Made SSH usage more Windows-friendly with OpenSSH presence checks and OS-aware null device handling.
- Updated install docs to emphasize downloading release wheels (Windows) and local wheel usage for pipx installs.

## [v0.4.7] - 2026-01-12

- Added `defaults.ha_mode` (active-passive default) and schema validation enforcing exactly one active tunnel per connection per gateway instance.
- Ensured passive tunnels include `gateway.local_prefixes` in traffic selectors so failover carries data, backed by swanctl/VICI `if_id` binding.
- Switched strongSwan rendering to swanctl (VICI) for deterministic XFRM interface binding and updated docs accordingly.
- Added manual `failover` and `failback` commands with BGP confirmation + elapsed time reporting; status now displays admin-down neighbors as `Down (Admin)`.
- Status output now includes tunnel role, carrying-traffic indicator, encryption, and d:h:m:s uptime, with swanctl de-duplication; list-routes-local shows role labels.
- Improved swanctl/VICI load reliability with socket readiness checks and retries.
- Updated defaults/template: IKEv1 disabled, SHA1/MODP1024 removed, BFD support kept optional (bfdd toggled when enabled) with default disabled, DPD/BGP timers set to 5/15 and 2/6, health monitor interval 10s with ping disabled, and `gateway.ipsec_mode` explicit; condensed template comments.
- Health monitor defaults/docs now reflect 10s checks and faster detection timing; ping checks remain optional.

## [v0.4.6] - 2026-01-10

- Added health monitor improvements: respect `health_monitoring.ping_enabled`, detect stale XFRM tunnels via error-counter deltas, and guard against duplicate monitor instances.
- Updated health monitor systemd unit to use a runtime directory and writable path for the lock under `/run/nebius-vpngw`.
- Fixed `restart-tunnel` ImportError by using the resolved plan merge path in the CLI.
- Avoided overlapping XFRM policies in HA by excluding local prefixes from passive tunnel `leftsubnet`.
- Stabilized FRR installation on Ubuntu 24.04 by removing the pinned package version and adding an apply-time install fallback.

## [v0.4.5] - 2026-01-07

- Added Active/Passive HA support with BGP MED (Multi-Exit Discriminator) and local-preference for bidirectional path control.
- Active tunnels use MED=0 and local-pref=200; passive tunnels use MED=100 and local-pref=100 for deterministic routing.
- Disabled `ensure_local_prefix_routes()` in frr_renderer.py and routing_guard.py to prevent routes that break packet forwarding.
- Added `no bgp network import-check` to BGP configuration to allow prefix advertisement without kernel routes.
- Comprehensive MED documentation added to design.md with verification commands for both Nebius and peer sides.
- Enhanced Project Structure documentation in design.md and README.md with all agent modules and systemd components.
- Added MTU/MSS hardening for XFRM gateways: TCP MSS clamp, TCP MTU probing, ICMP frag-needed allowances, and explicit XFRM MTU calculation.
- Ensured XFRM interfaces and local prefix routes are enforced even when config is unchanged; state tracking now uses render version.
- Routing guard now canonicalizes internal CIDR routes (dedup + onlink metric), flushes route cache after fixes, and uses a shared lock to prevent concurrent enforcement.
- Fix-routes timer now runs the Python entrypoint with systemd ordering/conditions and config path; legacy fix-routes shell script removed.
- Deployment updates: firewall setup script externalized, systemd assets staged via SSH push, and agent restart/reload logic refined.
- XFRM IP assignment made idempotent via `ip addr replace`.

## [v0.4.4] - 2025-12-21

- Added `create-from-peer-config` command to generate YAML from vendor peer files; removed `--peer-config-file` from `apply`.

## [v0.4.3] - 2025-12-20

- Enforced nested `gateway_group.external_ips` (list of lists) in schema and removed legacy flat-list handling.
- Static routing now requires `remote_prefixes` (connection-level or per-tunnel); example configs updated accordingly.
- Firewall setup aligned with XFRM BGP: TCP/179 not exposed on eth0, with tunnel-interface allowances and ICMP handling clarified.
- Embedded config template/docs refreshed; redundant template file removed and `*.config.yaml` ignored.

## [v0.4.2] - 2025-12-19

- Secrets file logging no longer prints the file path (CodeQL clear-text logging).

## [v0.4.1] - 2025-12-19

- Deployment no longer attempts Poetry builds; wheel build uses `python -m build --wheel` only.
- Hardened strongSwan secrets write: atomic file update, 0600 perms, CodeQL justification.
- SSH push install now verifies installed version via import metadata and uses a concise success log.
- Ruff lint configuration added with project-specific ignores/exclusions (including generated `_version.py`).
- Release script changelog update keeps a blank line between release headers and content.

## [v0.4.0] - 2025-12-19

- fix changelog update issue in the release.sh script

## [v0.3.0] - 2025-12-19

- Added new flags to the release.sh script (get --help please)
- Reformated README.md and doc/design.doc
- Removed the Poetry build path so nebius-vpngw apply always builds with python -m build --wheel. This avoids the likely Poetry failure with the current pyproject.toml.

## [v0.2.0] - 2025-12-18

### Added

- Git tag–driven versioning via `setuptools-scm` with a `--version` CLI flag that surfaces the tagged release.
- Clear install paths for end users (pipx + GitHub release wheel) and developers (editable install).
- Release workflow guidance for tagging, building, and publishing wheels with GitHub CLI.

## [0.1.0] - 2025-12-17

### Added

- Initial public release of the Nebius VM-based VPN Gateway orchestrator and agent.
- YAML schema validation with embedded config template generation.
- Multi-cloud peer support (GCP HA VPN, AWS Site-to-Site, Azure VPN Gateway, Cisco IOS).
- Agent-side routing guard, XFRM interface management, and UFW synchronization.

### Changed

### Fixed
