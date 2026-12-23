"""Context assembly over synthetic trusted originals, without runtime dispatch."""

import hashlib
from dataclasses import replace

import pytest
from tests.fixtures.task_context import claim, documents, inherited, reseal
from tests.unit.test_task_resource_view import EXPIRES, NOW, snapshot

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.task_context.projection import ContextSources, prepare_context

METER = "a" * 64


def inputs(*, parent=False, no_optional=False):
    docs = documents()
    if parent:
        prior = documents(scope={"run_id": "parent-run", "task_id": "earlier"})
        prior.receipt["receipt_id"] = "parent-input"
        prior.receipt["dependencies"][0]["reference"]["object_id"] = "uncited"
        inherited(docs.receipt, prior.receipt)
    docs.head["checkpoint_reference"] = {
        "checkpoint_id": "committed",
        "checkpoint_sha256": "1" * 64,
    }
    kinds = ("hypothesis", "negative_finding", "contradiction", "next_work")
    docs.head["active_claim_ids"] = sorted(kinds)
    docs.head["context_revision"] = 2
    docs.head["progress_sequence"] = 1
    policy = {
        "policy_id": "context-v2",
        "model_profile_id": docs.launch["model_profile_id"],
        "tokenizer_digest": METER,
        "brief_target_tokens": 1500,
        "brief_max_tokens": 3000,
        "artifact_max_tokens": 2000,
        "artifact_max_bytes": 16384,
        "artifact_scan_max_bytes": 1048576,
        "artifact_scan_deadline_ms": 3000,
    }
    return ContextSources(
        snapshot=canonical_json(docs.head),
        inputs=canonical_json(docs.receipt),
        policy=canonical_json(policy),
        resource=snapshot(docs.launch),
        active_claims=tuple(canonical_json(claim(k, kind=k)) for k in kinds),
        constraints=("Do not change infrastructure",),
        verified_progress_receipt_ids=("verified",),
        unresolved_effect_ids=("uncertain",),
        pending_work=("Check the original outcome",),
        optional_evidence_refs=() if no_optional else ("source-a",),
    )


def compile_one(source, **overrides):
    options = {
        "current": lambda supplied, dependencies: supplied is source and bool(dependencies),
        "measure": len,
        "clock": lambda: NOW,
        "tokenizer_digest": METER,
    } | overrides
    result = prepare_context(source, **options)
    value = strict_json(result.envelope)
    ContractRegistry().validate("TaskContextResult", value)
    if value["outcome"] != "ready":
        assert value["brief"] is value["manifest"] is value["resource_view"] is None
        assert result.manifest is None
        return value, None
    durable = strict_json(result.manifest)
    ContractRegistry().validate("TaskContextManifest", durable)
    assert hashlib.sha256(result.manifest).hexdigest() == value["manifest"]["content_digest"]
    assert (
        durable["brief_tokens"]
        == value["brief"]["tokens_used"]
        == options["measure"](result.envelope)
    )
    assert durable["eligible_for_reuse"] is False
    return value, durable


def test_compilation_is_deterministic_even_over_target_and_preserves_original_state():
    source = inputs(parent=True)
    policy = strict_json(source.policy)
    source = replace(source, policy=canonical_json(policy | {"brief_target_tokens": 1}))
    value, manifest = compile_one(source)
    assert compile_one(source) == (value, manifest)
    assert value["outcome"] == "ready"
    brief = value["brief"]
    assert brief["constraints"] == list(source.constraints)
    assert brief["pending_work"] == list(source.pending_work)
    assert brief["verified_progress_receipt_ids"] == ["verified"]
    assert brief["unresolved_effect_ids"] == ["uncertain"]
    assert brief["working_claims"] == sorted(
        (strict_json(raw) for raw in source.active_claims), key=lambda row: row["claim_id"]
    )
    assert brief["completeness"] == "optional_omitted"
    assert brief["evidence_refs"] == [] and manifest["omitted_optional_ids"] == ["source-a"]
    assert value["manifest"]["dependency_count"] == 2
    assert {item["reference"]["object_id"] for item in manifest["dependencies"]} == {
        "source-original",
        "uncited",
    }
    assert value["manifest"]["progress_sequence"] == manifest["progress_sequence"] == 1
    assert value["resource_view"]["decision_id"] == source.resource.decision_id
    assert value["resource_view"]["revision"] == source.resource.revision
    assert "dependencies" not in value["manifest"]


