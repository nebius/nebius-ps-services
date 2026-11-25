# Git, builds and publication alignment — 9 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Edition 1.34 implements the approved design-package change. The scope is native
Git/provider/registry connections, protected builds, hosted publishing skill
contracts and verified publication. Agents running in GitHub Actions are outside
AEP's design and roadmap. The selected application/runtime/workflow/credential
stack is unchanged.

## Review basis and corrections

Compared the changed package with the pre-edit edition 1.33 snapshot. The review
covered the [normative contract](../behavior/git-repositories-and-artifact-registries.md),
[research](../research/git-and-registry-integrations-2026-11-09.md), schemas, API,
permissions, protocols, data ownership, readiness/delivery catalogs, fixtures,
validators and synthetic preview. Two bounded read-only reviews checked contract
wiring and correctness/security; the editing owner applied the corrections.

| Finding | Final disposition |
| --- | --- |
| MCP-only credential targets cannot represent native protocols. | Replaced connection/authentication target shape; retained real MCP identities and model ownership rules; old shape rejected. |
| Registration had no complete native revision/activation lifecycle. | Added project resource commands and typed AdminOperation receipt kinds, resource kinds and expected revisions. |
| Native activation lacked an exact configuration-review path. | Existing configuration review carries strict native revision references; active resources retain distinct review and provider-qualification proof. |
| Repository/profile/auth scope and adapter capability joins were incomplete. | Added exact connection/owner/resource/generation checks and admitted adapter operation ceilings with adverse fixtures. |
| Build/publication binding could accept a different request or artifact kind. | Bind frozen request/toolchain/hosted-skill/policy identities and source; join result kind to request and destination. |
| Release and hosted-skill resume required explicit immutable state. | Added typed protected manifests and scalar-reference mappings to existing action templates and effects; no new approval ledger. |
| Mutable aliases and duplicate release publication IDs were accepted by synthetic predicates. | Reject reserved mutable aliases and duplicate asset names/publication IDs; negative fixtures cover both. |
| Preview still permitted publishing after qualification withdrawal. | Current qualification now fences publication; browser regression verifies the disabled action. |
| Dependent fixture/catalog copies had stale permission or digest data. | Refreshed derived copies while preserving deliberate negative cases and their expected failures. |

Final bounded review found no unresolved static blocker. The
[validation report](../../Agent-Execution-Platform-Design-Validation.md#git-build-and-publication--edition-134)
records the completed commands and evidence levels. The retained schema, API and
acceptance counts describe design surfaces, not implemented service behavior.

## Qualification boundary

All eight delivery packages remain not-started. Runtime/provider acceptance is
not-run and all fourteen readiness inputs are not-qualified. Exact BuildKit/gVisor
feasibility is a blocking prerequisite; server-side immutability/conditional creation
requires real concurrency evidence. Private output disclosure and credential/network
containment need actual enforcement. Existing publishing skill sources were not
changed or run, and their desktop executables are not asserted hosted-compatible.

No credential values, provider writes, cloud deployment, public publication, Git
commit or new dependencies were introduced. This standalone package retains its
existing document authority; the Git-based spec-maintenance adapter remains advisory
because no Git root is present. No compatibility aliases or duplicate spec tree were
created.

## TOC and index follow-up

The explicit follow-up alignment repaired documentation navigation in place without
changing edition or runtime contracts. The main Contents now includes all major
subsections, including Git repositories, builds and publication. Six existing
behavior TOCs include their appended sections, and the native delivery contract has
its own Contents. The root document guide, contract responsibility map and current
preview guide now expose the new workflow directly.

All 149 TOC links across eight documents were checked for heading coverage and
duplicates. A separate read-only review resolved all 64 added local links/anchors
and reconfirmed 167 focused native contract checks. Full validation passed 27,415
checks with 428 definitions, 337 API operations and 473 runtime acceptance
specifications. Python/Markdown lint and changed-preview syntax checks passed.
No new correctness/security blocker or performance issue was identified. No
functional preview changed, so its prior 198-assertion browser evidence was retained
without repeating browser execution. Runtime/provider qualification remains not-run.
