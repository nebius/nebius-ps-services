"""A schema-selected diagnostic proposal is not an independent verification."""

import hashlib
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from tests.fixtures.task_context import reseal, un64
from tests.unit.test_task_context_projection import METER, inputs
from tests.unit.test_task_resource_view import NOW, snapshot, stamp

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.diagnostic_result import inspect_diagnostic_result
from ai_support.task_context.projection import prepare_context

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = "evidence-example"


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def examples():
    docs = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())
    return {row["name"]: row["value"] for row in docs["fixtures"]}


def trial(*, supported=False, mutate_launch=None):
    docs = examples()
    launch = docs["Diagnostic-launch-valid"]
    result = docs["Diagnostic-result-valid"]
    route = docs["RoutingReceipt-valid"]
    launch["budget"]["deadline"] = stamp(NOW + timedelta(seconds=3))
    launch["parent_task_id"] = None
    context = launch["diagnostic_context"]
    window = {"start": stamp(NOW - timedelta(minutes=6)), "end": stamp(NOW - timedelta(minutes=1))}
    context["window"] = window
    route["created_at"] = stamp(NOW - timedelta(minutes=1))
    if mutate_launch:
        mutate_launch(launch)
    source = inputs(parent=True)
    head = strict_json(source.snapshot)
    receipt = strict_json(source.inputs)
    head["retained_metadata_bytes"] += len(canonical_json(launch)) - len(
        un64(head["original_launch_bytes"])
    )
    reseal(head, "original_launch", launch)
    receipt["launch_sha256"] = head["original_launch_sha256"]
    source = replace(
        source,
        snapshot=canonical_json(head),
        inputs=canonical_json(receipt),
        resource=snapshot(launch),
        unresolved_effect_ids=(),
    )

    def current(sources, dependencies):
        return sources is source and len(dependencies) >= 2

    controls = dict(current=current, clock=lambda: NOW, measure=len, tokenizer_digest=METER)
    compiled = prepare_context(source, **controls)
    assert compiled.manifest
    manifest = strict_json(compiled.manifest)
    result["continuity"].update(
        task_context_manifest_id=manifest["manifest_id"],
        constraints_preserved=list(source.constraints),
    )
    result["input_digest"] = receipt["input_manifest_sha256"]
    result["observed_at"] = stamp(NOW)
    result["evidence_ids"] = [EVIDENCE]
    obs = result["diagnostic"]["observations"][0]
    obs.update(window=dict(window), collected_at=stamp(NOW - timedelta(seconds=1)))
    if supported:
        result["status"] = "completed"
        diag = result["diagnostic"]
        diag["verdict"] = "supported"
        diag["hypotheses"][0]["status"] = "supported"
        diag["causal_claim"] = "The captured requests waited on the client pool."
        diag["cause_categories"] = ["implementation_inefficiency"]
        diag["referrals"] = []
    return dict(
        sources=source,
        route=route,
        result=result,
        route_sha256=digest(route),
        observation_pins={EVIDENCE: digest(obs)},
        telemetry_bindings={},
        authorized_evidence_ids=(EVIDENCE, "baseline-example"),
        **controls,
    )


def inspect(values):
    return inspect_diagnostic_result(
        **{
            **values,
            "route": canonical_json(values["route"]),
            "result": canonical_json(values["result"]),
        }
    )


@pytest.mark.parametrize("supported", [True, False])
def test_receipt_binds_originals_and_never_closes_the_case(supported):
    values = trial(supported=supported)
    decision = inspect(values)
    assert decision.verdict == ("supported" if supported else "inconclusive")
    assert decision.referrals == (0 if supported else 1)
    assert decision.result_sha256 == digest(values["result"])
    assert decision.complete_observations == 1
    assert decision.qualified_for_runtime is decision.verified_resolution is False
    assert EVIDENCE not in repr(decision)


def test_schema_valid_observation_is_not_its_own_authority():
    values = trial()
    values["result"]["evidence_ids"] = []
    ContractRegistry().validate("DiagnosticTaskResult", values["result"])
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)


