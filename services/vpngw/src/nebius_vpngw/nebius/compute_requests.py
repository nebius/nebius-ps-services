"""Build disk and single-NIC instance requests without consulting cloud or journal state."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .mutations import MUTATIONS, clone_nebius_sdk_message, message_digest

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
    disk_type: Any,
    block_bytes: int,
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import DiskSpec

    return CREATE_DISK.new_request(
        metadata=ResourceMetadata(name=name, parent_id=project, labels=labels),
        spec=DiskSpec(
            source_image_id=image_id,
            size_gibibytes=size_gib,
            type=disk_type,
            block_size_bytes=block_bytes,
        ),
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


def network_interface(
    *,
    name: str,
    subnet: str | None,
    public_allocation: str | None,
    private_allocation: str | None,
    group_ids: Iterable[str],
) -> Any:
    from nebius.api.nebius.compute.v1 import IPAddress, NetworkInterfaceSpec, PublicIPAddress

    public = PublicIPAddress() if public_allocation is None else static_public_ip(public_allocation)
    private = (
        IPAddress() if private_allocation is None else IPAddress(allocation_id=private_allocation)
    )
    return NetworkInterfaceSpec(
        name=name,
        subnet_id=subnet,
        ip_address=private,
        public_ip_address=public,
        security_groups=security_groups(group_ids),
    )


def instance(
    *,
    project: str,
    name: str,
    platform: str,
    preset: Any,
    disk_id: str,
    interfaces: list[Any],
    cloud_init: str,
    labels: dict[str, str] | None = None,
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import (
        AttachedDiskSpec,
        ExistingDisk,
        InstanceSpec,
        ResourcesSpec,
    )

    return CREATE_INSTANCE.new_request(
        metadata=ResourceMetadata(name=name, parent_id=project, labels=labels),
        spec=InstanceSpec(
            resources=ResourcesSpec(platform=platform, preset=preset),
            boot_disk=AttachedDiskSpec(
                attach_mode="READ_WRITE", device_id="boot", existing_disk=ExistingDisk(id=disk_id)
            ),
            network_interfaces=interfaces,
            cloud_init_user_data=cloud_init,
        ),
    )


def stop_instance(sdk: Any, identifier: str, **options: Any) -> Any:
    return STOP_INSTANCE.submit(sdk, STOP_INSTANCE.new_request(id=identifier), **options)


def start_instance(sdk: Any, identifier: str, **options: Any) -> Any:
    return START_INSTANCE.submit(sdk, START_INSTANCE.new_request(id=identifier), **options)


def update_instance(sdk: Any, resource_metadata: Any, spec: Any, **options: Any) -> Any:
    request = UPDATE_INSTANCE.new_request(metadata=resource_metadata, spec=spec)
    return UPDATE_INSTANCE.submit(sdk, request, **options)


def set_interface_groups(spec: Any, by_name: Mapping[str, Iterable[str]]) -> None:
    interfaces = list(spec.network_interfaces)
    for nic in interfaces:
        nic.security_groups = security_groups(by_name[nic.name])
    spec.network_interfaces = interfaces


def update_interface_groups(instance: Any, by_name: Mapping[str, Iterable[str]]) -> Any:
    """Build a revision-guarded update retaining every other instance spec field."""
    metadata = clone_nebius_sdk_message(instance.metadata)
    revision = str(metadata.resource_version)
    if not revision.isdecimal() or int(revision) <= 0:
        raise RuntimeError("Security Group update requires a positive resource version")
    spec = clone_nebius_sdk_message(instance.spec)
    set_interface_groups(spec, by_name)
    unchanged = clone_nebius_sdk_message(spec)
    original_nics = {nic.name: nic for nic in instance.spec.network_interfaces}
    nics = list(unchanged.network_interfaces)
    for nic in nics:
        nic.security_groups = list(original_nics[nic.name].security_groups)
    unchanged.network_interfaces = nics
    if message_digest(unchanged) != message_digest(instance.spec):
        raise RuntimeError("Security Group update changed unrelated Compute fields")
    return UPDATE_INSTANCE.new_request(metadata=metadata, spec=spec)
