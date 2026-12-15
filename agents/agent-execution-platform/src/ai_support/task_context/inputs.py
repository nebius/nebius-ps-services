"""Bounded original-byte parsing and immutable owner observations."""

from __future__ import annotations

import base64
import hashlib
import re
from functools import lru_cache

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from referencing import Registry

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.task_context.records import (
    ParsedWorkingState,
    WorkingClaim,
    WorkingStateError,
    WorkingStateScope,
)

SAFE_INT = 9007199254740991
MIB = 1024 * 1024
SCOPE_FIELDS = (
    "tenant_id",
    "application_project_id",
    "run_id",
    "task_id",
    "principal_id",
    "execution_epoch",
    "recovery_generation",
)
PROTECTED_KINDS = frozenset({"negative_finding", "contradiction", "next_work"})


def require(condition: bool, code: str = "shape_rejected") -> None:
    if not condition:
        raise WorkingStateError(code)


def integer(value, minimum=0, maximum=SAFE_INT):
    require(type(value) is int and minimum <= value <= maximum)
    return value


def text(value, maximum=512, *, private=False):
    require(type(value) is str)
    require(1 <= len(value) <= maximum and "\x00" not in value)
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise WorkingStateError("shape_rejected") from None
    if private:
        require(re.fullmatch(r"[A-Za-z0-9_-]+", value) is not None)
    return value


def digest(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def scope_values(scope):
    require(type(scope) is WorkingStateScope)
    result = tuple(getattr(scope, name) for name in SCOPE_FIELDS)
    for name, value in zip(SCOPE_FIELDS, result, strict=True):
        integer(value, 1) if name == "execution_epoch" else text(value)
    return result


def closed(value, fields):
    require(type(value) is dict and set(value) == set(fields))
    return value


def scope_record(value):
    closed(value, SCOPE_FIELDS)
    result = WorkingStateScope(**value)
    scope_values(result)
    return result


def exact_correspondence(actual, expected):
    """Compare bounded native observations without bool/int or scalar coercion.

    The retained original fixes the traversal shape. Unknown native types and
    subclasses fail before their equality or container protocols can run.
    """
    kind = type(expected)
    if type(actual) is not kind:
        return False
    if kind is dict:
        if len(actual) != len(expected) or any(type(key) is not str for key in actual):
            return False
        return all(
            key in actual and exact_correspondence(actual[key], value)
            for key, value in expected.items()
        )
    if kind is list or kind is tuple:
        return len(actual) == len(expected) and all(
            exact_correspondence(first, second)
            for first, second in zip(actual, expected, strict=True)
        )
    if kind is str or kind is bytes or kind is int or kind is bool or kind is type(None):
        return actual == expected
    return False


def measured(value):
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 32 and count <= 100000, "bounded_profile_exceeded")
        if type(item) is dict:
            for key, child in item.items():
                require("\x00" not in key)
                pending.append((child, depth + 1))
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is str:
            require("\x00" not in item)
    return count


def decode(raw, maximum=MIB, *, canonical=True):
    require(type(raw) is bytes)
    require(len(raw) <= maximum, "bounded_profile_exceeded")
    # A lexical depth guard prevents recursive JSON decoding past the admitted
    # structure, while strict_json remains the sole JSON/duplicate-key owner.
    depth = 0
    quoted = escaped = False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            require(depth <= 33, "bounded_profile_exceeded")
        elif byte in (93, 125):
            depth -= 1
    try:
        value = strict_json(raw, max_bytes=maximum)
    except (ValueError, UnicodeError, RecursionError, OverflowError) as error:
        code = (
            "bounded_profile_exceeded"
            if str(error) == "JSON structure exceeds limit"
            else "shape_rejected"
        )
        raise WorkingStateError(code) from None
    measured(value)
    if canonical:
        require(canonical_json(value) == raw)
    return value


@lru_cache(maxsize=1)
def contracts():
    return ContractRegistry()


def _constant(validator, expected, value, schema):
    if type(expected) is int and type(value) is not int:
        yield ValidationError("Exact integer required")
    else:
        yield from Draft202012Validator.VALIDATORS["const"](validator, expected, value, schema)


def _pattern(validator, pattern, value, schema):
    if pattern == "^[a-f0-9]{64}$" and type(value) is str:
        if re.fullmatch(r"[a-f0-9]{64}", value) is None:
            yield ValidationError("Exact digest required")
    else:
        yield from Draft202012Validator.VALIDATORS["pattern"](validator, pattern, value, schema)


_Strict = validators.extend(
    Draft202012Validator,
    validators={"const": _constant, "pattern": _pattern},
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _, value: type(value) is int and 0 <= value <= SAFE_INT
    ),
)


@lru_cache(maxsize=8)
def _validator(name):
    return _Strict(
        {**contracts().schema, "$ref": "#/$defs/" + name},
        format_checker=FormatChecker(),
        registry=Registry(),
    )