@pytest.mark.parametrize(
    "which",
    [
        "binding",
        "manifest",
        "input",
        "constraints",
        "model",
        "base",
        "route",
        "route-role",
        "route-context",
        "route-id",
        "future",
        "retired",
        "missing",
        "context",
        "revision",
        "claim",
        "route-time",
        "dup",
        "tech",
        "profile",
    ],
)
def test_semantic_join_fails_even_for_well_formed_results(which):
    values = trial()
    result = values["result"]
    diag = result["diagnostic"]
    if which == "binding":
        result["binding"]["execution_epoch"] += 1
    elif which == "manifest":
        result["continuity"]["task_context_manifest_id"] = "other"
    elif which == "input":
        result["input_digest"] = "b" * 64
    elif which == "constraints":
        result["continuity"]["constraints_preserved"] = []
    elif which == "model":
        result["model_binding"]["binding_id"] = "other"
    elif which == "base":
        del result["diagnostic"]
        ContractRegistry().validate("TaskResult", result)
    elif which == "route":
        values["route_sha256"] = "a" * 64
    elif which.startswith("route-"):
        field = {
            "role": "role_id",
            "context": "context_id",
            "id": "route_decision_id",
            "time": "created_at",
        }[which[6:]]
        values["route"][field] = {
            "role_id": "compute-troubleshooter",
            "created_at": stamp(NOW + timedelta(seconds=1)),
        }.get(field, "other")
        values["route_sha256"] = digest(values["route"])
    elif which == "future":
        result["observed_at"] = "2026-01-01T00:00:00.0000001Z"
    elif which == "retired":
        values["authorized_evidence_ids"] = ("baseline-example",)
    elif which == "missing":
        values["authorized_evidence_ids"] = (EVIDENCE,)
    elif which == "context":
        diag["context_id"] = "other"
    elif which == "revision":
        diag["context_revision"] += 1
    elif which == "claim":
        diag["causal_claim"] = "invented"
    elif which == "dup":
        diag["observations"] *= 2
    elif which == "tech":
        diag["technology_assessment"]["source_evidence_ids"] = ["other"]
    else:
        values["route"] = examples()["knowledge-routing-receipt"]
        values["route_sha256"] = digest(values["route"])
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)


@pytest.mark.parametrize(
    "case",
    [
        "payload",
        "target",
        "window",
        "quality",
        "effects",
        "future",
        "unknown",
        "evidence",
        "contradicted",
        "same-id",
        "experiment",
        "check",
        "check-id",
        "blank",
        "no-pin",
        "mitigation",
    ],
)
def test_supported_hypothesis_requires_real_current_observation(case):
    values = trial(supported=True)
    result = values["result"]
    diag = result["diagnostic"]
    obs = diag["observations"][0]
    h = diag["hypotheses"][0]
    if case == "target":
        obs["target_id"] = "other"
    elif case == "window":
        obs["window"]["start"] = "2025-12-31T22:00:00Z"
    elif case == "quality":
        obs["quality"] = "partial"
    elif case == "effects":
        obs["effects"] = "unknown"
    elif case == "future":
        obs["collected_at"] = stamp(NOW + timedelta(seconds=1))
    elif case == "unknown":
        diag["cause_categories"] = ["unknown"]
    elif case == "evidence":
        h["supporting_evidence_ids"] = ["missing"]
    elif case == "contradicted":
        h["contradicting_evidence_ids"] = [EVIDENCE]
    elif case == "same-id":
        diag["hypotheses"] *= 2
    elif case == "experiment":
        diag["experiments"] = [{}]
    elif case in ("check", "check-id"):
        result["checks"] = [
            {
                "criterion_id": "criterion",
                "verdict": "pass",
                "evidence_ids": [] if case == "check" else ["unknown"],
                "reason": "unsupported",
            }
        ]
    elif case == "blank":
        diag["causal_claim"] = " "
    elif case == "mitigation":
        diag["observations"] = []
        diag["mitigation_observed"] = ["symptom temporarily disappeared"]
    if case == "payload":
        obs["value"] = 0
    elif case == "no-pin":
        values["observation_pins"] = {}
    else:
        values["observation_pins"][EVIDENCE] = digest(obs)
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)


@pytest.mark.parametrize(
    "case", ["context", "revision", "evidence", "eliminated", "same", "duplicate"]
)
def test_referrals_keep_parent_context_evidence_and_hypothesis_identity(case):
    values = trial()
    rows = values["result"]["diagnostic"]["referrals"]
    if case == "duplicate":
        rows *= 2
    else:
        field, value = {
            "context": ("context_id", "new"),
            "revision": ("context_revision", 2),
            "evidence": ("evidence_ids", ["other"]),
            "eliminated": ("eliminated_hypothesis_ids", ["unseen"]),
            "same": ("eliminated_hypothesis_ids", rows[0]["remaining_hypothesis_ids"]),
        }[case]
        rows[0][field] = value
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)


