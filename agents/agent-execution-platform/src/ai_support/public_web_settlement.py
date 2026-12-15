"""Assess a protected Research receipt, charge and normalized report independently.

Only for already submitted effects. The owner supplies immutable original
records, authenticated usage, current fences and the protected artifact pin.
No missing evidence can produce retry permission or remote cancellation.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from ai_support.contracts import strict_json
from ai_support.domain_budgets.inputs import MAXIMUM, validated
from ai_support.public_web_admission import _REGISTRY, _json, _timestamp
from ai_support.public_web_research import _hash, _text
from ai_support.public_web_results import WebSource, _ranked_sources


@dataclass(frozen=True, slots=True, repr=False)
class Reconciliation:
    """Original operation authority is independent of current task publication."""

    scope_sha256: str
    reservation_id: str
    reservation_sha256: str
    submission_count: int
    original_sha256: str
    receipt_sha256: str
    prior_remote_id: str | None
    settlement_authorized: bool
    publish_current: bool
    checked_at: str
    qualified_ceiling_microunits: int
    charged_microunits: int | None
    report_sha256: str | None
    truncated: bool
    max_output_bytes: int


@dataclass(frozen=True, slots=True)
class ResearchReport:
    text: str = field(repr=False)
    sources: tuple[WebSource, ...]
    provenance: Literal["model_proposed"] = field(default="model_proposed", init=False)


@dataclass(frozen=True, slots=True)
class ResearchDecision:
    remote_receipt_id: str | None = field(repr=False)
    hold_reservation: bool
    report: ResearchReport | None

    @property
    def reconciliation_required(self) -> bool:
        return self.hold_reservation

    @property
    def publishable(self) -> bool:
        return self.report is not None


def _report(output: bytes, limit: int) -> tuple[ResearchReport | None, bool]:
    """Return untrusted leads and whether the response contradicts completion."""
    try:
        data = strict_json(output, max_bytes=limit)
        if type(data) is dict and data.get("status", "completed") != "completed":
            # Status is evidence about the operation, even when the task is fenced.
            return None, True
        if (
            type(data) is not dict
            or data.keys() not in ({"report", "sources"}, {"report", "sources", "status"})
            or not data["sources"]
        ):
            return None, False
        _text(data["report"], limit)
        sources = _ranked_sources("research", {"results": data["sources"]}, limit)
        return ResearchReport(data["report"], sources), False
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        return None, False


def _matches(
    hold: dict[str, Any], original: dict[str, Any], receipt: dict[str, Any], current: Reconciliation
) -> None:
    for record in (original, receipt):
        _json(record)
        _REGISTRY.validate("EffectReceipt", record)
        for key in ("effect_id", "action_id", "reservation_id"):
            _text(record[key])
        for key in ("remote_receipt_id", "result_artifact_id"):
            if record[key] is not None:
                _text(record[key])
    for pin in (
        current.scope_sha256,
        current.reservation_sha256,
        current.reservation_id,
        current.original_sha256,
        current.receipt_sha256,
    ):
        _text(pin)
    if current.prior_remote_id is not None:
        _text(current.prior_remote_id)
    if (
        type(current.submission_count) is not int
        or current.submission_count != 1
        or re.fullmatch("[a-f0-9]{64}", current.scope_sha256) is None
        or current.scope_sha256 != hold["request_id"]
        or current.reservation_sha256 != _hash(hold)
        or current.original_sha256 != _hash(original)
        or current.receipt_sha256 != _hash(receipt)
        or original["state"] != "submitted"
        or original["verified_at"] is not None
        or original["result_artifact_id"] is not None
        or original["reservation_id"] != current.reservation_id
        or original["request_digest"] != hold["request_digest"]
        or any(
            original[k] != receipt[k]
            for k in ("action_id", "effect_id", "submitted_at", "request_digest", "reservation_id")
        )
        or any(
            previous is not None and previous != receipt["remote_receipt_id"]
            for previous in (current.prior_remote_id, original["remote_receipt_id"])
        )
        or receipt["state"]
        not in ("submitted", "unknown", "reconciliation_required", "succeeded", "failed")
    ):
        raise ValueError
    submitted = _timestamp(original["submitted_at"])
    now = _timestamp(current.checked_at)
    if (
        submitted >= _timestamp(hold["deadline"])
        or submitted > now
        or (
            receipt["verified_at"] is not None
            and not submitted <= _timestamp(receipt["verified_at"]) <= now
        )
    ):
        raise ValueError


def assess_research(
    *,
    hold: dict[str, Any],
    original: dict[str, Any],
    receipt: dict[str, Any],
    current: Reconciliation,
    output: bytes | None,
) -> ResearchDecision:
    """Classify matched evidence. An exception leaves the outstanding hold unresolved."""
    try:
        if type(current) is not Reconciliation or current.settlement_authorized is not True:
            raise ValueError
        hold = validated(hold)
        _matches(hold, original, receipt, current)
        reserved = hold["amounts"]["cost_microunits"]
        charge = current.charged_microunits
        if (
            type(current.publish_current) is not bool
            or type(current.truncated) is not bool
            or type(current.max_output_bytes) is not int
            or not 0 < current.max_output_bytes <= MAXIMUM
            or type(current.qualified_ceiling_microunits) is not int
            or not 0 < current.qualified_ceiling_microunits <= reserved
            or hold["amounts"]
            != {"tokens": 0, "tool_calls": 1, "model_calls": 0, "cost_microunits": reserved}
            or (charge is not None and (type(charge) is not int or not 0 <= charge <= reserved))
        ):
            raise ValueError
        report = None
        incomplete = receipt["state"] == "succeeded" and output is None
        if output is not None:
            if (
                type(output) is not bytes
                or type(current.report_sha256) is not str
                or receipt["state"] != "succeeded"
                or receipt["result_artifact_id"] is None
                or hashlib.sha256(output).hexdigest() != current.report_sha256
            ):
                raise ValueError
            candidate, incomplete = _report(output, current.max_output_bytes)
            if (
                current.publish_current
                and not current.truncated
                and _timestamp(current.checked_at) < _timestamp(hold["deadline"])
            ):
                report = candidate
        elif current.report_sha256 is not None:
            raise ValueError
        unresolved = incomplete or receipt["state"] not in ("succeeded", "failed") or charge is None
        return ResearchDecision(receipt["remote_receipt_id"], unresolved, report)
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        raise ValueError("Invalid Research settlement") from None
