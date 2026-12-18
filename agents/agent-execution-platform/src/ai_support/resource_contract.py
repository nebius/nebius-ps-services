"""Fixed resource component bytes and pure current-schema correspondence.

This identifies the contract consumed by the existing resource owners. It does
not validate a profile, grant authority, or qualify a runtime workload.
"""

import hashlib
import json
import math
from importlib.resources import files

_SCHEMA_SIZE = 1_415_756
_SCHEMA_SHA256 = "baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa"
_PROJECTION_SIZE = 27_202
_PROJECTION_SHA256 = "e4ca3ea78c7e402fbefedf06d09e3ff8d31c68ded786a71394eaec454467894e"
_ROOT_KEYS = ("$schema", "$id", "title", "description")
_DEFINITIONS = (
    "Binding",
    "BoundMethod",
    "ConditionCoverage",
    "MetricCoverage",
    "MetricSlot",
    "PlatformQualification",
    "PlatformTuple",
    "PressureCondition",
    "QualificationEvidenceRef",
    "RecoveryMetricRule",
    "ResourceDecision",
    "ResourceManagementPolicy",
    "ResourceObservation",
    "ResourceObservationBatch",
    "ResourceObservationReceipt",
    "ResourceQuantities",
    "ResourceRecoveryPolicy",
    "ResourceWatermarks",
    "ResourceWorkloadProfile",
    "RunResourceReservation",
)


def load_resource_contract_schema() -> bytes:
    """Load only the packaged component asset, refusing any byte substitution."""
    try:
        asset = files("ai_support").joinpath("data/schemas/resource-control-v1.schema.json")
        with asset.open("rb") as stream:
            raw = stream.read(_SCHEMA_SIZE + 1)
        if len(raw) != _SCHEMA_SIZE or hashlib.sha256(raw).hexdigest() != _SCHEMA_SHA256:
            raise ValueError
    except (OSError, ValueError):
        raise ValueError("Resource contract asset rejected") from None
    return raw


def _bounded_json(value, depth=0, *, budget):
    """Bound selected JSON before serialization; unrelated definitions are opaque."""
    budget[0] -= 1
    if depth > 32 or budget[0] < 0:
        raise ValueError
    kind = type(value)
    if kind is str:
        budget[0] -= len(value)
        if budget[0] < 0:
            raise ValueError
    elif kind is dict:
        if len(value) > budget[0]:
            raise ValueError
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError
            _bounded_json(key, depth + 1, budget=budget)
            _bounded_json(item, depth + 1, budget=budget)
    elif kind is list:
        if len(value) > budget[0]:
            raise ValueError
        for item in value:
            _bounded_json(item, depth + 1, budget=budget)
    elif kind is int:
        if value.bit_length() > 64:
            raise ValueError
    elif kind is float:
        if not math.isfinite(value):
            raise ValueError
    elif value is not None and kind is not bool:
        raise ValueError


def require_current_resource_contract(schema: dict) -> None:
    """Require the fixed root and 20 definitions; never resolve external references."""
    try:
        if (
            type(schema) is not dict
            or len(schema) != len(_ROOT_KEYS) + 1
            or type(schema.get("$defs")) is not dict
        ):
            raise ValueError
        projection = {key: schema[key] for key in _ROOT_KEYS}
        projection["$defs"] = {name: schema["$defs"][name] for name in _DEFINITIONS}
        _bounded_json(projection, budget=[_PROJECTION_SIZE])
        raw = json.dumps(
            projection, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("ascii")
        if len(raw) != _PROJECTION_SIZE or hashlib.sha256(raw).hexdigest() != _PROJECTION_SHA256:
            raise ValueError
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("Resource contract projection rejected") from None
