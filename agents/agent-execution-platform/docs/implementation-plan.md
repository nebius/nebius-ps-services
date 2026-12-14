# Implementation plan

The [design and delivery map](development/delivery-map.md) reconciles every
document with the recovered original slice graph and current obligation catalogs.
Its [machine map](contracts/delivery-map.json) and
[historical projection](planning/recovered-program.json) preserve source bindings,
phase exits, first implementation owners and final acceptance owners separately.
The ten unavailable original definitions remain explicit gaps. Component commits
and static mapping checks award no whole-slice or phase-exit acceptance credit.

The selected [product installation design](contracts/behavior/product-installation.md)
replaces separate first-party charts and mandatory Helmfile with one product chart,
exclusive Helm/Flux delivery and finite product lifecycle operations. W-01 must
materialize the catalog/schema/compiler/fixture changes together; W-02 assembly,
W-07 recovery and W-08 native/Flux qualification remain within the existing 190
slices. Preserve all slice IDs and completion evidence. Only the optional cxcli
wizard/catalog adapter follows completion; it is not a W-08 dependency.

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

The selected [repository workspace design](contracts/behavior/repository-workspaces.md)
refines existing REQ/FEAT-010/012/036/038 and their existing packages. W-01 first
materializes explicit Run repository selection, immutable manifests and checkout
joins across schemas, OpenAPI and generated clients. W-04 then delivers one
repository-to-Run vertical and independent parallel integration; W-06 completes
governed publication/UI and W-08 qualifies recovery, isolation and resource
limits. Preserve existing GRA and DW acceptance owners and the recorded slice
denominator. This is selected future work, not an implemented API or a completed
slice. The W-01 schema prerequisite is now materialized, including closed
`RunCreate.repositories`, immutable manifests, checkout joins and generated
contracts. Ref preview, source authority and runtime admission remain unavailable;
static/local contract proof cannot complete a runtime acceptance criterion.

Start W-01 with typed schemas, permission mapping, release identity, migration
ownership and finite profile registry. Freeze candidate version/license closure
and prepare builder/storage/publication experiments before dependent investment.
W-02 owns durable command/effect/recovery foundations; later vertical slices
consume those owners without parallel ledgers. Follow every existing scoped
completion check in [implementation.json](contracts/implementation.json).

The [ASA/AEP boundary](contracts/behavior/asa-aep-api-boundary.md) refines the
support vertical within these existing owners. First implement ticket-only ASA
intake/list/detail/contribution and CaseWorkflow create/reopen receipts with no
Run or execution effects, including while AEP execution is unavailable. Next
qualify browser versus registered ASA workload callers at the same AEP Run
admission owner, then the existing journal/outbox's on-demand investigation
handoff and exact semantic deduplication. Qualified execution, independently
verified support resolution and complete WebUI journeys remain later proof.
This uses the shared deployment and platform infrastructure with separate API
ownership; it adds no second ledger, workflow engine or ASA agent editor.

Preserve command `202` versus resource `201` meanings, nullable current Case Run
binding and retained history, current human/service authority, original retry
identities, cumulative budgets, unknown-outcome reservations and cleanup fences.
Add no-Run intake/reopen, forbidden agent/team input, forged service origin,
lost-reply, concurrent-request, cancel-before-bind and authority-revocation
negatives without deleting the existing safety cases. Historical package/190-slice
descriptors are scope maps, not an instruction to execute the retired phase
engine or a hard gate on independent implementation; real semantic prerequisites
and qualification gates still apply. This documentation amendment does not
establish implemented APIs or runtime success.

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
