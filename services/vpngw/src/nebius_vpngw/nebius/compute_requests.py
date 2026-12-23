"""Build disk and single-NIC instance requests without consulting cloud or journal state."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from .mutations import MUTATIONS, clone_nebius_sdk_message, message_digest
from .observations import ObservedInstance, source_message
from .prepared import PreparedRequest, restore_summary
from .prepared import message as message_of

CREATE_DISK = MUTATIONS["CreateDiskRequest"]
DELETE_DISK = MUTATIONS["DeleteDiskRequest"]
CREATE_INSTANCE = MUTATIONS["CreateInstanceRequest"]
UPDATE_INSTANCE = MUTATIONS["UpdateInstanceRequest"]
DELETE_INSTANCE = MUTATIONS["DeleteInstanceRequest"]
START_INSTANCE = MUTATIONS["StartInstanceRequest"]
STOP_INSTANCE = MUTATIONS["StopInstanceRequest"]


def boot_disk(
    *,
    project: str,
    name: str,
    labels: dict[str, str],
    image_id: str,
    size_gib: int,
    disk_type: str,
    block_bytes: int,
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import DiskSpec

    return PreparedRequest(
        CREATE_DISK.new_request(
            metadata=ResourceMetadata(name=name, parent_id=project, labels=labels),
            spec=DiskSpec(
                source_image_id=image_id,
                size_gibibytes=size_gib,
                # The generated wrapper accepts the enum name the feature supplies.
                type=cast(Any, disk_type),
                block_size_bytes=block_bytes,
            ),
        )
    )


def static_public_ip(allocation_id: str) -> Any:
    from nebius.api.nebius.compute.v1 import PublicIPAddress

    return PublicIPAddress(allocation_id=allocation_id, static=True)


def aliases(allocation_ids: Iterable[str]) -> list[Any]:
    from nebius.api.nebius.compute.v1 import IPAlias

    return [IPAlias(allocation_id=identifier) for identifier in allocation_ids]


def security_groups(identifiers: Iterable[str]) -> list[Any]:
    from nebius.api.nebius.compute.v1 import SecurityGroup

    return [SecurityGroup(id=identifier) for identifier in identifiers]


@dataclass(frozen=True)
class NetworkInterfaceIntent:
    """One requested NIC; ``None`` allocations let the cloud assign an address."""

    name: str
    subnet_id: str | None
    public_allocation_id: str | None
    private_allocation_id: str | None
    security_group_ids: tuple[str, ...]


def _network_interface(intent: NetworkInterfaceIntent) -> Any:
    from nebius.api.nebius.compute.v1 import IPAddress, NetworkInterfaceSpec, PublicIPAddress

    public = (
        PublicIPAddress()
        if intent.public_allocation_id is None
        else static_public_ip(intent.public_allocation_id)
    )
    private = (
        IPAddress()
        if intent.private_allocation_id is None
        else IPAddress(allocation_id=intent.private_allocation_id)
    )
    return NetworkInterfaceSpec(
        name=intent.name,
        subnet_id=intent.subnet_id,
        ip_address=private,
        public_ip_address=public,
        security_groups=security_groups(intent.security_group_ids),
    )


def instance(
    *,
    project: str,
    name: str,
    platform: str,
    preset: str | None,
    disk_id: str,
    interfaces: Sequence[NetworkInterfaceIntent],
    cloud_init: str,
    labels: dict[str, str] | None = None,
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import (
        AttachedDiskSpec,
        ExistingDisk,
        InstanceSpec,
        ResourcesSpec,
    )

    return PreparedRequest(
        CREATE_INSTANCE.new_request(
            metadata=ResourceMetadata(name=name, parent_id=project, labels=labels),
            spec=InstanceSpec(
                resources=ResourcesSpec(platform=platform, preset=preset),
                boot_disk=AttachedDiskSpec(
                    attach_mode=AttachedDiskSpec.AttachMode.READ_WRITE,
                    device_id="boot",
                    existing_disk=ExistingDisk(id=disk_id),
                ),
                network_interfaces=[_network_interface(item) for item in interfaces],
                cloud_init_user_data=cloud_init,
            ),
        )
    )


def set_interface_groups(spec: Any, by_name: Mapping[str, Iterable[str]]) -> None:
    interfaces = list(spec.network_interfaces)
    for nic in interfaces:
        nic.security_groups = security_groups(by_name[nic.name])
    spec.network_interfaces = interfaces


def _current(instance: ObservedInstance) -> Any:
    """The exact retained read of one observed instance, as a fresh SDK message."""
    from nebius.api.nebius.compute.v1 import Instance

    if not isinstance(instance, ObservedInstance):
        raise TypeError("Compute updates require an observed instance")
    return Instance(source_message(instance))


def update_interface_groups(
    instance: ObservedInstance, by_name: Mapping[str, Iterable[str]]
) -> PreparedRequest:
    """Build a revision-guarded update retaining every other instance spec field."""
    current = _current(instance)
    metadata = clone_nebius_sdk_message(current.metadata)
    revision = str(metadata.resource_version)
    if not revision.isdecimal() or int(revision) <= 0:
        raise RuntimeError("Security Group update requires a positive resource version")
    spec = clone_nebius_sdk_message(current.spec)
    set_interface_groups(spec, by_name)
    unchanged = clone_nebius_sdk_message(spec)
    original_nics = {nic.name: nic for nic in current.spec.network_interfaces}
    nics = list(unchanged.network_interfaces)
    for nic in nics:
        nic.security_groups = list(original_nics[nic.name].security_groups)
    unchanged.network_interfaces = nics
    if message_digest(unchanged) != message_digest(current.spec):
        raise RuntimeError("Security Group update changed unrelated Compute fields")
    return PreparedRequest(UPDATE_INSTANCE.new_request(metadata=metadata, spec=spec))


def with_interface_groups(
    request: PreparedRequest, by_name: Mapping[str, Iterable[str]]
) -> PreparedRequest:
    """The same instance update with each named NIC's explicit groups replaced."""
    if request.request_type != "UpdateInstanceRequest":
        raise TypeError("Interface groups apply only to a Compute update")
    edited = message_of(request)
    set_interface_groups(edited.spec, by_name)
    return PreparedRequest(edited)


