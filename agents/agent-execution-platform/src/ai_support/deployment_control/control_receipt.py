"""Bounded, data-only checks for the protected-control receipt.

A parsed record cannot prove a Lease, a successful write or a terminal outcome.
The foundation coordinator has its own wire format and state machine.
"""

from ai_support.contracts import canonical_json, strict_json

from .control_attempt_authority import _attempt_uids, _joined_control_attempt, _observed_pin
from .control_launch_intent import ControlLaunchIntent, closed, digest, hash_value, number, text
from .inputs import identity

_LIMIT = 16384
_RESOURCES = ("job", "pod", "service", "ingress_policy", "api_egress_policy")
_GATEWAY = ("registration_id", "operation_id", "load_id", "publication_id")
_PROBE = ("tenant_id", "application_project_id", "operation_id")
_TERMINAL = ("observed", "failed")


class ControlReceiptError(ValueError):
    """Reject a receipt without disclosing record contents."""


def _require(condition):
    if not condition:
        raise ControlReceiptError("control_receipt_invalid")


def _selector(kind, selector):
    if kind == "model_probe":
        for value in closed(selector, _PROBE).values():
            identity(value)
        return
    _require(kind in ("gateway_boot", "load_prepare", "load_acknowledge"))
    closed(selector, _GATEWAY)
    identity(selector["registration_id"])
    identity(selector["operation_id"])
    for field in ("load_id", "publication_id"):
        if selector[field] is not None:
            identity(selector[field])
    if kind == "gateway_boot":
        _require(selector["load_id"] is None and selector["publication_id"] is None)
    elif kind == "load_prepare":
        _require(selector["publication_id"] is not None)
    else:
        _require(selector["load_id"] is not None)


def _call(item):
    closed(
        item,
        ("index", "kind", "request_sha256", "peer_sha256", "selector", "state", "evidence_sha256"),
    )
    _require(number(item["index"]) <= 4)
    hash_value(item["request_sha256"])
    hash_value(item["peer_sha256"])
    _selector(item["kind"], item["selector"])
    if item["state"] == "known":
        hash_value(item["evidence_sha256"])
    else:
        _require(item["state"] in ("pending", "unknown") and item["evidence_sha256"] is None)


def _validate(value):
    closed(
        value,
        (
            "format",
            "authority_sha256",
            "intent_sha256",
            "namespace_uid",
            "lease_uid",
            "operation_id",
            "attempt_id",
            "state",
            "resources",
            "calls",
            "terminal",
        ),
    )
    _require(value["format"] == "aep.protected-control-receipt.v1")
    hash_value(value["authority_sha256"])
    hash_value(value["intent_sha256"])
    for key in ("namespace_uid", "lease_uid", "operation_id", "attempt_id"):
        identity(value[key])
    uids = {value["namespace_uid"], value["lease_uid"]}
    for pin in closed(value["resources"], _RESOURCES).values():
        _observed_pin(pin)
        uids.add(pin["uid"])
    _require(len(uids) == 2 + len(_RESOURCES))
    state, calls, terminal = value["state"], value["calls"], value["terminal"]
    _require(type(calls) is list and len(calls) <= 4)
    _require(state != "prepared" or not calls)
    operations = {value["operation_id"], value["attempt_id"]}
    previous = 0
    for item in calls:
        _call(item)
        _require(item["state"] != "unknown" or state == "unknown")
        operation = item["selector"]["operation_id"]
        _require(item["index"] > previous and operation not in operations)
        previous = item["index"]
        operations.add(operation)
    if state in _TERMINAL:
        _require(state != "failed" or calls)
        _require(all(item["state"] == "known" for item in calls))
        closed(
            terminal,
            (
                "current_head_revision",
                "desired_generation",
                "import_sha256",
                "recovery_generation",
                "outcome_sha256",
            ),
        )
        number(terminal["current_head_revision"])
        number(terminal["desired_generation"])
        hash_value(terminal["import_sha256"])
        text(terminal["recovery_generation"])
        hash_value(terminal["outcome_sha256"])
    else:
        _require(state in ("prepared", "submitted", "draining", "unknown") and terminal is None)


def parse_control_receipt(raw: bytes) -> dict:
    """Decode exactly one closed, canonical receipt. No observation or effect."""
    try:
        _require(type(raw) is bytes and 0 < len(raw) <= _LIMIT)
        value = strict_json(raw, max_bytes=_LIMIT)
        _require(canonical_json(value) == raw)
        _validate(value)
        return value
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise ControlReceiptError("control_receipt_invalid") from None


