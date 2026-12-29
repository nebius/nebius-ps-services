"""Immutable observations: exact conversion, detachment and legacy equivalence."""

from __future__ import annotations

import copy
import dataclasses
import json
import pickle

import pytest
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.json_format import MessageToDict
from nebius.api.nebius.vpc.v1 import allocation_pb2
from tests import legacy_provisioning, observed

from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius import observations, provisioning, support
from nebius_vpngw.nebius.allocations import create_allocation_request
from nebius_vpngw.nebius.observations import (
    InterfaceAssignment,
    ObservedAllocation,
    ProviderSource,
)

UNKNOWN_FIELD = bytes.fromhex("c03e07")  # field 1000, varint 7


def _full_allocation():
    message = observed.allocation_message(
        id="alloc-a",
        parent_id="project-a",
        name="gateway-ip",
        resource_version=5,
        labels={"b": "2", "a": "1"},
        family="ipv4_public",
        subnet_id="subnet-a",
        cidr="203.0.113.7/32",
        state="ASSIGNED",
        allocated_cidr="203.0.113.7/32",
        details_subnet_id="subnet-a",
        details_pool_id="pool-a",
        static=True,
        owner=("compute-a", "eth0"),
    )
    message.__pb2_message__.spec.MergeFromString(UNKNOWN_FIELD)
    message.__pb2_message__.status.MergeFromString(UNKNOWN_FIELD)
    return message


def _immutable(value: object) -> None:
    """Every nested value is a frozen dataclass, tuple, scalar or ProviderSource."""
    if dataclasses.is_dataclass(value):
        assert type(value).__dataclass_params__.frozen  # type: ignore[attr-defined]
        for item in dataclasses.fields(value):
            _immutable(getattr(value, item.name))
    elif isinstance(value, tuple):
        for item in value:
            _immutable(item)
    else:
        assert value is None or isinstance(value, (str, int, bool, bytes, ProviderSource))


def test_allocation_observation_is_exact_minimal_and_detached() -> None:
    message = _full_allocation()
    allocation = observations.allocation(message, retain_source=True)

    assert (allocation.id, allocation.parent_id, allocation.name) == (
        "alloc-a",
        "project-a",
        "gateway-ip",
    )
    assert allocation.labels == (("a", "1"), ("b", "2"))
    assert allocation.label("b") == "2"
    assert allocation.resource_version == 5
    assert (allocation.family, allocation.public, allocation.private) == (
        "ipv4_public",
        True,
        False,
    )
    assert allocation.requested_subnet_id == "subnet-a"
    assert allocation.requested_pool_id == ""
    assert allocation.requested_cidr == "203.0.113.7/32"
    assert (allocation.allocated_cidr, allocation.subnet_id, allocation.pool_id) == (
        "203.0.113.7/32",
        "subnet-a",
        "pool-a",
    )
    assert (allocation.state, allocation.static, allocation.assigned) == ("ASSIGNED", True, True)
    assert allocation.interface == InterfaceAssignment("compute-a", "eth0")
    assert allocation.load_balancer_id is None
    assert allocation.legacy_public_address is None
    _immutable(allocation)

    before = pickle.dumps(allocation)
    message.metadata.labels["a"] = "changed"
    message.status.assignment.network_interface.instance_id = "compute-b"
    message.spec.ipv4_public.subnet_id = "subnet-b"
    message.status.state = "DELETING"
    assert pickle.dumps(allocation) == before
    assert allocation.interface == InterfaceAssignment("compute-a", "eth0")

    with pytest.raises(dataclasses.FrozenInstanceError):
        allocation.state = "ALLOCATED"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        allocation.interface.instance_id = "x"  # type: ignore[union-attr,misc]
    with pytest.raises(AttributeError):
        allocation._source._payload = b""  # type: ignore[union-attr]
    assert "_source" not in repr(allocation) and "ProviderSource" not in repr(allocation)
    assert pickle.loads(before) == allocation
    assert copy.deepcopy(allocation) == allocation