def at_revision(request: PreparedRequest, resource_version: int) -> PreparedRequest:
    """The same Compute update guarded by another resource revision."""
    if request.request_type != "UpdateInstanceRequest":
        raise TypeError("A revision guard applies only to a Compute update")
    edited = message_of(request)
    edited.metadata.resource_version = resource_version
    return PreparedRequest(edited)


def stop_instance(instance_id: str) -> PreparedRequest:
    return PreparedRequest(STOP_INSTANCE.new_request(id=instance_id))


def start_instance(instance_id: str) -> PreparedRequest:
    return PreparedRequest(START_INSTANCE.new_request(id=instance_id))


def delete_instance(instance_id: str) -> PreparedRequest:
    return PreparedRequest(DELETE_INSTANCE.new_request(id=instance_id))


def delete_disk(disk_id: str) -> PreparedRequest:
    return PreparedRequest(DELETE_DISK.new_request(id=disk_id))


def _instance_update(
    instance: ObservedInstance,
    edit: Callable[[Any, Any], None],
    *,
    require_positive_revision: bool = True,
) -> PreparedRequest:
    """Edit copies of one observed instance's exact read into a revision-guarded update.

    The update carries the read's own revision as its precondition. Replacement
    and repair owners also refuse a non-positive revision; a caller whose
    authority predates that rule opts out explicitly.
    """
    current = _current(instance)
    metadata = current.metadata
    spec = current.spec
    if require_positive_revision and metadata.resource_version <= 0:
        raise RuntimeError("Replacement mutation requires a positive Compute revision")
    edit(metadata, spec)
    return PreparedRequest(UPDATE_INSTANCE.new_request(metadata=metadata, spec=spec))


def detach_public_addresses(
    instance: ObservedInstance, allocation_ids: tuple[str, ...]
) -> PreparedRequest:
    """Remove the exact observed public addresses, retaining every other field."""

    def edit(_metadata: Any, spec: Any) -> None:
        interfaces = list(spec.network_interfaces)
        observed = tuple(str(nic.public_ip_address.allocation_id) for nic in interfaces)
        if observed != allocation_ids:
            raise RuntimeError("Public allocation attachment changed before cutover")
        for nic in interfaces:
            nic.public_ip_address = None
        spec.network_interfaces = interfaces

    return _instance_update(instance, edit)


