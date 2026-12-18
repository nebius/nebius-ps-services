"""Private correspondence checks for diagnostic telemetry, without source I/O."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, fields

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.wire_time import instant_key

_REGISTRY = ContractRegistry()
_INPUT = "diagnostic_observation_input"
_MISMATCH = "diagnostic_observation_mismatch"


@dataclass(frozen=True, slots=True, repr=False)
class ObservationBinding:
    """Requested series and window, pinned independently of returned evidence."""

    query_binding_id: str
    query_digest: str
    signal: str
    target_id: str
    source_revision: str
    tool_version: str
    configuration_digest: str | None
    metric: str
    unit: str
    statistic: str
    population: str
    start: str
    end: str


@dataclass(frozen=True, slots=True, repr=False)
class ObservationInspection:
    quality: str
    effects: str
    has_value: bool
    measured_zero: bool
    sample_count: int | None
    expected_sample_count: int | None
    sampling_ratio: float | None
    truncated: bool | None
    has_gaps: bool | None
    qualified_for_runtime: bool = field(default=False, init=False)


def _inspect_observation(
    raw: bytes, *, expected: ObservationBinding, expected_digest: str
) -> ObservationInspection:
    """Summarize quality without returning payloads, identifiers or limitation text."""
    if (
        type(raw) is not bytes
        or type(expected) is not ObservationBinding
        or type(expected_digest) is not str
    ):
        raise ValueError(_INPUT)
    for item in fields(expected):
        value = getattr(expected, item.name)
        if item.name == "configuration_digest" and value is None:
            continue
        if type(value) is not str or not value:
            raise ValueError(_INPUT)
    try:
        document = strict_json(raw)
        if (
            type(document) is not dict
            or "telemetry_context" not in document
            or canonical_json(document) != raw
        ):
            raise ValueError(_INPUT)
        _REGISTRY.validate("DiagnosticObservation", document)
        if instant_key(document["window"]["start"]) >= instant_key(document["window"]["end"]):
            raise ValueError(_INPUT)
        instant_key(document["collected_at"])
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError(_INPUT) from None

    context = document["telemetry_context"]
    window = document["window"]
    actual = ObservationBinding(
        context["query_binding_id"],
        context["query_digest"],
        context["signal"],
        document["target_id"],
        document["source_revision"],
        document["tool_version"],
        document["configuration_digest"],
        document["metric"],
        document["unit"],
        document["statistic"],
        document["population"],
        window["start"],
        window["end"],
    )
    if actual != expected or hashlib.sha256(raw).hexdigest() != expected_digest:
        raise ValueError(_MISMATCH)

    count = context["sample_count"]
    total = context["expected_sample_count"]
    quality = document["quality"]
    value = document["value"]
    gaps = bool(context["gaps"])
    if any(v is not None and type(v) is not int for v in (count, total)):
        raise ValueError(_INPUT)
    if quality == "denied":
        return ObservationInspection(
            quality, document["effects"], False, False, None, None, None, None, None
        )
    if quality == "complete" and (
        value is None
        or count == 0
        or gaps
        or (total is not None and count is not None and count < total)
    ):
        raise ValueError(_INPUT)

    return ObservationInspection(
        quality,
        document["effects"],
        value is not None,
        type(value) in (int, float) and value == 0,
        count,
        total,
        context["sampling_ratio"],
        context["truncated"],
        gaps,
    )
