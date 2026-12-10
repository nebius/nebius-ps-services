"""Generate the same simulated VPC route status on every supported SDK."""

from __future__ import annotations

from typing import Literal

from nebius.api.nebius.vpc import v1 as vpc
from nebius.api.nebius.vpc.v1 import route_pb2

_STATUS_TYPE_WIRE = {"static": b"\x18\x01", "redistributed": b"\x18\x02"}


def simulated_route_status(kind: Literal["static", "redistributed"]) -> vpc.RouteStatus:
    return vpc.RouteStatus(route_pb2.RouteStatus.FromString(_STATUS_TYPE_WIRE[kind]))


def simulated_route_is_redistributed(route: vpc.Route) -> bool:
    """Recognize the simulator's type-only status without calling production code."""
    status_wire = route.status.__pb2_message__.SerializeToString()
    return status_wire == _STATUS_TYPE_WIRE["redistributed"]


def simulated_subnet_status(
    cidr: str, *, state: vpc.SubnetStatus.State | None = None
) -> vpc.SubnetStatus:
    """Expose an effective private CIDR through the installed SDK's status schema."""
    status = vpc.SubnetStatus(state=state)
    status_pool = getattr(vpc, "SubnetStatusPool", None)
    if status_pool is None:
        status.ipv4_private_cidrs = [cidr]
    else:
        status.ipv4_private_pools = [status_pool(cidrs=[cidr])]
    return status
