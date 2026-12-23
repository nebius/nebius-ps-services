"""Closed loader wire and lifecycle controls; doubles confer no SQL authority."""

import copy
import json

import pytest

from ai_support.contracts import canonical_json


def sample():
    request = {
        "schema_version": 1,
        "workflow_binding_id": "binding",
        "after_sequence": 0,
        "limit": 100,
    }
    response = {
        "schema_version": 1,
        "deployment_id": "deployment",
        "environment_id": "local",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "case_id": "case",
        "generation": 1,
        "workflow_binding_id": "binding",
        "temporal_namespace": "namespace",
        "workflow_id": "case-case-1",
        "worker_deployment_name": "worker",
        "worker_build_id": "build",
        "release_manifest_digest": "a" * 64,
        "configuration_digest": "b" * 64,
        "recovery_generation": "recovery",
        "after_sequence": 0,
        "through_sequence": 1,
        "high_watermark": 1,
        "has_more": False,
        "commands": [
            {
                "command_id": "command",
                "sequence": 1,
                "kind": "create",
                "payload_digest": "c" * 64,
                "expected_objective_revision": 1,
                "deadline": "2020-01-01T00:00:00Z",
            }
        ],
    }
    return request, response


def test_closed_canonical_loader_records_keep_expired_reference():
    from ai_support.cases import command_loader_records as records

    request, response = sample()
    assert records.decode_request(canonical_json(request)) == request
    assert records.decode_response(canonical_json(response), request, "case") == response


@pytest.mark.parametrize(
    "change",
    ["bool", "negative", "unsafe", "limit_zero", "limit_large", "extra", "duplicate", "oversized"],
)
def test_request_refuses_ambiguous_unbounded_and_open_shapes(change):
    from ai_support.cases import command_loader_records as records

    request, _ = sample()
    if change in {"bool", "negative", "unsafe"}:
        request["after_sequence"] = {"bool": True, "negative": -1, "unsafe": 9007199254740992}[
            change
        ]
    elif change.startswith("limit"):
        request["limit"] = 0 if change == "limit_zero" else 101
    elif change == "extra":
        request["tenant_id"] = "caller"
    raw = json.dumps(request).encode()
    if change == "duplicate":
        raw = raw[:-1] + b',"limit":100}'
    if change == "oversized":
        raw += b" " * 4096
    with pytest.raises(records.CommandLoaderError):
        records.decode_request(raw)


@pytest.mark.parametrize(
    "change",
    [
        "extra",
        "body",
        "gap",
        "through",
        "watermark",
        "more",
        "scope",
        "binding",
        "after",
        "unsupported",
        "malformed_digest",
        "noncanonical",
        "too_many",
        "boolean",
    ],
)
def test_response_refuses_disclosure_scope_and_sequence_corruption(change):
    from ai_support.cases import command_loader_records as records

    request, value = sample()
    if change == "extra":
        value["credential"] = "unexpected"
    elif change == "body":
        value["commands"][0]["body"] = "undisclosed"
    elif change == "gap":
        value["commands"][0]["sequence"] = 2
    elif change == "through":
        value["through_sequence"] = 2
    elif change == "watermark":
        value["high_watermark"] = 0
    elif change == "more":
        value["has_more"] = True
    elif change == "scope":
        value["case_id"] = "other"
    elif change == "binding":
        value["workflow_binding_id"] = "other"
    elif change == "after":
        value["after_sequence"] = 1
    elif change == "unsupported":
        value["commands"][0]["kind"] = "seal"
    elif change == "malformed_digest":
        value["commands"][0]["payload_digest"] = "invalid"
    elif change == "too_many":
        value["commands"] *= 101
    elif change == "boolean":
        value["through_sequence"] = True
    raw = canonical_json(value) + (b" " if change == "noncanonical" else b"")
    with pytest.raises(records.CommandLoaderError):
        records.decode_response(raw, request, "case")


def test_empty_page_only_at_captured_end_and_count_bound():
    from ai_support.cases import command_loader_records as records

    request, response = sample()
    response.update(through_sequence=0, high_watermark=0, commands=[])
    records.decode_response(canonical_json(response), request, "case")
    broken = copy.deepcopy(response)
    broken.update(high_watermark=1, has_more=True)
    with pytest.raises(records.CommandLoaderError):
        records.decode_response(canonical_json(broken), request, "case")
