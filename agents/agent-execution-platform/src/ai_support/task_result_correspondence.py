"""Pure ordinary-result correspondence over original, caller-trusted records."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from threading import Event
from typing import Literal

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from referencing import Registry

from ai_support.contracts import canonical_json, strict_json

_MIB = 1024 * 1024
_SCHEMA_SIZE = 1_493_392
_SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
_SHA = re.compile(r"[a-f0-9]{64}")
_SAFE_INT = 9007199254740991


@dataclass(frozen=True, slots=True, repr=False)
class ResultEvidenceObservation:
    evidence_id: str
    reference_json: bytes


@dataclass(frozen=True, slots=True, repr=False)
class BaseResultExpectation:
    launch_sha256: str
    context_manifest_sha256: str
    result_sha256: str
    input_digest: str
    required_constraints: tuple[str, ...]
    required_negative_findings: tuple[str, ...]
    required_uncertainties: tuple[str, ...]
    evidence: tuple[ResultEvidenceObservation, ...]
    artifacts: tuple[bytes, ...]


@dataclass(frozen=True, slots=True, repr=False)
class BaseResultCorrespondence:
    launch_sha256: str
    context_manifest_sha256: str
    result_sha256: str
    task_id: str
    result_id: str
    reported_status: Literal["completed", "needs_input", "blocked", "interrupted", "unresolved"]
    task_context_manifest_id: str
    result_json: bytes
    referenced_evidence_ids: tuple[str, ...]
    artifact_ids: tuple[str, ...]
    input_fingerprint: str
    independently_verified: Literal[False] = field(default=False, init=False)
    qualified_for_runtime: Literal[False] = field(default=False, init=False)


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise ValueError("task_result_" + code)


def _cancel(event: Event) -> None:
    _require(type(event) is Event, "input")
    state = Event.is_set(event)
    _require(type(state) is bool, "input")
    if state:
        raise RuntimeError("task_result_cancelled")


def _add_size(total: int, amount: int) -> int:
    total += amount
    _require(total <= 16 * _MIB, "bounds")
    return total


def _wire_size(value: bytes, limit: int) -> int:
    _require(type(value) is bytes, "input")
    _require(len(value) <= limit, "bounds")
    return len(value)


def _text_size(value: str) -> int:
    _require(type(value) is str, "input")
    try:
        return len(value.encode("utf-8", errors="strict"))
    except UnicodeError:
        raise ValueError("task_result_input") from None


def _tuple(value: tuple, limit: int) -> None:
    _require(type(value) is tuple, "input")
    _require(len(value) <= limit, "bounds")


def _inputs(launch, manifest, result, expected, schema_bytes, event):
    _cancel(event)
    _require(type(expected) is BaseResultExpectation and type(schema_bytes) is bytes, "input")
    total = 0
    for raw, limit in ((launch, _MIB), (manifest, 4 * _MIB), (result, 4 * _MIB)):
        _cancel(event)
        total = _add_size(total, _wire_size(raw, limit))
    for value in (
        expected.launch_sha256,
        expected.context_manifest_sha256,
        expected.result_sha256,
        expected.input_digest,
    ):
        _cancel(event)
        _require(type(value) is str and _SHA.fullmatch(value) is not None, "input")
        total = _add_size(total, _text_size(value))
    for values in (
        expected.required_constraints,
        expected.required_negative_findings,
        expected.required_uncertainties,
    ):
        _cancel(event)
        _tuple(values, 50)
        for value in values:
            _cancel(event)
            _require(type(value) is str and bool(value), "input")
            _require(len(value) <= 2000, "bounds")
            total = _add_size(total, _text_size(value))
    _tuple(expected.evidence, 100)
    _tuple(expected.artifacts, 50)
    for observation in expected.evidence:
        _cancel(event)
        _require(type(observation) is ResultEvidenceObservation, "input")
        _require(
            type(observation.evidence_id) is str and 1 <= len(observation.evidence_id) <= 512,
            "input",
        )
        total = _add_size(total, _text_size(observation.evidence_id))
        total = _add_size(total, _wire_size(observation.reference_json, 16 * 1024))
    for raw in expected.artifacts:
        _cancel(event)
        total = _add_size(total, _wire_size(raw, 16 * 1024))
    return total


def _pattern(validator, pattern, value, schema):
    if pattern == "^[a-f0-9]{64}$" and type(value) is str:
        if _SHA.fullmatch(value) is None:
            yield ValidationError("Invalid digest")
    else:
        yield from Draft202012Validator.VALIDATORS["pattern"](validator, pattern, value, schema)


def _const(validator, constant, value, schema):
    # Numeric schema versions are declared as consts without a separate type.
    if type(constant) is int and (type(value) is not int or not 0 <= value <= _SAFE_INT):
        yield ValidationError("Invalid integer")
    else:
        yield from Draft202012Validator.VALIDATORS["const"](validator, constant, value, schema)


_Validator = validators.extend(
    Draft202012Validator,
    validators={"pattern": _pattern, "const": _const},
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int and 0 <= value <= _SAFE_INT
    ),
)


def _original(raw: bytes, definition: str, limit: int, schema: dict, event: Event) -> dict:
    _cancel(event)
    try:
        value = strict_json(raw, max_bytes=limit, max_nodes=100000)
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("task_result_json") from None
    _cancel(event)
    _require(canonical_json(value) == raw, "canonical")
    try:
        _Validator(
            {**schema, "$ref": "#/$defs/" + definition},
            format_checker=FormatChecker(),
            registry=Registry(),
        ).validate(value)
    except ValidationError:
        raise ValueError("task_result_schema") from None
    _cancel(event)
    return value


def _summary(raw: bytes) -> dict:
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def _fingerprint(launch, manifest, result, expected, schema_bytes, event) -> str:
    evidence, artifacts = [], []
    for observation in expected.evidence:
        _cancel(event)
        evidence.append(
            {
                "evidence_id": observation.evidence_id,
                "reference_json": _summary(observation.reference_json),
            }
        )
    for raw in expected.artifacts:
        _cancel(event)
        artifacts.append(_summary(raw))
    _cancel(event)
    envelope = {
        "kind": "aep-base-task-result-correspondence-v1",
        "version": 1,
        "inputs": {
            "schema_sha256": hashlib.sha256(schema_bytes).hexdigest(),
            "launch_json": _summary(launch),
            "context_manifest_json": _summary(manifest),
            "result_json": _summary(result),
            "expected": {
                "launch_sha256": expected.launch_sha256,
                "context_manifest_sha256": expected.context_manifest_sha256,
                "result_sha256": expected.result_sha256,
                "input_digest": expected.input_digest,
                "required_constraints": list(expected.required_constraints),
                "required_negative_findings": list(expected.required_negative_findings),
                "required_uncertainties": list(expected.required_uncertainties),
                "evidence": evidence,
                "artifacts": artifacts,
            },
        },
    }
    return hashlib.sha256(canonical_json(envelope)).hexdigest()


def _inspect_base_task_result(
    *,
    launch_json: bytes,
    context_manifest_json: bytes,
    result_json: bytes,
    expected: BaseResultExpectation,
    schema_bytes: bytes,
    cancel_event: Event,
) -> BaseResultCorrespondence:
    _inputs(launch_json, context_manifest_json, result_json, expected, schema_bytes, cancel_event)
    _cancel(cancel_event)
    _require(
        len(schema_bytes) == _SCHEMA_SIZE
        and hashlib.sha256(schema_bytes).hexdigest() == _SCHEMA_SHA,
        "schema_bytes",
    )
    schema = strict_json(schema_bytes, max_bytes=_SCHEMA_SIZE)
    launch = _original(launch_json, "TaskLaunch", _MIB, schema, cancel_event)
    manifest = _original(
        context_manifest_json, "TaskContextManifest", 4 * _MIB, schema, cancel_event
    )
    result = _original(result_json, "TaskResult", 4 * _MIB, schema, cancel_event)
    evidence, artifacts = [], []
    for observation in expected.evidence:
        _cancel(cancel_event)
        evidence.append(
            _original(
                observation.reference_json,
                "ExternalEvidenceReference",
                16 * 1024,
                schema,
                cancel_event,
            )
        )
    for raw in expected.artifacts:
        _cancel(cancel_event)
        artifacts.append(_original(raw, "Artifact", 16 * 1024, schema, cancel_event))
    _cancel(cancel_event)
    for raw, pin in (
        (launch_json, expected.launch_sha256),
        (context_manifest_json, expected.context_manifest_sha256),
        (result_json, expected.result_sha256),
    ):
        _cancel(cancel_event)
        _require(hashlib.sha256(raw).hexdigest() == pin, "pin")
    _require(
        launch["result_schema"] == "TaskResult"
        and launch["specialist_input"] is None
        and "diagnostic" not in result
        and result["specialist_assessment"] is None
        and "review_binding" not in result
        and not result.get("repository_results"),
        "profile",
    )
    binding = launch["binding"]
    _require(
        binding == manifest["binding"] == result["binding"]
        and launch["model_binding"] == result["model_binding"]
        and launch["input_manifest_id"] == manifest["input_manifest_id"]
        and result["continuity"]["task_context_manifest_id"] == manifest["manifest_id"]
        and result["input_digest"] == expected.input_digest,
        "binding",
    )
    for values, name in (
        (expected.required_constraints, "constraints_preserved"),
        (expected.required_negative_findings, "negative_findings"),
        (expected.required_uncertainties, "uncertainties"),
    ):
        _cancel(cancel_event)
        for value in values:
            _cancel(cancel_event)
            _require(value in result["continuity"][name], "continuity")
    referenced = {}
    for collection in (
        result["evidence_ids"],
        *(check["evidence_ids"] for check in result["checks"]),
    ):
        _cancel(cancel_event)
        for identity in collection:
            _cancel(cancel_event)
            referenced[identity] = None
            _require(len(referenced) <= 100, "bounds")
    observed = set()
    scope = binding["tenant_id"], binding["application_project_id"]
    for observation, original in zip(expected.evidence, evidence, strict=True):
        _cancel(cancel_event)
        _require(observation.evidence_id not in observed, "evidence")
        observed.add(observation.evidence_id)
        _require((original["tenant_id"], original["application_project_id"]) == scope, "evidence")
    _require(observed == set(referenced), "evidence")
    by_id = {}
    for original in artifacts:
        _cancel(cancel_event)
        identity = original["artifact_id"]
        _require(identity not in by_id, "artifact")
        _require((original["tenant_id"], original["application_project_id"]) == scope, "artifact")
        by_id[identity] = original
    artifact_ids = []
    seen = set()
    for artifact in result["artifact_refs"]:
        _cancel(cancel_event)
        identity = artifact["artifact_id"]
        _require(identity not in seen and by_id.get(identity) == artifact, "artifact")
        artifact_ids.append(identity)
        seen.add(identity)
    _require(seen == set(by_id), "artifact")
    fingerprint = _fingerprint(
        launch_json, context_manifest_json, result_json, expected, schema_bytes, cancel_event
    )
    output = BaseResultCorrespondence(
        expected.launch_sha256,
        expected.context_manifest_sha256,
        expected.result_sha256,
        binding["task_id"],
        result["result_id"],
        result["status"],
        manifest["manifest_id"],
        result_json,
        tuple(referenced),
        tuple(artifact_ids),
        fingerprint,
    )
    _cancel(cancel_event)
    return output
