"""Exact resource observations for an approved provisioning transaction.

Names are discovery inputs only. Every execution observation uses an ID from
the frozen predecessor or a successful creation receipt.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, TypeVar, overload

from ..nebius import provisioning
from ..nebius.errors import NebiusIdentityError
from ..nebius.observations import (
    Observed,
    ObservedAllocation,
    ObservedDisk,
    ObservedImage,
    ObservedInstance,
    ObservedNetwork,
    ObservedPool,
    ObservedRoute,
    ObservedRouteTable,
    ObservedSecurityGroup,
    ObservedSubnet,
)
from ..nebius.policy import ReadPolicy
from ..nebius.prepared import PreparedRequest
from ..nebius.services import CloudServices
from ..nebius.vpc import VPC_OBJECT_KINDS
from .vm_ha_cloud import VM_HA_EXACT_READ, vm_ha_request_kwargs

RESOURCE_KINDS = VPC_OBJECT_KINDS | {"allocation", "security-group", "disk", "compute", "image"}

# The observation each provisioning kind reads as; ``read`` enforces it.
KIND_TYPES: Mapping[str, type[Observed]] = {
    "network": ObservedNetwork,
    "pool": ObservedPool,
    "subnet": ObservedSubnet,
    "table": ObservedRouteTable,
    "route": ObservedRoute,
    "allocation": ObservedAllocation,
    "security-group": ObservedSecurityGroup,
    "disk": ObservedDisk,
    "compute": ObservedInstance,
    "image": ObservedImage,
}

_Observed = TypeVar("_Observed", bound=Observed)


def narrowed(resource: Observed, kind: type[_Observed]) -> _Observed:
    """``resource`` as the observation type its provisioning kind reads as."""
    if not isinstance(resource, kind):
        raise RuntimeError("Provisioning observation returned a different resource")
    return resource


def _policy() -> ReadPolicy:
    return ReadPolicy(request_kwargs=vm_ha_request_kwargs)


@overload
def read(
    services: CloudServices,
    kind: Literal["allocation"],
    identifier: str,
    *,
    include_user_data: bool = False,
) -> ObservedAllocation: ...


@overload
def read(
    services: CloudServices,
    kind: Literal["security-group"],
    identifier: str,
    *,
    include_user_data: bool = False,
) -> ObservedSecurityGroup: ...


@overload
def read(
    services: CloudServices,
    kind: Literal["disk"],
    identifier: str,
    *,
    include_user_data: bool = False,
) -> ObservedDisk: ...


@overload
def read(
    services: CloudServices,
    kind: Literal["compute"],
    identifier: str,
    *,
    include_user_data: bool = False,
) -> ObservedInstance: ...


@overload
def read(
    services: CloudServices,
    kind: Literal["image"],
    identifier: str,
    *,
    include_user_data: bool = False,
) -> ObservedImage: ...


@overload
def read(
    services: CloudServices, kind: str, identifier: str, *, include_user_data: bool = False
) -> Observed: ...


def read(
    services: CloudServices, kind: str, identifier: str, *, include_user_data: bool = False
) -> Observed:
    """Read one exact resource as its kind's observation; Compute may include its bootstrap."""
    if include_user_data and kind != "compute":
        raise ValueError("Only Compute has private bootstrap data")
    return narrowed(
        _read(services, kind, identifier, include_user_data), KIND_TYPES.get(kind, Observed)
    )


def _read(services: CloudServices, kind: str, identifier: str, include_user_data: bool) -> Observed:
    try:
        if kind == "allocation":
            return services.vpc.get_allocation(allocation_id=identifier, policy=VM_HA_EXACT_READ)
        if kind in VPC_OBJECT_KINDS:
            return services.vpc.get_vpc_object(kind, identifier, policy=_policy())
        if kind == "disk":
            return services.compute.get_disk(disk_id=identifier, policy=VM_HA_EXACT_READ)
        if kind == "compute":
            return services.compute.get_instance(
                instance_id=identifier, policy=VM_HA_EXACT_READ, include_user_data=include_user_data
            )
        if kind == "image":
            return services.compute.get_image(image_id=identifier, policy=VM_HA_EXACT_READ)
        if kind == "security-group":
            return services.vpc.get_security_group(group_id=identifier, policy=VM_HA_EXACT_READ)
    except NebiusIdentityError as error:
        raise RuntimeError("Provisioning observation returned a different resource") from error
    raise KeyError(kind)


def snapshot(kind: str, resource: Observed) -> dict:
    if kind not in RESOURCE_KINDS:
        raise RuntimeError("Provisioning requires an exact versioned resource observation")
    return provisioning.snapshot(kind, resource, status=kind in {"allocation", "security-group"})


@overload
def inventory(
    services: CloudServices, kind: Literal["subnet"], parent: str
) -> tuple[ObservedSubnet, ...]: ...


@overload
def inventory(
    services: CloudServices, kind: Literal["route"], parent: str
) -> tuple[ObservedRoute, ...]: ...


@overload
def inventory(services: CloudServices, kind: str, parent: str) -> tuple[Observed, ...]: ...


def inventory(services: CloudServices, kind: str, parent: str) -> tuple[Observed, ...]:
    try:
        if kind == "subnet":
            return services.vpc.list_subnets_on(
                network_id=parent,
                policy=_policy(),
                list_context="Provisioning inventory",
            )
        if kind == "route":
            return services.vpc.list_routes_in(
                route_table_id=parent,
                policy=_policy(),
                list_context="Provisioning inventory",
            )
    except NebiusIdentityError as error:
        raise RuntimeError("Provisioning inventory contains a foreign resource") from error
    raise ValueError("Unknown provisioning inventory")


def matches(resource: Observed, request: PreparedRequest) -> bool:
    """Verify submitted metadata/spec intent; operation settlement remains separate."""
    return provisioning.matches(resource, request)