def test_complete_projection_includes_optional_refs_when_they_fit():
    source = inputs()
    value, manifest = compile_one(source, measure=lambda data: len(data) // 3)
    assert value["brief"]["evidence_refs"] == ["source-a"]
    assert value["brief"]["completeness"] == "complete"
    assert manifest["omitted_optional_ids"] == []
    assert manifest["authorized_dependency_ids"] == [
        dep["dependency_id"] for dep in manifest["dependencies"]
    ]


def test_mandatory_overflow_does_not_remove_protected_claims_or_return_a_handle():
    source = inputs()
    oversized = replace(source, pending_work=("a" * 1900, "b" * 1900))
    assert compile_one(oversized)[0]["outcome"] == "blocked_overflow"
    policy = strict_json(source.policy)
    policy.update(brief_max_tokens=1, brief_target_tokens=1)
    assert (
        compile_one(replace(source, policy=canonical_json(policy)))[0]["outcome"]
        == "blocked_overflow"
    )


@pytest.mark.parametrize("deny_at", [1, 2])
def test_all_inputs_reauthorized_including_uncited_before_release(deny_at):
    source = inputs(parent=True)
    calls = 0

    def current(candidate, dependencies):
        nonlocal calls
        assert candidate is source
        assert {strict_json(d)["reference"]["object_id"] for d in dependencies} == {
            "source-original",
            "uncited",
        }
        calls += 1
        return calls != deny_at

    assert compile_one(source, current=current)[0]["outcome"] == "blocked_required_state"
    assert calls == deny_at


@pytest.mark.parametrize("change", ["missing", "closed", "old", "unsealed", "stale", "claim"])
def test_cannot_infer_mandatory_state_from_notes(change):
    source = inputs()
    head = strict_json(source.snapshot)
    if change == "missing":
        head["checkpoint_reference"] = None
    if change == "closed":
        head["closed"] = True
    if change == "old":
        head["cancellation_generation"] += 1
    if change == "unsealed":
        head["input_sealed_revision"] += 1
    if change == "stale":
        binding = documents().launch["binding"]
        binding["objective_revision"] += 1
        reseal(head, "current_binding", binding)
    if change == "claim":
        head["active_claim_ids"] = head["active_claim_ids"][1:]
    result, _ = compile_one(replace(source, snapshot=canonical_json(head)))
    assert result["outcome"] == "blocked_required_state"


@pytest.mark.parametrize("count", [False, 1.0, 0, -1])
def test_untrusted_meter_or_tokenizer_has_no_usable_brief(count):
    source = inputs()
    assert compile_one(source, measure=lambda _: count)[0]["outcome"] == "blocked_required_state"
    assert compile_one(source, tokenizer_digest="f" * 64)[0]["outcome"] == "blocked_required_state"


@pytest.mark.parametrize(
    "changes",
    [
        {"constraints": ("x" * 2001,)},
        {"pending_work": ("essential",) * 51},
        {"unresolved_effect_ids": tuple(f"effect{i}" for i in range(101))},
        {"verified_progress_receipt_ids": tuple(f"receipt{i}" for i in range(51))},
    ],
)
def test_structural_limits_block_overflow_without_slicing(changes):
    assert compile_one(replace(inputs(), **changes))[0]["outcome"] == "blocked_overflow"


def test_long_objective_cannot_be_shortened_to_fit():
    source = inputs()
    head, delivered = strict_json(source.snapshot), strict_json(source.inputs)
    launch = documents().launch
    launch["objective"] = "x" * 4001
    reseal(head, "original_launch", launch)
    delivered["launch_sha256"] = head["original_launch_sha256"]
    large = replace(source, snapshot=canonical_json(head), inputs=canonical_json(delivered))
    assert compile_one(large)[0]["outcome"] == "blocked_overflow"


def test_unstable_meter_and_meter_revocation_cannot_expose_content():
    def alternating(raw):
        count = strict_json(raw)["brief"]["tokens_used"]
        return 100 if count != 100 else 101

    def outage(*_):
        raise OSError("synthetic unavailable owner")

    source = inputs()
    for changes in (
        {"measure": alternating},
        {"measure": outage},
        {"current": outage},
        {"current": lambda *_: 1},
    ):
        assert compile_one(source, **changes)[0]["outcome"] == "blocked_required_state"


def test_citations_are_never_optional_and_must_belong_to_current_inputs():
    source = inputs(no_optional=True)
    policy = strict_json(source.policy)
    policy["brief_target_tokens"] = 1

    def with_reference(identity):
        updated = strict_json(source.active_claims[0])
        updated["evidence_refs"] = [identity]
        return replace(
            source,
            policy=canonical_json(policy),
            active_claims=(canonical_json(updated), *source.active_claims[1:]),
        )

    cited, _ = compile_one(with_reference("source-a"))
    assert cited["brief"]["evidence_refs"] == ["source-a"]
    assert cited["brief"]["omitted_optional_count"] == 0
    assert compile_one(with_reference("unknown"))[0]["outcome"] == "blocked_required_state"
    duplicate = replace(with_reference("source-a"), optional_evidence_refs=("source-a",))
    assert compile_one(duplicate)[0]["outcome"] == "blocked_required_state"


def test_changed_resource_or_policy_cannot_silently_select_a_default():
    source = inputs()
    policy = strict_json(source.policy)
    for changed in (
        replace(source, resource=replace(source.resource, decision=b"null")),
        replace(source, policy=canonical_json(policy | {"model_profile_id": "unknown"})),
        replace(source, policy=canonical_json(policy | {"brief_max_tokens": 1499})),
        replace(source, active_claims=source.active_claims[:1] * len(source.active_claims)),
    ):
        assert compile_one(changed)[0]["outcome"] == "blocked_required_state"


def test_head_change_during_overflow_does_not_reveal_previously_authorized_size():
    gate = iter([True, False])
    value, _ = compile_one(inputs(), current=lambda *_: next(gate), measure=lambda _: 3001)
    assert value["outcome"] == "blocked_required_state"


def test_stale_resource_decision_during_count_never_returns_a_brief():
    now = NOW

    def count(wire):
        nonlocal now
        now = EXPIRES
        return len(wire)

    result, _ = compile_one(inputs(), measure=count, clock=lambda: now)
    assert result["outcome"] == "blocked_required_state"


def test_shedding_omits_only_optional_context():
    source = inputs(parent=True)
    narrowed = snapshot(
        documents().launch,
        state="shedding",
        reason_codes=["memory_pressure"],
        allowed_work_classes=["existing_bounded", "cleanup"],
    )
    value, manifest = compile_one(replace(source, resource=narrowed), measure=lambda _: 100)
    assert value["outcome"] == "ready"
    assert value["resource_view"]["allowed_work_classes"] == ["existing_bounded", "cleanup"]
    assert value["resource_view"]["state"] == "shedding"
    assert len(manifest["dependencies"]) == 2
    assert len(value["brief"]["working_claims"]) == 4
    assert value["brief"]["unresolved_effect_ids"] == ["uncertain"]
    assert value["brief"]["evidence_refs"] == []
    assert manifest["omitted_optional_ids"] == ["source-a"]


def test_no_health_fallback_for_other_reservations_or_revisions():
    original = inputs()
    for decision in (
        replace(original.resource, revision=3),
        snapshot(documents().launch, reservation_ids=["other"]),
    ):
        result, _ = compile_one(replace(original, resource=decision))
        assert result["outcome"] == "blocked_required_state"
