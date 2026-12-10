"""Pure network requests shared by provisioning planning and execution."""

from __future__ import annotations

from typing import Any

from .mutations import MUTATIONS, clone_nebius_sdk_message


def _update_parts(resource: Any, project: str) -> tuple[Any, Any]:
    metadata = clone_nebius_sdk_message(resource.metadata)
    if not metadata.id or metadata.parent_id != project or metadata.resource_version <= 0:
        raise RuntimeError("Network update requires exact project identity and positive revision")
    return metadata, clone_nebius_sdk_message(resource.spec)


def extend_pool(pool: Any, project: str, cidr: str) -> Any:
    from nebius.api.nebius.vpc.v1 import PoolCidr, UpdatePoolRequest

    metadata, spec = _update_parts(pool, project)
    spec.cidrs = [*spec.cidrs, PoolCidr(cidr=cidr)]
    return UpdatePoolRequest(metadata=metadata, spec=spec)


def attach_table(subnet: Any, project: str, table: str) -> Any:
    from nebius.api.nebius.vpc.v1 import UpdateSubnetRequest

    if not table:
        raise RuntimeError("Subnet attachment requires an exact route table")
    metadata, spec = _update_parts(subnet, project)
    spec.route_table_id = table
    return UpdateSubnetRequest(metadata=metadata, spec=spec)


def create_subnet(project: str, name: str, network: str, cidr: str) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import (
        CreateSubnetRequest,
        IPv4PrivateSubnetPools,
        SubnetCidr,
        SubnetPool,
        SubnetSpec,
    )

    return CreateSubnetRequest(
        metadata=ResourceMetadata(name=name, parent_id=project),
        spec=SubnetSpec(
            network_id=network,
            ipv4_private_pools=IPv4PrivateSubnetPools(
                use_network_pools=False, pools=[SubnetPool(cidrs=[SubnetCidr(cidr=cidr)])]
            ),
        ),
    )


def create_table(
    project: str, name: str, network: str, *, labels: dict[str, str] | None = None
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import CreateRouteTableRequest, RouteTableSpec

    return CreateRouteTableRequest(
        metadata=ResourceMetadata(name=name, parent_id=project, labels=labels),
        spec=RouteTableSpec(network_id=network),
    )


def create_default_route(table: str) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import CreateRouteRequest, route_pb2

    return CreateRouteRequest(
        metadata=ResourceMetadata(name="default-egress", parent_id=table),
        spec=route_pb2.RouteSpec(
            destination=route_pb2.DestinationMatch(cidr="0.0.0.0/0"),
            next_hop=route_pb2.NextHop(default_egress_gateway=True),
        ),
    )


def allocation_route(
    *,
    table: str,
    name: str,
    cidr: str,
    allocation_id: str,
    labels: dict[str, str] | None = None,
    description: str | None = None,
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import AllocationNextHop, DestinationMatch, NextHop, RouteSpec

    return MUTATIONS["CreateRouteRequest"].new_request(
        metadata=ResourceMetadata(name=name, parent_id=table, labels=labels),
        spec=RouteSpec(
            destination=DestinationMatch(cidr=cidr),
            next_hop=NextHop(allocation=AllocationNextHop(id=allocation_id)),
            description=description,
        ),
    )


def copy_route(route: Any) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata

    return MUTATIONS["CreateRouteRequest"].new_request(
        metadata=ResourceMetadata(
            parent_id=route.metadata.parent_id,
            name=route.metadata.name,
            labels=dict(route.metadata.labels),
        ),
        spec=clone_nebius_sdk_message(route.spec),
    )


def subnet_update(subnet: Any) -> Any:
    return MUTATIONS["UpdateSubnetRequest"].new_request(
        metadata=clone_nebius_sdk_message(subnet.metadata),
        spec=clone_nebius_sdk_message(subnet.spec),
    )


def update_allocation_route(
    *,
    route_id: str,
    parent_id: str,
    name: str,
    resource_version: int,
    labels: dict[str, str],
    description: str,
    prefix: str,
    allocation_id: str,
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import (
        AllocationNextHop,
        DestinationMatch,
        NextHop,
        RouteSpec,
        UpdateRouteRequest,
    )

    return UpdateRouteRequest(
        metadata=ResourceMetadata(
            id=route_id,
            parent_id=parent_id,
            name=name,
            resource_version=resource_version,
            labels=dict(labels),
        ),
        spec=RouteSpec(
            description=description,
            destination=DestinationMatch(cidr=prefix),
            next_hop=NextHop(allocation=AllocationNextHop(id=allocation_id)),
        ),
    )
