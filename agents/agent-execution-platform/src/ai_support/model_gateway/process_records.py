"""Inert process-profile records and comparison of declared closure bytes.

No API in this module observes a process or authenticates an artifact. Matching
declarations never grant runtime authority or compatibility qualification.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from functools import wraps

from .process_code import (
    CODE_LIMIT,
    _blob,
    _Budget,
    _closed,
    _code_record,
    _digest,
    _encode,
    _parse,
    _require,
    _text,
    _unblob,
    _value_record,
)

PROFILE_LIMIT = 64 * 1024
CLOSURE_LIMIT = 16 * 1024**2


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ProcessProfile:
    gateway_manifest_sha256: str
    application_wheel_sha256: str
    runtime_lock_sha256: str
    collector_member_sha256: str
    expected_closure_sha256: str
    trusted_base_sha256: str
    native_symbols: tuple[str, ...]
    runner_artifact_id: str
    runner_manifest_sha256: str
    compatibility_profile_sha256: str
    python_version: str
    format: str = "aep.gateway-cpython-process.v1"
    platform: str = "linux/amd64"
    implementation: str = "cpython"
    cache_tag: str = "cpython-312"
    soabi: str = "cpython-312-x86_64-linux-gnu"
    startup_mode: str = "isolated_no_site"
    integrity_scope: str = "trusted_cpython_declared_closure"
    image_identity_mode: str = "direct_oci_manifest"
    gateway_artifact_id: str = "image:aep-backend"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ExpectedCodeRecord:
    code_id: str
    module_name: str
    member_path: str
    source_sha256: str
    canonical_code: bytes
    canonical_code_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class DeclaredCodeRecord:
    code_id: str
    module_name: str
    member_path: str
    canonical_code: bytes
    canonical_code_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class BindingRecord:
    binding_id: str
    kind: str
    code_id: str | None
    native_symbol: str | None
    value_bytes: bytes | None
    edges: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ExpectedClosure:
    application_wheel_sha256: str
    runtime_lock_sha256: str
    code_records: tuple[ExpectedCodeRecord, ...]
    bindings: tuple[BindingRecord, ...]
    roots: tuple[str, ...]
    format: str = "aep.gateway-expected-closure.v1"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class DeclaredObservation:
    profile_sha256: str
    code_records: tuple[DeclaredCodeRecord, ...]
    bindings: tuple[BindingRecord, ...]
    roots: tuple[str, ...]
    format: str = "aep.gateway-declared-observation.v1"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ClosureComparison:
    profile_sha256: str
    expected_sha256: str
    observed_sha256: str
    content_equal: bool
    mismatched_code_ids: tuple[str, ...]
    mismatched_binding_ids: tuple[str, ...]
    unresolved_slot_ids: tuple[str, ...]
    authority_granted: bool = field(default=False, init=False)
    runtime_qualified: bool = field(default=False, init=False)


_PROFILE_CONSTANTS = {
    "format": "aep.gateway-cpython-process.v1",
    "platform": "linux/amd64",
    "implementation": "cpython",
    "cache_tag": "cpython-312",
    "soabi": "cpython-312-x86_64-linux-gnu",
    "startup_mode": "isolated_no_site",
    "integrity_scope": "trusted_cpython_declared_closure",
    "image_identity_mode": "direct_oci_manifest",
    "gateway_artifact_id": "image:aep-backend",
}
_PROFILE_DIGESTS = (
    "gateway_manifest_sha256",
    "application_wheel_sha256",
    "runtime_lock_sha256",
    "collector_member_sha256",
    "expected_closure_sha256",
    "trusted_base_sha256",
    "runner_manifest_sha256",
    "compatibility_profile_sha256",
)
_PROFILE_FIELDS = (
    *_PROFILE_CONSTANTS,
    *_PROFILE_DIGESTS,
    "python_version",
    "native_symbols",
    "runner_artifact_id",
)
_BINDING_FIELDS = ("binding_id", "kind", "code_id", "native_symbol", "value_bytes", "edges")
_CODE_FIELDS = ("code_id", "module_name", "member_path", "canonical_code", "canonical_code_sha256")
_EXPECTED_FIELDS = (
    "format",
    "application_wheel_sha256",
    "runtime_lock_sha256",
    "code_records",
    "bindings",
    "roots",
)
_OBSERVED_FIELDS = ("format", "profile_sha256", "code_records", "bindings", "roots")
_KINDS = (
    "function",
    "module",
    "class",
    "staticmethod",
    "classmethod",
    "property",
    "value",
    "native",
    "runtime_slot",
)


def _public(function):
    @wraps(function)
    def checked(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            UnicodeError,
            RecursionError,
            OverflowError,
        ):
            raise ValueError("gateway_process_input") from None

    return checked


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _ordered(values):
    _require(all(a < b for a, b in zip(values, values[1:], strict=False)))


def _tuple(value, maximum):
    _require(type(value) is tuple and len(value) <= maximum)


def _strings(value, budget, depth, maximum):
    _tuple(value, maximum)
    budget.array(len(value), depth)
    result = [budget.string(_text(item), depth + 1) for item in value]
    _ordered(result)
    return result


def _profile(value):
    _require(type(value) is ProcessProfile)
    budget = _Budget(PROFILE_LIMIT)
    budget.obj(_PROFILE_FIELDS, 0)
    output = {}
    for name, constant in _PROFILE_CONSTANTS.items():
        item = _text(getattr(value, name))
        _require(item == constant)
        output[name] = budget.string(item, 1)
    for name in _PROFILE_DIGESTS:
        output[name] = budget.string(_digest(getattr(value, name)), 1)
    version = _text(value.python_version)
    _require(re.fullmatch(r"3\.12\.(0|[1-9][0-9]*)", version) is not None)
    output["python_version"] = budget.string(version, 1)
    # The existing gateway runner selection uses an opaque bounded ID, not a path.
    output["runner_artifact_id"] = budget.string(_text(value.runner_artifact_id), 1)
    output["native_symbols"] = _strings(value.native_symbols, budget, 1, 1024)
    return output


def _member(value):
    _text(value, 4096)
    _require(not value.startswith("/") and "\\" not in value)
    _require(all(part not in ("", ".", "..") for part in value.split("/")))
    return value


def _code(value, expected, budget, depth):
    _require(type(value) is (ExpectedCodeRecord if expected else DeclaredCodeRecord))
    fields = (*_CODE_FIELDS, "source_sha256") if expected else _CODE_FIELDS
    budget.obj(fields, depth)
    output = {
        "code_id": budget.string(_text(value.code_id), depth + 1),
        "module_name": budget.string(_text(value.module_name), depth + 1),
        "member_path": budget.string(_member(value.member_path), depth + 1),
    }
    raw = value.canonical_code
    output["canonical_code"] = _blob(raw, budget, depth + 1, CODE_LIMIT)
    _code_record(raw)
    digest = _digest(value.canonical_code_sha256)
    _require(digest == _sha(raw))
    output["canonical_code_sha256"] = budget.string(digest, depth + 1)
    if expected:
        output["source_sha256"] = budget.string(_digest(value.source_sha256), depth + 1)
    return output


def _binding(value, budget, depth):
    _require(type(value) is BindingRecord)
    budget.obj(_BINDING_FIELDS, depth)
    output = {
        "binding_id": budget.string(_text(value.binding_id), depth + 1),
        "kind": budget.string(_text(value.kind), depth + 1),
    }
    _require(output["kind"] in _KINDS)
    for name in ("code_id", "native_symbol"):
        item = getattr(value, name)
        output[name] = (
            budget.scalar(None, depth + 1)
            if item is None
            else budget.string(_text(item), depth + 1)
        )
    raw = value.value_bytes
    output["value_bytes"] = (
        budget.scalar(None, depth + 1) if raw is None else _blob(raw, budget, depth + 1, CODE_LIMIT)
    )
    _tuple(value.edges, 8192)
    budget.array(len(value.edges), depth + 1)
    edges = []
    for edge in value.edges:
        _require(type(edge) is tuple and len(edge) == 2)
        budget.array(2, depth + 2)
        edges.append(
            [
                budget.string(_text(edge[0], 512), depth + 3),
                budget.string(_text(edge[1]), depth + 3),
            ]
        )
    _ordered(edges)
    # A label selects one binding, even when target IDs differ.
    _require(len({edge[0] for edge in edges}) == len(edges))
    output["edges"] = edges
    if raw is not None:
        _value_record(raw, slot=output["kind"] == "runtime_slot")
    return output


def _index(text):
    _require(re.fullmatch(r"0|[1-9][0-9]*", text) is not None)
    value = int(text)
    _require(value < 8192)
    return value


def _graph(value):
    codes = {row["code_id"] for row in value["code_records"]}
    bindings = {row["binding_id"]: row for row in value["bindings"]}
    roots = value["roots"]
    _require(all(root in bindings for root in roots))
    _require(sum(row["kind"] == "module" for row in bindings.values()) <= 128)
    _require(sum(len(row["edges"]) for row in bindings.values()) <= 8192)
    for row in bindings.values():
        kind, edges = row["kind"], row["edges"]
        _require(all(target in bindings for _, target in edges))
        _require((row["code_id"] is not None) == (kind == "function"))
        _require((row["native_symbol"] is not None) == (kind == "native"))
        _require((row["value_bytes"] is not None) == (kind in ("value", "runtime_slot")))
        if kind == "function":
            _require(row["code_id"] in codes)
            indices = {"default": [], "cell": []}
            cell_names = []
            for label, _ in edges:
                parts = label.split(":", 2)
                prefix = parts[0]
                if prefix in ("kwdefault", "global", "builtin"):
                    _require(len(parts) >= 2)
                    _text(label.split(":", 1)[1])
                elif prefix == "default":
                    _require(len(parts) == 2)
                    indices[prefix].append(_index(parts[1]))
                elif prefix == "cell":
                    _require(len(parts) == 3)
                    indices[prefix].append(_index(parts[1]))
                    cell_names.append(_text(parts[2]))
                else:
                    raise ValueError("gateway_process_input")
            for values in indices.values():
                _require(sorted(values) == list(range(len(values))))
            _require(len(set(cell_names)) == len(cell_names))
        elif kind in ("module", "class"):
            bases = []
            for label, target in edges:
                if label.startswith("attr:"):
                    _text(label[5:])
                else:
                    _require(kind == "class" and label.startswith("base:"))
                    bases.append(_index(label[5:]))
                    _require(bindings[target]["kind"] in ("class", "native"))
            _require(sorted(bases) == list(range(len(bases))))
        elif kind in ("staticmethod", "classmethod"):
            _require(len(edges) == 1 and edges[0][0] == "function")
            _require(bindings[edges[0][1]]["kind"] == "function")
        elif kind == "property":
            _require(1 <= len(edges) <= 3)
            _require(
                all(
                    label in ("get", "set", "delete") and bindings[target]["kind"] == "function"
                    for label, target in edges
                )
            )
        else:
            _require(not edges)
    seen = set()
    pending = list(roots)
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(target for _, target in bindings[current]["edges"])
    _require(seen == set(bindings))


def _closure(value, expected):
    _require(type(value) is (ExpectedClosure if expected else DeclaredObservation))
    budget = _Budget(CLOSURE_LIMIT)
    budget.obj(_EXPECTED_FIELDS if expected else _OBSERVED_FIELDS, 0)
    format_name = (
        "aep.gateway-expected-closure.v1" if expected else "aep.gateway-declared-observation.v1"
    )
    _require(_text(value.format) == format_name)
    output = {"format": budget.string(format_name, 1)}
    for name in (
        ("application_wheel_sha256", "runtime_lock_sha256") if expected else ("profile_sha256",)
    ):
        output[name] = budget.string(_digest(getattr(value, name)), 1)
    _tuple(value.code_records, 4096)
    budget.array(len(value.code_records), 1)
    output["code_records"] = [_code(row, expected, budget, 2) for row in value.code_records]
    _ordered([row["code_id"] for row in output["code_records"]])
    _tuple(value.bindings, 8192)
    budget.array(len(value.bindings), 1)
    output["bindings"] = [_binding(row, budget, 2) for row in value.bindings]
    _ordered([row["binding_id"] for row in output["bindings"]])
    output["roots"] = _strings(value.roots, budget, 1, 8192)
    _graph(output)
    return output


def _decode_closure(raw, expected):
    value = _parse(raw, CLOSURE_LIMIT)
    _closed(value, _EXPECTED_FIELDS if expected else _OBSERVED_FIELDS)
    for name, maximum in (("code_records", 4096), ("bindings", 8192), ("roots", 8192)):
        _require(type(value[name]) is list and len(value[name]) <= maximum)
    codes = []
    for row in value["code_records"]:
        _closed(row, (*_CODE_FIELDS, "source_sha256") if expected else _CODE_FIELDS)
        captured = {**row, "canonical_code": _unblob(row["canonical_code"], CODE_LIMIT)}
        codes.append((ExpectedCodeRecord if expected else DeclaredCodeRecord)(**captured))
    bindings = []
    for row in value["bindings"]:
        _closed(row, _BINDING_FIELDS)
        _require(type(row["edges"]) is list and len(row["edges"]) <= 8192)
        _require(all(type(edge) is list and len(edge) == 2 for edge in row["edges"]))
        captured = {
            **row,
            "edges": tuple(tuple(edge) for edge in row["edges"]),
            "value_bytes": None
            if row["value_bytes"] is None
            else _unblob(row["value_bytes"], CODE_LIMIT),
        }
        bindings.append(BindingRecord(**captured))
    captured = {
        **value,
        "code_records": tuple(codes),
        "bindings": tuple(bindings),
        "roots": tuple(value["roots"]),
    }
    result = (ExpectedClosure if expected else DeclaredObservation)(**captured)
    _require(_encode(_closure(result, expected), CLOSURE_LIMIT) == raw)
    return result


@_public
def encode_process_profile(value: ProcessProfile) -> bytes:
    return _encode(_profile(value), PROFILE_LIMIT)


@_public
def decode_process_profile(raw: bytes) -> ProcessProfile:
    value = _parse(raw, PROFILE_LIMIT)
    _closed(value, _PROFILE_FIELDS)
    _require(type(value["native_symbols"]) is list and len(value["native_symbols"]) <= 1024)
    result = ProcessProfile(**{**value, "native_symbols": tuple(value["native_symbols"])})
    _require(encode_process_profile(result) == raw)
    return result


@_public
def encode_expected_closure(value: ExpectedClosure) -> bytes:
    return _encode(_closure(value, True), CLOSURE_LIMIT)


@_public
def decode_expected_closure(raw: bytes) -> ExpectedClosure:
    return _decode_closure(raw, True)


@_public
def encode_declared_observation(value: DeclaredObservation) -> bytes:
    return _encode(_closure(value, False), CLOSURE_LIMIT)


@_public
def decode_declared_observation(raw: bytes) -> DeclaredObservation:
    return _decode_closure(raw, False)


@_public
def compare_declared_closure(
    profile: ProcessProfile, expected: ExpectedClosure, observed: DeclaredObservation
) -> ClosureComparison:
    """Compare captured declarations only; all authority fields remain false."""
    # Work on detached, validated byte captures, not mutable caller aliases.
    profile_raw = encode_process_profile(profile)
    expected_raw = encode_expected_closure(expected)
    observed_raw = encode_declared_observation(observed)
    p = _parse(profile_raw, PROFILE_LIMIT)
    e = _parse(expected_raw, CLOSURE_LIMIT)
    o = _parse(observed_raw, CLOSURE_LIMIT)
    _require(p["expected_closure_sha256"] == _sha(expected_raw))
    _require(o["profile_sha256"] == _sha(profile_raw))
    _require(all(p[key] == e[key] for key in ("application_wheel_sha256", "runtime_lock_sha256")))
    allowed = set(p["native_symbols"])
    for closure in (e, o):
        _require(
            all(
                row["native_symbol"] in allowed
                for row in closure["bindings"]
                if row["kind"] == "native"
            )
        )
    ec = {
        row["code_id"]: {k: v for k, v in row.items() if k != "source_sha256"}
        for row in e["code_records"]
    }
    oc = {row["code_id"]: row for row in o["code_records"]}
    eb = {row["binding_id"]: row for row in e["bindings"]}
    ob = {row["binding_id"]: row for row in o["bindings"]}
    code_diff = tuple(sorted(key for key in ec.keys() | oc.keys() if ec.get(key) != oc.get(key)))
    root_diff = set(e["roots"]) ^ set(o["roots"])
    binding_diff = tuple(
        sorted(root_diff | {key for key in eb.keys() | ob.keys() if eb.get(key) != ob.get(key)})
    )
    slots = tuple(
        sorted(
            {
                row["binding_id"]
                for closure in (e, o)
                for row in closure["bindings"]
                if row["kind"] == "runtime_slot"
            }
        )
    )
    return ClosureComparison(
        profile_sha256=_sha(profile_raw),
        expected_sha256=_sha(expected_raw),
        observed_sha256=_sha(observed_raw),
        content_equal=not (code_diff or binding_diff or slots),
        mismatched_code_ids=code_diff,
        mismatched_binding_ids=binding_diff,
        unresolved_slot_ids=slots,
    )
