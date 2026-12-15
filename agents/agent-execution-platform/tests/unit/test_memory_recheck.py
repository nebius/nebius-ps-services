"""Current owner observations cannot renew a saved Memory extraction binding."""

import json
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import timedelta

import pytest
from tests.unit.test_memory_admission import (
    NOW,
    change_record,
    digest,
    external,
    forbid_io,
    node,
    reference,
)
from tests.unit.test_memory_admission import (
    arguments as arguments,
)
from tests.unit.test_memory_admission import (
    schema_bytes as schema_bytes,
)

from ai_support.contracts import canonical_json
from ai_support.memory.admission import (
    SummaryInput,
    _bind_memory_extraction,
    _validate_extraction_binding,
)
from ai_support.memory.recheck import _recheck_memory_extraction

LATER = NOW + timedelta(seconds=1)


def observations(arguments, now=LATER):
    binding = _bind_memory_extraction(**arguments).binding
    assert binding is not None
    return dict(
        binding=binding,
        expected_digest=binding.input_fingerprint,
        producer=replace(binding.producer, evaluated_at=now),
        job=binding.job,
        nodes=arguments["nodes"],
        original_checks=arguments["external_checks"],
        external_checks=(),
        context=replace(binding.context, request_id="recheck"),
        schema_bytes=arguments["schema_bytes"],
        now=now,
    )


def test_current_result_is_detached_and_cannot_renew_authority(arguments, monkeypatch):
    inputs = observations(arguments)
    before = inputs["binding"]
    with monkeypatch.context() as guard:
        forbid_io(guard)
        result = _recheck_memory_extraction(**inputs)
        assert _recheck_memory_extraction(**inputs) == result
    assert result.code == "current"
    assert result.lineage_code is None and result.qualified_for_runtime is False
    assert not hasattr(result, "binding") and not hasattr(result, "payload")
    assert before.evaluated_at == NOW and before.producer.evaluated_at == NOW
    assert before.input_fingerprint == inputs["expected_digest"]
    assert len(result.fingerprint) == 64
    with pytest.raises(FrozenInstanceError):
        result.code = "other"


def derived(arguments):
    root, summary = reference(), reference("summary")
    parent, uncited = reference("parent"), reference("uncited")
    change_record(
        arguments,
        "manifest",
        dependencies=[asdict(root), asdict(summary)],
        previous_summary_revision_ids=[summary.revision_id],
    )
    arguments["summaries"] = (SummaryInput(summary.revision_id, summary),)
    arguments["nodes"] = (
        node(root),
        node(summary, (parent,)),
        node(parent, (uncited,)),
        node(uncited),
    )
    return observations(arguments)


@pytest.mark.parametrize("index", range(4))
@pytest.mark.parametrize("state", ["denied", "deleted", "unavailable"])
def test_historical_validation_survives_but_current_use_fails(arguments, index, state):
    inputs = derived(arguments)
    selected = list(inputs["nodes"])
    selected[index] = replace(selected[index], current_state=state)
    result = _recheck_memory_extraction(**(inputs | {"nodes": tuple(selected)}))
    assert (result.code, result.lineage_code) == ("lineage_denied", "dependency_" + state)
    assert _validate_extraction_binding(
        inputs["binding"],
        expected_digest=inputs["expected_digest"],
        schema_bytes=inputs["schema_bytes"],
    )
    assert result.fingerprint != _recheck_memory_extraction(**inputs).fingerprint


@pytest.mark.parametrize("kind", ["omit", "reparent", "manifest"])
def test_cannot_rewrite_original_graph_even_when_all_nodes_are_eligible(arguments, kind):
    inputs = derived(arguments)
    root, summary, parent, leaf = inputs["nodes"]
    if kind == "omit":
        parent = node(parent.ref)
    elif kind == "reparent":
        root, parent = node(root.ref, (leaf.ref,)), node(parent.ref)
    else:
        parent = replace(parent, manifest_digest=digest("changed"))
    inputs["nodes"] = (leaf, parent, summary, root)
    assert _recheck_memory_extraction(**inputs).code == "lineage_changed"


def test_unreachable_denial_and_reordering_are_irrelevant(arguments):
    inputs = derived(arguments)
    inputs["nodes"] = (
        *reversed(inputs["nodes"]),
        node(reference("unused"), current_state="denied"),
    )
    assert _recheck_memory_extraction(**inputs).code == "current"


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("attempts_consumed", 0, "job_changed"),
        ("model_calls_consumed", 2, "job_changed"),
        ("original_deadline", NOW + timedelta(seconds=270), "job_changed"),
        ("cost_held_microunits", 0, "job_changed"),
        ("prompt_digest", digest("new"), "job_changed"),
        ("dispatch_state", "unresolved", "dispatch_unresolved"),
        ("dispatch_state", "closed", "job_closed"),
        ("cost_held_microunits", 80, "cost_limit"),
    ],
)
def test_exact_job_snapshot_is_required(arguments, field, value, code):
    inputs = observations(arguments)
    inputs["job"] = replace(inputs["job"], **{field: value})
    assert _recheck_memory_extraction(**inputs).code == code


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("state", "denied", "authority_denied"),
        ("state", "unavailable", "authority_unavailable"),
        ("complete_inputs", False, "inputs_incomplete"),
        ("expires_at", LATER, "expired"),
        ("expires_at", NOW + timedelta(seconds=31), "producer_changed"),
        ("idempotency_key", "another", "producer_changed"),
        ("origin_id", "changed", "producer_changed"),
        ("permitted_scope_ids", ("team", "another"), "producer_changed"),
        ("evaluated_at", NOW, "binding_mismatch"),
        ("application_project_id", "foreign", "scope_mismatch"),
    ],
)
def test_producer_must_still_match(arguments, field, value, code):
    inputs = observations(arguments)
    inputs["producer"] = replace(inputs["producer"], **{field: value})
    assert _recheck_memory_extraction(**inputs).code == code


