# Project issue review: services/vpngw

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

## Review dispositions

| Issue | Primary owner | Scope evidence | Outcome and limits |
| --- | --- | --- | --- |
| [nebius/nebius-ps-services#253](https://github.com/nebius/nebius-ps-services/issues/253) | `services/vpngw` | VM-HA APIPA proof, runtime readiness and REQ-011 | Reviewed enhancement; high availability priority; implementation recommended. Default/split-default rejection reproduced locally. Standby exclusion and immediate fencing are source-supported. Reported outage duration and historical repair exhaustion remain unverified. |

Merged [PR #284](https://github.com/nebius/nebius-ps-services/pull/284) introduced
the narrower exception and is supporting evidence only. No relationship group
or additional issue is included. The existing #238 plan is not part of this
proposal. This is a one-issue snapshot, not a complete backlog assessment.

## Proposed implementation set

| Order | Batch | Repository-relative path | Primary project | SHA-256 | Proposed members | Prerequisites | Readiness |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | [DHCP APIPA readiness](batch-253-dhcp-apipa-readiness.md) | `services/vpngw/docs/github-issues/batch-253-dhcp-apipa-readiness.md` | `services/vpngw` | `0c748aa5fc4a8ca5a2dded6764cd06a08a9e57e964f0b063a17dcd13f45d825c` | `nebius/nebius-ps-services#253` only | Existing PR #284 merged; no other batch dependency. Reconcile the proposed REQ-011/FEAT-011 policy through the spec owner after approval. | Ready for local implementation approval; native/live qualification is future work. |

The batch owns the design, change boundaries and eight acceptance criteria.
This overview does not expand them. Both artifacts are saved locally; neither
has been committed or published by this review.

## Operator handoff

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

## Verification and evidence limits

- Current APIPA unit suite: 55 passed, before product changes.
- Credential-free fixture exercise: default, split-default and covering `/15`
  reject before native reads; the existing non-overlapping case succeeds.
- Read-only source and plan review: no unresolved material findings.
- Plan alignment: source/contract references, scope, acceptance coverage,
  public-safe content, links, digest and Markdown checked.
- No product implementation, native kernel trial, cloud action or live traffic
  qualification was performed. Unrelated repository work was preserved.
