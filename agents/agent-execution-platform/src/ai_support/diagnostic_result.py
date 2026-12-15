"""Inspect a read-only diagnostic proposal against the original admitted task.

The controller owns the routing receipt and evidence pins. Its current lookup
must reauthorize all of them and the full input closure, including uncited
dependencies. Inspection never admits a referral, experiment or resolution.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ai_support.contracts import canonical_json
from ai_support.diagnostic_observation import ObservationBinding, _inspect_observation
from ai_support.task_context.inputs import MIB, binary, decode, digest, public, require, sha, text
from ai_support.task_context.projection import ContextSources, prepare_context
from ai_support.task_context.resource_view import project_resource
from ai_support.task_context.snapshot import inspect_head
from ai_support.wire_time import instant_key


@dataclass(frozen=True, slots=True)
class DiagnosticInspection:
    result_sha256: str = field(repr=False)
    verdict: str
    referrals: int
    complete_observations: int
    qualified_for_runtime: bool = field(default=False, init=False)
    verified_resolution: bool = field(default=False, init=False)


def _ids(items: list[str] | tuple[str, ...]) -> set[str]:
    values = {text(item) for item in items}
    require(len(items) == len(values) and all(value.strip() for value in values))
    return values


def _observations(
    rows: list[dict[str, Any]],
    context: dict[str, Any],
    cited: set[str],
    observed_at: str,
    pins: dict[str, str],
    telemetry: dict[str, ObservationBinding],
) -> set[str]:
    require(type(pins) is dict and type(telemetry) is dict)
    identities = _ids([row["evidence_id"] for row in rows])
    require(identities <= cited)
    targets = _ids(context["target_ids"])
    window = context["window"]
    require(instant_key(window["start"]) < instant_key(window["end"]))
    complete = set()
    for row in rows:
        identity = row["evidence_id"]
        raw = canonical_json(row)
        require(
            row["target_id"] in targets
            and row["window"] == window
            and instant_key(row["collected_at"]) <= instant_key(observed_at)
            and sha(raw) == digest(pins[identity])
            and row["effects"] == "passive"
        )
        require(("telemetry_context" in row) == (identity in telemetry))
        if "telemetry_context" in row:
            _inspect_observation(raw, expected=telemetry[identity], expected_digest=pins[identity])
        if row["quality"] == "complete":
            require(
                row["value"] is not None
                and instant_key(window["end"]) <= instant_key(row["collected_at"])
            )
            complete.add(identity)
    return complete


def _hypotheses(diagnostic: dict[str, Any], cited: set[str], complete: set[str]) -> None:
    rows = diagnostic["hypotheses"]
    known = _ids([row["hypothesis_id"] for row in rows])
    refuted = set()
    for row in rows:
        positive = _ids(row["supporting_evidence_ids"])
        negative = _ids(row["contradicting_evidence_ids"])
        require(positive.isdisjoint(negative) and (positive | negative) <= cited)
        if row["status"] == "supported":
            require(bool(positive & complete))
        if row["status"] == "refuted":
            require(bool(negative & complete))
            refuted.add(row["hypothesis_id"])
    if diagnostic["verdict"] == "supported":
        require(
            bool(diagnostic["causal_claim"].strip())
            and "unknown" not in diagnostic["cause_categories"]
        )
    else:
        require(diagnostic["causal_claim"] is None)
    require(_ids(diagnostic["technology_assessment"]["source_evidence_ids"]) <= cited)
    referrals = diagnostic["referrals"]
    _ids([row["referral_id"] for row in referrals])
    for referral in referrals:
        remaining = _ids(referral["remaining_hypothesis_ids"])
        eliminated = _ids(referral["eliminated_hypothesis_ids"])
        require(
            referral["context_id"] == diagnostic["context_id"]
            and referral["context_revision"] == diagnostic["context_revision"]
            and remaining <= known - refuted
            and eliminated <= refuted
            and _ids(referral["evidence_ids"]) <= cited
        )


def inspect_diagnostic_result(
    *,
    sources: ContextSources,
    route: bytes,
    route_sha256: str,
    result: bytes,
    current: Callable[[ContextSources, tuple[bytes, ...]], bool],
    clock: Callable[[], datetime],
    measure: Callable[[bytes], int],
    tokenizer_digest: str,
    authorized_evidence_ids: tuple[str, ...],
    observation_pins: dict[str, str],
    telemetry_bindings: dict[str, ObservationBinding],
) -> DiagnosticInspection:
    """Check a controller-supplied snapshot and reject changes before returning."""
    last: datetime | None = None

    def sampled_clock() -> datetime:
        nonlocal last
        value = clock()
        require(type(value) is datetime and value.tzinfo is UTC and not value.fold)
        require(last is None or value >= last)
        last = value
        return value

    try:
        projection = prepare_context(
            sources,
            current=current,
            clock=sampled_clock,
            measure=measure,
            tokenizer_digest=tokenizer_digest,
        )
        if projection.manifest is None:
            raise ValueError
        manifest = decode(projection.manifest, 16 * MIB)
        resource = decode(projection.envelope)["resource_view"]
        head, _ = inspect_head(sources.snapshot)
        launch = decode(binary(head["original_launch_bytes"]))
        require(
            launch["result_schema"] == "DiagnosticTaskResult"
            and launch["access_phase"] == "target_enabled"
        )
        context = launch["diagnostic_context"]
        receipt = public("RoutingReceipt", decode(route))
        proposal = public(launch["result_schema"], decode(result))
        diagnostic = proposal["diagnostic"]
        continuity = proposal["continuity"]
        require(
            sha(route) == digest(route_sha256)
            and receipt["workload"] == "diagnostic"
            and receipt["route_decision_id"] == launch["routing_decision_id"]
            and receipt["role_id"] == launch["role_id"]
            and receipt["context_id"] == context["context_id"] == diagnostic["context_id"]
            and receipt["context_revision"] == context["revision"] == diagnostic["context_revision"]
            and proposal["binding"] == launch["binding"]
            and proposal["model_binding"] == launch["model_binding"]
            and proposal["input_digest"]
            == decode(sources.inputs, 16 * MIB)["input_manifest_sha256"]
            and continuity["task_context_manifest_id"] == manifest["manifest_id"]
            and tuple(continuity["constraints_preserved"]) == sources.constraints
            and not diagnostic["experiments"]
            and not proposal["proposed_action_ids"]
        )
        require(type(authorized_evidence_ids) is tuple and len(authorized_evidence_ids) <= 10000)
        allowed = _ids(authorized_evidence_ids)
        cited = _ids(proposal["evidence_ids"])
        require(cited <= allowed and _ids(context["baseline_evidence_ids"]) <= allowed)
        for measurement in context["measurements"]:
            require(_ids(measurement["evidence_ids"]) <= allowed)
        complete = _observations(
            diagnostic["observations"],
            context,
            cited,
            proposal["observed_at"],
            observation_pins,
            telemetry_bindings,
        )
        _hypotheses(diagnostic, cited, complete)
        _ids([check["criterion_id"] for check in proposal["checks"]])
        for check in proposal["checks"]:
            refs = _ids(check["evidence_ids"])
            require(refs <= cited and (check["verdict"] != "pass" or bool(refs & complete)))
        dependencies = tuple(canonical_json(item) for item in manifest["dependencies"])
        require(current(sources, dependencies) is True)
        now = sampled_clock()
        require(
            instant_key(receipt["created_at"])
            <= instant_key(proposal["observed_at"])
            <= instant_key(now.isoformat())
            < instant_key(launch["budget"]["deadline"])
            and project_resource(sources.resource, launch, now) == resource
        )
        return DiagnosticInspection(
            sha(result), diagnostic["verdict"], len(diagnostic["referrals"]), len(complete)
        )
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError):
        raise ValueError("Invalid diagnostic result") from None
