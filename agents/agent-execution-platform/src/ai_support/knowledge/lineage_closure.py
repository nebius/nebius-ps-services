"""Pure complete-input lineage checks over explicit trusted-owner snapshots.

This kernel neither obtains nor authenticates producer manifests or authority
decisions. Its result is a request-bound description, never a serving grant.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from referencing import Registry

from ai_support.contracts import canonical_json, strict_json

_SCHEMA_SIZE = 1_493_392
_SCHEMA_SHA256 = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
_MAX_NODES = 4096
_MAX_EDGES = 16384
_MAX_PARENTS = 100
_WIRE_LIMIT = 1024 * 1024
_ERROR = "Invalid evidence lineage input"
_DOMAINS = ("application", "knowledge", "memory")
_HEX = re.compile(r"[a-f0-9]{64}")
_Validator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)


def _invalid() -> None:
    raise ValueError(_ERROR)


def _identifier(value: Any) -> None:
    if type(value) is not str or not 1 <= len(value) <= 512:
        _invalid()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_ERROR) from None


def _integer(value: Any, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        _invalid()


def _decimal(value: int) -> str:
    # Do not change the process-wide int/string safety limit for owner counters.
    parts = []
    while value >= 1_000_000_000:
        value, remainder = divmod(value, 1_000_000_000)
        parts.append(f"{remainder:09d}")
    return str(value) + "".join(reversed(parts))


def _digest(value: Any) -> None:
    if type(value) is not str or _HEX.fullmatch(value) is None:
        _invalid()


def _choice(value: Any, choices: tuple[str, ...]) -> None:
    if type(value) is not str or value not in choices:
        _invalid()


@dataclass(frozen=True, slots=True, repr=False)
class EvidenceRef:
    issuer_id: str
    domain: str
    tenant_id: str
    object_id: str
    revision_id: str
    content_digest: str
    authorization_dependency_id: str
    authorization_epoch: int
    recorded_from_seq: int
    recovery_generation: str
    application_project_id: str

    def __post_init__(self) -> None:
        _validate_ref(self)


def _validate_ref(ref: EvidenceRef) -> None:
    if type(ref) is not EvidenceRef:
        _invalid()
    for value in (
        ref.issuer_id,
        ref.tenant_id,
        ref.object_id,
        ref.revision_id,
        ref.authorization_dependency_id,
        ref.recovery_generation,
        ref.application_project_id,
    ):
        _identifier(value)
    _choice(ref.domain, _DOMAINS)
    _digest(ref.content_digest)
    _integer(ref.authorization_epoch, 0)
    _integer(ref.recorded_from_seq, 1)


@dataclass(frozen=True, slots=True, repr=False)
class LineageNode:
    ref: EvidenceRef
    parents: tuple[EvidenceRef, ...]
    manifest_digest: str
    manifest_state: str
    current_state: str

    def __post_init__(self) -> None:
        _validate_node(self)


def _validate_refs(refs: tuple[EvidenceRef, ...]) -> None:
    if type(refs) is not tuple:
        _invalid()
    for ref in refs:
        _validate_ref(ref)


def _validate_node(node: LineageNode) -> None:
    if type(node) is not LineageNode:
        _invalid()
    _validate_ref(node.ref)
    _validate_refs(node.parents)
    _digest(node.manifest_digest)
    _choice(node.manifest_state, ("complete", "source_leaf", "unavailable"))
    _choice(node.current_state, ("eligible", "denied", "deleted", "unavailable"))
    if node.manifest_state == "source_leaf" and node.parents:
        _invalid()


def _public_ref(ref: EvidenceRef) -> dict[str, Any]:
    # Every accepted ExternalEvidenceReference field, without a private adapter.
    return {
        "issuer_id": ref.issuer_id,
        "domain": ref.domain,
        "tenant_id": ref.tenant_id,
        "object_id": ref.object_id,
        "revision_id": ref.revision_id,
        "content_digest": ref.content_digest,
        "authorization_dependency_id": ref.authorization_dependency_id,
        "authorization_epoch": ref.authorization_epoch,
        "recorded_from_seq": ref.recorded_from_seq,
        "recovery_generation": ref.recovery_generation,
        "application_project_id": ref.application_project_id,
    }


def _private_ref(ref: EvidenceRef) -> dict[str, Any]:
    value = _public_ref(ref)
    value["authorization_epoch"] = _decimal(ref.authorization_epoch)
    value["recorded_from_seq"] = _decimal(ref.recorded_from_seq)
    return value


def _key(ref: EvidenceRef) -> tuple[str, ...]:
    return (
        ref.issuer_id,
        ref.domain,
        ref.tenant_id,
        ref.application_project_id,
        ref.object_id,
        ref.revision_id,
    )


def _sort_key(ref: EvidenceRef) -> tuple[bytes, ...]:
    return tuple(
        value.encode("utf-8")
        for value in (
            *_key(ref),
            ref.content_digest,
            ref.authorization_dependency_id,
            _decimal(ref.authorization_epoch),
            _decimal(ref.recorded_from_seq),
            ref.recovery_generation,
        )
    )


def _schema(schema_bytes: bytes) -> dict[str, Any]:
    if (
        type(schema_bytes) is not bytes
        or len(schema_bytes) != _SCHEMA_SIZE
        or hashlib.sha256(schema_bytes).hexdigest() != _SCHEMA_SHA256
    ):
        _invalid()
    # This is the exact pinned schema, not a caller-controlled data envelope.
    try:
        return strict_json(schema_bytes, max_bytes=_SCHEMA_SIZE)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValueError(_ERROR) from None


def _wire(raw: bytes, name: str, schema: dict[str, Any]) -> dict[str, Any]:
    if type(raw) is not bytes:
        _invalid()
    try:
        value = strict_json(raw, max_bytes=_WIRE_LIMIT)
        if type(value) is not dict or canonical_json(value) != raw:
            _invalid()
        # An explicit empty registry refuses retrieval of remote resources.
        _Validator(
            {**schema, "$ref": "#/$defs/" + name},
            registry=Registry(),
            format_checker=FormatChecker(),
        ).validate(value)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError, ValidationError):
        raise ValueError(_ERROR) from None


@dataclass(frozen=True, slots=True, repr=False)
class Scope:
    tenant_id: str
    application_project_id: str

    def __post_init__(self) -> None:
        _identifier(self.tenant_id)
        _identifier(self.application_project_id)


@dataclass(frozen=True, slots=True, repr=False)
class Context:
    scope: Scope
    domain: str
    principal: str
    scope_binding: str
    purpose: str
    audience: str
    recovery_generation: str
    authorization_epoch: int
    request_id: str

    def __post_init__(self) -> None:
        _validate_context(self)


def _validate_context(context: Context) -> None:
    if type(context) is not Context or type(context.scope) is not Scope:
        _invalid()
    _identifier(context.scope.tenant_id)
    _identifier(context.scope.application_project_id)
    _choice(context.domain, ("knowledge", "memory"))
    for value in (
        context.principal,
        context.scope_binding,
        context.purpose,
        context.audience,
        context.recovery_generation,
        context.request_id,
    ):
        _identifier(value)
    _integer(context.authorization_epoch, 0)


@dataclass(frozen=True, slots=True, repr=False)
class ExternalCheck:
    request_id: str
    request_bytes: bytes
    decision_bytes: bytes

    def __post_init__(self) -> None:
        _validate_check(self)


def _validate_check(check: ExternalCheck) -> None:
    if type(check) is not ExternalCheck:
        _invalid()
    _identifier(check.request_id)
    if type(check.request_bytes) is not bytes or type(check.decision_bytes) is not bytes:
        _invalid()


@dataclass(frozen=True, slots=True, repr=False)
class ClosureResult:
    code: str
    digest: str | None
    refs: tuple[EvidenceRef, ...]
    node_count: int
    edge_count: int
    qualified_for_runtime: bool = field(default=False, init=False)


def _denied(code: str) -> ClosureResult:
    return ClosureResult(code, None, (), 0, 0)


def _private_context(context: Context) -> dict[str, Any]:
    return {
        "scope": {
            "tenant_id": context.scope.tenant_id,
            "application_project_id": context.scope.application_project_id,
        },
        "domain": context.domain,
        "principal": context.principal,
        "scope_binding": context.scope_binding,
        "purpose": context.purpose,
        "audience": context.audience,
        "recovery_generation": context.recovery_generation,
        "authorization_epoch": _decimal(context.authorization_epoch),
        "request_id": context.request_id,
    }


def _private_check(
    check: ExternalCheck, request: dict[str, Any], decision: dict[str, Any]
) -> dict[str, Any]:
    return {
        "request_id": check.request_id,
        "request": {
            "scope_binding_id": request["scope_binding_id"],
            "purpose": request["purpose"],
            "output_audience_id": request["output_audience_id"],
            "references": [_private_ref(EvidenceRef(**ref)) for ref in request["references"]],
        },
        "decision": {
            "decision_id": decision["decision_id"],
            "issuer_id": decision["issuer_id"],
            "domain": decision["domain"],
            "tenant_id": decision["tenant_id"],
            "principal_id": decision["principal_id"],
            "scope_binding_id": decision["scope_binding_id"],
            "purpose": decision["purpose"],
            "output_audience_id": decision["output_audience_id"],
            "request_digest": decision["request_digest"],
            "decided_at": decision["decided_at"],
            "authorization_epoch": _decimal(decision["authorization_epoch"]),
            "recovery_generation": decision["recovery_generation"],
            "outcome": decision["outcome"],
            "dependency_closure_digest": decision["dependency_closure_digest"],
            "reusable": decision["reusable"],
            "application_project_id": decision["application_project_id"],
        },
    }


def _external_code(
    ref: EvidenceRef,
    check: ExternalCheck,
    request: dict[str, Any],
    decision: dict[str, Any],
    context: Context,
) -> str | None:
    if (
        check.request_id != context.request_id
        or decision["request_digest"] != hashlib.sha256(check.request_bytes).hexdigest()
        or decision["principal_id"] != context.principal
    ):
        return "external_check_mismatch"
    for field_name, value in (
        ("scope_binding_id", context.scope_binding),
        ("purpose", context.purpose),
        ("output_audience_id", context.audience),
    ):
        if request[field_name] != value or decision[field_name] != value:
            return "external_check_mismatch"
    for field_name, value in (
        ("issuer_id", ref.issuer_id),
        ("domain", ref.domain),
        ("tenant_id", context.scope.tenant_id),
        ("application_project_id", context.scope.application_project_id),
    ):
        if decision[field_name] != value:
            return "external_check_mismatch"
    if _public_ref(ref) not in request["references"]:
        return "external_check_mismatch"
    # A batch decision describes one owner and one exact current owner fence.
    # Do not compare that foreign fence with the receiving domain's counters.
    for item in request["references"]:
        if any(
            item[name] != decision[name]
            for name in ("issuer_id", "domain", "tenant_id", "application_project_id")
        ):
            return "external_check_mismatch"
        if item["recovery_generation"] != decision["recovery_generation"]:
            return "recovery_changed"
        if item["authorization_epoch"] != decision["authorization_epoch"]:
            return "external_check_mismatch"
    if decision["outcome"] == "denied":
        return "external_check_denied"
    if decision["outcome"] == "unavailable":
        return "external_check_unavailable"
    return None


def _validate_lineage_closure(
    roots: tuple[EvidenceRef, ...],
    nodes: tuple[LineageNode, ...],
    external_checks: tuple[ExternalCheck, ...],
    context: Context,
    *,
    schema_bytes: bytes,
) -> ClosureResult:
    """Validate an entire reachable producing-input closure, without effects.

    All supplied shapes are checked before any ordinary denial. Unreachable
    valid owner states cannot authorize or deny a selected closure. Identical
    snapshots deduplicate; contradictory immutable snapshots never merge.
    """
    _validate_context(context)
    _validate_refs(roots)
    if type(nodes) is not tuple or type(external_checks) is not tuple:
        _invalid()
    for node in nodes:
        _validate_node(node)
    for check in external_checks:
        _validate_check(check)
    schema = _schema(schema_bytes)
    checks = []
    for check in external_checks:
        request = _wire(check.request_bytes, "EvidenceAuthorizationRequest", schema)
        decision = _wire(check.decision_bytes, "EvidenceAuthorizationDecision", schema)
        # Constructor validation also rejects lone Unicode surrogates and bools.
        for item in request["references"]:
            _validate_ref(EvidenceRef(**item))
        for name in (
            "decision_id",
            "issuer_id",
            "tenant_id",
            "principal_id",
            "scope_binding_id",
            "purpose",
            "output_audience_id",
            "recovery_generation",
            "application_project_id",
        ):
            _identifier(decision[name])
        _integer(decision["authorization_epoch"], 0)
        _digest(decision["request_digest"])
        _digest(decision["dependency_closure_digest"])
        # JSON Schema const false must not accept Python's equality 0 == False.
        if type(decision["reusable"]) is not bool or decision["reusable"]:
            _invalid()
        checks.append((check, request, decision))

    if (
        len(roots) > _MAX_NODES
        or len(nodes) > _MAX_NODES
        or len(checks) > _MAX_NODES
        or any(len(node.parents) > _MAX_PARENTS for node in nodes)
        or sum(len(node.parents) for node in nodes) > _MAX_EDGES
    ):
        return _denied("budget_exceeded")

    references: dict[tuple[str, ...], EvidenceRef] = {}
    conflict = False

    def register(ref: EvidenceRef) -> None:
        nonlocal conflict
        key = _key(ref)
        if key in references and references[key] != ref:
            conflict = True
        references[key] = ref

    for ref in roots:
        register(ref)
    by_key: dict[tuple[str, ...], LineageNode] = {}
    for node in nodes:
        register(node.ref)
        for ref in node.parents:
            register(ref)
        key = _key(node.ref)
        normalized = LineageNode(
            node.ref,
            tuple(sorted(set(node.parents), key=_sort_key)),
            node.manifest_digest,
            node.manifest_state,
            node.current_state,
        )
        if key in by_key and by_key[key] != normalized:
            conflict = True
        by_key[key] = normalized
    # Keep differing decisions visible: a second candidate is not a retry or
    # authority upgrade. The owner must supply one exact current observation.
    check_index: dict[tuple[str, ...], set[int]] = {}
    unique_checks: dict[ExternalCheck, int] = {}
    for index, (check, request, _decision) in enumerate(checks):
        index = unique_checks.setdefault(check, index)
        for item in request["references"]:
            ref = EvidenceRef(**item)
            register(ref)
            key = _key(ref)
            check_index.setdefault(key, set()).add(index)
    if conflict:
        return _denied("reference_conflict")

    colors: dict[tuple[str, ...], int] = {}
    visited: dict[tuple[str, ...], EvidenceRef] = {}
    local_nodes: list[LineageNode] = []
    used_checks: set[int] = set()
    edge_count = 0
    pending = [(ref, False) for ref in reversed(sorted(set(roots), key=_sort_key))]
    while pending:
        ref, exiting = pending.pop()
        key = _key(ref)
        if exiting:
            colors[key] = 2
            continue
        if colors.get(key) == 1:
            return _denied("cycle")
        if colors.get(key) == 2:
            continue
        if (
            ref.tenant_id != context.scope.tenant_id
            or ref.application_project_id != context.scope.application_project_id
        ):
            return _denied("scope_mismatch")
        visited[key] = ref
        if len(visited) > _MAX_NODES:
            return _denied("budget_exceeded")
        if ref.domain != context.domain:
            candidates = check_index.get(key, set())
            if not candidates:
                return _denied("external_check_missing")
            if len(candidates) != 1:
                return _denied("external_check_mismatch")
            index = next(iter(candidates))
            code = _external_code(ref, *checks[index], context)
            if code is not None:
                return _denied(code)
            used_checks.add(index)
            colors[key] = 2
            continue
        if ref.recovery_generation != context.recovery_generation:
            return _denied("recovery_changed")
        if ref.authorization_epoch != context.authorization_epoch:
            return _denied("dependency_unavailable")
        node = by_key.get(key)
        if node is None:
            return _denied("missing_node")
        if node.current_state != "eligible":
            return _denied("dependency_" + node.current_state)
        if node.manifest_state == "unavailable":
            return _denied("manifest_unavailable")
        colors[key] = 1
        local_nodes.append(node)
        edge_count += len(node.parents)
        if edge_count > _MAX_EDGES:
            return _denied("budget_exceeded")
        pending.append((ref, True))
        pending.extend((parent, False) for parent in reversed(node.parents))

    refs = tuple(sorted(visited.values(), key=_sort_key))
    envelope = {
        "version": 1,
        "kind": "evidence-closure-v1",
        "value": {
            "context": _private_context(context),
            "roots": [_private_ref(ref) for ref in sorted(set(roots), key=_sort_key)],
            "refs": [_private_ref(ref) for ref in refs],
            "nodes": [
                {
                    "ref": _private_ref(node.ref),
                    "parents": [_private_ref(ref) for ref in node.parents],
                    "manifest_digest": node.manifest_digest,
                    "manifest_state": node.manifest_state,
                    "current_state": node.current_state,
                }
                for node in sorted(local_nodes, key=lambda node: _sort_key(node.ref))
            ],
            "external_checks": [
                _private_check(*checks[index])
                for index in sorted(
                    used_checks,
                    key=lambda index: (
                        checks[index][0].request_bytes,
                        checks[index][0].decision_bytes,
                    ),
                )
            ],
        },
    }
    try:
        digest = hashlib.sha256(canonical_json(envelope)).hexdigest()
    except (ValueError, TypeError, UnicodeError):
        raise ValueError(_ERROR) from None
    return ClosureResult("complete", digest, refs, len(refs), edge_count)
