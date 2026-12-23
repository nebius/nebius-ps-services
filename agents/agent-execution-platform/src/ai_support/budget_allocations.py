"""Pure allocation projections; supplied accounting is never current authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from ai_support.configuration import _tenant_budget_policy
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_LIMIT = 1024 * 1024
_MAX = 2**53 - 1
_DIMENSIONS = frozenset(
    (
        "tokens",
        "tool_calls",
        "model_calls",
        "cost_microunits",
        "execution_cpu_millicores",
        "execution_memory_bytes",
        "execution_pods",
    )
)
_DOMAINS = frozenset(("application_db", "knowledge_db", "memory_db"))


@dataclass(frozen=True, slots=True, repr=False)
class BudgetAllocationProjection:
    """Detached proposal, with no authentication, reservation or publication effect."""

    source_sha256: str
    policy_sha256: str
    snapshot_bytes: bytes
    changed: bool
    qualified_for_runtime: bool = field(default=False, init=False)


def _require(value):
    if not value:
        raise ValueError("budget_allocation_projection_rejected")


def _closed(value, keys):
    _require(type(value) is dict and set(value) == set(keys))
    return value


def _identity(value):
    _require(type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value)
    value.encode("utf-8", errors="strict")


def _integer(value, minimum=0):
    _require(type(value) is int and minimum <= value <= _MAX)


def _vector(value):
    _closed(value, _DIMENSIONS)
    for amount in value.values():
        _integer(amount)


def _decode(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= _LIMIT)
    value = strict_json(raw)
    _require(type(value) is dict and canonical_json(value) == raw)
    return value


def _policy(registry, policy, snapshot):
    registry.validate("TenantBudgetPolicy", policy)
    _tenant_budget_policy(policy)
    for key in ("policy_id", "deployment_id", "tenant_id", "window_id"):
        _identity(policy[key])
    _require(policy["deployment_id"] == snapshot["deployment_id"])
    _require(policy["window_id"] == snapshot["window_id"])
    return {row["dimension"]: row for row in policy["dimensions"]}


def _snapshot(registry, value):
    _closed(
        value,
        (
            "schema",
            "deployment_id",
            "window_id",
            "revision",
            "global_limits",
            "policies",
            "obligations",
        ),
    )
    _require(value["schema"] == "aep.budget-allocation-snapshot.v1")
    _identity(value["deployment_id"])
    _identity(value["window_id"])
    _integer(value["revision"], 1)
    _vector(value["global_limits"])
    policies, obligations = value["policies"], value["obligations"]
    _require(type(policies) is list and len(policies) <= 256)
    _require(type(obligations) is list and len(obligations) <= 4096)
    tenants, totals, usage = {}, dict.fromkeys(_DIMENSIONS, 0), {}
    for policy in policies:
        dimensions = _policy(registry, policy, value)
        tenant = policy["tenant_id"]
        _require(tenant not in tenants)
        tenants[tenant] = (policy, dimensions)
        usage[tenant] = {domain: dict.fromkeys(_DIMENSIONS, 0) for domain in _DOMAINS}
        for dimension, row in dimensions.items():
            totals[dimension] += row["tenant_limit"]
    _require(all(totals[key] <= value["global_limits"][key] for key in _DIMENSIONS))

    identifiers = set()
    for obligation in obligations:
        _closed(
            obligation, ("obligation_id", "tenant_id", "window_id", "domain", "state", "amounts")
        )
        for key in ("obligation_id", "tenant_id", "window_id"):
            _identity(obligation[key])
        identifier, tenant, domain = (
            obligation["obligation_id"],
            obligation["tenant_id"],
            obligation["domain"],
        )
        _require(identifier not in identifiers and tenant in tenants)
        identifiers.add(identifier)
        _require(obligation["window_id"] == value["window_id"])
        _require(type(domain) is str and domain in _DOMAINS)
        _require(
            type(obligation["state"]) is str
            and obligation["state"] in {"settled", "held", "unknown"}
        )
        _vector(obligation["amounts"])
        for dimension, amount in obligation["amounts"].items():
            if domain != "application_db" and dimension.startswith("execution_"):
                _require(amount == 0)
            usage[tenant][domain][dimension] += amount
    for tenant, (_policy_value, dimensions) in tenants.items():
        for dimension, row in dimensions.items():
            for domain in _DOMAINS:
                _require(usage[tenant][domain][dimension] <= row["domain_allocations"][domain])
    return tenants


def project_tenant_budget_revision(
    *, snapshot_bytes: bytes, policy_bytes: bytes
) -> BudgetAllocationProjection:
    """Project one policy over an unchanged, declared accounting snapshot.

    Inputs have no authority: completeness, signatures, current global capacity,
    revision CAS and disjoint accounting normalization belong to a future owner.
    There is no transfer, usage replacement, window reset or spending operation.
    """
    try:
        snapshot, policy = _decode(snapshot_bytes), _decode(policy_bytes)
        registry = ContractRegistry()
        tenants = _snapshot(registry, snapshot)
        dimensions = _policy(registry, policy, snapshot)
        prior = tenants.get(policy["tenant_id"])
        changed = True
        if prior is None:
            _require(policy["revision"] == 1)
            snapshot["policies"].append(policy)
        else:
            previous, previous_dimensions = prior
            _require(policy["policy_id"] == previous["policy_id"])
            if canonical_json(previous) == policy_bytes:
                changed = False
            else:
                _require(policy["revision"] == previous["revision"] + 1)
                # No donor fence or durable reduction acknowledgment exists here.
                # Refuse releasing domain capacity, even if supplied usage is zero.
                for dimension, row in dimensions.items():
                    for domain in _DOMAINS:
                        _require(
                            row["domain_allocations"][domain]
                            >= previous_dimensions[dimension]["domain_allocations"][domain]
                        )
                snapshot["policies"][snapshot["policies"].index(previous)] = policy
        if changed:
            _integer(snapshot["revision"] + 1, 1)
            snapshot["revision"] += 1
            _snapshot(registry, snapshot)
            projected = canonical_json(snapshot)
            # A successful projection must remain a valid next-call input.
            _decode(projected)
        else:
            projected = snapshot_bytes
        return BudgetAllocationProjection(
            hashlib.sha256(snapshot_bytes).hexdigest(),
            hashlib.sha256(policy_bytes).hexdigest(),
            projected,
            changed,
        )
    except (KeyError, TypeError, ValueError, RecursionError, UnicodeError, OverflowError):
        raise ValueError("budget_allocation_projection_rejected") from None
