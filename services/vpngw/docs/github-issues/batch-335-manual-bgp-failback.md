# Batch 335 — Manual BGP tunnel failback

An operator must be able to release an exclusive tunnel override while the
preferred peer is still waiting for local advertisements. Success means the
configured BGP policy is back in effect and every required destination has a
verified forwarding path. A healthy backup may carry the traffic.

| Review field | Value |
| --- | --- |
| Artifact | `remediation-batch-plan` requested through `--action create-plan` |
| Repository | `github.com/nebius/nebius-ps-services` (`R_kgDOPRGzqg`) |
| Batch identity | `335-manual-bgp-failback` |
| Owner and affected project | `services/vpngw` only, selected from the invocation folder |
| Review date and order | 2026-12-28 UTC, one selected issue in one project |
| Reviewed revision | Clean local HEAD, GitHub `main` and tag `nebius-vpngw-v0.9.2` all pointed to [8ecae2266056](https://github.com/nebius/nebius-ps-services/commit/8ecae2266056fe205b640bbee0481269ee6ea6a2) |
| Planning status | Complete. Ready for local implementation approval. |
| Implementation status | No implementation in this review. A candidate exists in [PR #315](https://github.com/nebius/nebius-ps-services/pull/315). |

## Member decisions and acceptance

| Accepted member | Assessment | Severity and priority | Acceptance |
| --- | --- | --- | --- |
| [nebius/nebius-ps-services#335](https://github.com/nebius/nebius-ps-services/issues/335), API ID `7161873671` | Reviewed, open bug. High confidence from source and offline reproduction. | High. An operator can be unable to restore redundancy while the backup still works. Address before relying on manual recovery in this topology. | All checks A1–A9 below, for Single-VM and VM-HA where applicable. |

This is a single connection-level operation shared by both deployment modes.
The report has no discussion comments at review time. Reach and outage duration
are unknown. Waiting for expiry can recover an admitted operation, but it
cannot help a request rejected at admission and it leaves a failed result.

### Related work and dependencies

- [PR #315 at 9185097fe789](https://github.com/nebius/nebius-ps-services/commit/9185097fe7893f92b414caf067477b5602d8a8b0)
  contains a candidate. The [review of that revision](https://github.com/nebius/nebius-ps-services/pull/315#pullrequestreview-6515974293)
  reports a successful HA trial with the remote promoted VM still serving.
  The PR remains open with changes requested elsewhere. The candidate is
  outside the reviewed default branch. Its live result applies to that build.
- [Merged PR #347](https://github.com/nebius/nebius-ps-services/pull/347)
  added a received-route check for manual selection after the candidate
  diverged. Keep that protection for exclusive failover. Reconcile the focused
  changes with this newer baseline before accepting any candidate.
- [#312](https://github.com/nebius/nebius-ps-services/issues/312) covers the
  surrounding SDK work. [#333](https://github.com/nebius/nebius-ps-services/issues/333)
  expands selection eligibility and [#334](https://github.com/nebius/nebius-ps-services/issues/334)
  proposes runtime preference changes. [#247](https://github.com/nebius/nebius-ps-services/issues/247)
  addressed initial origination. None is a prerequisite or member. No shared
  issue label or additional implementation batch is needed.

## Problem and evidence

1. Both [Single-VM](../../src/nebius_vpngw/agent/ordinary_selection.py)
   and the [HA mailbox consumer](../../src/nebius_vpngw/agent/vm_ha/tunnel_runtime.py)
   use the same selector. [Request admission](https://github.com/nebius/nebius-ps-services/blob/8ecae2266056fe205b640bbee0481269ee6ea6a2/services/vpngw/src/nebius_vpngw/agent/vm_ha/tunnels.py#L411-L463)
   requires preferred health and received routes for BGP failback, even when
   the policy is already normal.
2. [Operation advancement](https://github.com/nebius/nebius-ps-services/blob/8ecae2266056fe205b640bbee0481269ee6ea6a2/services/vpngw/src/nebius_vpngw/agent/vm_ha/tunnels.py#L1017-L1046)
   repeats the check before activation. Fenced restart preparation also
   retains a healthy override until preferred recovery or expiry. The override
   withholds the advertisements that peer may need to send routes back.
3. Offline fixtures reproduced three outcomes on the reviewed revision.
   The native verifier accepted coverage over a backup while admission
   rejected the down preferred path. A healthy session without preferred
   imports failed the coverage check. When imports disappeared after
   admission, activation waited until expiry and the operation ended
   `failed` with `normal-policy-restored`.
4. [REQ-025](../requirements.md#req-025-shared-connection-tunnel-selection-and-safe-upgrades),
   [FEAT-023](../design.md#feat-023-controller-owned-connection-tunnel-policy)
   and the [operator guide](../../README.md) currently describe the prerequisite.
   The reported deadlock is a defect in that ordering. This proposal
   intentionally changes the BGP failback rule and preserves failover safety.

## Decision and scope

Use the existing selector, stored operation, renderer and native verifier.
FRR continues to choose paths. Higher local preference favors the configured
path when eligible. MED can influence the peer subject to its own policy.
See [FRR 10.5 route selection](https://docs.frrouting.org/en/stable-10.5/bgp.html#route-selection)
and [per-neighbor route observations](https://docs.frrouting.org/en/stable-10.5/bgp.html).

Keeping the current order or waiting longer leaves both peers waiting.
Removing only the admission check leaves the same dependency during execution
and restart. Treating a reload acknowledgement as success could hide a stale
filter or a missing route. Fresh reads cost time, so bound them by the existing
operation budget and limit detailed policy comparisons to the affected peers.

Keep the command syntax, eligible targets, configuration, persisted schema,
ordinary locks and HA authority model. Leave remote policy, automatic BGP,
Static selection, VM transfers, VPC routes and other connections unchanged.
This is deterministic guest routing work with no new provider calls, services,
deployment topology or credentials.

## Execution project binding

Resolve the repository identity above, read its ancestor and project instructions,
and use `services/vpngw` for all commands. Refresh the issue, linked PR and
review, related decisions, default branch, local changes and overview digest.
If the fix has landed, reassess A1–A9 before making changes. Coordinate with
the existing contribution to avoid competing fixes. Reuse applicable work with
attribution and keep unrelated SDK changes outside this batch.

Limit edits to the files named below under `services/vpngw/`. Treat the
existing policy and renderer as dependencies. Keep the candidate's broader
client, route provisioning and replacement changes out of this patch.

## Design and implementation work

1. **Record the decision and reproduce the defect.** On implementation approval,
   reconcile REQ-025 and FEAT-023 together through `maintain-project-specs` in
   `docs/requirements.md` and `docs/design.md`. Capture the changed success
   condition and the retained failover check. Add the peer dependency test
   first. Make the peer return routes only after it observes restored exports.
2. **Release the override.** In `src/nebius_vpngw/agent/vm_ha/tunnels.py`,
   keep target resolution and authority checks. Require target health and
   received coverage before exclusive BGP failover. For manual BGP failback,
   let the preferred name identify the connection. Remove the preferred-path
   prerequisite in `request`, `_advance` and `prepare_bgp_resume`. Persist the
   request, then durably clear only this connection's selection before native
   activation. A fenced restart may update desired intent under existing
   authority. It cannot apply tunnel effects or certify
   success. Reuse the current ordinary and HA writer exclusions.
3. **Check the installed policy.** In `src/nebius_vpngw/agent/vm_ha/tunnel_runtime.py`,
   reuse `effective_config`, `src/nebius_vpngw/ha_tunnel_policy.py`,
   `src/nebius_vpngw/agent/frr_renderer.py` and the existing FRR activation
   and peer soft refresh. Compare a read-only render with running IPv4
   policy for these peers, including down peers.
   Check import and export bindings, referenced route maps, prefix lists and
   origination. Observe actual permitted advertisements and MED on established
   peers. Reject ambiguous or incomplete evidence. For each required prefix,
   match the installed BGP route, routing table, interface and next hop to a
   healthy encrypted path and a valid route received from that peer.
4. **Revalidate after retries and restarts.** In the same controller, retain the
   operation ID, original deadlines, requested verb and failure reason.
   In `src/nebius_vpngw/agent/ordinary_selection.py` and the HA runtime,
   discard pre-restart confirmations once per process restart. Check active
   authority before and after each sample. In `src/nebius_vpngw/agent/vm_ha/tunnel_requests.py`,
   reuse an identical outstanding request. A completed BGP failback needs a
   fresh verification on repeat. Use `verify-unchanged` without another
   activation. Preserve the 10-second attempt and 29-second operation
   deadlines. On expiry or loss-budget exhaustion, carry the failure through
   normal-policy cleanup. A CLI timeout leaves any outstanding operation
   intact. Keep existing Static and failover retry behavior.
5. **Explain the result.** Update `src/nebius_vpngw/cli.py`, the quick start,
   selection and recovery guidance in `README.md`, and `CHANGELOG.md` under
   `[Unreleased]`. Distinguish normal policy, actual observed forwarding paths
   and pending or failed verification. Use fresh per-destination observations
   for path reporting. In `_format_role_override_lines`, avoid recommending
   another failback solely because the backup is carrying traffic. Confirm an
   actual override from current selection state. Never infer a path from
   the requested name or BGP session state alone. Preserve the existing status
   and operation formats and distinguish earlier qualification evidence.

## Tests and acceptance

| Check | Observable result |
| --- | --- |
| A1 — Normal and dependent peers | Begin with a verified exclusive override. Test both a healthy peer and a peer that waits for restored exports. Observe the exports before the dependent peer returns routes. With both paths eligible, FRR selects the preferred path. The operation succeeds without expiry recovery. |
| A2 — Degraded and recovered paths | With the preferred peer down or established without required imports, the verified backup carries all required traffic. When the preferred peer recovers, FRR returns traffic automatically without another command. |
| A3 — Policy fidelity | Restore local preferences 200/100 and MED 0/100 plus the existing HA member offset. Check eligible exports, `advertise_local_prefixes: false`, other filters and down-peer policy. Detect stale maps, filters or advertised metrics. |
| A4 — Coverage and truthfulness | Require explicit destinations and currently learned admitted destinations. A withdrawn optional prefix can retain protection without blocking success. Empty dynamic evidence, missing routes on both paths, wrong tables, invalid imports or unavailable advertisements cannot certify connectivity. |
| A5 — Time and authority | Require two consecutive fresh healthy observations on separate passes within the original deadline. Unknown evidence resets the count. Reject stale configuration, boot, generation, allocation, owner, peer capability and authority loss during a read. A late recovery keeps the failed result. |
| A6 — Crash recovery | Replay existing v1 records before activation, after applying policy and after one confirmation. Preserve ID and deadlines, reset stale confirmations, and resume under exact authority. Keep fenced preparation separate from active verification. Expiry or exhausted recovery cannot turn cleanup into success. |
| A7 — Repeat requests | Deduplicate a pending request. Repeat a completed failback using explicit and unambiguous omitted names. Prove current coverage without rewriting policy, restarting sessions or returning stale success after route loss. |
| A8 — Compatibility and isolation | Exercise Single-VM and both HA owner roles. Verify IPsec and BGP session continuity where supported. Keep unrelated connections, VPC routes, Static recovery, VM transfers and automatic BGP unchanged. Reject ambiguous or standby targets and exclusive failover to a warm peer lacking imports. |
| A9 — Operator evidence | Verify help, status, timeout and failure diagnostics. Separate configured preference from actual forwarding. Independently check bidirectional workload traffic, installed routes and advertisements on the candidate under test. |

### Validation order

The review ran **395 unit tests** and **52 simulated integration tests** on
the baseline. All passed. These used Python 3.12 with the reviewed checkout
first on the import path. The restart test
`test_failback_waits_for_preferred_evidence_then_expired_cleanup` currently
asserts the old behavior. Replace that expectation while retaining its deadline
and fencing controls. Keep the failover coverage test from #347.

Use the existing project development environment. Add focused tests in
`tests/unit/test_ha_tunnel_failback.py` and `tests/unit/test_frr_peer_route_policy.py`
with sanitized FRR samples in `tests/unit/fixtures/frr_10_5/`. Adapt the
relevant candidate cases to current source. Extend the existing suites below
where their contracts change.

```bash
python -m pytest -q tests/unit/test_ha_tunnel_failback.py tests/unit/test_frr_peer_route_policy.py
python -m pytest -q tests/unit/test_ha_tunnel_selection.py tests/unit/test_ha_tunnel_restart.py \
  tests/unit/test_ha_tunnel_cli.py tests/unit/test_ordinary_selection_status.py \
  tests/unit/test_frr_renderer.py tests/unit/test_shared_path_selection.py
python -m pytest -q tests/unit/test_cli_helpers.py -k 'role_overrides or failback'
python -m pytest -q -m integration tests/integration/test_ha_bgp_restart_composed.py \
  tests/integration/test_ha_tunnel_repair_order.py
make check
```

Then run `tests/integration/test_ha_tunnel_native.py` in its isolated systemd
fixture. In a separately authorized non-production pair, freeze the build,
owner, routes, session identities and traffic expectations before testing.
Exercise a real override, release it with the remote promoted owner still
serving, then observe native return. Verify both directions independently.
Keep fixture recovery and manual policy changes outside the product trial.
Record any intervention and replay from a clean checkpoint. This review ran
neither a native daemon trial nor a cloud deployment.

## Rollout, recovery and handoff

Use normal package delivery and the existing HA non-owner-first upgrade.
Check both members' capabilities and exact ownership before tunnel commands.
Stop rollout on policy drift, missing route proof, session disruption or
unrelated changes. Inspect the original operation through status and allow
the controller to complete bounded recovery. Preserve checkpoints and fencing.
After writers are idle, use the supported package recovery procedure if needed.
The earlier build restores the original limitation. Never edit selection
records or force a VM transfer to complete a tunnel request.

Only #335 is proposed. Record each check as resolved, partial or unresolved
against the exact implementation revision and pass evidence to the spec owner.
Recheck the default branch before any separately authorized closure. Ordinary
approval covers local implementation. Explicit `$implement` selects its own
workflow. This plan grants no execution, commit, publication, deployment or
closure authority.
