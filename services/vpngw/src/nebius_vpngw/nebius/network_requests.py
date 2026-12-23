"""Pure network requests shared by provisioning planning and execution.

Every builder returns a ``PreparedRequest``; the generated message never leaves
the adapter.
"""

from __future__ import annotations

from typing import Any

from .mutations import MUTATIONS, message_digest
from .observations import ObservedPool, ObservedRoute, ObservedSubnet, source_message
from .prepared import PreparedRequest
from .prepared import message as message_of


def _read(resource: ObservedPool | ObservedSubnet | ObservedRoute) -> Any:
    """The exact retained read of one observed pool, subnet or route, as an SDK message."""
    from nebius.api.nebius.vpc.v1 import Pool, Route, Subnet

    if isinstance(resource, ObservedPool):
        return Pool(source_message(resource))
    if isinstance(resource, ObservedSubnet):
        return Subnet(source_message(resource))
    if isinstance(resource, ObservedRoute):
        return Route(source_message(resource))
    raise TypeError("Network updates require an observed pool, subnet or route")


def _update_parts(resource: ObservedPool | ObservedSubnet, project: str) -> tuple[Any, Any]:
    current = _read(resource)
    metadata = current.metadata
    if not metadata.id or metadata.parent_id != project or metadata.resource_version <= 0:
        raise RuntimeError("Network update requires exact project identity and positive revision")
    return metadata, current.spec


def extend_pool(pool: ObservedPool, project: str, cidr: str) -> PreparedRequest:
    from nebius.api.nebius.vpc.v1 import PoolCidr, UpdatePoolRequest

    metadata, spec = _update_parts(pool, project)
    spec.cidrs = [*spec.cidrs, PoolCidr(cidr=cidr)]
    return PreparedRequest(UpdatePoolRequest(metadata=metadata, spec=spec))


def attach_table(subnet: ObservedSubnet, project: str, table: str) -> PreparedRequest:
    from nebius.api.nebius.vpc.v1 import UpdateSubnetRequest

    if not table:
        raise RuntimeError("Subnet attachment requires an exact route table")
    metadata, spec = _update_parts(subnet, project)
    spec.route_table_id = table
    return PreparedRequest(UpdateSubnetRequest(metadata=metadata, spec=spec))


