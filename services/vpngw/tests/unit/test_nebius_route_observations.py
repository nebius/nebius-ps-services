"""Route and RouteTable observations: exact, detached and legacy-equivalent.

Each legacy construction below is the pre-observation code path written out
against the generated message, so byte and digest equivalence is proven on the
real serializer rather than on the code under test.
"""

from __future__ import annotations

import json
import pickle
from types import SimpleNamespace
from typing import Any

import pytest
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.json_format import MessageToDict
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc import v1 as vpc
from nebius.api.nebius.vpc.v1 import route_pb2
from tests import observed
from tests.unit.test_nebius_observations import _immutable

from nebius_vpngw.deploy import ordinary_route_ownership
from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend, RouteManager
from nebius_vpngw.deploy.vm_ha_routes import RouteRollbackSnapshot
from nebius_vpngw.nebius import network_requests, observations
from nebius_vpngw.nebius.mutations import (
    MUTATIONS,
    clone_nebius_sdk_message,
    message_bytes,
    message_digest,
)
from nebius_vpngw.nebius.observations import ObservationSourceError, RouteNextHop
from nebius_vpngw.nebius.pagination import EvidencePage
from nebius_vpngw.nebius.prepared import PreparedRequest
from nebius_vpngw.nebius.prepared import message as prepared_message
from nebius_vpngw.schema import VMHARouteTarget

UNKNOWN_FIELD = bytes.fromhex("c03e07")  # field 1000, varint 7
TARGET = VMHARouteTarget(
    project_id="project-a",
    network_id="net-a",
    workload_subnet_id="subnet-a",
    route_table_id="rt-a",
)


def _opaque(message: Any) -> Any:
    """Unknown fields at the root and in every reviewed submessage."""
    for part in (message, message.metadata, message.spec, message.status):
        part.__pb2_message__.MergeFromString(UNKNOWN_FIELD)
    message.metadata.__pb2_message__.updated_at.seconds = 1_700_000_000
    return message


def _serialized(message: Any) -> bytes:
    return message.__pb2_message__.SerializeToString(deterministic=True)


def _route(**fields: Any) -> Any:
    defaults: dict[str, Any] = {
        "id": "route-a",
        "parent_id": "rt-a",
        "name": "vpngw-10.20.0.0-16",
        "resource_version": 9,
        "labels": {"b": "2", "a": "1"},
        "destination": "10.20.0.0/16",
        "allocation_id": "alloc-a",
        "description": "customer description",
    }
    message = observed.route_message(**{**defaults, **fields})
    message.spec.next_hop.__pb2_message__.MergeFromString(UNKNOWN_FIELD)
    return _opaque(message)


ROUTE_SHAPES = {
    "allocation": lambda: _route(),
    "allocation-without-id": lambda: _route(allocation_id=""),
    "default-egress": lambda: _route(allocation_id=None, default_egress_gateway=True),
    "no-next-hop": lambda: _route(allocation_id=None),
    "redistributed": lambda: _route(
        allocation_id=None, default_egress_gateway=True, kind="redistributed"
    ),
    "static": lambda: _route(kind="static"),
}


# --- legacy code paths, verbatim against the generated message -----------------------


def _legacy_allocation_id(route: Any) -> str:
    next_hop = route.spec.next_hop
    allocation = getattr(next_hop, "allocation", None)
    if allocation is not None and allocation.id:
        return str(allocation.id)
    if getattr(next_hop, "default_egress_gateway", False):
        return ""
    raise RuntimeError("Route observation has an incomplete or unsupported next hop")


def _legacy_snapshot(route: Any) -> dict:
    if (
        not route.metadata.id
        or not route.metadata.parent_id
        or route.metadata.resource_version <= 0
    ):
        raise RuntimeError("Route observation has incomplete identity or revision")
    return {
        "id": str(route.metadata.id),
        "parent_id": str(route.metadata.parent_id),
        "name": str(route.metadata.name),
        "labels": dict(route.metadata.labels),
        "spec_sha256": message_digest(route.spec),
        "destination": str(route.spec.destination.cidr),
        "allocation_id": _legacy_allocation_id(route),
    }


