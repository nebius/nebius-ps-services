"""Ordinary-route features hold prepared requests; bytes match the legacy edits.

Each ``_legacy_*`` function below is the code the feature ran before it held
``PreparedRequest`` values, written out verbatim against the generated message,
so equivalence is proven on the real serializer rather than on the code under
test.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest
from google.protobuf.json_format import MessageToDict, ParseDict
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc.v1 import SubnetSpec, UpdateSubnetRequest

from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import ordinary_route_plan
from nebius_vpngw.deploy.ordinary_route_conversion import resolve, table_label
from nebius_vpngw.deploy.ordinary_route_ownership import labels
from nebius_vpngw.nebius import network_requests
from nebius_vpngw.nebius.mutations import MUTATIONS, message_bytes, message_digest
from nebius_vpngw.nebius.prepared import PreparedRequest, message, restore_summary

UNKNOWN = bytes.fromhex("a00607")


def _legacy_request_record(request: Any, **scope: Any) -> dict:
    if type(request).__name__ not in ordinary_route_plan.ORDINARY_ROUTE_REQUESTS:
        raise RuntimeError("Approved route request type is not permitted")
    return {
        "type": type(request).__name__,
        "sha256": message_digest(request),
        "protobuf": base64.b64encode(message_bytes(request)).decode("ascii"),
        "request": MessageToDict(request.__pb2_message__, preserving_proto_field_name=True),
        **scope,
    }


def _legacy_retarget(record: dict, plan: dict, target: str) -> Any:
    request = MUTATIONS[record["type"]].restore(record["protobuf"])
    if record["type"] == "CreateRouteRequest":
        request.metadata.parent_id = target
        if "instance_index" in record:
            request.metadata.labels = labels(
                plan["project"],
                plan["gateway"],
                target,
                request.spec.destination.cidr,
                record["instance_index"],
            )
            request.metadata.name = "vpngw-" + digest([target, request.spec.destination.cidr])[:32]
    elif record["type"] == "UpdateSubnetRequest":
        request.spec.route_table_id = target
    return request


def _route() -> Any:
    request = message(
        network_requests.allocation_route(
            table="rt-private",
            name="route-a",
            cidr="10.20.0.0/16",
            allocation_id="allocation-a",
            labels={"z": "1", "a": "2"},
        )
    )
    request.__pb2_message__.MergeFromString(UNKNOWN)
    return request


def _subnet_update() -> Any:
    request = UpdateSubnetRequest(
        metadata=ResourceMetadata(
            id="subnet-a", parent_id="project-a", name="subnet-a", resource_version=4
        ),
        spec=SubnetSpec(network_id="network-a", route_table_id="rt-old"),
    )
    request.spec.__pb2_message__.MergeFromString(UNKNOWN)
    return request


def _requests() -> dict[str, Any]:
    return {
        "route": _route(),
        "egress": message(network_requests.create_default_route("rt-private")),
        "table": message(network_requests.create_table("project-a", "private", "network-a")),
        "subnet": _subnet_update(),
        "delete": message(network_requests.delete_route("route-old")),
    }


@pytest.mark.parametrize("name", sorted(_requests()))
def test_plan_record_is_byte_identical_to_the_legacy_request_record(name):
    raw = _requests()[name]
    scope = {"table_source": "private", "instance_index": 1}
    current = ordinary_route_plan.request_record(PreparedRequest(raw), **scope)
    legacy = _legacy_request_record(raw, **scope)
    assert current == legacy
    assert (
        json.dumps(current, sort_keys=True).encode() == json.dumps(legacy, sort_keys=True).encode()
    )


def test_plan_record_refuses_raw_and_unpermitted_requests():
    with pytest.raises(TypeError):
        ordinary_route_plan.request_record(_route())  # type: ignore[arg-type]
    allocation = MUTATIONS["DeleteAllocationRequest"].new_request(id="allocation-a")
    with pytest.raises(RuntimeError, match="not permitted"):
        ordinary_route_plan.request_record(PreparedRequest(allocation))


@pytest.mark.parametrize(
    "name,scope",
    [
        ("route", {"table_source": "private", "instance_index": 0}),
        ("route", {"table_source": "private"}),
        ("egress", {"table_source": "private"}),
        ("subnet", {"table_source": "private"}),
        ("route", {}),
        ("delete", {}),
    ],
)
def test_resolve_retargets_exactly_as_the_legacy_in_place_edit(name, scope):
    raw = _requests()[name]
    record = _legacy_request_record(raw, **scope)
    plan = {"project": "project-a", "gateway": "gateway-a"}
    operations = {
        "op": {"label": table_label("private"), "status": "settled", "resource_id": "rt-new"}
    }
    current = resolve(record, plan, operations)
    legacy = (
        _legacy_retarget(record, plan, "rt-new")
        if "table_source" in scope
        else MUTATIONS[record["type"]].restore(record["protobuf"])
    )
    assert isinstance(current, PreparedRequest)
    assert current.request_type == type(legacy).__name__
    assert base64.b64decode(current.protobuf) == message_bytes(legacy)
    assert current.sha256 == message_digest(legacy)
    assert (UNKNOWN in message_bytes(legacy)) == (name in {"route", "subnet"})


@pytest.mark.parametrize("tamper", ["sha256", "request", "protobuf", "type"])
def test_resolve_refuses_a_changed_record_as_the_legacy_check_did(tamper):
    record = _legacy_request_record(_route())
    if tamper == "sha256":
        record["sha256"] = "0" * 64
    elif tamper == "request":
        record["request"]["metadata"]["name"] = "renamed"
    elif tamper == "protobuf":
        record["protobuf"] = "%%%"
    else:
        record["type"] = "CreateAllocationRequest"
    with pytest.raises(RuntimeError, match="Approved route request changed"):
        resolve(record, {}, {})


@pytest.mark.parametrize("name", sorted(_requests()))
def test_route_facts_match_the_legacy_field_reads(name):
    raw = _requests()[name]
    facts = PreparedRequest(raw).facts
    spec = raw.spec if hasattr(raw, "spec") else None
    destination = spec.destination.cidr if name in {"route", "egress"} else ""
    hop = getattr(spec.next_hop.allocation, "id", None) if name in {"route", "egress"} else None
    assert facts.destination == destination
    assert facts.next_hop_allocation_id == hop
    assert (name == "route") == (hop == "allocation-a")
    metadata = raw.metadata if hasattr(raw, "metadata") else None
    assert facts.resource_version == int(getattr(metadata, "resource_version", 0) or 0)
    assert facts.resource_id == (raw.id if name == "delete" else metadata.id)


@pytest.mark.parametrize("name", ["route", "subnet", "egress"])
def test_restore_summary_matches_the_legacy_parse_dict_projection(name):
    raw = _requests()[name]
    frozen = _legacy_request_record(raw)
    legacy = type(raw)()
    ParseDict(frozen["request"], legacy.__pb2_message__)
    current = restore_summary(frozen["type"], frozen["request"])
    assert base64.b64decode(current.protobuf) == message_bytes(legacy)
    assert current.sha256 == message_digest(legacy)
    # The rollback guard: a lossy JSON projection differs exactly when legacy did.
    assert (
        (current.sha256 != frozen["sha256"])
        == (message_digest(legacy) != frozen["sha256"])
        == (name in {"route", "subnet"})
    )


def test_creation_binding_restore_matches_the_legacy_field_checks():
    # A settled receipt keeps the JSON summary; protobuf JSON omits unknown fields.
    summary = _legacy_request_record(_route())["request"]
    legacy = MUTATIONS["CreateRouteRequest"].new_request()
    ParseDict(summary, legacy.__pb2_message__)
    current = restore_summary("CreateRouteRequest", summary)
    assert current.sha256 == message_digest(legacy)
    assert current.facts.spec_sha256 == message_digest(legacy.spec)
    assert current.parent_id == legacy.metadata.parent_id
    assert current.name == legacy.metadata.name
    assert dict(current.facts.labels) == dict(legacy.metadata.labels)