@pytest.mark.parametrize("quality", ["partial", "stale", "clock_uncertain"])
def test_uncertainty_is_not_a_zero_or_accepted_cause(quality):
    values = trial()
    obs = values["result"]["diagnostic"]["observations"][0]
    obs.update(quality=quality, limitations=["no time alignment"])
    values["observation_pins"][EVIDENCE] = digest(obs)
    assert inspect(values).complete_observations == 0


@pytest.mark.parametrize(
    "change", ["before", "after", "clock", "deadline", "stale", "cancel", "disabled"]
)
def test_context_owner_rechecked_through_result_inspection(change):
    values = trial()
    source = values["sources"]
    if change in ("before", "after"):
        calls = []

        def current(sources, dependencies):
            calls.append(len(dependencies))
            return len(calls) < (1 if change == "before" else 3)

        values["current"] = current
    elif change in ("clock", "deadline"):
        end = NOW + timedelta(seconds=3 if change == "deadline" else -1)
        times = iter((NOW, NOW))
        values["clock"] = lambda: next(times, end)
    else:
        head = strict_json(source.snapshot)
        if change == "stale":
            head["context_revision"] += 1
        elif change == "cancel":
            head["cancellation_generation"] += 1
        else:
            head["closed"] = True
        values["sources"] = replace(source, snapshot=canonical_json(head))
        values["current"] = lambda *_: True
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)


def telemetry(values):
    from tests.unit.test_diagnostic_observation import binding

    obs = values["result"]["diagnostic"]["observations"][0]
    data = examples()["TelemetryObservation-empty"]["telemetry_context"]
    data.update(sample_count=1, expected_sample_count=1)
    obs["telemetry_context"] = data
    values["observation_pins"][EVIDENCE] = digest(obs)
    values["telemetry_bindings"][EVIDENCE] = replace(binding(), **obs["window"])
    return obs


def test_matching_bound_metric_including_zero_is_evidence():
    values = trial(supported=True)
    obs = telemetry(values)
    obs["value"] = 0
    values["observation_pins"][EVIDENCE] = digest(obs)
    assert inspect(values).complete_observations == 1


@pytest.mark.parametrize("case", ["unbound", "missing", "wrong-query", "zero-count", "gaps"])
def test_expected_telemetry_not_replaceable_by_ordinary_observation(case):
    values = trial(supported=True)
    obs = telemetry(values)
    data = obs["telemetry_context"]
    if case == "unbound":
        values["telemetry_bindings"] = {}
    elif case == "missing":
        del obs["telemetry_context"]
    elif case == "wrong-query":
        data["query_digest"] = "c" * 64
    elif case == "gaps":
        data["gaps"] = ["gap"]
    else:
        data["sample_count"] = 0
    values["observation_pins"][EVIDENCE] = digest(obs)
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)


def test_refuted_hypothesis_requires_contradicting_evidence_before_elimination():
    values = trial()
    diag = values["result"]["diagnostic"]
    h = diag["hypotheses"][0]
    h.update(status="refuted", supporting_evidence_ids=[])
    diag["referrals"][0].update(
        remaining_hypothesis_ids=[], eliminated_hypothesis_ids=[h["hypothesis_id"]]
    )
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)
    h["contradicting_evidence_ids"] = [EVIDENCE]
    assert inspect(values).referrals == 1


def test_even_if_observed_before_rollback_the_final_clock_cannot_regress():
    values = trial()
    times = iter((NOW, NOW + timedelta(seconds=2), NOW + timedelta(seconds=1)))
    values["clock"] = lambda: next(times)
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)


@pytest.mark.parametrize("which", ["premature", "pass", "mismatch", "unknown"])
def test_measurement_controls_do_not_authorize_full_pass_on_partial_evidence(which):
    values = trial()
    obs = values["result"]["diagnostic"]["observations"][0]
    if which == "premature":
        obs["collected_at"] = obs["window"]["start"]
    else:
        obs["quality"] = "partial"
        values["result"]["checks"] = [
            dict(
                criterion_id="criterion",
                reason="insufficient",
                verdict="pass",
                evidence_ids=[EVIDENCE],
            )
        ]
        if which == "mismatch":
            values["result"]["checks"][0]["evidence_ids"] = ["baseline-example"]
        if which == "unknown":
            values["result"]["checks"][0]["evidence_ids"] = ["missing"]
    values["observation_pins"][EVIDENCE] = digest(obs)
    with pytest.raises(ValueError, match="^Invalid diagnostic result$"):
        inspect(values)
