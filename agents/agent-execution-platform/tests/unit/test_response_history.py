"""Local authenticated-owner projections for native continuation checks."""

from dataclasses import replace
from hashlib import sha256

import pytest
from tests.unit.test_model_request_plan import request_case, seal
from tests.unit.test_response_prefix import call, group, output

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_request_plan import check_response_plan
from ai_support.response_history import ContinuationSource
from ai_support.task_context.inputs import binary


def pin(raw):
    return sha256(raw).hexdigest()


def evidence(case, rows, index, *, producer="batch-original"):
    inputs = case["context"].sources.inputs
    raw = strict_json(inputs)
    payload = canonical_json(rows)
    item = {
        "record_id": f"record-{index}",
        "binding": strict_json(case["task_binding"]),
        "kind": "model_response" if index == 0 else "tool_result",
        "producer_receipt_id": f"receipt-{index}",
        "payload_artifact_id": f"payload-{index}",
        "payload_sha256": pin(payload),
        "input_manifest_artifact_id": "manifest-original",
        "input_manifest_sha256": raw["input_manifest_sha256"],
        "interaction_group_id": producer,
        "provider_profile_digest": pin(case["current"].profile),
        "trust": "untrusted_observation",
        "complete": True,
    }
    ContractRegistry().validate("ModelContinuationRecord", item)
    record = canonical_json(item)
    return ContinuationSource(
        record=record,
        verified_record_sha256=pin(record),
        producer_receipt_id=item["producer_receipt_id"],
        payload_artifact_id=item["payload_artifact_id"],
        payload=payload,
        input_manifest_artifact_id=item["input_manifest_artifact_id"],
        source_receipt_sha256=pin(inputs),
        projected_items_sha256=pin(payload),
    )


def install(case, sources):
    case["context"] = replace(case["context"], select_history=lambda _: sources)
    return case


def trial():
    case = request_case(native_groups=True)
    model = [{"type": "reasoning", "id": "opaque-item"}, call("left"), call("right")]
    first, second = output("right"), output("left")
    native = model + [first, second]
    case["sequence"] = replace(case["sequence"], history=(group(*native),))
    case["observation"]["expected_request"]["input"][:0] = native
    sources = (evidence(case, model, 0), evidence(case, [first], 1), evidence(case, [second], 2))
    return install(seal(case), sources), sources


def changed(source, **changes):
    record = canonical_json({**strict_json(source.record), **changes})
    return replace(source, record=record, verified_record_sha256=pin(record))


def test_current_owner_selects_original_group_and_rechecks_every_record():
    case, sources = trial()
    reads = []

    def select(source):
        reads.append(pin(source.inputs))
        return sources

    case["context"] = replace(case["context"], select_history=select)
    body, prefix = check_response_plan(**case)
    assert body["input"] == case["observation"]["expected_request"]["input"]
    assert len(reads) == 2 and len(set(reads)) == 1
    assert all("opaque-item" not in repr(value) for value in (*sources, prefix))
    case["claimed_prefix"] = prefix
    assert check_response_plan(**case)[1] == prefix


@pytest.mark.parametrize(
    "change",
    [
        "lost",
        "swapped",
        "extra",
        "record_id",
        "incomplete",
        "trust",
        "group",
        "profile",
        "binding",
        "producer",
        "payload",
        "payload_id",
        "manifest_id",
        "manifest_pin",
        "input_original",
        "wrong_projection",
        "wrong_kind",
        "digest",
        "inherited",
        "mutable",
        "caller",
    ],
)
def test_missing_or_substituted_owner_evidence_never_becomes_history(change):
    case, sources = trial()
    model, first, second = sources
    if change == "record_id":
        first = changed(first, record_id="record-2")
    if change == "incomplete":
        model = changed(model, complete=False)
    if change == "trust":
        model = changed(model, trust="instruction")
    if change == "group":
        first = changed(first, interaction_group_id="other")
    if change == "profile":
        model = changed(model, provider_profile_digest="1" * 64)
    if change == "binding":
        first = changed(first, binding={**strict_json(case["task_binding"]), "run_id": "other"})
    if change == "producer":
        first = replace(first, producer_receipt_id="other")
    if change == "payload":
        first = replace(first, payload=b"[]")
    if change == "payload_id":
        first = replace(first, payload_artifact_id="other")
    if change == "manifest_id":
        first = replace(first, input_manifest_artifact_id="elsewhere")
    if change == "manifest_pin":
        first = changed(first, input_manifest_sha256="f" * 64)
    if change == "input_original":
        first = replace(first, source_receipt_sha256="f" * 64)
    if change == "wrong_projection":
        first = replace(first, projected_items_sha256=second.projected_items_sha256)
    if change == "wrong_kind":
        first = changed(first, kind="model_response")
    if change == "digest":
        first = replace(first, verified_record_sha256="1" * 64)
    if change == "inherited":
        parent = binary(
            strict_json(case["context"].sources.inputs)["inherited_receipts"][0][
                "original_receipt_bytes"
            ]
        )
        first = replace(
            changed(first, input_manifest_sha256=strict_json(parent)["input_manifest_sha256"]),
            source_receipt_sha256=pin(parent),
        )
    selected = (model, first, second)
    if change == "lost":
        selected = selected[:2]
    if change == "swapped":
        selected = (model, second, first)
    if change == "extra":
        selected += sources
    if change == "mutable":
        selected = list(selected)
    if change == "caller":
        selected = (None, first, second)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**install(case, selected))