def create_subnet(
    project: str, name: str, network: str, cidr: str, *, route_table_id: str | None = None
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import (
        CreateSubnetRequest,
        IPv4PrivateSubnetPools,
        SubnetCidr,
        SubnetPool,
        SubnetSpec,
    )

    return PreparedRequest(
        CreateSubnetRequest(
            metadata=ResourceMetadata(name=name, parent_id=project),
            spec=SubnetSpec(
                network_id=network,
                ipv4_private_pools=IPv4PrivateSubnetPools(
                    use_network_pools=False, pools=[SubnetPool(cidrs=[SubnetCidr(cidr=cidr)])]
                ),
                route_table_id=route_table_id,
            ),
        )
    )


def create_table(
    project: str, name: str, network: str, *, labels: dict[str, str] | None = None
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import CreateRouteTableRequest, RouteTableSpec

    return PreparedRequest(
        CreateRouteTableRequest(
            metadata=ResourceMetadata(name=name, parent_id=project, labels=labels),
            spec=RouteTableSpec(network_id=network),
        )
    )


def create_default_route(table: str) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import CreateRouteRequest, route_pb2

    return PreparedRequest(
        CreateRouteRequest(
            metadata=ResourceMetadata(name="default-egress", parent_id=table),
            spec=route_pb2.RouteSpec(
                destination=route_pb2.DestinationMatch(cidr="0.0.0.0/0"),
                next_hop=route_pb2.NextHop(default_egress_gateway=True),
            ),
        )
    )


def allocation_route(
    *,
    table: str,
    name: str,
    cidr: str,
    allocation_id: str,
    labels: dict[str, str] | None = None,
    description: str | None = None,
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import AllocationNextHop, DestinationMatch, NextHop, RouteSpec

    return PreparedRequest(
        MUTATIONS["CreateRouteRequest"].new_request(
            metadata=ResourceMetadata(name=name, parent_id=table, labels=labels),
            spec=RouteSpec(
                destination=DestinationMatch(cidr=cidr),
                next_hop=NextHop(allocation=AllocationNextHop(id=allocation_id)),
                description=description,
            ),
        )
    )


def copy_route(route: ObservedRoute) -> PreparedRequest:
    """A creation of the same route, from its exact retained read."""
    from nebius.api.nebius.common.v1 import ResourceMetadata

    current = _read(route)
    return PreparedRequest(
        MUTATIONS["CreateRouteRequest"].new_request(
            metadata=ResourceMetadata(
                parent_id=current.metadata.parent_id,
                name=current.metadata.name,
                labels=dict(current.metadata.labels),
            ),
            spec=current.spec,
        )
    )


def route_in_table(
    request: PreparedRequest,
    table: str,
    *,
    name: str | None = None,
    labels: dict[str, str] | None = None,
    allocation_id: str | None = None,
) -> PreparedRequest:
    """The same route creation placed in ``table``; optionally renamed, relabelled or
    sent to another allocation."""
    created = _route_creation(request)
    created.metadata.parent_id = table
    if allocation_id is not None:
        created.spec.next_hop.allocation.id = allocation_id
    if labels is not None:
        created.metadata.labels = labels
    if name is not None:
        created.metadata.name = name
    return PreparedRequest(created)


def route_via_allocation(request: PreparedRequest, allocation_id: str) -> PreparedRequest:
    """The same route creation sending its traffic to another allocation."""
    created = _route_creation(request)
    created.spec.next_hop.allocation.id = allocation_id
    return PreparedRequest(created)


def subnet_to_table(request: PreparedRequest, table: str) -> PreparedRequest:
    """The same subnet update attaching ``table``."""
    if request.request_type != "UpdateSubnetRequest":
        raise TypeError("A table attachment applies only to a subnet update")
    edited = message_of(request)
    edited.spec.route_table_id = table
    return PreparedRequest(edited)


def delete_route(route_id: str) -> PreparedRequest:
    return PreparedRequest(MUTATIONS["DeleteRouteRequest"].new_request(id=route_id))


def route_request_allocation_id(request: PreparedRequest) -> str:
    """The allocation a route request's next hop names; ``""`` for default egress.

    The same rule as ``ordinary_route_ownership.allocation_id`` for a read.
    """
    next_hop = _route_creation(request).__pb2_message__.spec.next_hop
    if next_hop.HasField("allocation") and next_hop.allocation.id:
        return str(next_hop.allocation.id)
    if next_hop.default_egress_gateway:
        return ""
    raise RuntimeError("Route observation has an incomplete or unsupported next hop")


def _route_creation(request: PreparedRequest) -> Any:
    if not isinstance(request, PreparedRequest) or request.request_type != "CreateRouteRequest":
        raise TypeError("A route snapshot requires a prepared route creation")
    return message_of(request)


def created_route_snapshot(request: PreparedRequest, route_id: str) -> dict[str, Any]:
    """The ownership snapshot of the route ``request`` created as ``route_id``.

    It has the keys and values of ``ordinary_route_ownership.snapshot`` for the
    route's read, without reading it.
    """
    created = _route_creation(request)
    protobuf = created.__pb2_message__
    allocation_id = route_request_allocation_id(request)
    return {
        "id": route_id,
        "parent_id": protobuf.metadata.parent_id,
        "name": protobuf.metadata.name,
        "labels": dict(protobuf.metadata.labels),
        "spec_sha256": message_digest(created.spec),
        "destination": protobuf.spec.destination.cidr,
        "allocation_id": allocation_id,
    }


def subnet_update(subnet: ObservedSubnet) -> PreparedRequest:
    """The unchanged update of one exact subnet read, frozen as a plan template."""
    current = _read(subnet)
    return PreparedRequest(
        MUTATIONS["UpdateSubnetRequest"].new_request(metadata=current.metadata, spec=current.spec)
    )


def at_subnet_revision(request: PreparedRequest, subnet: ObservedSubnet) -> PreparedRequest:
    """``request`` carrying the exact current metadata of one observed subnet read."""
    if request.request_type != "UpdateSubnetRequest":
        raise TypeError("A subnet revision applies only to a subnet update")
    edited = message_of(request)
    edited.metadata = _read(subnet).metadata
    return PreparedRequest(edited)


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
) -> PreparedRequest:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import (
        AllocationNextHop,
        DestinationMatch,
        NextHop,
        RouteSpec,
        UpdateRouteRequest,
    )

    return PreparedRequest(
        UpdateRouteRequest(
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
    )
