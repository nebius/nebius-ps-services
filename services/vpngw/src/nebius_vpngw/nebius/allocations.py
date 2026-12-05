"""Nebius allocation request builders and exact inventory reads."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .mutations import MUTATIONS
from .policy import WORKSTATION_READ, ReadPolicy
from .reads import get_by_id, get_by_name_or_none, list_by_parent


def allocation_service(sdk: Any) -> Any:
    return MUTATIONS["CreateAllocationRequest"].service(sdk)


def get_allocation(
    service: Any, *, allocation_id: str, policy: ReadPolicy = WORKSTATION_READ
) -> Any:
    from nebius.api.nebius.vpc.v1 import GetAllocationRequest

    return get_by_id(
        service,
        GetAllocationRequest(id=allocation_id),
        kind="Allocation",
        expected_id=allocation_id,
        policy=policy,
    )


def find_allocation(
    service: Any, *, project_id: str, name: str, policy: ReadPolicy = WORKSTATION_READ
) -> Any | None:
    from nebius.api.nebius.vpc.v1 import GetAllocationByNameRequest

    return get_by_name_or_none(
        service,
        GetAllocationByNameRequest(parent_id=project_id, name=name),
        kind="Allocation",
        project_id=project_id,
        name=name,
        policy=policy,
    )


def list_allocations(
    service: Any,
    *,
    project_id: str,
    context: str = "Allocation",
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[Any, ...]:
    from nebius.api.nebius.vpc.v1 import ListAllocationsRequest

    return list_by_parent(
        service,
        ListAllocationsRequest,
        parent_id=project_id,
        context=context,
        policy=policy,
    )


def create_allocation_request(
    project_id: str,
    name: str,
    subnet_id: str,
    *,
    public: bool,
    cidr: str | None = None,
    labels: Mapping[str, str] | None = None,
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import (
        AllocationSpec,
        IPv4PrivateAllocationSpec,
        IPv4PublicAllocationSpec,
    )

    if not public and cidr is not None:
        raise ValueError("Primary private allocation uses its reviewed subnet allocation policy")
    if public:
        spec = AllocationSpec(ipv4_public=IPv4PublicAllocationSpec(subnet_id=subnet_id, cidr=cidr))
    else:
        spec = AllocationSpec(ipv4_private=IPv4PrivateAllocationSpec(subnet_id=subnet_id))
    return MUTATIONS["CreateAllocationRequest"].new_request(
        metadata=ResourceMetadata(name=name, parent_id=project_id, labels=dict(labels or {})),
        spec=spec,
    )


def delete_allocation_request(allocation_id: str) -> Any:
    return MUTATIONS["DeleteAllocationRequest"].new_request(id=allocation_id)