def test_late_revocation_of_uncited_input_blocks_even_a_matching_prefix():
    case, _ = trial()
    case["claimed_prefix"] = check_response_plan(**case)[1]
    count = 0

    def current(_, rows):
        nonlocal count
        count += 1
        return not (
            count == 3 and any(strict_json(r)["reference"]["object_id"] == "uncited" for r in rows)
        )

    case["context"] = replace(case["context"], current=current)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)
    assert count == 3


def test_owner_lost_before_release():
    case, sources = trial()
    reads = iter((sources, ()))
    case["context"] = replace(case["context"], select_history=lambda _: next(reads))
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**case)


def test_same_bytes_with_new_producer_require_a_fresh_prefix():
    case, sources = trial()
    _, prior = check_response_plan(**case)
    model = replace(
        changed(sources[0], producer_receipt_id="renewed"), producer_receipt_id="renewed"
    )
    install(case, (model, *sources[1:]))
    assert check_response_plan(**case)[1] != prior
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**{**case, "claimed_prefix": prior})


@pytest.mark.parametrize("bad", ["receipt", "payload", "manifest"])
def test_identity_cannot_refer_to_two_different_originals(bad):
    case, (model, first, second) = trial()
    if bad == "receipt":
        first = replace(
            changed(first, producer_receipt_id=second.producer_receipt_id),
            producer_receipt_id=second.producer_receipt_id,
        )
    if bad == "payload":
        first = replace(
            changed(first, payload_artifact_id=second.payload_artifact_id),
            payload_artifact_id=second.payload_artifact_id,
        )
    if bad == "manifest":
        first = replace(
            changed(first, input_manifest_artifact_id=second.payload_artifact_id),
            input_manifest_artifact_id=second.payload_artifact_id,
        )
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**install(case, (model, first, second)))


def test_current_history_limits_apply_to_large_retained_payloads_even_with_a_short_preview():
    from tests.fixtures.task_context import RELEASE, reseal
    from tests.unit.test_task_context_projection import compile_one

    case, (model, first, second) = trial()
    context = case["context"]
    head = strict_json(context.sources.snapshot)
    reseal(head, "current_bounds", RELEASE | {"closure_metadata_bytes": 256 * 1024})
    updated = replace(context.sources, snapshot=canonical_json(head))
    _, manifest = compile_one(updated)
    prep = strict_json(case["prepared"])
    prep["task_context_manifest_id"] = manifest["manifest_id"]
    case.update(prepared=canonical_json(prep), context=replace(context, sources=updated))
    check_response_plan(**seal(case))
    raw = b"V" * (256 * 1024)
    first = replace(changed(first, payload_sha256=pin(raw)), payload=raw)
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**install(case, (model, first, second)))


@pytest.mark.parametrize("bad", ["reuse", "mixed", "after_results"])
def test_no_mixed_channels_or_reuse_of_a_closed_group_identity(bad):
    case, sources = trial()
    rows = case["observation"]["expected_request"]["input"]
    message = {"role": "assistant", "content": "Return a result"}
    sequence = case["sequence"]
    if bad == "reuse":
        rows.insert(-1, message)
        extra = changed(evidence(case, [message], 3), kind="model_response")
        case["sequence"] = replace(sequence, history=sequence.history + (group(message),))
        install(case, (*sources, extra))
    if bad == "mixed":
        case["sequence"] = replace(sequence, history=(group(*rows),), turn=())
    if bad == "after_results":
        rows.insert(-1, message)
        case["sequence"] = replace(sequence, history=(group(*rows[:-1]),))
    with pytest.raises(ValueError, match="^Responses plan rejected$"):
        check_response_plan(**seal(case))


def test_shared_producer_lineage_keeps_a_single_manifest_pin():
    from tests.fixtures.task_context import documents, inherited

    from ai_support.response_history import _manifests

    root, first, second, prior = [documents().receipt for _ in range(4)]
    first["receipt_id"] = "first"
    second["receipt_id"] = "second"
    prior["receipt_id"] = "grandparent"
    for branch in (first, second):
        inherited(branch, prior)
        inherited(root, branch)
    assert _manifests(canonical_json(root), binary(root["binding_bytes"])) == {
        pin(canonical_json(row)): row["input_manifest_sha256"]
        for row in (root, first, second, prior)
    }