def _legacy_copy_route(route: Any) -> Any:
    return MUTATIONS["CreateRouteRequest"].new_request(
        metadata=ResourceMetadata(
            parent_id=route.metadata.parent_id,
            name=route.metadata.name,
            labels=dict(route.metadata.labels),
        ),
        spec=clone_nebius_sdk_message(route.spec),
    )


def _legacy_next_hop_allocation_id(route: Any) -> str | None:
    spec = getattr(route, "spec", None)
    next_hop = getattr(spec, "next_hop", None) if spec else None
    allocation = getattr(next_hop, "allocation", None) if next_hop else None
    allocation_id = getattr(allocation, "id", None) if allocation else None
    return str(allocation_id) if allocation_id else None


def _legacy_next_hop_label(route: Any) -> str:
    allocation_id = _legacy_next_hop_allocation_id(route)
    if allocation_id:
        return f"allocation {allocation_id}"
    if getattr(route.spec.next_hop, "default_egress_gateway", False):
        return "default-egress"
    return "non-allocation next-hop"


def _legacy_redistributed(route: Any) -> bool:
    status = getattr(route, "status", None)
    if status is None:
        return False
    try:
        kind = status.type
    except ValueError:
        return False
    return isinstance(kind, int) and not isinstance(kind, bool) and int(kind) == 2


def _legacy_rollback(route: Any) -> tuple:
    labels = route.metadata.labels
    cidr = route.spec.destination.cidr
    prefix = None if not cidr else RouteManager._parse_ipv4_network(str(cidr))
    return (
        str(route.metadata.id or ""),
        str(route.metadata.resource_version or ""),
        str(route.metadata.name or ""),
        tuple(sorted((str(key), str(value)) for key, value in labels.items())),
        str(route.spec.description or ""),
        "" if prefix is None else str(prefix),
        str(_legacy_next_hop_allocation_id(route) or ""),
    )


# --- exact, detached, immutable --------------------------------------------------------


def test_route_observation_is_exact_minimal_and_detached() -> None:
    message = _route(kind="redistributed")
    before = _serialized(message)
    route = observations.route(message, retain_source=True)

    assert (route.id, route.parent_id, route.name) == ("route-a", "rt-a", "vpngw-10.20.0.0-16")
    assert route.labels == (("a", "1"), ("b", "2"))
    assert route.resource_version == 9
    assert (route.description, route.destination) == ("customer description", "10.20.0.0/16")
    # No owner decides on a route's provider state, so the observation omits it.
    assert not hasattr(route, "state")
    assert route.next_hop == RouteNextHop(allocation_id="alloc-a", default_egress_gateway=False)
    assert route.redistributed is True
    _immutable(route)
    with pytest.raises(AttributeError):
        route.destination = "0.0.0.0/0"  # type: ignore[misc]

    message.spec.destination.cidr = "0.0.0.0/0"
    message.spec.next_hop.allocation.id = "changed"
    message.metadata.labels["c"] = "3"
    assert route.destination == "10.20.0.0/16"
    assert route.next_hop.allocation_id == "alloc-a"
    assert route.labels == (("a", "1"), ("b", "2"))
    assert observations.source_message(route).SerializeToString(deterministic=True) == before
    assert pickle.loads(pickle.dumps(route)) == route