def pin_public_address(instance: ObservedInstance, allocation_id: str) -> PreparedRequest:
    """Make the single NIC's observed public allocation static."""

    def edit(_metadata: Any, spec: Any) -> None:
        interfaces = list(spec.network_interfaces)
        interfaces[0].public_ip_address = static_public_ip(allocation_id)
        spec.network_interfaces = interfaces

    return _instance_update(instance, edit)


def attach_public_addresses(
    instance: ObservedInstance, allocation_ids: tuple[str, ...]
) -> PreparedRequest:
    """Attach one static public allocation to each NIC in order."""

    def edit(_metadata: Any, spec: Any) -> None:
        interfaces = list(spec.network_interfaces)
        if len(interfaces) != len(allocation_ids):
            raise RuntimeError("Candidate NIC set changed before allocation transfer")
        for nic, allocation in zip(interfaces, allocation_ids, strict=True):
            nic.public_ip_address = static_public_ip(allocation)
        spec.network_interfaces = interfaces

    return _instance_update(instance, edit)


def set_interface_aliases(
    instance: ObservedInstance,
    interface_name: str,
    allocation_ids: Iterable[str],
    *,
    require_positive_revision: bool = True,
) -> PreparedRequest:
    """Replace one named NIC's alias allocations, retaining every other field."""
    desired = tuple(allocation_ids)

    def edit(_metadata: Any, spec: Any) -> None:
        interfaces = list(spec.network_interfaces)
        for candidate in interfaces:
            if candidate.name == interface_name:
                candidate.aliases = aliases(desired)
        spec.network_interfaces = interfaces

    return _instance_update(instance, edit, require_positive_revision=require_positive_revision)


def rename_instance(
    instance: ObservedInstance, name: str, labels: Mapping[str, str]
) -> PreparedRequest:
    """Publish a new name and add ownership labels, keeping existing labels."""

    def edit(metadata: Any, _spec: Any) -> None:
        metadata.name = name
        metadata.labels = {**dict(metadata.labels), **labels}

    return _instance_update(instance, edit)


def restore_instance_update(
    request_metadata: Mapping[str, Any],
    *,
    request_sha256: str,
    user_data_source: str | None,
    current: ObservedInstance,
) -> PreparedRequest:
    """Reconstruct an approved update without journaling private bytes.

    JSON omits protobuf fields newer than the pinned SDK. Recover opaque
    metadata and specification from the same Compute identity, then restore
    their original known fields. The original binary hash must still match every
    byte; a changed or unavailable field never permits a different request.
    """
    request = message_of(restore_summary("UpdateInstanceRequest", request_metadata))
    identifier = request.metadata.id
    if not identifier or current.id != identifier:
        raise RuntimeError("Compute request reconstruction requires the same resource identity")
    source = _current(current)
    for name in ("metadata", "spec"):
        restored = clone_nebius_sdk_message(getattr(source, name))
        for item, _ in restored.__pb2_message__.ListFields():
            restored.__pb2_message__.ClearField(item.name)
        restored.__pb2_message__.MergeFrom(getattr(request, name).__pb2_message__)
        setattr(request, name, restored)
    if user_data_source:
        if user_data_source != identifier:
            raise RuntimeError("Compute request reconstruction has a different private-data source")
        request.spec.cloud_init_user_data = source.spec.cloud_init_user_data
    prepared = PreparedRequest(request)
    if prepared.sha256 != request_sha256:
        raise RuntimeError("Compute request reconstruction changed; retain the checkpoint")
    return prepared


def source_spec_digest(instance: ObservedInstance) -> str:
    """Bind every source spec field except the approved public-address pin.

    Actual public allocation identities are separately bound to authoritative
    NIC status and allocation assignment. Auto-assigned addresses can therefore
    become static before detachment without hiding any other spec change.
    """
    if not isinstance(instance, ObservedInstance):
        raise TypeError("A source binding requires an observed instance")
    return instance.spec_sha256_without_public
