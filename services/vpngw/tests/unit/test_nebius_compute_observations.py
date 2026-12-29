"""Compute and Disk observations: exact, detached, private, and legacy-equivalent.

Each legacy construction below is the pre-observation code path written out
against the generated message, so byte and digest equivalence is proven on the
real serializer rather than on the code under test.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import pickle

import pytest
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from nebius.api.nebius.compute.v1 import (
    IPAlias,
    PublicIPAddress,
    SecurityGroup,
    UpdateInstanceRequest,
    disk_pb2,
    instance_pb2,
    network_interface_pb2,
)
from tests import observed
from tests.unit.test_nebius_observations import _immutable

from nebius_vpngw.nebius import compute_requests, observations
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message, message_bytes, message_digest
from nebius_vpngw.nebius.observations import (
    NetworkInterface,
    NetworkInterfaceStatus,
    ObservationSourceError,
    PrivateText,
    PublicAddressSpec,
)
from nebius_vpngw.nebius.prepared import PreparedRequest, message

UNKNOWN_FIELD = bytes.fromhex("c03e07")  # field 1000, varint 7
SECRET = "#cloud-config\nprivate-bootstrap-token"


def _full_instance():
    read = observed.instance_message(
        id="compute-a",
        parent_id="project-a",
        name="gateway-0",
        resource_version=9,
        labels={"b": "2", "a": "1"},
        state="RUNNING",
        platform="cpu-d3",
        preset="4vcpu-16gb",
        boot_disk_id="disk-a",
        user_data=SECRET,
        interfaces=(
            observed.nic(
                subnet_id="subnet-a",
                allocation_id="private-a",
                address="10.0.0.5/32",
                public_allocation_id="public-a",
                public_address="203.0.113.5/32",
                static=True,
                aliases=("shared-a",),
                security_groups=("sg-a", "sg-b"),
            ),
            observed.nic(
                name="eth1",
                subnet_id="subnet-b",
                allocation_id="private-b",
                public_allocation_id="public-b",
            ),
        ),
    )
    for part in (read.__pb2_message__.metadata, read.__pb2_message__.spec):
        part.MergeFromString(UNKNOWN_FIELD)
    read.__pb2_message__.status.MergeFromString(UNKNOWN_FIELD)
    return read


def test_instance_observation_is_exact_minimal_and_detached() -> None:
    read = _full_instance()
    instance = observations.instance(read)

    assert (instance.id, instance.parent_id, instance.name) == (
        "compute-a",
        "project-a",
        "gateway-0",
    )
    assert instance.labels == (("a", "1"), ("b", "2"))
    assert instance.resource_version == 9 and instance.state == "RUNNING"
    assert (instance.platform, instance.preset, instance.boot_disk_id) == (
        "cpu-d3",
        "4vcpu-16gb",
        "disk-a",
    )
    assert instance.interfaces == (
        NetworkInterface(
            name="eth0",
            subnet_id="subnet-a",
            primary_allocation_id="private-a",
            public=PublicAddressSpec(allocation_id="public-a", static=True),
            alias_allocation_ids=("shared-a",),
            security_group_ids=("sg-a", "sg-b"),
        ),
        NetworkInterface(
            name="eth1",
            subnet_id="subnet-b",
            primary_allocation_id="private-b",
            public=PublicAddressSpec(allocation_id="public-b", static=False),
            alias_allocation_ids=(),
            security_group_ids=(),
        ),
    )
    assert instance.interface_status == (
        NetworkInterfaceStatus("eth0", "10.0.0.5/32", "private-a", "203.0.113.5/32", "public-a"),
        NetworkInterfaceStatus("eth1", "", "private-b", "", "public-b"),
    )
    assert instance.user_data is None
    assert instance.user_data_sha256 == hashlib.sha256(SECRET.encode()).hexdigest()
    assert instance.legacy_cores is None and instance.legacy_memory_gb is None
    _immutable(instance)
    with pytest.raises(dataclasses.FrozenInstanceError):
        instance.name = "changed"  # type: ignore[misc]

    before = pickle.dumps(instance)
    read.metadata.name = "renamed"
    read.spec.network_interfaces[0].subnet_id = "foreign"
    read.status.network_interfaces[0].ip_address.address = "10.9.9.9/32"
    assert pickle.dumps(instance) == before
    assert pickle.loads(before) == instance
    assert SECRET not in repr(instance) and SECRET.encode() not in before


def test_private_user_data_is_opt_in_redacted_and_never_pickled() -> None:
    read = _full_instance()
    instance = observations.instance(read, include_user_data=True)

    assert isinstance(instance.user_data, PrivateText)
    assert instance.user_data.reveal() == SECRET
    assert SECRET not in repr(instance) and SECRET not in repr(instance.user_data)
    assert SECRET not in str(instance.user_data)
    with pytest.raises(TypeError):
        pickle.dumps(instance.user_data)
    with pytest.raises(TypeError):
        pickle.dumps(instance)
    # Private data never decides equality; its digest does.
    assert instance == observations.instance(read)


@pytest.mark.parametrize("include_user_data", [False, True], ids=["redacted", "opted-in"])
def test_a_retained_compute_source_with_bootstrap_is_never_serialized(include_user_data) -> None:
    """The exact read kept for a same-read update carries the private bootstrap."""
    read = _full_instance()
    instance = observations.instance(read, retain_source=True, include_user_data=include_user_data)
    public = observations.instance(read)
    assert SECRET not in repr(instance)
    for value in (instance, instance._source):
        with pytest.raises(TypeError, match="never serialized"):
            pickle.dumps(value)
    # Copies stay in process; the public observation and same-read decoding
    # are unchanged.
    assert copy.copy(instance) == instance and copy.deepcopy(instance) == instance
    assert instance == public and pickle.loads(pickle.dumps(public)) == public
    assert observations.source_message(instance).spec.cloud_init_user_data == SECRET


def test_a_retained_compute_source_without_bootstrap_still_serializes() -> None:
    read = _full_instance()
    read.spec.cloud_init_user_data = ""
    instance = observations.instance(read, retain_source=True)
    restored = pickle.loads(pickle.dumps(instance))
    assert restored == instance and restored._source == instance._source


def test_instance_digests_equal_the_legacy_constructions() -> None:
    read = _full_instance()
    instance = observations.instance(read)

    # Former replacement_cloud.source_spec_digest.
    without_public = clone_nebius_sdk_message(read.spec)
    nics = list(without_public.network_interfaces)
    for nic in nics:
        nic.public_ip_address = None
    without_public.network_interfaces = nics
    assert instance.spec_sha256_without_public == message_digest(without_public)
    assert compute_requests.source_spec_digest(instance) == message_digest(without_public)

    # Former replacement_ha.spec_digest after its alias admission.
    without_addresses = clone_nebius_sdk_message(read.spec)
    nics = list(without_addresses.network_interfaces)
    for nic in nics:
        nic.aliases = []
        nic.public_ip_address = None
    without_addresses.network_interfaces = nics
    assert instance.spec_sha256_without_addresses == message_digest(without_addresses)

    # Former security-group proof and continuity epoch digests.
    assert instance.fingerprint.revision_metadata_sha256 == message_digest(read.metadata)
    assert instance.fingerprint.spec_sha256 == message_digest(read.spec)
    # Unknown fields reach every digest.
    assert message_bytes(read.spec).endswith(UNKNOWN_FIELD)


def test_disk_observation_is_exact_and_detached() -> None:
    read = observed.disk_message(
        id="disk-a",
        parent_id="project-a",
        name="gateway-0-boot",
        resource_version=3,
        type="NETWORK_SSD_IO_M3",
        spec_size_bytes=1 << 30,
        source_image_id="image-a",
        size_bytes=200 << 30,
        block_size_bytes=4096,
        read_write_attachment="compute-a",
        read_only_attachments=("compute-b",),
    )
    disk = observations.disk(read)
    assert (disk.id, disk.name, disk.state, disk.type) == (
        "disk-a",
        "gateway-0-boot",
        "READY",
        "NETWORK_SSD_IO_M3",
    )
    assert (disk.source_image_id, disk.size_bytes, disk.block_size_bytes) == (
        "image-a",
        200 << 30,
        4096,
    )
    assert disk.read_write_attachment == "compute-a"
    assert disk.read_only_attachments == ("compute-b",)
    assert disk.legacy_status is None
    _immutable(disk)
    before = pickle.dumps(disk)
    read.status.read_only_attachments = []
    assert pickle.dumps(disk) == before


def _compatible(root, edits, build):
    """A message from a schema that still defines the given legacy fields."""
    pool = descriptor_pool.DescriptorPool()
    added: set[str] = set()

    def add(file) -> None:
        if file.name in added:
            return
        added.add(file.name)
        for dependency in file.dependencies:
            add(dependency)
        proto = descriptor_pb2.FileDescriptorProto()
        file.CopyToProto(proto)
        for message_name, field_name, field_type in edits.get(file.name, ()):
            target = next(item for item in proto.message_type if item.name == message_name)
            target.field.add(
                name=field_name,
                number=1000 + len(target.field),
                type=field_type,
                label=descriptor_pb2.FieldDescriptorProto.LABEL_OPTIONAL,
            )
        pool.Add(proto)

    add(root.DESCRIPTOR)
    full_name = {instance_pb2: "nebius.compute.v1.Instance", disk_pb2: "nebius.compute.v1.Disk"}
    value = message_factory.GetMessageClass(pool.FindMessageTypeByName(full_name[root]))()
    build(value)

    class Wrapper:
        __pb2_message__ = value

    return Wrapper()


STRING = descriptor_pb2.FieldDescriptorProto.TYPE_STRING
INT64 = descriptor_pb2.FieldDescriptorProto.TYPE_INT64


def _legacy_instance(cores: int, address: str, disk_id: str):
    def build(value) -> None:
        value.metadata.id = "compute-legacy"
        value.metadata.parent_id = "project-a"
        value.spec.resources.platform = "cpu-e2"
        value.spec.resources.cores = cores
        value.spec.resources.memory_gb = 32
        value.spec.boot_disk.disk_id = disk_id
        nic = value.spec.network_interfaces.add(name="eth0", subnet_id="subnet-a")
        nic.public_ip_address.allocation_id = "public-a"
        nic.public_ip_address.address = address

    return _compatible(
        instance_pb2,
        {
            instance_pb2.DESCRIPTOR.name: (
                ("ResourcesSpec", "cores", INT64),
                ("ResourcesSpec", "memory_gb", INT64),
                ("AttachedDiskSpec", "disk_id", STRING),
            ),
            network_interface_pb2.DESCRIPTOR.name: (("PublicIPAddress", "address", STRING),),
        },
        build,
    )


def test_legacy_fields_are_absent_on_the_supported_sdk() -> None:
    instance = observations.instance(_full_instance())
    assert instance.legacy_cores is None and instance.legacy_memory_gb is None
    assert instance.interfaces[0].public is not None
    assert instance.interfaces[0].public.legacy_address is None
    assert observations.disk(observed.disk_message()).legacy_status is None


def test_legacy_fields_are_read_when_a_response_schema_defines_them() -> None:
    instance = observations.instance(_legacy_instance(8, "198.51.100.7/32", "disk-legacy"))
    assert (instance.legacy_cores, instance.legacy_memory_gb) == (8, 32)
    assert instance.platform == "cpu-e2" and instance.preset is None
    assert instance.boot_disk_id == "disk-legacy"
    assert instance.interfaces[0].public == PublicAddressSpec(
        allocation_id="public-a", static=False, legacy_address="198.51.100.7/32"
    )
    # A defined zero is a value, as the former getattr read returned it.
    zero = observations.instance(_legacy_instance(0, "", ""))
    assert zero.legacy_cores == 0 and zero.boot_disk_id == ""
    assert zero.interfaces[0].public is not None
    assert zero.interfaces[0].public.legacy_address is None

    def build(value) -> None:
        value.metadata.id = "disk-legacy"
        value.status.status = "ready"

    disk = observations.disk(
        _compatible(
            disk_pb2, {disk_pb2.DESCRIPTOR.name: (("DiskStatus", "status", STRING),)}, build
        )
    )
    assert disk.legacy_status == "ready"


# Each former builder: clone the read's metadata and spec, edit, then submit.
def _legacy_update(read, edit) -> bytes:
    metadata = clone_nebius_sdk_message(read.metadata)
    spec = clone_nebius_sdk_message(read.spec)
    edit(metadata, spec)
    return message_bytes(UpdateInstanceRequest(metadata=metadata, spec=spec))


def _set_nics(spec, edit) -> None:
    nics = list(spec.network_interfaces)
    edit(nics)
    spec.network_interfaces = nics


def _detach(_metadata, spec) -> None:
    def edit(nics) -> None:
        for nic in nics:
            nic.public_ip_address = None

    _set_nics(spec, edit)


def _pin(_metadata, spec) -> None:
    def edit(nics) -> None:
        nics[0].public_ip_address = PublicIPAddress(allocation_id="public-a", static=True)

    _set_nics(spec, edit)


def _attach(_metadata, spec) -> None:
    def edit(nics) -> None:
        for nic, allocation in zip(nics, ("public-x", "public-y"), strict=True):
            nic.public_ip_address = PublicIPAddress(allocation_id=allocation, static=True)

    _set_nics(spec, edit)


def _aliases(_metadata, spec) -> None:
    def edit(nics) -> None:
        for nic in nics:
            if nic.name == "eth1":
                nic.aliases = [IPAlias(allocation_id="shared-b")]

    _set_nics(spec, edit)


def _rename(metadata, _spec) -> None:
    metadata.name = "gateway-next"
    metadata.labels = {**dict(metadata.labels), "role": "candidate"}


def _groups(_metadata, spec) -> None:
    def edit(nics) -> None:
        for nic in nics:
            nic.security_groups = [
                SecurityGroup(id=value) for value in {"eth0": ("sg-c",), "eth1": ()}[nic.name]
            ]

    _set_nics(spec, edit)


@pytest.mark.parametrize(
    "build,legacy",
    [
        (lambda i: compute_requests.detach_public_addresses(i, ("public-a", "public-b")), _detach),
        (lambda i: compute_requests.pin_public_address(i, "public-a"), _pin),
        (
            lambda i: compute_requests.attach_public_addresses(i, ("public-x", "public-y")),
            _attach,
        ),
        (lambda i: compute_requests.set_interface_aliases(i, "eth1", ("shared-b",)), _aliases),
        (
            lambda i: compute_requests.rename_instance(i, "gateway-next", {"role": "candidate"}),
            _rename,
        ),
        (
            lambda i: compute_requests.update_interface_groups(i, {"eth0": ("sg-c",), "eth1": ()}),
            _groups,
        ),
    ],
    ids=["detach", "pin", "attach", "aliases", "rename", "groups"],
)
def test_update_builders_equal_the_pre_observation_bytes(build, legacy) -> None:
    read = _full_instance()
    before = message_bytes(read)
    request = build(observations.instance(read, retain_source=True))
    assert base64_bytes(request) == _legacy_update(read, legacy)
    assert message_bytes(read) == before
    assert message_bytes(message(request).spec).endswith(UNKNOWN_FIELD)


def base64_bytes(request: PreparedRequest) -> bytes:
    import base64

    return base64.b64decode(request.protobuf)


def test_request_edits_equal_the_former_clone_and_assign() -> None:
    read = _full_instance()
    current = observations.instance(read, retain_source=True)
    request = compute_requests.update_interface_groups(current, {"eth0": ("sg-c",), "eth1": ()})

    # Former attachment settlement: clone the restored request, replace groups.
    before = clone_nebius_sdk_message(message(request))
    compute_requests.set_interface_groups(before.spec, {"eth0": ("sg-a",), "eth1": ("sg-z",)})
    replaced = compute_requests.with_interface_groups(
        request, {"eth0": ("sg-a",), "eth1": ("sg-z",)}
    )
    assert base64_bytes(replaced) == message_bytes(before)

    # Former attachment retry: clone the request, restore an older revision guard.
    previous = clone_nebius_sdk_message(message(request))
    previous.metadata.resource_version = 8
    assert base64_bytes(compute_requests.at_revision(request, 8)) == message_bytes(previous)
    assert compute_requests.at_revision(request, 8).facts.resource_version == 8
    assert request.facts.resource_version == 9


def test_builders_refuse_a_projection_without_its_read() -> None:
    projection = observations.instance(_full_instance())
    with pytest.raises(ObservationSourceError):
        compute_requests.pin_public_address(projection, "public-a")
    with pytest.raises(TypeError):
        compute_requests.pin_public_address(_full_instance(), "public-a")  # type: ignore[arg-type]


def test_cloud_init_text_fails_closed_without_the_private_read() -> None:
    from nebius_vpngw.deploy.vm_ha_identity import cloud_init_text

    read = _full_instance()
    assert cloud_init_text(observations.instance(read, include_user_data=True)) == SECRET
    with pytest.raises(RuntimeError, match="without its private bootstrap"):
        cloud_init_text(observations.instance(read))


def _legacy_shared_approval(allocation_id: str, read) -> dict[str, object]:
    """The pre-observation getattr construction of the shared-allocation approval."""
    spec = read.spec
    private = spec.ipv4_private
    status = read.status
    assignment = status.assignment
    nic = assignment.network_interface if assignment is not None else None
    return {
        "allocation_id": allocation_id,
        "parent_id": str(read.metadata.parent_id or ""),
        "private_subnet_id": str(getattr(private, "subnet_id", "") or ""),
        "public_shape_present": spec.__pb2_message__.HasField("ipv4_public"),
        "resource_revision": str(read.metadata.resource_version or ""),
        "owner": (
            None
            if nic is None
            else {"compute_id": nic.instance_id, "network_interface_name": nic.name}
        ),
    }


@pytest.mark.parametrize(
    "fields",
    [
        dict(
            family="ipv4_private",
            subnet_id="subnet-a",
            owner=("compute-a", "eth0"),
            state="ASSIGNED",
        ),
        dict(family="ipv4_private", subnet_id="subnet-a", resource_version=0),
        dict(
            family="ipv4_public", owner=("compute-b", "eth0"), state="ASSIGNED", resource_version=12
        ),
    ],
    ids=["private-owned", "private-unrevised", "public-owned"],
)
def test_shared_allocation_approval_equals_the_legacy_observation(fields) -> None:
    from nebius_vpngw.deploy.vm_manager import VMManager

    read = observed.allocation_message(id="alloc-shared", parent_id="project-a", **fields)
    approval = VMManager._shared_allocation_approval("alloc-shared", observations.allocation(read))
    assert approval == _legacy_shared_approval("alloc-shared", read)


def test_member_approval_equals_the_legacy_observation() -> None:
    from nebius_vpngw.deploy.vm_manager import VMManager

    read = observed.instance_message(
        id="compute-a",
        parent_id="project-a",
        resource_version=4,
        state="STOPPED",
        boot_disk_id="disk-a",
        interfaces=(
            observed.nic(
                subnet_id="subnet-a",
                allocation_id="private-a",
                public_allocation_id="public-a",
                aliases=("shared-a",),
            ),
        ),
    )
    nic = read.spec.network_interfaces[0]
    assert VMManager._approval_member("gw-0", observations.instance(read), "203.0.113.5") == {
        "aliases": ["shared-a"],
        "boot_disk_id": "disk-a",
        "compute_id": "compute-a",
        "compute_revision": "4",
        "instance_name": "gw-0",
        "network_interface_name": nic.name,
        "parent_id": "project-a",
        "primary_allocation_id": nic.ip_address.allocation_id,
        "public_allocation_id": nic.public_ip_address.allocation_id,
        "public_ip": "203.0.113.5",
        "subnet_id": nic.subnet_id,
        "state": "stopped",
        "present": True,
    }
