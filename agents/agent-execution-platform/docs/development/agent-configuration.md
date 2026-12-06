# Agent configuration reference compilation

`ai_support.configuration.compile_agent_configuration(settings, deployment_profile)`
is a pure dependency for later agent validation and admission. It validates the
complete `AgentSettings` and `DeploymentProfile` shapes through `ContractRegistry`
and resolves the exact template, runtime and output contract from the packaged
release catalog. Both deployment-owned references resolve from the one supplied
profile: the resource record must have workload class `runtime`, and the budget
record must have a unique exact ID.

Missing, unknown or duplicate references fail without defaults. Compilation also
rejects non-integer resource quantities or budget ceilings and any budget whose
parallel child limit exceeds its total child limit, including unselected budgets.
The existing schema bounds catalog counts, resource quantities and child counts;
canonical JSON rejects nonfinite or unsupported integer values.

The result contains only the resolved template/runtime/output IDs, detached
resource and budget records, and canonical SHA-256 digests of the complete input
settings, deployment profile and packaged catalog. It does not return unrelated
deployment data. Changing either supplied record changes the deployment digest;
changing instructions changes the settings digest. Caller mutations cannot alter
the already returned records, and result mutations cannot change the inputs.

`qualified_for_runtime` is always `false`. Content digests do not authenticate a
signature or establish that the supplied deployment revision is current. The
caller must separately establish signed configuration provenance, current
authority and grants, extension and model readiness, activation and admission.
This helper neither persists state nor reserves budget or starts work. No
validation or activation endpoint is implemented by this helper.

Focused tests are in `tests/unit/test_agent_configuration.py`; the accepted
reference rules remain in
[`platform-and-agents.md`](../contracts/behavior/platform-and-agents.md) and
the `AGENT-DEFINITION` protocol.

## Explicit model-setting compatibility

`ai_support.model_settings.model_settings_errors(choice, supported)` is a pure
compiler prerequisite over the complete `ModelSelection` and
`SupportedModelSettings` contracts. It returns a new list of stable diagnostic
codes. It performs no lookup, provider call, persistence or lifecycle operation.
Future callers must obtain current authoritative capabilities and enforce model
eligibility, grants, caching, configuration validation and activation separately.

Both complete contracts are validated before interpreting settings, including
when every requested setting is null. Malformed input raises the static
`ValueError("Model settings contracts rejected")`. Nonfinite or unsafe canonical
JSON numbers, coerced token-limit integers, reversed temperature bounds,
recommendations outside the supported effort set and malformed digest identities
are rejected. Submitted values are not included in errors.

Explicit settings require qualified support and the exact capability digest.
Unavailable support returns `MODEL_SETTINGS_UNQUALIFIED`; a mismatched or absent
requested digest returns `MODEL_SETTINGS_STALE`. With matching qualified support,
the helper reports unsupported effort, temperature and output limits as
`MODEL_EFFORT_UNSUPPORTED`, `MODEL_TEMPERATURE_UNSUPPORTED` and
`MODEL_OUTPUT_LIMIT`, in sorted order. Temperature bounds are inclusive. Output
limits must be positive exact integers no greater than the supported maximum.

Null settings remain unspecified: no recommendation or default is inserted.
An all-null request can return an empty list with valid unavailable metadata;
that means only that there are no explicit setting conflicts. It establishes no
model readiness or evidence authenticity. The caching field receives complete
contract-shape validation but remains the existing caching owner's responsibility.

The independent design fixtures and oracle remain unchanged. Five historical
setting scenarios compare directly with their expected diagnostics. The sixth,
`unknown-support`, contains unavailable metadata with a qualification record,
recommendation and effort values, violating the complete contract; product tests
retain its rejection and separately exercise a valid unavailable projection.
Focused tests also cover exact bounds, malformed metadata, numeric rejection,
unchanged inputs, independent returned lists and calculation without I/O.

```sh
PYTHONPATH=src uv run --locked pytest tests/unit/test_model_settings.py
```

This helper does not complete ACR-01/ACR-02 or expose agent lifecycle endpoints.
Installed-wheel checks verify the packaged helper and bundled contracts separately
from source tests; neither establishes live provider or activation behavior.

## Tool definition namespaces

The pure `compile_tool_definitions` helper validates the existing definition
schema and keeps tool IDs globally unique. Exact tool names are unique within
their server namespace: two MCP servers may expose the same local name, while
duplicates within one server are rejected. Domain and runtime definitions share
the null-server namespace. Returned definitions retain their original contents
and order and remain `qualified_for_runtime=False`; this check does not implement
registry admission, gateway routing or live MCP qualification.

Two pre-fix cases rejected valid independent namespaces. All five focused compiler
cases now pass, retaining duplicate-name and duplicate-ID controls. The containing
foundation file passes 46 cases; its separate opt-in composed Cosign case is not
run by this scoped check.