def public(name, value):
    try:
        contracts().validate(name, value)
        _validator(name).validate(value)
    except (ValueError, ValidationError):
        raise WorkingStateError("shape_rejected") from None
    return value


def binary(value, maximum=MIB):
    require(type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]*", value) is not None)
    require(len(value) <= 4 * ((maximum + 2) // 3), "bounded_profile_exceeded")
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except ValueError:
        raise WorkingStateError("shape_rejected") from None
    require(len(raw) <= maximum, "bounded_profile_exceeded")
    require(base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") == value)
    return raw


def parse_proposal(proposal_bytes: bytes) -> ParsedWorkingState:
    value = decode(proposal_bytes, canonical=False)
    public("TaskWorkingStateProposal", value)
    integer(value["schema_version"], 1, 1)
    integer(value["expected_revision"])
    claims = []
    ids = set()
    for claim in value["claims"]:
        identity = text(claim["claim_id"], 128, private=True)
        require(identity not in ids)
        ids.add(identity)
        text(claim["text"], 2000)
        refs = tuple(text(ref, 128, private=True) for ref in claim["evidence_refs"])
        require(len(set(refs)) == len(refs))
        claims.append(
            WorkingClaim(identity, claim["kind"], claim["text"], refs, canonical_json(claim))
        )
    targets = tuple(text(item, 128, private=True) for item in value["supersedes_claim_ids"])
    require(len(set(targets)) == len(targets))
    raw = canonical_json(value)
    require(len(raw) <= MIB, "bounded_profile_exceeded")
    return ParsedWorkingState(
        proposal_bytes, raw, sha(raw), value["expected_revision"], tuple(claims), targets
    )


def framed_digest(prefix: bytes, fields: tuple[str, ...]):
    framed = prefix
    for field in fields:
        raw = field.encode("utf-8")
        framed += len(raw).to_bytes(8, "big") + raw
    return sha(framed)


def receipt(scope, key, proposal, revision):
    values = scope_values(scope)
    text(key, 128, private=True)
    identity = framed_digest(
        b"aep.task-working-state-receipt.v1",
        ("working_state_append", *(str(value) for value in values), key, proposal.canonical_sha256),
    )
    raw = canonical_json(
        {
            "task_id": scope.task_id,
            "receipt_id": identity,
            "revision": integer(revision),
            "outcome": "accepted",
            "brief_id": None,
            "context_manifest_id": None,
            "context_status": "blocked_required_state",
        }
    )
    require(len(raw) <= 16384, "bounded_profile_exceeded")
    return raw


LIMITS = {
    "accepted_admissions_lifetime": 1024,
    "active_claims": 40,
    "citation_bindings": 10000,
    "claim_characters": 2000,
    "claims_per_proposal": 40,
    "closure_dependencies": 10000,
    "closure_edges": 10000,
    "closure_members": 10000,
    "closure_metadata_bytes": 16 * MIB,
    "evidence_refs_per_claim": 20,
    "head_byte_field_bytes": MIB,
    "idempotency_key_max_characters": 128,
    "immutable_metadata_bytes_lifetime": 256 * MIB,
    "inherited_levels": 32,
    "json_depth": 32,
    "json_nodes": 100000,
    "proposal_canonical_bytes": MIB,
    "proposal_original_bytes": MIB,
    "receipt_bytes": 16384,
    "supersessions_per_proposal": 40,
}
RECEIPT_FIELDS = (
    "schema_version",
    "receipt_id",
    "scope",
    "producer_execution_id",
    "binding_bytes",
    "binding_sha256",
    "launch_sha256",
    "input_manifest_id",
    "input_manifest_bytes",
    "input_manifest_sha256",
    "collector_profile_sha256",
    "ordered_roots",
    "dependencies",
    "membership_edges",
    "inherited_receipts",
    "citation_bindings",
    "sealed_revision",
)


def encoded(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def bounds(raw):
    value = closed(decode(raw), LIMITS)
    for name, ceiling in LIMITS.items():
        integer(value[name], 1, ceiling)
    return value


def byte_pair(value, name, maximum=MIB):
    raw = binary(value[name + "_bytes"], maximum)
    require(sha(raw) == digest(value[name + "_sha256"]), "input_closure_unavailable")
    return raw


def _list(value, maximum):
    require(type(value) is list)
    require(len(value) <= maximum, "bounded_profile_exceeded")
    return value


def member_identity(scope, receipt_id, receipt_sha256, node_id):
    return framed_digest(
        b"",
        (
            "aep.task-context-member.v1",
            *(str(v) for v in scope_values(scope)),
            receipt_id,
            receipt_sha256,
            node_id,
        ),
    )


def _dag(nodes, roots, edges, maximum):
    outgoing = {key: [] for key in nodes}
    degrees = dict.fromkeys(nodes, 0)
    seen = set()
    for edge in edges:
        closed(edge, ("from_id", "to_id"))
        first = text(edge["from_id"], 128, private=True)
        second = text(edge["to_id"], 128, private=True)
        require(
            first in nodes and second in nodes and (first, second) not in seen,
            "input_closure_unavailable",
        )
        seen.add((first, second))
        outgoing[first].append(second)
        degrees[second] += 1
    reachable = set(roots)
    frontier = list(roots)
    while frontier:
        for child in outgoing[frontier.pop()]:
            if child not in reachable:
                reachable.add(child)
                frontier.append(child)
    require(reachable == set(nodes), "input_closure_unavailable")
    ready = [node for node, degree in degrees.items() if degree == 0]
    depths = dict.fromkeys(ready, 1)
    visited = 0
    while ready:
        node = ready.pop()
        visited += 1
        require(depths[node] <= maximum, "bounded_profile_exceeded")
        for child in outgoing[node]:
            depths[child] = max(depths.get(child, 1), depths[node] + 1)
            degrees[child] -= 1
            if degrees[child] == 0:
                ready.append(child)
    require(visited == len(nodes), "input_closure_unavailable")


def validate_closure(original: bytes, *, head: dict, limits: dict):
    """Validate complete retained originals; return detached index observations.

    Memoization is by original digest, never an unqualified parent-local ID.
    Stored occurrences are counted separately from unique decoded work.
    """
    memo = {}
    identities = {}
    visiting = set()
    members = {}
    totals = {
        "json_nodes": 0,
        "closure_dependencies": 0,
        "closure_edges": 0,
        "citation_bindings": 0,
        "closure_members": 0,
    }

    def visit(raw, level):
        require(level <= limits["inherited_levels"], "bounded_profile_exceeded")
        require(
            type(raw) is bytes and len(raw) <= limits["closure_metadata_bytes"],
            "bounded_profile_exceeded",
        )
        pin = sha(raw)
        require(pin not in visiting, "input_closure_unavailable")
        if pin in memo:
            require(
                level + memo[pin][2] - 1 <= limits["inherited_levels"], "bounded_profile_exceeded"
            )
            return memo[pin]
        visiting.add(pin)
        row = closed(decode(raw, 16 * MIB), RECEIPT_FIELDS)
        count = measured(row)
        totals["json_nodes"] += count
        require(totals["json_nodes"] <= limits["json_nodes"], "bounded_profile_exceeded")
        # The lower selected depth also applies to every decoded original.
        pending = [(row, 0)]
        while pending:
            item, depth = pending.pop()
            require(depth <= limits["json_depth"], "bounded_profile_exceeded")
            if type(item) is dict:
                pending.extend((v, depth + 1) for v in item.values())
            elif type(item) is list:
                pending.extend((v, depth + 1) for v in item)
        integer(row["schema_version"], 1, 1)
        source = scope_record(row["scope"])
        identity = text(row["receipt_id"], 128, private=True)
        own_key = (*scope_values(source), identity)
        require(
            own_key not in identities or identities[own_key] == pin, "input_closure_unavailable"
        )
        identities[own_key] = pin
        binding = public("Binding", decode(byte_pair(row, "binding")))
        require(
            all(binding[name] == row["scope"][name] for name in SCOPE_FIELDS),
            "input_binding_mismatch",
        )
        text(row["producer_execution_id"], 128, private=True)
        text(row["input_manifest_id"])
        integer(row["sealed_revision"])
        digest(row["launch_sha256"])
        digest(row["collector_profile_sha256"])
        manifest = closed(
            decode(byte_pair(row, "input_manifest")),
            (
                "schema_version",
                "input_manifest_id",
                "producer_execution_id",
                "binding_sha256",
                "ordered_inputs",
            ),
        )
        integer(manifest["schema_version"], 1, 1)
        require(
            all(
                manifest[name] == row[name]
                for name in ("input_manifest_id", "producer_execution_id", "binding_sha256")
            ),
            "input_binding_mismatch",
        )
        roots = _list(row["ordered_roots"], limits["closure_members"])
        require(
            exact_correspondence(manifest["ordered_inputs"], roots), "input_closure_unavailable"
        )
        nodes = {}
        root_ids = []

        def add(node_id, kind, value):
            require(node_id not in nodes, "input_closure_unavailable")
            nodes[node_id] = (kind, value)

        for position, root in enumerate(roots):
            closed(root, ("input_id", "original_bytes_sha256", "wire_position", "trust_channel"))
            key = text(root["input_id"], 128, private=True)
            digest(root["original_bytes_sha256"])
            integer(root["wire_position"])
            require(root["wire_position"] == position, "input_closure_unavailable")
            require(
                type(root["trust_channel"]) is str
                and root["trust_channel"]
                in ("instruction", "user", "tool", "evidence", "working_state")
            )
            add(key, "root", root)
            root_ids.append(key)
        dependencies = _list(row["dependencies"], limits["closure_dependencies"])
        for dependency in dependencies:
            public("TaskContextDependency", dependency)
            key = text(dependency["dependency_id"], 128, private=True)
            add(key, "dependency", dependency)
        edges = _list(row["membership_edges"], limits["closure_edges"])
        inherited = _list(row["inherited_receipts"], limits["closure_members"])
        all_dependencies = {
            sha(canonical_json({k: v for k, v in item.items() if k != "dependency_id"})): item
            for item in dependencies
        }
        height = 1
        inherited_dependencies = {}
        for parent in inherited:
            closed(parent, ("receipt_id", "original_bytes_sha256", "original_receipt_bytes"))
            parent_id = text(parent["receipt_id"], 128, private=True)
            parent_raw = binary(parent["original_receipt_bytes"], 16 * MIB)
            require(
                sha(parent_raw) == digest(parent["original_bytes_sha256"]),
                "input_closure_unavailable",
            )
            parent_row, parent_deps, parent_height = visit(parent_raw, level + 1)
            require(parent_row["receipt_id"] == parent_id, "input_closure_unavailable")
            height = max(height, parent_height + 1)
            inherited_dependencies.update(parent_deps)
            all_dependencies.update(parent_deps)
            add(parent_id, "inherited_receipt", parent)
        require(
            totals["closure_members"] + len(nodes) <= limits["closure_members"],
            "bounded_profile_exceeded",
        )
        _dag(nodes, root_ids, edges, limits["inherited_levels"])
        citations = _list(row["citation_bindings"], limits["citation_bindings"])
        aliases = set()
        by_id = {item["dependency_id"]: item for item in dependencies}
        for alias in citations:
            closed(alias, ("evidence_ref", "dependency_id"))
            name = text(alias["evidence_ref"], 128, private=True)
            key = text(alias["dependency_id"], 128, private=True)
            require(name not in aliases and key in by_id, "input_closure_unavailable")
            aliases.add(name)
            chosen = by_id[key]
            for parent in inherited_dependencies.values():
                if chosen["reference"] == parent["reference"]:
                    require(
                        chosen["producer_manifest_id"] == parent["producer_manifest_id"],
                        "input_closure_unavailable",
                    )
        for node_id, (kind, value) in nodes.items():
            member_id = member_identity(source, identity, pin, node_id)
            member_bytes = canonical_json(value)
            metadata = {
                "member_id": member_id,
                "source_scope": row["scope"],
                "source_receipt_id": identity,
                "source_receipt_sha256": pin,
                "local_node_id": node_id,
                "member_kind": kind,
                "member_sha256": sha(member_bytes),
            }
            members[member_id] = (metadata, member_bytes)
        for name, amount in (
            ("closure_members", len(nodes)),
            ("closure_dependencies", len(dependencies)),
            ("closure_edges", len(edges)),
            ("citation_bindings", len(citations)),
        ):
            totals[name] += amount
            require(totals[name] <= limits[name], "bounded_profile_exceeded")
        visiting.remove(pin)
        result = row, all_dependencies, height
        memo[pin] = result
        return result

    row, _, _ = visit(original, 1)
    require(row["scope"] == head["scope"], "input_binding_mismatch")
    require(
        all(row[name] == head[name] for name in ("producer_execution_id", "input_manifest_id")),
        "input_binding_mismatch",
    )
    require(
        row["binding_sha256"] == head["current_binding_sha256"]
        and binary(row["binding_bytes"]) == binary(head["current_binding_bytes"])
        and row["launch_sha256"] == head["original_launch_sha256"]
        and row["sealed_revision"] == head["input_sealed_revision"],
        "input_binding_mismatch",
    )
    # Every actual stored copy is counted, even when a shared parent was decoded once.
    normalized = {name: head["scope"][name] for name in SCOPE_FIELDS[:5]}
    payload = {
        key: value
        for key, value in row.items()
        if key not in ("binding_bytes", "input_manifest_bytes")
    }
    payload["original_receipt_sha256"] = sha(original)
    projection = normalized | {"receipt_id": row["receipt_id"], "payload": payload}
    metadata_size = (
        len(original)
        + len(binary(row["binding_bytes"]))
        + len(binary(row["input_manifest_bytes"]))
        + 2 * len(canonical_json(projection))
    )
    metadata_size += sum(
        len(raw) + 2 * len(canonical_json(normalized | {"receipt_id": row["receipt_id"]} | meta))
        for meta, raw in members.values()
    )
    require(metadata_size <= limits["closure_metadata_bytes"], "bounded_profile_exceeded")
    return row, tuple(members[key] for key in sorted(members))
