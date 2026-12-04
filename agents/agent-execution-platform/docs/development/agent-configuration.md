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