def test_route_table_observation_is_exact_minimal_and_detached() -> None:
    message = _opaque(
        observed.route_table_message(
            id="rt-a",
            parent_id="project-a",
            name="workloads",
            resource_version=3,
            labels={"keep": "yes"},
            network_id="net-a",
            default=True,
            subnet_ids=("subnet-b", "subnet-a"),
        )
    )
    table = observations.route_table(message)

    assert (table.id, table.parent_id, table.name, table.resource_version) == (
        "rt-a",
        "project-a",
        "workloads",
        3,
    )
    assert (table.state, table.network_id, table.default) == ("READY", "net-a", True)
    # Listed order is kept: consumers compare as sets or exact sequences.
    assert table.assigned_subnet_ids == ("subnet-b", "subnet-a")
    _immutable(table)
    message.status.assignment.subnets.append("subnet-c")
    message.status.default = False
    assert table.assigned_subnet_ids == ("subnet-b", "subnet-a")
    assert table.default is True
    assert pickle.loads(pickle.dumps(table)) == table
    with pytest.raises(ObservationSourceError):
        observations.source_message(table)


def test_route_table_fields_equal_the_legacy_reads() -> None:
    for default in (False, True):
        message = observed.route_table_message(default=default, subnet_ids=("s1",))
        table = observations.route_table(message)
        status = message.status
        legacy_default = getattr(status, "default", None) is not False
        assert table.default is legacy_default
        assert set(table.assigned_subnet_ids) == set(status.assignment.subnets)
        assert table.network_id == str(message.spec.network_id)
        assert table.fingerprint.spec_sha256 == message_digest(message.spec)

    future = observed.route_table_message(state=None)
    future.__pb2_message__.status.state = 99
    assert observations.route_table(future).state == "99"


# --- consumer equivalence --------------------------------------------------------------


@pytest.mark.parametrize("shape", sorted(ROUTE_SHAPES))
def test_route_consumers_read_the_same_values_as_the_legacy_code(shape: str) -> None:
    message = ROUTE_SHAPES[shape]()
    route = observations.route(message, retain_source=True)

    assert route.redistributed is _legacy_redistributed(message)
    assert route.next_hop_sha256 == message_digest(message.spec.next_hop)
    assert route.fingerprint.spec_sha256 == message_digest(message.spec)
    assert RouteManager._route_next_hop_allocation_id(route) == _legacy_next_hop_allocation_id(
        message
    )
    assert RouteManager._route_next_hop_label(route) == _legacy_next_hop_label(message)
    fields = _legacy_rollback(message)
    try:
        # The legacy path built the same snapshot type from these values.
        RouteRollbackSnapshot(*fields, route_target=TARGET)
    except ValueError:
        with pytest.raises(RuntimeError, match="not exactly restorable"):
            NebiusSDKRouteBackend._rollback_snapshot(route, TARGET)
    else:
        rollback = NebiusSDKRouteBackend._rollback_snapshot(route, TARGET)
        assert (
            rollback.route_id,
            rollback.resource_version,
            rollback.name,
            rollback.labels,
            rollback.description,
            rollback.prefix,
            rollback.allocation_id,
        ) == fields

    try:
        legacy = _legacy_snapshot(message)
    except RuntimeError as error:
        with pytest.raises(RuntimeError, match=str(error)):
            ordinary_route_ownership.snapshot(route)
        with pytest.raises(RuntimeError, match=str(error)):
            ordinary_route_ownership.allocation_id(route)
    else:
        current = ordinary_route_ownership.snapshot(route)
        # Journals encode snapshots as sorted-key JSON: compare the bytes too.
        assert current == legacy
        assert json.dumps(current, sort_keys=True) == json.dumps(legacy, sort_keys=True)
        assert ordinary_route_ownership.allocation_id(route) == _legacy_allocation_id(message)


@pytest.mark.parametrize("shape", sorted(ROUTE_SHAPES))
def test_copy_route_is_byte_identical_to_the_legacy_clone_construction(shape: str) -> None:
    message = ROUTE_SHAPES[shape]()
    route = observations.route(message, retain_source=True)

    prepared = network_requests.copy_route(route)
    current = prepared_message(prepared)
    legacy = _legacy_copy_route(message)

    assert prepared.sha256 == message_digest(legacy)
    assert prepared.request_type == type(legacy).__name__
    assert type(current) is type(legacy)
    assert message_bytes(current) == message_bytes(legacy)
    assert message_digest(current) == message_digest(legacy)
    # The unknown next-hop field of the exact read survives into the request.
    assert UNKNOWN_FIELD in message_bytes(current.spec.next_hop)


