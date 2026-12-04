# Implementation plan

Edition1.41, active design revision2026-11-25. This is a design handoff, not
whole-application completion evidence. W-01 has partial local identity, access,
admission and shared AEP/ASA WebUI foundations. Complete runtime and support
workflows and all whole-package acceptance remain pending. Preserve the
existing dependency graph and W-08 separate 8A candidate / 8B production exits.
The operator supplies Kubernetes and qualified external infrastructure in Phase0.

The initial project scaffold establishes the root Python distribution, independent
deployment package and frontend shell. It does not complete W-01 or change any
delivery-package acceptance status. Runtime implementation and qualification
remain governed by the ordered packages below.

## Ordered delivery packages

| Package | Outcome | Dependencies | Acceptance obligations |
| --- | --- | --- | --- |
| W-01 | Platform, identity, contract and frontend foundations | none | 93 |
| W-02 | Durable Run admission, support intake, service effects/model gateway and external telemetry | W-01 | 93 |
| W-03 | Knowledge and temporal SQL graph | W-02 | 30 |
| W-04 | Isolated hosted agents, read-only diagnostics, extensions and qualified native builds | W-03 | 172 |
| W-05 | Independent Memory Service, governed recall and diagnostic evidence sources | W-04 | 26 |
| W-06 | Complete Web experience, controlled effects and verified native publication | W-05 | 98 |
| W-07 | Redis installation and cache qualification | W-06 | 31 |
| W-08 | Production qualification and operational handoff | W-07 | 62 |

## Implementation order and proof

Start W-01 with typed schemas, permission mapping, release identity, migration
ownership and finite profile registry. Freeze candidate version/license closure
and prepare builder/storage/publication experiments before dependent investment.
W-02 owns durable command/effect/recovery foundations; later vertical slices
consume those owners without parallel ledgers. Follow every existing scoped
completion check in [implementation.json](contracts/implementation.json).

New first-owner obligations are W-01 PORTABLE/CLOSURE, W-04 WSL/NBUILD/AIQ,
W-05 AUTO, W-06 SMTP and W-08 NOBS. Tests for optional profiles are required only
when those profiles are selected; generic baseline tests remain mandatory.
Publication conflict tests additionally execute at the W-06 publication owner
and W-08 release boundary even when their first contract implementation is W-04.

For each slice, freeze the target, exact release/profile/configuration, expected
product-owned workflow, fixture setup, independent oracle, numeric thresholds,
failure injection and cleanup. A 202 receipt, schema-valid example, rendered
manifest or upstream feature is not observed completion. Preserve failed and
intervened trials. Never pre-satisfy a product-owned transition in test setup.

Before enabling dependent capabilities, supply exact Kubernetes/CRI/kernel/CSI/
runtime pins, actual storage geometry/fencing, model wire and evaluation policy,
SMTP identity/destination, registry conflict/visibility evidence, telemetry
retention/roles and measured capacity/RPO/RTO/SLOs. Missing values block that
qualification, not unrelated implementation. No silent fallback or fabricated
quality threshold is permitted.

Use [active acceptance](contracts/acceptance.json), [protocols](contracts/protocols.json),
[readiness inputs](contracts/design-readiness.json) and [compatibility gates](contracts/compatibility.json)
as the execution checklist. Rollout enables only the exact qualified revision;
rollback preserves denial generations, unknown effects, ledgers and writer fences.