def test_ordinary_reads_carry_no_provider_bytes() -> None:
    allocation = observations.allocation(_full_allocation())

    assert allocation._source is None
    with pytest.raises(observations.ObservationSourceError, match="without its provider"):
        observations.source_message(allocation)
    with pytest.raises(observations.ObservationSourceError, match="without its provider"):
        support.document(allocation)


def test_retained_source_keeps_the_exact_read_including_unknown_fields() -> None:
    message = _full_allocation()
    allocation = observations.allocation(message, retain_source=True)

    decoded = observations.source_message(allocation)
    assert decoded.SerializeToString(
        deterministic=True
    ) == message.__pb2_message__.SerializeToString(deterministic=True)
    assert UNKNOWN_FIELD in decoded.spec.SerializeToString()
    restored = pickle.loads(pickle.dumps(allocation._source))
    assert restored == allocation._source


@pytest.mark.parametrize(
    "change",
    [{"id": "alloc-b"}, {"parent_id": "project-b"}, {"name": "other"}, {"resource_version": 6}],
)
def test_retained_source_must_match_the_observed_identity(change) -> None:
    allocation = observations.allocation(_full_allocation(), retain_source=True)
    copied = dataclasses.replace(allocation, **change)

    assert copied._source is allocation._source
    with pytest.raises(observations.ObservationSourceError, match="differs"):
        observations.source_message(copied)
    with pytest.raises(observations.ObservationSourceError, match="differs"):
        support.document(copied)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"state": "STATE_UNSPECIFIED"}, ("STATE_UNSPECIFIED", False, None, None)),
        ({"state": 99}, ("99", False, None, None)),
        # An empty load-balancer assignment is still a provider assignment.
        ({"state": "ALLOCATED", "load_balancer_id": ""}, ("ALLOCATED", True, None, "")),
        ({"state": "ASSIGNED", "load_balancer_id": "lb"}, ("ASSIGNED", True, None, "lb")),
        (
            {"state": "ASSIGNED", "owner": ("compute", "")},
            ("ASSIGNED", True, InterfaceAssignment("compute", ""), None),
        ),
    ],
)
def test_allocation_translates_enums_and_preserves_absence(fields, expected) -> None:
    allocation = observed.allocation(family="ipv4_private", **fields)

    assert (
        allocation.state,
        allocation.assigned,
        allocation.interface,
        allocation.load_balancer_id,
    ) == expected


def test_allocation_without_ip_spec_has_no_family() -> None:
    allocation = observed.allocation(family=None)

    assert (allocation.family, allocation.public, allocation.private) == ("", False, False)
    assert allocation.requested_subnet_id == allocation.requested_pool_id == ""
    pooled = observed.allocation(family="ipv4_private", pool_id="pool-a")
    assert (pooled.requested_subnet_id, pooled.requested_pool_id) == ("", "pool-a")


@pytest.mark.parametrize("status", [True, False])
def test_provisioning_snapshot_of_an_observation_equals_the_recorded_legacy_digest(status) -> None:
    message = _full_allocation()

    assert provisioning.snapshot(
        "allocation", observations.allocation(message), status=status
    ) == legacy_provisioning.snapshot("allocation", message, status=status)


@pytest.mark.parametrize(
    ("change", "expected"),
    [(None, True), ("cidr", True), ("subnet", False), ("label", False), ("scope", False)],
)
def test_matches_on_an_observation_equals_the_legacy_comparison(change, expected) -> None:
    desired = create_allocation_request(
        "project-a", "gateway-ip", "subnet-a", public=False, labels={"role": "x"}
    )
    message = observed.allocation_message(
        id="alloc-a",
        parent_id="project-a",
        name="gateway-ip",
        labels={"role": "x"},
        family="ipv4_private",
        subnet_id="subnet-a",
    )
    if change == "cidr":
        message.spec.ipv4_private.cidr = "/32"
    elif change == "subnet":
        message.spec.ipv4_private.subnet_id = "subnet-b"
    elif change == "label":
        message.metadata.labels["role"] = "y"
    elif change == "scope":
        message.spec.ipv4_private.cidr = "/28"

    assert legacy_provisioning.matches(message, desired) is expected
    assert provisioning.matches(observations.allocation(message), desired) is expected