def join_control_receipt(
    intent: ControlLaunchIntent, authority: bytes, raw: bytes, *, lease_uid: str
) -> None:
    """Compare the retained Helm records. The caller must still verify live custody."""
    try:
        child = _joined_control_attempt(intent, authority)
    except ValueError:
        raise ControlReceiptError("control_receipt_invalid") from None
    receipt = parse_control_receipt(raw)
    birth = {child["parent"]["installation_id"], child["parent"]["installation_operation_id"]}
    _require(all(entry["selector"]["operation_id"] not in birth for entry in receipt["calls"]))
    _require(receipt["authority_sha256"] == digest(authority))
    _require(receipt["intent_sha256"] == intent.sha256)
    _require(type(lease_uid) is str and receipt["lease_uid"] == lease_uid)
    # The namespace, Job and Pod must repeat their pins. Every other
    # receipt object is distinct from the objects in the child record.
    additional = {lease_uid}
    additional.update(
        pin["uid"] for key, pin in receipt["resources"].items() if key not in ("job", "pod")
    )
    _require(additional.isdisjoint(_attempt_uids(child)))
    bootstrap = child["bootstrap"]
    _require(receipt["namespace_uid"] == bootstrap["control_namespace"]["uid"])
    for key in ("operation_id", "attempt_id"):
        _require(receipt[key] == child["attempt"][key])
    for key in ("job", "pod"):
        observed = receipt["resources"][key]
        _require(all(observed[k] == v for k, v in bootstrap[key].items()))
    terminal = receipt["terminal"]
    if terminal is not None:
        current = child["current"]
        _require(terminal["current_head_revision"] == current["head_revision"])
        for key in ("desired_generation", "import_sha256", "recovery_generation"):
            _require(terminal[key] == current[key])


def _same_request(left, right):
    return all(
        left[key] == right[key] for key in ("kind", "selector", "peer_sha256", "request_sha256")
    )


def _call_change(before, after):
    if len(after) == len(before) + 1:
        _require(after[:-1] == before and after[-1]["state"] == "pending")
        return
    _require(len(before) == len(after))
    changes = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    _require(len(changes) == 1)
    old, new = changes[0]
    _require(old["state"] == "pending" and new["state"] == "known")
    _require(old["index"] == new["index"] and _same_request(old, new))


def check_control_transition(previous: bytes, candidate: bytes) -> None:
    """Check a single proposed durable step, without performing or confirming it."""
    old, new = parse_control_receipt(previous), parse_control_receipt(candidate)
    _require(all(new[k] == v for k, v in old.items() if k not in ("state", "calls", "terminal")))
    source, target = old["state"], new["state"]
    if source == target == "submitted":
        _call_change(old["calls"], new["calls"])
        return
    if target == "unknown" and source in ("submitted", "draining"):
        _require(len(old["calls"]) == len(new["calls"]))
        for before, after in zip(old["calls"], new["calls"], strict=True):
            if before != after:
                _require(before["state"] == "pending" and after == dict(before, state="unknown"))
        return
    _require(old["calls"] == new["calls"])
    _require(
        target
        in {
            "prepared": ("submitted", "unknown"),
            "submitted": ("draining",),
            "draining": _TERMINAL,
        }.get(source, ())
    )


def propose_control_call(
    raw: bytes, *, kind: str, request_sha256: str, peer_sha256: str, selector: dict
) -> bytes:
    """Propose a pending reference. Identical bytes mean reuse, never redispatch."""
    current = parse_control_receipt(raw)
    _require(current["state"] == "submitted")
    calls = current["calls"]
    try:
        _selector(kind, selector)
        hash_value(peer_sha256)
        hash_value(request_sha256)
        proposal = dict(
            kind=kind, selector=selector, request_sha256=request_sha256, peer_sha256=peer_sha256
        )
        for item in calls:
            if item["selector"]["operation_id"] == selector["operation_id"]:
                _require(_same_request(item, proposal))
                return raw
        index = calls[-1]["index"] + 1 if calls else 1
        calls.append(dict(proposal, index=index, state="pending", evidence_sha256=None))
        candidate = canonical_json(current)
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise ControlReceiptError("control_receipt_invalid") from None
    check_control_transition(raw, candidate)
    return candidate
