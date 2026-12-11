# Selected global-budget content

`verify_configuration_references` requires `raw_global_budget_policy`: concrete
immutable bytes containing one canonical `GlobalBudgetCapacityPolicy` object,
bounded to 1 MiB. The closed document has `authority_id`, `deployment_id`,
`window_id`, `revision` and `global_limits`. Each identifier contains 1–512 Unicode
code points without NUL. Revision is an exact integer from 1 through 2^53−1.
The six existing token, tool-call, cost, CPU, memory and Pod dimensions are all
required; each ceiling is an exact integer from 0 through 2^53−1. Booleans and
integral floats are refused. There is no optional fallback or inferred policy.

The original bytes' SHA-256 must match
`project_execution.global_budget_policy_digest` in the independently authenticated
private configuration. The facade uses its single captured schema after verifying
the original configuration and public release through their separate trust chains.
The policy belongs to the private configuration bundle. Any exact digest match in
any public release artifact family is refused; this does not detect transformed
or embedded private information.

Global and selected tenant policies must match the independently authenticated
deployment and share a window. Their revisions are independent. Each tenant limit
must fit the corresponding global ceiling. This is a necessary content check,
not proof that the sum of all tenants fits the pool. The separate
[conservation projection](budget-conservation.md) checks that arithmetic over a
supplied snapshot; it does not establish snapshot completeness or current ownership.

`authority_id` and `window_id` remain authenticated claims. They do not establish
a unique current accounting authority, the meaning or duration of a window, or
deployment-wide continuity. CPU, memory and Pod values declare occupancy ceilings;
a new window, revision or environment does not release reservations, discard
unknown occupancy or create another physical pool. Current publication, locked
accounting, transfer and rollover rules remain separate prerequisites.

The immutable `global_budget_policy` observation contains detached original bytes
and their digest, omits private content from its representation and keeps
`qualified_for_runtime` false. Installation originals require these bytes and
include their digest in the nonsecret input inventory. Desired imports retain
the bytes in their closed loader and bind a separate global-policy digest into
operation identity. Changing only these bytes cannot replay an earlier operation.
No current allocation, spending, grant, activation or dispatch authority is added.

## Verification

Focused tests exercise concrete byte bounds before copying or cryptography,
canonical and closed content, exact numeric and identifier bounds, deployment,
window, digest and tenant-limit joins, independent revisions and captured
schema. Native cases verify independently signed originals, invalid signed
content, wrong trust, public exact-digest exposure and private policy updates
that leave the public release bytes and signatures unchanged. Matched source
and ordinary-installed selections pass all 1,353 cases; all 406 installed
application files match the ordinary wheel. Each selection observes 1,091
actual signature-verifier processes under OS network denial, with 3,273
independent process, group and directory cleanup checks.

Installation identity and closed-loader regressions cover exact byte custody.
The original-owned desired-import trial checks unchanged replay, refusal when
only global bytes change, retained global bytes and unchanged desired state after
refusal. The installed trial releases the acquired lease before replay and
conflict checks; it passes along with 269 independent resource cleanup checks.
Signature, import and cleanup evidence remains component-specific;
it does not qualify deployed accounting or the complete configuration slice.