def _compatible_allocation(address: str):
    """An Allocation message from a schema whose public spec still has ``address``."""
    pool = descriptor_pool.DescriptorPool()
    added: set[str] = set()

    def add(file) -> None:  # dependencies first, each file once
        if file.name in added:
            return
        added.add(file.name)
        for dependency in file.dependencies:
            add(dependency)
        if file is not allocation_pb2.DESCRIPTOR:
            proto = descriptor_pb2.FileDescriptorProto()
            file.CopyToProto(proto)
            pool.Add(proto)

    add(allocation_pb2.DESCRIPTOR)
    proto = descriptor_pb2.FileDescriptorProto()
    allocation_pb2.DESCRIPTOR.CopyToProto(proto)
    public = next(item for item in proto.message_type if item.name == "IPv4PublicAllocationSpec")
    public.field.add(
        name="address",
        number=1000,
        type=descriptor_pb2.FieldDescriptorProto.TYPE_STRING,
        label=descriptor_pb2.FieldDescriptorProto.LABEL_OPTIONAL,
    )
    pool.Add(proto)
    message_class = message_factory.GetMessageClass(
        pool.FindMessageTypeByName("nebius.vpc.v1.Allocation")
    )
    message = message_class()
    message.metadata.id = "alloc-legacy"
    message.metadata.parent_id = "project-1"
    message.spec.ipv4_public.subnet_id = "subnet-1"
    message.spec.ipv4_public.address = address
    message.status.details.allocated_cidr = "198.51.100.9/32"

    class Wrapper:
        __pb2_message__ = message

    return Wrapper()


def test_legacy_public_address_is_absent_on_the_supported_sdk() -> None:
    assert "address" not in allocation_pb2.IPv4PublicAllocationSpec.DESCRIPTOR.fields_by_name
    allocation = observed.allocation(family="ipv4_public", allocated_cidr="198.51.100.9/32")
    assert allocation.legacy_public_address is None

    manager = VMManager(project_id="project-1", region="eu-north1")
    reads = []

    class Client:
        class vpc:
            @staticmethod
            def get_allocation(*, allocation_id):
                reads.append(allocation_id)
                return allocation

    manager._get_client = lambda: Client  # type: ignore[method-assign]
    assert manager.get_allocation_ip("alloc-1") == "198.51.100.9"
    assert reads == ["alloc-1"]
    assert manager._allocation_ip_from_obj(allocation) == "198.51.100.9"


def test_legacy_public_address_is_read_first_when_a_response_carries_it() -> None:
    allocation = observations.allocation(_compatible_allocation("203.0.113.44/32"))
    assert allocation.legacy_public_address == "203.0.113.44/32"
    empty = observations.allocation(_compatible_allocation(""))
    assert empty.legacy_public_address is None

    manager = VMManager(project_id="project-1", region="eu-north1")
    reads = []

    class Client:
        class vpc:
            @staticmethod
            def get_allocation(*, allocation_id):
                reads.append(allocation_id)
                return allocation

    manager._get_client = lambda: Client  # type: ignore[method-assign]
    assert manager.get_allocation_ip("alloc-legacy") == "203.0.113.44"
    assert reads == ["alloc-legacy"]
    # The legacy address keeps its precedence over the spec and status CIDRs.
    assert manager._allocation_ip_from_obj(allocation) == "203.0.113.44"
    assert manager._allocation_ip_from_obj(empty) == "198.51.100.9"


def test_support_document_equals_the_legacy_allocation_export() -> None:
    message = _full_allocation()
    legacy = MessageToDict(message.__pb2_message__, preserving_proto_field_name=True)
    details = legacy["status"].pop("details", {})
    legacy["status"]["allocation_details"] = {
        key: details[key] for key in ("allocated_cidr", "pool_id", "subnet_id") if key in details
    }

    retained = observations.allocation(message, retain_source=True)
    assert json.loads(support.document(retained)) == legacy


def test_observation_conversion_rejects_untyped_doubles() -> None:
    with pytest.raises(TypeError, match="generated Nebius message"):
        observations.allocation(object())
    assert isinstance(observed.allocation(), ObservedAllocation)
