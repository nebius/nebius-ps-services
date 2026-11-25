# Design validation — 25 November 2026

The active design passes the project-owned static validator and its negative
controls. All 46 designs remain ready for implementation entry, W-01–W-08 remain
not-started, and all 605 runtime acceptance cases remain **not-run**. No live
provider, browser, application or infrastructure trial was performed.

## Reproduce

From the AEP root, follow the [validator instructions](../../../tools/design-validation/README.md).
Install the locked environment, then run the validator offline with optional
`--json-output` outside its input folders. The generated report records the exact
input hashes, source/fixture registry/lock hashes, Python and installed dependency
versions. CI preserves that report beside the existing exact-checkout evidence.
The checked-in [validation summary](validation.json) records coverage and checks;
it does not self-certify its own input digest. A fresh generated report binds it.

## Executed checks

| Surface | Evidence |
| --- | --- |
| Schemas and OpenAPI | 576 domain definitions; 404 operations; local JSON references and OpenAPI 3.1 validate |
| Explicit fixture registry | 26 files, 98 families; missing/new/unimplemented coverage fails |
| Shape cases | 1,229 JSON Schema and 86 HTTP request/response examples |
| Synthetic predicate/hybrid rows | 1,954 rows across current project-owned suites; suite assertions include repeated shape/cross-catalog checks |
| Runtime plans | 42 plans have valid acceptance/owner/oracle references; remain **not-run** |
| Skill evaluation definitions | 102 trigger rows, 49 quality cases, 28 diagnostic plans; inventory and structure checked, quality **not evaluated** |
| Ownership and readiness | 605 cases have one first package; 9 sign-off groups, 23 qualification inputs and 42 gates resolve |
| Permissions and navigation | 60 permission keys; operation/role links, local Markdown links, anchors and TOCs checked |
| Tool regression tests | Negative controls cover missing/nested/unknown fixtures, stale provenance, schema identity collisions, invalid pointers, lifecycle/provider assumptions, permission/owner drift, remote/path references, changed inputs and future slots |
| Active provenance | Complete active contract, tooling and canonical-pair inventories; duplicate paths, missing mappings and stale hashes fail |
| Packaging and workflow | Locked environment, distribution build/install smoke, Ruff and actionlint checks |

The validator reads a captured byte snapshot and rejects drift before success.
Every schema runner uses a registry without remote retrieval. Both ordinary and
dynamic references are confined to the selected project. Tests disable sockets;
clean relocation verifies that no private source tree or historical import is
required. Dependency installation is separate from offline validation.

The follow-up alignment closed gaps in JSON pointer syntax, nested fixture
discovery, schema identity ownership and active provenance enforcement. Eight
existing design-closure additions now have explicit provenance mappings. Frozen
source hashes remain a separate preservation check, outside active validation.

## Current predicate ownership

The four previous historical exceptions have current project-owned checks:
platform support paths, native protocol vocabulary, generic workload bindings and
IAM machine contracts. Additional capability, packaging, information-boundary,
observability, steering, reopen and implementation families are included.
No expected-failure waiver is used. Predicate constructors retain synthetic
semantics; they do not execute application state transitions.

The validator exposed and corrected stale SMTP readiness, native Messages/build
wording, two gate owners, a required workload connection field, observability
scope mutation and package-owner fixture lists. All 23 qualification inputs
remain **not-qualified**. Nebius adapter payload/registry qualification, storage
fencing, BuildKit feasibility, model quality, SMTP ambiguity and deployment
recovery remain obligations at their named runtime gates.

## Evidence exclusions

Frozen extraction/source artifacts are preserved; archive links are navigation,
not active executable inputs. The excluded HTML previews were not browser-tested.
The absent `shared-diagnosis-0.1.0.zip` baseline comparator remains explicitly
unavailable; no quality comparison is claimed. Runtime plans and acceptance
statuses were not promoted. Local workflow validation is not a hosted CI run.

Canonical requirements/design content validation passes. Because the AEP project
is still untracked, the repository-wide Git spec validator's `SPEC_REQUIRED`
finding remains advisory; no staging or publication was performed to silence it.
