# Project issue review: services/vpngw

## Manual BGP tunnel failback — 2026-12-28

The reviewed release could reject [manual BGP failback](https://github.com/nebius/nebius-ps-services/issues/335)
while a healthy backup still provided coverage. The scoped implementation
adapts the routing changes from [PR #315](https://github.com/nebius/nebius-ps-services/pull/315)
and retains the exclusive failover checks from #347. See
[FEAT-023](../design.md#feat-023-controller-owned-connection-tunnel-policy)
for the implementation and its independent live test results.

| Review field | Current scope |
| --- | --- |
| Artifact | `project-review-overview` for `--action create-plan` |
| Repository | `github.com/nebius/nebius-ps-services` (`R_kgDOPRGzqg`) |
| Project | `services/vpngw` from the invocation folder, verified by project instructions, package and shared selector |
| Selection | Only #335, with no label filter, limit or priority override |
| Collection | 2026-12-28, 15:53:15–15:53:18 UTC. Issue and supporting evidence refreshed before handoff. |
| Source | Local HEAD, GitHub `main` and tag `nebius-vpngw-v0.9.2` at `8ecae2266056fe205b640bbee0481269ee6ea6a2` |
| Coverage | 1 of 1 selected issues assessed, full body and zero comments. No exclusions or uncertain matches. The remaining backlog was outside scope. |
| Planning status | Complete. Verified the batch contents, relative link, membership, dependencies and digest. |

### Review disposition

| Issue | Owner and boundary | Assessment and evidence |
| --- | --- | --- |
| [nebius/nebius-ps-services#335](https://github.com/nebius/nebius-ps-services/issues/335) | `services/vpngw` owns Single-VM and VM-HA tunnel selection under REQ-025 and FEAT-023. | High severity. Reproduced the admission failure and timeout offline. The fix passed the focused regressions, native Linux tests and one live HA/HA BGP pair test. |

### Accepted implementation set

| Order | Batch | Repository-relative path | Primary project | SHA-256 | Proposed members | Prerequisites | Readiness |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | [Manual BGP tunnel failback](batch-335-manual-bgp-failback.md) | `services/vpngw/docs/github-issues/batch-335-manual-bgp-failback.md` | `services/vpngw` | `b625770477c56fb186fd22fe0dec9669809d460e6ebad5aa224830cc6541db89` | `nebius/nebius-ps-services#335` only | No other batch. Preserve the merged #347 failover guard when reconciling #315. | Implemented and tested against A1–A9. |

The linked plan preserves the original assessment and acceptance checks.
Issues #312, #333 and #334 remain separate.

## Previous review of #253 — 2026-12-03

- Planning requested: `create-plan`, from the operator's review-and-plan request.
- Artifact kind: project-review-overview.
- Repository: `github.com/nebius/nebius-ps-services`, `R_kgDOPRGzqg`.
- Selected project: `services/vpngw`, resolved from the invocation folder,
  project instructions, package and implemented routing boundary.
- Selectors: issue `253` only; no label filter, count cap or priority override.
- Review date: 2026-12-03; issue discussion refreshed through 20:36 UTC.
- Local revision: `ba4d1c3633fd2ab10de22dfd1ed9d4d60d30a935`.
- Observed main: `6a0841b50b4f1a60873de4dc133eb4e5b6c7a0d1`.
- Coverage: 1/1 selected issue assessed; complete body and both comments read.
  No excluded, inaccessible or uncertain selectors. Other issues were not selected.
- Planning status: Complete; batch contents, digest and relative link verified.

### Review dispositions

| Issue | Primary owner | Scope evidence | Outcome and limits |
| --- | --- | --- | --- |
| [nebius/nebius-ps-services#253](https://github.com/nebius/nebius-ps-services/issues/253) | `services/vpngw` | VM-HA APIPA proof, runtime readiness and REQ-011 | Reviewed enhancement; high availability priority; implementation recommended. Default/split-default rejection reproduced locally. Standby exclusion and immediate fencing are source-supported. Reported outage duration and historical repair exhaustion remain unverified. |

Merged [PR #284](https://github.com/nebius/nebius-ps-services/pull/284) introduced
the narrower exception and is supporting evidence only. No relationship group
or additional issue is included. The existing #238 plan is not part of this
proposal. This is a one-issue snapshot, not a complete backlog assessment.

### Proposed implementation set

| Order | Batch | Repository-relative path | Primary project | SHA-256 | Proposed members | Prerequisites | Readiness |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | [DHCP APIPA readiness](batch-253-dhcp-apipa-readiness.md) | `services/vpngw/docs/github-issues/batch-253-dhcp-apipa-readiness.md` | `services/vpngw` | `0c748aa5fc4a8ca5a2dded6764cd06a08a9e57e964f0b063a17dcd13f45d825c` | `nebius/nebius-ps-services#253` only | Existing PR #284 merged; no other batch dependency. Reconcile the proposed REQ-011/FEAT-011 policy through the spec owner after approval. | Ready for local implementation approval; native/live qualification is future work. |

The batch owns the design, change boundaries and eight acceptance criteria.
This overview does not expand them. Both artifacts are saved locally; neither
has been committed or published by this review.

### Operator handoff

Proposed set: **batch 253, issue #253 only, in `services/vpngw`**. The proposal
permits proven harmless DHCP renewal without weakening ownership, forwarding
fencing or destination protection. It intentionally rejects the suggested
no-contained-prefix shortcut and ambiguous effective-route evidence.

Approve this exact set for ordinary local implementation, request a revision,
or leave it for later. Explicit `$implement` selects that workflow; natural
approval selects ordinary local implementation. Neither these artifacts nor
the issue's review labels grant execution authority. Refresh exact bytes,
checkout binding, source and material discussion before implementation.
Commit, push, PR, merge, deployment and issue closure require their own authority.

### Verification and evidence limits

- Current APIPA unit suite: 55 passed, before product changes.
- Credential-free fixture exercise: default, split-default and covering `/15`
  reject before native reads; the existing non-overlapping case succeeds.
- Read-only source and plan review: no unresolved material findings.
- Plan alignment: source/contract references, scope, acceptance coverage,
  public-safe content, links, digest and Markdown checked.
- No product implementation, native kernel trial, cloud action or live traffic
  qualification was performed. Unrelated repository work was preserved.