def test_copy_route_never_rebuilds_a_request_from_a_projection() -> None:
    with pytest.raises(ObservationSourceError):
        network_requests.copy_route(observations.route(_route()))


@pytest.mark.parametrize("shape", sorted(ROUTE_SHAPES))
def test_created_route_snapshot_equals_the_legacy_request_snapshot(shape: str) -> None:
    message = ROUTE_SHAPES[shape]()
    request = _legacy_copy_route(message)

    def legacy() -> dict:
        return {
            "id": "route-new",
            "parent_id": request.metadata.parent_id,
            "name": request.metadata.name,
            "labels": dict(request.metadata.labels),
            "spec_sha256": message_digest(request.spec),
            "destination": request.spec.destination.cidr,
            "allocation_id": _legacy_allocation_id(request),
        }

    prepared = PreparedRequest(request)
    try:
        expected = legacy()
    except RuntimeError as error:
        with pytest.raises(RuntimeError, match=str(error)):
            network_requests.created_route_snapshot(prepared, "route-new")
        with pytest.raises(RuntimeError, match=str(error)):
            network_requests.route_request_allocation_id(prepared)
        return
    assert network_requests.created_route_snapshot(prepared, "route-new") == expected
    assert network_requests.route_request_allocation_id(prepared) == _legacy_allocation_id(request)
    # It is also what the created route's own readback snapshots to.
    readback = clone_nebius_sdk_message(message)
    readback.metadata.id = "route-new"
    assert ordinary_route_ownership.snapshot(observations.route(readback)) == expected


def test_redistributed_is_read_identically_on_a_schema_without_the_route_type() -> None:
    """An older schema keeps ``RouteStatus.type`` as an unknown varint (field 3)."""
    pool = descriptor_pool.DescriptorPool()
    added: set[str] = set()

    def add(file: Any) -> None:
        if file.name in added:
            return
        added.add(file.name)
        for dependency in file.dependencies:
            add(dependency)
        proto = descriptor_pb2.FileDescriptorProto()
        file.CopyToProto(proto)
        if file.name == route_pb2.DESCRIPTOR.name:
            status = next(item for item in proto.message_type if item.name == "RouteStatus")
            kept = [field for field in status.field if field.name != "type"]
            del status.field[:]
            status.field.extend(kept)
        pool.Add(proto)

    add(route_pb2.DESCRIPTOR)
    older = message_factory.GetMessageClass(pool.FindMessageTypeByName("nebius.vpc.v1.Route"))
    assert "type" not in older.DESCRIPTOR.fields_by_name["status"].message_type.fields_by_name

    for type_wire in (b"", b"\x18\x01", b"\x18\x02", b"\x18\x07", b"\x18\x02\x18\x01"):
        status_wire = b"\x08\x0a" + type_wire
        wire = b"\x1a" + bytes([len(status_wire)]) + status_wire
        current = observations.route(vpc.Route(route_pb2.Route.FromString(wire)))
        legacy_schema = observations.route(SimpleNamespace(__pb2_message__=older.FromString(wire)))
        assert legacy_schema.redistributed is current.redistributed


def test_evidence_pages_render_the_same_json_support_exported_from_the_response() -> None:
    response = vpc.ListRoutesResponse(items=[_route(kind="redistributed")], next_page_token="n")
    page = EvidencePage.of(response)

    legacy = MessageToDict(response.__pb2_message__, preserving_proto_field_name=True)
    assert json.loads(page.document) == legacy
    assert page.next_page_token == "n" and page.truncated
    with pytest.raises(TypeError, match="generated Nebius list response"):
        EvidencePage.of(SimpleNamespace(items=[], next_page_token=""))
