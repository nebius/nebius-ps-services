# Batch 253: DHCP APIPA readiness without unnecessary fencing

- Planning requested: `create-plan`, from the operator's review-and-plan request.
- Artifact kind: remediation-batch-plan.
- Repository: `github.com/nebius/nebius-ps-services`, `R_kgDOPRGzqg`.
- Batch identity: `253-dhcp-apipa-readiness`.
- Accepted member: [nebius/nebius-ps-services#253](https://github.com/nebius/nebius-ps-services/issues/253), API ID `6244596084`, node ID `I_kwDOPRGzqs8AAAABdDT5dA`.
- Owning and affected project: `services/vpngw` only.
- Relationship groups: none; this is a singleton batch.
- Related nonmember: merged [PR #284](https://github.com/nebius/nebius-ps-services/pull/284) supplies the current narrower exception. It does not resolve all of #253.
- Review date: 2026-12-03.
- Reviewed local revision: `ba4d1c3633fd2ab10de22dfd1ed9d4d60d30a935`.
- Observed default branch: `6a0841b50b4f1a60873de4dc133eb4e5b6c7a0d1`.
- Reported release: `nebius-vpngw-v0.7.2`, peeled commit `76aef08213cd95ecfc826490e4a77f3ef1413a52`.
- Source limits: the APIPA helper, runtime and controller are identical across those three revisions. The project worktree was clean at intake; other repository work is unrelated and must be preserved. Other project files differ between the local branch and main.
- Planning status: Complete; independently reviewed and read back on 2026-12-03.
- Implementation status: Not started by this skill.
- Project review order: one selected issue in one project; the remaining backlog was not selected.
- Severity: High availability impact; recommended priority P1, with no delivery commitment.

## Execution project binding

Resolve a matching checkout of the repository above and use `services/vpngw` as
the implementation and validation working directory. Read applicable ancestor
and project instructions, refresh this plan and its overview digest, and compare
the relevant source with the reviewed revisions. Preserve unrelated changes.
Do not substitute another checkout or treat an issue comment as execution authority.

Permitted implementation boundaries, all below `services/vpngw/`, are:

- `src/nebius_vpngw/agent/vm_ha/apipa.py` and `runtime.py` for the shared proof
  and its role admission, including the final activation recheck.
- Existing VM-HA diagnostics only if needed for bounded, sanitized proof reasons.
- `tests/unit/test_vm_ha_apipa.py`, `test_vm_ha_runtime_ports.py`,
  `test_vm_ha_agent_runtime.py`, and `test_vm_ha_controller.py`.
- A focused `tests/integration/test_vm_ha_apipa_native.py`, using the disposable
  systemd/DHCP fixture conventions in `test_underlay_native.py`, plus composed
  transition checks in `tests/integration/test_vm_ha_failover.py`.
- `docs/requirements.md`, `docs/design.md`, `README.md`, and `CHANGELOG.md`.

Controller fencing decisions, cloud ownership, routing cleanup and destination
protection are dependencies to verify, not authority to redesign those systems.
No sibling project, skill, public CLI, configuration schema, persisted format,
new compatibility path, or new cloud resource is part of the proposed repair.

## Member decisions and acceptance

| Issue | Review outcome | Severity and eligibility | Required outcome |
| --- | --- | --- | --- |
| `nebius/nebius-ps-services#253` | Reviewed; enhancement; no remaining whole-issue information blocker for this proposed scope. The source reproduces the default-prefix rejection and standby exclusion. | High: avoidable active fencing and lost standby readiness affect HA availability. Ready for a proposed contract refinement, subject to implementation approval. | AC-253-1 through AC-253-8 below. |

This remains an enhancement under the repository taxonomy because REQ-011
explicitly requires overlap rejection and excludes passive/promotion phases.
The reported behavior is undesirable, but follows that accepted policy. A new
approval must intentionally refine it; the implementation must not silently
reinterpret the existing requirement as already granting broader admission.

Refresh the complete issue discussion, PR #284 state, release/default source,
REQ-011 and FEAT-011 before implementation. There are no selected sibling
dependencies. PR #284 is already merged; no additional issue is admitted here.
The historical repair-budget exhaustion and reported 77–80 second workload
outage remain incident observations, not independently reproduced measurements.
They are not prerequisites for correcting the demonstrated policy limitation.

## Problem and evidence

The issue's December 3 follow-up supplies the version and causal route condition
missing from the earlier assessment. These boundaries were checked directly:

| Boundary | Evidence at the reviewed local revision |
| --- | --- |
| FRR input | `agent/vm_ha/runtime.py:1120` collects RIB prefixes; `:1883` combines configured/retained protection with learned prefixes minus enforced destinations. RIB membership does not prove which route wins in the kernel. |
| Early rejection | `agent/vm_ha/apipa.py:125` rejects any protected prefix overlapping `169.254.0.0/16`, before native evidence is read. Defaults and a covering split default overlap it. |
| Role exclusion | `agent/vm_ha/runtime.py:1874` invokes the proof only in ACTIVE, for warm BGP-only mode. |
| Consequence | `agent/vm_ha/runtime.py:930` reports failed hygiene; `agent/vm_ha_controller.py:133` classifies it as SAFETY and `:1014` immediately disables the active owner. This explains the fence trigger, not a measured failover duration. |
| Standby | Controller promotion/transfer readiness requires hygiene. `agent/routing_guard.py:176` owns passive cleanup; `systemd/nebius-vpngw-fix-routes.timer:7` uses a five-minute cadence. Lock contention or failure can extend recovery beyond that cadence. |
| Contract | REQ-011 at `docs/requirements.md:516` and FEAT-011 at `docs/design.md:1118` explicitly require the current exclusions. README describes the same limit. |
| Existing safety | `agent/vm_ha/forwarding.py:155` retains configured and previously admitted workload destinations; `ready()` verifies protection. Underlay proof, table-220 exclusion and ownership checks are separate. |

An isolated fixture exercise used the existing APIPA test evidence. A private
workload prefix was accepted after five native reads. Replacing it with a default,
split defaults, or a covering `/15` returned false with zero native reads. The
existing `tests/unit/test_vm_ha_apipa.py` suite passed: **55 tests**. This is local
Python evidence; no real DHCP renewal, kernel routing, VM failure or traffic
measurement was performed during review.

The proposed shortcut, “no protected prefix lies inside APIPA,” is insufficient:
a covering route into a tunnel can still be displaced by the DHCP `/16`. Merely
selecting one matching default is also insufficient when equal-cost defaults,
policy routing or another covering route can change the result.

## Decision and scope

Extend the existing observational proof conservatively. Preserve its current
non-overlapping-workload case. For overlapping prefixes, accept only a route
that provably duplicates the effective physical DHCP default under the strict
conditions below. Apply the same proof to eligible warm BGP standby observations
and the already-authorized, forwarding-fenced origination phase.

This addresses defaults learned in BGP without assuming every learned prefix is
the selected FIB path. A default actually selected through a tunnel, or a covering
split-default route, remains rejected if equivalence cannot be established.
The proposal intentionally does not promise support for every topology that
advertises a default or redistributes link-local prefixes.

Retain the periodic cleanup owner and cadence. No grace period, debounce,
automatic trust of APIPA, disabling DHCP, or new route writer is introduced.
Ordinary/non-HA, Static, mixed and cold-standby behavior remains unchanged.
The original `/30` unreachable-route suggestion is an alternative, not a
required implementation mechanism: it introduces a separate route lifecycle and
does not by itself prove workload, policy-routing or cloud-ownership safety.

## Design

### One observational proof

Keep the canonical implementation in `vm_ha/apipa.py`. Separate prefix-policy
eligibility from the existing native proof without adding a second permissive
implementation. All accepted broad routes still require exact DHCP ownership,
physical device, gateway, source, route type and networkd identity; canonical
policy rules with the existing exact owned-rule exception; and every configured
peer's source, XFRM interface ID, `/32` route and unforced lookup.

Use these admission cases:

1. No protected workload prefix overlaps APIPA: retain the existing proof.
2. Any protected prefix overlaps APIPA, including a default, a covering prefix,
   or a contained prefix: require all the existing peer/ownership checks plus
   conservative default equivalence from a complete fresh IPv4 main-table view.

Default equivalence requires all of the following:

- Exactly one lowest-metric eligible default, after considering the complete
  default inventory. It is a simple unicast, networkd-owned DHCP route with the
  same physical interface, gateway and preferred source as the broad route.
  Verify its own DHCP ownership; matching text alone is insufficient.
- No tie at the winning metric, multipath/nexthop object, unsupported selector,
  encapsulation, non-unicast winning route, invalid metric or malformed record.
  Unsupported evidence fails closed; do not choose an arbitrary route.
- No main-table `/1` through `/15` route covering APIPA, regardless of protocol
  or route type. Such a route could become the winner without the `/16`.
  Reject even a seemingly equivalent covering route in this bounded first change.
- The existing exact broad-route check admits at most its single DHCP `/16`.
  More-specific routes remain unaffected by that `/16`, but all existing
  workload protection and peer-path checks still have to pass. This is not
  permission to use DHCP as the fallback for protected VPN workloads.
- Route inventory, broad/default identity, rules and relevant peer evidence
  agree within the existing bounded observation. Re-read the relevant route
  identity before returning success; material drift or an exhausted observation
  budget fails closed. Do not add unbounded retries or extend shared deadlines.

Normalize only documented iproute2 representations. Use narrowly validated
attributes and reject unsupported TOS/source/VRF or other route selectors rather
than pretending a destination-only lookup models them. Table-220 exclusion,
underlay verification, destination protection, learned-route provenance and
configured/retained protection remain independent requirements.

### Role and transition behavior

ACTIVE may use the proof under its existing authority checks. Warm BGP PASSIVE
may use it only with exact current-boot/generation passive authority, disabled
forwarding, completed materialization and the existing deny-all export proof.
This permits truthful standby readiness while cleanup remains pending.

ORIGINATING may use the same proof only inside the existing authorized owner
transition, with forwarding still disabled and its current authority checked.
Reprove the route condition at the last activation safety boundary; do not reuse
a standby observation as permission to enable forwarding. A failed reproof must
retain or restore BLOCKED authority through the existing rollback path.

The exception supplies only routing-hygiene evidence. The former Compute owner
must still be Stopped and the shared allocation confirmed on the candidate before
forwarding or route reconciliation. Cloud fencing, activation, exports and
heartbeat readiness retain their existing owners. BLOCKED, stale, unknown,
Static, mixed and cold-passive states never gain this exception.

Passive materialization still removes prohibited route artifacts and verifies
its receipt. A later harmless renewal may retain readiness; this does not allow
the materializer to skip its existing cleanup. Truly harmful or unproven routes
continue to produce immediate safety fencing and existing passive cleanup.
CLI diagnostics may truthfully report broad-route presence while aggregate HA
readiness is healthy; presence and the proof result must not be conflated.

### Alternatives and review findings

| Option | Decision and trade-off |
| --- | --- |
| Current blanket overlap rejection | Safe conservative baseline, but retains the demonstrated default-route availability problem. |
| No-contained-prefix shortcut | Rejected: ignores covering routes and the effective FIB. |
| Shared proof with strict default equivalence | Selected: addresses the demonstrated case without introducing a route writer or bypassing existing protection. Some benign exotic routes remain conservatively rejected. |
| General FIB simulation or sampled APIPA lookup | Rejected for this change: full policy semantics expand scope; one sampled address does not prove every protected path. |
| Persistent per-tunnel unreachable `/30` routes | Not selected: additional lifecycle, metric and stale-route ownership work; does not replace workload or policy proof. Reconsider only with a separately established unmet protection requirement. |

`research` and `design` supplied the evidence and proposal. `system-design-rules`
review identified the covering-route shortcut, tied-default ambiguity, stale
proof and passive-to-origination hazards; the constraints above address them.
`nebius` guidance preserves product-owned fencing and provider networking.
The application stack is fixed and this is deterministic routing logic, so
app-stack and AI subsystem/model selection are not applicable. No internal
connector research was needed: the public issue, accepted contracts and source
resolved the relevant intent and ownership.

## Implementation work

1. Through `maintain-project-specs`, revise REQ-011 and FEAT-011 together for
   the exact proof and eligible roles above. Reconcile the passive-readiness
   sentence as well as the active-only exception. Preserve the cleanup receipt
   requirement and distinguish proposed scope from delivered evidence.
2. Add regressions to the existing APIPA suite for the demonstrated default
   case and every ambiguity/control in AC-253-1 through AC-253-4. Demonstrate
   the new acceptance cases fail against the current implementation.
3. Refactor `apipa.py` to retain its existing native proof and add the bounded
   default-equivalence predicate. Bind evidence to the current observation;
   keep its public/private calling shape minimal and preserve strict failures.
4. Update `runtime.py` role admission and activation reproof. Extend runtime,
   controller and agent tests through standby, origination and active transitions;
   preserve immediate fencing for actual safety faults and all cleanup ownership.
5. Add focused native Linux qualification in `test_vm_ha_apipa_native.py`, then update README routing-hygiene
   guidance and CHANGELOG `[Unreleased]`. Run scoped alignment and return exact
   implementation/verification evidence to the canonical spec owner.

## Tests and acceptance

| Criterion | Observable acceptance and required checks |
| --- | --- |
| AC-253-1: default-route renewal | A default or split default present in the BGP RIB does not alone reject the proof. With a unique equivalent physical DHCP default and no intervening FIB cover, all native proof checks execute and pass. |
| AC-253-2: protected paths | Configured, learned and retained APIPA-contained destinations require default equivalence and unchanged destination protection. Missing peer `/32`, wrong source/interface/ID, diverted lookup or missing protection cannot become healthy. |
| AC-253-3: harmful and ambiguous routes | Actual tunnel-winning default, covering `/1`–`/15`, tied defaults, gateway/device/source mismatch, non-DHCP ownership, multipath/nhid, unsupported selectors, non-unicast routes, malformed or failed reads, and noncanonical policy rules remain rejected. More-specific routes and enforced-routing ownership receive explicit controls. |
| AC-253-4: fresh bounded evidence | Route/rule/authority changes during collection, observation timeout and concurrent cleanup are tested. Cleanup to a fresh empty inventory may use the ordinary clean path; stale evidence may not authorize acceptance. Native reads consume the existing shared deadline. |
| AC-253-5: owner availability | Repeated harmless renewals cause no DISABLE_ACTIVE action, service restart, owner change or repair-budget consumption. A genuinely unsafe route still immediately fences; no debounce is added. |
| AC-253-6: standby and promotion | A proven warm standby remains readiness-eligible after renewal; status and heartbeat agree. A complete authorized PASSIVE → ORIGINATING → ACTIVE sequence revalidates the proof. Drift before activation keeps forwarding disabled. Former-owner stop and allocation fencing remain mandatory. |
| AC-253-7: unchanged boundaries | Static/mixed, ordinary/non-HA, cold passive, blocked and stale authority remain strict. Passive materialization and the existing timer still remove the broad route; table-220 and underlay faults stay degraded. Observation performs no mutation. Configuration changes retire obsolete peer identities from the proof without deleting unrelated routes. |
| AC-253-8: native qualification | In an isolated Linux/networkd fixture, exercise natural DHCP renewal with BGP default and contained-prefix inputs, both roles and an authorized transition. Independently inspect effective routes, forwarding, guards, protection and packet egress; harmful controls must fail closed. No manual route cleanup may satisfy a product-owned step. |

Focused commands, from `services/vpngw`, after implementation:

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/unit/test_vm_ha_apipa.py \
  tests/unit/test_vm_ha_runtime_ports.py \
  tests/unit/test_vm_ha_agent_runtime.py \
  tests/unit/test_vm_ha_controller.py
.venv/bin/python -m ruff check --no-cache \
  src/nebius_vpngw/agent/vm_ha/apipa.py \
  src/nebius_vpngw/agent/vm_ha/runtime.py \
  tests/unit/test_vm_ha_apipa.py
```

Extend lint to every actually changed Python file, run the project's type check
and paired-spec validation, and use the existing disposable systemd harness for
AC-253-8. The new native test must require `VPNGW_ISOLATED_SYSTEMD_TEST=1`, root
inside the disposable container and systemd as PID 1, as the existing native
underlay test does; never execute its network setup on the development host.
No native-harness success is claimed here. A subsequent authorized non-production
VM-HA trial must verify repeated real renewals on both members, status/heartbeat,
planned transfer in both directions, bidirectional workload continuity and exact
cleanup before claiming a live fix. Freeze the test artifact and expected
behavior first; separate fixture preparation and recovery from product proof.
This plan approval alone does not authorize cloud deployments or availability
effects. Local implementation can complete while live qualification is reported
separately as unverified.

## Rollout and risks

Ship one canonical policy with no compatibility flag or migration shim. Review
new read cost against the existing deadline before release; added observations
must not create a new source of false fencing. Roll out only through the
supported package/apply owner under separate deployment authority. Reverting
the source change restores the old conservative rule and its availability
limitation; do not invent a manual on-host downgrade or route repair procedure.

The main risk is false acceptance, so negative controls take precedence over
broader topology admission. Current DHCP lease period, outage duration and
networkd route representation require actual fixture/live evidence. Do not
hard-code a one-hour lease or infer that link-local addressing alone prevents
kernel egress. No secrets, customer configuration or private endpoints belong
in tests, documentation or public evidence.

## Primary references

- [Issue follow-up](https://github.com/nebius/nebius-ps-services/issues/253#issuecomment-7386648314): reported release, route condition and outage; incident evidence remains attributed to the reporter.
- [Release source for the APIPA proof](https://github.com/nebius/nebius-ps-services/blob/76aef08213cd95ecfc826490e4a77f3ef1413a52/services/vpngw/src/nebius_vpngw/agent/vm_ha/apipa.py#L98): exact early-overlap behavior.
- [Accepted REQ-011](https://github.com/nebius/nebius-ps-services/blob/6a0841b50b4f1a60873de4dc133eb4e5b6c7a0d1/services/vpngw/docs/requirements.md#L500): existing strict policy and authority boundaries.
- [strongSwan XFRM interfaces](https://docs.strongswan.org/docs/5.9/features/routeBasedVpn.html#_xfrm_interfaces_on_linux): traffic sent to an XFRM interface without matching policies/SAs is dropped; this does not prove safety when another interface is selected.
- [iproute2 route manual source](https://raw.githubusercontent.com/iproute2/iproute2/main/man/man8/ip-route.8.in): route types, metrics, table selection and route lookup semantics; verify actual installed output in native qualification.
- [systemd 255 networkctl](https://www.freedesktop.org/software/systemd/man/255/networkctl.html): native link observation and JSON output; retain exact existing ownership validation.
- [RFC 3927](https://www.rfc-editor.org/rfc/rfc3927.txt): link-local forwarding requirements are not evidence that this gateway's kernel configuration enforces them.
- [Nebius DNS](https://docs.nebius.com/vpc/dns/overview) and [instance metadata](https://docs.nebius.com/compute/virtual-machines/instance-metadata): provider networking uses link-local services and DHCP. The retrieved pages do not establish the reported broad-route lease cadence.

## Issue delivery and maintainer handoff

The exact candidate set is **#253 only**, with all eight criteria above. Record
each as resolved, partial or unresolved after implementation; do not use passing
unit tests as live qualification or as evidence of the historical outage duration.
Refresh this plan, source and discussion before acting. Related PRs and the
existing #238 plan are context only and gain no implementation or closure scope.

Natural approval of this exact proposal authorizes ordinary local implementation
and its necessary local validation/documentation. Explicit `$implement` selects
that workflow instead. This artifact grants no execution, commit, push, PR,
merge, deployment or closure authority. Leave the issue open until a separately
authorized owner has verified the applicable resolution criteria.
