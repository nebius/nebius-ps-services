# Selected tenant-budget content

`verify_configuration_references` requires `raw_tenant_budget_policy`: concrete,
immutable bytes containing exactly one canonical `TenantBudgetPolicy` JSON object,
bounded to 1 MiB. It authenticates the original configuration and release bytes
through the existing independent trust chains before checking budget content.
No artifact is retrieved and no default budget is inferred.

The policy's raw SHA-256 must match the assembled
`project_execution.tenant_budget_policy_digest` in the authenticated private
configuration. The bytes belong to the private configuration bundle; the public
release supplies reusable schema and validation rules. No public artifact is
required to carry the customer policy. An exact policy digest match in any
public release artifact family is refused. This detects exact exposure only,
not transformed or embedded private information. Independent public release
signature and reference verification remains mandatory.

The facade uses its single captured schema. The direct `compile_tenant_budget`
entry point retains its own contract validation; both paths share the same
private semantic checks. Revision is an exact integer from 1 through 2^53−1.
Every limit and allocation is an exact integer from 0 through 2^53−1. Booleans,
integral floats and nonfinite values are refused. All six dimensions must occur
exactly once, domain allocations cannot exceed the tenant limit, and execution
resource allocations belong only to `application_db`.

`deployment_id` must equal the independently authenticated desired revision's
deployment ID. Tenant and window IDs remain authenticated content claims. This
check does not establish current tenant/window authority, global cross-tenant
conservation, reservation continuity, import, activation or Run admission.
The separate [global-budget content check](global-budget-content.md) requires
the same deployment and window and refuses a selected tenant limit above its
corresponding global ceiling. Both revisions remain independent content claims.

The returned `tenant_budget_policy` observation contains detached immutable
original bytes and digest; there is no public artifact ID. Its representation omits private content
and `qualified_for_runtime` remains false. Full configuration dependency closure
is still pending; this component supplies one necessary content predicate.

## Verification

Focused tests cover concrete byte bounds, canonical JSON, closed shape, exact
numeric bounds, conservation, scope and private digest joins, immutable observations,
and schema capture. Existing model, foundation and human-permission negatives
remain in the verification set. Native tests use independently signed original
configuration and release bytes, including private budget updates with unchanged
public release bytes and signatures, exact public digest exposure, re-signed
invalid budgets, wrong trust and tampering. Run those with the pinned `AEP_COSIGN_EXECUTABLE` and OS
network denial. The corrected boundary passes matching 314-case source and
ordinary-installed selections, including 13 signed budget cases, plus one
genuine original-owned desired-import/replay trial with independent cleanup.
Local cryptographic and import proof does not qualify deployed accounting.

The separate [conservation projection](budget-conservation.md) composes supplied
tenant policies and retained liabilities against a declared global ceiling. Its
arithmetic does not authenticate that snapshot, publish a current allocation or
convert existing C10/physical occupancy accounting.
