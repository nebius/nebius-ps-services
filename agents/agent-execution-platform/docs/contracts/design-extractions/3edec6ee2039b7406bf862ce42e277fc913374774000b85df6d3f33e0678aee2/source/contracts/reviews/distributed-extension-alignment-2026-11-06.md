# Distributed Run and extension alignment — edition 1.28

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Scope and disposition

The approved plan changes the existing design package in place. Alignment covers
the main design, executive presentation, README, active behavior contracts,
schemas, OpenAPI, permissions, data/protocol/component catalogs, delivery gates,
fixtures, validators, skill guidance and synthetic UI. Historical research and
dated test reports retain their evidence boundaries. No application service,
deployment, live provider call or fleet workload was implemented or qualified here.

`design`, `research` and `maintain-project-specs` supplied design/evidence ownership;
`align` coordinated cross-contract review, nested report-only `code-review`,
`linter` and `apply-security`. The conventional managed requirements/design pair
and Git HEAD workflow do not exist in this standalone package; existing canonical
files were edited directly under the user's approved scope. No parallel spec pair,
Git initialization, commit or deployment was created.

## Findings and repairs

| Finding | Repair and evidence |
| --- | --- |
| Case-bound execution cannot represent standalone work. | Added first-class Run records/routes and mandatory Run correlation in task bindings. Case correlation may be null; positive and negative fixtures cover paired case fields and missing Run identity. |
| The twelve-task profile conflicts with the new fleet target. | Active limits now reference measured coordinator/workspace profiles, bounded 100-task groups and the 10,000-agent qualification target. Historical development arithmetic remains labeled. |
| Local worktrees do not establish distributed ownership or isolation. | Private repository copies, exact object identities, independent validation, writer quiescence, target fencing and expected-head promotion are explicit. Multi-repository partial completion remains visible. |
| Existing admission text routes user packages through product review. | Scoped application installations own tenant/project uploads. Curated public product releases and deployment configuration retain their separate Git authority. No installation queue or Git prerequisite is imposed. |
| Instruction-only rules exclude approved executable extensions. | Added explicit executable skill profiles, ASA hook manifests and plugin/package contracts, with isolated build/test/runtime requirements and no coordinator package mutation. |
| Foundation administration could be confused with project access. | Added separate permissions and tenant request schemas that reject embedded project credential/destination bindings. Tenant administrators retain no implicit project content rights. |
| Cleanup could require a digest that a failed build never produced. | Expected-revision lifecycle commands allow validation, denial and removal without a successful artifact build; activation retains exact package/policy checks. |
| Fixtures and UI embedded catalogs drift after contract changes. | Updated canonical examples, release-catalog digests, compatibility coverage, permission schemas and embedded inventories while preserving negative-test failures. |
| Per-task extension versions were absent from public task projections. | TaskView now exposes assignment/group identity and the exact effective bundle/component versions. |
| The preview lacked the requested journeys. | Added Foundation, effective/project/inherited/activity tool views, five-step installation, permission explanations and paginated Run groups. Sample state is explicitly synthetic. |

## Quality gates

Cross-contract checks cover strict JSON schemas, API ownership/authentication/CSRF,
permission catalog parity, asynchronous status links, protocol owners, acceptance
ownership, package inputs, Markdown links and embedded preview catalogs. Added
synthetic predicates cover stale epochs/assignments, foreign Runs/tenants/projects,
budget over-allocation, unsafe integration, uncertain cleanup, mandatory omission,
identity collision/reordering, changed installation permission/package/policy,
revocation, failed required hooks and obsolete bundles.

The code-review lane examined the changed contracts, validators and preview for
ownership, consistency, failure paths and maintainability. The security lane checked
archive/endpoint boundaries, credential custody, scoped RBAC, mandatory inheritance,
execution isolation, hook authority, update/revocation races and publication authority.
The repairs above are within the approved design change. No new dependency, external
integration, secret, IAM mutation or production exposure was introduced.

Full contract validation, package-wide Markdown lint with the existing MD013/MD033
allowances, Ruff without cache, JavaScript syntax and Playwright preview checks are
recorded in the [current validation report](../../Agent-Execution-Platform-Design-Validation.md#distributed-workers-and-extensions--edition-128).
Desktop/mobile screenshots were visually inspected. Browser tests cover skill/MCP/hook
installation, failed-test blocking, inherited locks, project isolation, permission
boundaries, Run admission/pagination, existing navigation and the executive presentation.

## Remaining qualification and delivery

Runtime delivery remains not-started and DW-01–DW-06 / EX-01–EX-05 remain not-run.
Required evidence includes multi-node dispatch/recovery, duplicate effects and spending,
hostile Git/package handling, executable isolation, real tenant rollout and rollback,
browser-close durability, complete accessibility, provider compatibility and sustained
100/1,000/10,000-agent workloads. Static snapshots cannot establish those behaviors.

The earlier resource-safety and provider-administration implementation prerequisites
remain explicitly documented in their owning contracts. The new Run reservation shape
does not claim to complete every resource observer or provider adapter. Measured node
counts, per-Pod concurrency, workspace capacity and live model throughput are still
required. There is no justified speculative performance optimization or deployment
change in this design-only alignment. Implement the ordered vertical slices and retain
their evidence before making a runtime readiness claim.