def test_current_scope_cannot_be_rebound_on_both_sides(arguments):
    inputs = observations(arguments)
    inputs["producer"] = replace(inputs["producer"], principal="another")
    inputs["context"] = replace(inputs["context"], principal="another")
    assert _recheck_memory_extraction(**inputs).code == "context_changed"


def test_refuse_bad_pin_and_repeated_request(arguments):
    inputs = observations(arguments)
    assert (
        _recheck_memory_extraction(**(inputs | {"expected_digest": digest("wrong")})).code
        == "binding_changed"
    )
    inputs["context"] = inputs["binding"].context
    assert _recheck_memory_extraction(**inputs).code == "request_reused"


def test_clock_must_not_move_backwards(arguments):
    inputs = observations(arguments, NOW - timedelta(microseconds=1))
    assert _recheck_memory_extraction(**inputs).code == "clock_regressed"


def test_no_deadline_renewal(arguments):
    arguments["producer"] = replace(arguments["producer"], expires_at=NOW + timedelta(minutes=10))
    inputs = observations(arguments, arguments["job"].original_deadline)
    assert _recheck_memory_extraction(**inputs).code == "deadline"


def test_malformed_observations_keep_the_admission_input_error(arguments):
    inputs = observations(arguments)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _recheck_memory_extraction(**(inputs | {"original_checks": [object()]}))


def foreign(arguments):
    ref = reference(
        "foreign",
        domain="knowledge",
        issuer_id="knowledge-owner",
        authorization_epoch=999,
        recovery_generation="independent-generation",
    )
    arguments["nodes"] = (node(reference(), (ref,)),)
    check = external(arguments["context"], ref)
    arguments["external_checks"] = (check,)
    inputs = observations(arguments)
    current = external(inputs["context"], ref)
    inputs["external_checks"] = (
        decision(current, decision_id="current-id", decided_at="2026-01-01T00:00:00.999999999Z"),
    )
    return inputs


def decision(check, **changes):
    return replace(check, decision_bytes=canonical_json(json.loads(check.decision_bytes) | changes))


def test_fresh_foreign_decision_for_unchanged_foreign_closure(arguments):
    inputs = foreign(arguments)
    assert _recheck_memory_extraction(**inputs).code == "current"
    inputs["external_checks"] *= 2
    assert _recheck_memory_extraction(**inputs).code == "current"


@pytest.mark.parametrize(
    ("change", "code", "lineage"),
    [
        ({"decision_id": "foreign-decision"}, "external_reused", None),
        ({"decided_at": "2025-12-31T23:59:59Z"}, "external_stale", None),
        ({"decided_at": "2026-01-01T00:00:01.000000001Z"}, "external_stale", None),
        ({"dependency_closure_digest": digest("another")}, "lineage_changed", None),
        ({"outcome": "denied"}, "lineage_denied", "external_check_denied"),
        ({"outcome": "unavailable"}, "lineage_denied", "external_check_unavailable"),
        ({"application_project_id": "another"}, "lineage_denied", "external_check_mismatch"),
    ],
)
def test_foreign_denial_or_replayed_decision_cannot_be_current(arguments, change, code, lineage):
    inputs = foreign(arguments)
    inputs["external_checks"] = (decision(inputs["external_checks"][0], **change),)
    result = _recheck_memory_extraction(**inputs)
    assert (result.code, result.lineage_code) == (code, lineage)


def test_relabelling_old_foreign_check_is_not_a_new_decision(arguments):
    inputs = foreign(arguments)
    original = inputs["original_checks"][0]
    inputs["external_checks"] = (replace(original, request_id=inputs["context"].request_id),)
    assert _recheck_memory_extraction(**inputs).code == "external_reused"


def test_prior_and_current_evidence_are_both_required(arguments):
    inputs = foreign(arguments)
    missing = _recheck_memory_extraction(**(inputs | {"external_checks": ()}))
    assert (missing.code, missing.lineage_code) == ("lineage_denied", "external_check_missing")
    assert (
        _recheck_memory_extraction(**(inputs | {"original_checks": ()})).code == "lineage_changed"
    )
    other = decision(inputs["original_checks"][0], decision_id="not-original")
    assert (
        _recheck_memory_extraction(**(inputs | {"original_checks": (other,)})).code
        == "lineage_changed"
    )


def test_expanding_the_foreign_request_changes_the_original_closure(arguments):
    inputs = foreign(arguments)
    (check,) = inputs["external_checks"]
    request = json.loads(check.request_bytes)
    extra = request["references"][0] | {"object_id": "another"}
    request["references"].append(extra)
    raw = canonical_json(request)
    inputs["external_checks"] = (
        decision(replace(check, request_bytes=raw), request_digest=digest(raw)),
    )
    assert _recheck_memory_extraction(**inputs).code == "lineage_changed"


def test_only_reachable_foreign_references_require_a_fresh_decision(arguments):
    inputs = observations(arguments)
    unused = external(inputs["context"], reference("other", domain="knowledge"), "denied")
    inputs["external_checks"] = (unused,)
    assert _recheck_memory_extraction(**inputs).code == "current"
