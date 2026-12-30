"""Real generated Nebius messages and their VPNGW observations for tests.

Adapter tests feed the generated messages through SDK fakes. Feature tests use
the immutable observation the adapter returns for the same message.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.observations import (
    ObservedAllocation,
    ObservedDisk,
    ObservedInstance,
    ObservedNetwork,
    ObservedPool,
    ObservedRoute,
    ObservedRouteTable,
    ObservedSecurityGroup,
    ObservedSecurityRule,
    ObservedSubnet,
)


def allocation_message(
    *,
    id: str = "alloc-1",
    parent_id: str = "project-1",
    name: str = "",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    family: str | None = "ipv4_public",
    subnet_id: str = "",
    pool_id: str = "",
    cidr: str = "",
    state: str = "ALLOCATED",
    allocated_cidr: str = "",
    details_subnet_id: str = "",
    details_pool_id: str = "",
    static: bool = False,
    owner: tuple[str, str] | None = None,
    load_balancer_id: str | None = None,
) -> Any:
    """A generated ``nebius.vpc.v1.Allocation`` with only the given fields set."""
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc.v1 import (
        Allocation,
        AllocationDetails,
        AllocationSpec,
        AllocationStatus,
        Assignment,
        IPv4PrivateAllocationSpec,
        IPv4PublicAllocationSpec,
        LoadBalancerAssignment,
        NetworkInterfaceAssignment,
    )

    spec = AllocationSpec()
    if family is not None:
        kind = IPv4PublicAllocationSpec if family == "ipv4_public" else IPv4PrivateAllocationSpec
        pool = {"subnet_id": subnet_id} if subnet_id else {"pool_id": pool_id} if pool_id else {}
        spec = AllocationSpec(**{family: kind(cidr=cidr, **pool)})
    assignment = None
    if owner is not None:
        assignment = Assignment(
            network_interface=NetworkInterfaceAssignment(instance_id=owner[0], name=owner[1])
        )
    elif load_balancer_id is not None:
        assignment = Assignment(load_balancer=LoadBalancerAssignment(id=load_balancer_id))
    status = AllocationStatus(
        state=state,
        static=static,
        details=AllocationDetails(
            allocated_cidr=allocated_cidr, subnet_id=details_subnet_id, pool_id=details_pool_id
        ),
    )
    if assignment is not None:
        status.assignment = assignment
    return Allocation(
        metadata=ResourceMetadata(
            id=id,
            parent_id=parent_id,
            name=name,
            resource_version=resource_version,
            labels=dict(labels or {}),
        ),
        spec=spec,
        status=status,
    )


def allocation(**fields: Any) -> ObservedAllocation:
    """The observation the adapter returns for :func:`allocation_message`.

    It retains its source so :func:`message_of` can give SDK fakes the same
    message; features never read that source.
    """
    return observations.allocation(allocation_message(**fields), retain_source=True)


def nic(
    *,
    name: str = "eth0",
    subnet_id: str = "subnet-1",
    allocation_id: str = "",
    address: str = "",
    public_allocation_id: str | None = None,
    public_address: str = "",
    static: bool = False,
    aliases: tuple[str, ...] = (),
    security_groups: tuple[str, ...] = (),
    status: bool = True,
) -> dict[str, Any]:
    """One single-NIC spec and, unless ``status`` is false, its status.

    ``public_allocation_id=None`` leaves the public address unset; ``""``
    sets an empty public address message.
    """
    return {
        "name": name,
        "subnet_id": subnet_id,
        "allocation_id": allocation_id,
        "address": address,
        "public_allocation_id": public_allocation_id,
        "public_address": public_address,
        "static": static,
        "aliases": tuple(aliases),
        "security_groups": tuple(security_groups),
        "status": status,
    }


def instance_message(
    *,
    id: str = "compute-1",
    parent_id: str = "project-1",
    name: str = "gateway-0",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    state: str | None = "RUNNING",
    reconciling: bool = False,
    platform: str = "cpu-d3",
    preset: str | None = "4vcpu-16gb",
    boot_disk_id: str | None = "disk-1",
    user_data: str = "",
    interfaces: tuple[dict[str, Any], ...] | None = None,
) -> Any:
    """A generated ``nebius.compute.v1.Instance`` with only the given fields set."""
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import (
        AttachedDiskSpec,
        ExistingDisk,
        Instance,
        InstanceSpec,
        InstanceStatus,
        IPAddress,
        IPAddressStatus,
        IPAlias,
        NetworkInterfaceSpec,
        NetworkInterfaceStatus,
        PublicIPAddress,
        PublicIPAddressStatus,
        ResourcesSpec,
        SecurityGroup,
    )

    nics = (nic(),) if interfaces is None else interfaces
    specs = []
    statuses = []
    for item in nics:
        spec = NetworkInterfaceSpec(
            name=item["name"],
            subnet_id=item["subnet_id"],
            ip_address=IPAddress(allocation_id=item["allocation_id"]),
            aliases=[IPAlias(allocation_id=value) for value in item["aliases"]],
            security_groups=[SecurityGroup(id=value) for value in item["security_groups"]],
        )
        if item["public_allocation_id"] is not None:
            spec.public_ip_address = PublicIPAddress(
                allocation_id=item["public_allocation_id"], static=item["static"]
            )
        specs.append(spec)
        if item["status"]:
            status = NetworkInterfaceStatus(
                name=item["name"],
                ip_address=IPAddressStatus(
                    address=item["address"], allocation_id=item["allocation_id"]
                ),
            )
            if item["public_allocation_id"] is not None or item["public_address"]:
                status.public_ip_address = PublicIPAddressStatus(
                    address=item["public_address"],
                    allocation_id=item["public_allocation_id"] or "",
                    static=item["static"],
                )
            statuses.append(status)
    resources = ResourcesSpec(platform=platform)
    if preset is not None:
        resources.preset = preset
    spec = InstanceSpec(
        resources=resources,
        network_interfaces=specs,
        cloud_init_user_data=user_data,
    )
    if boot_disk_id is not None:
        spec.boot_disk = AttachedDiskSpec(existing_disk=ExistingDisk(id=boot_disk_id))
    status = InstanceStatus(network_interfaces=statuses, reconciling=reconciling)
    if state is not None:
        status.state = state
    return Instance(
        metadata=ResourceMetadata(
            id=id,
            parent_id=parent_id,
            name=name,
            resource_version=resource_version,
            labels=dict(labels or {}),
        ),
        spec=spec,
        status=status,
    )


def instance(*, include_user_data: bool = True, **fields: Any) -> ObservedInstance:
    """The observation the adapter returns for :func:`instance_message`."""
    return observations.instance(
        instance_message(**fields), retain_source=True, include_user_data=include_user_data
    )


def disk_message(
    *,
    id: str = "disk-1",
    parent_id: str = "project-1",
    name: str = "gateway-0-boot",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    state: str | None = "READY",
    reconciling: bool = False,
    type: str | None = "NETWORK_SSD",
    spec_size_bytes: int | None = None,
    spec_source_image_id: str = "",
    source_image_id: str = "",
    size_bytes: int = 0,
    block_size_bytes: int = 0,
    read_write_attachment: str = "",
    read_only_attachments: tuple[str, ...] = (),
) -> Any:
    """A generated ``nebius.compute.v1.Disk`` with only the given fields set."""
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import Disk, DiskSpec, DiskStatus

    spec = DiskSpec(source_image_id=spec_source_image_id)
    if type is not None:
        spec.type = type
    if spec_size_bytes is not None:
        spec.size_bytes = spec_size_bytes
    status = DiskStatus(
        source_image_id=source_image_id,
        size_bytes=size_bytes,
        block_size_bytes=block_size_bytes,
        read_write_attachment=read_write_attachment,
        read_only_attachments=list(read_only_attachments),
        reconciling=reconciling,
    )
    if state is not None:
        status.state = state
    return Disk(
        metadata=ResourceMetadata(
            id=id,
            parent_id=parent_id,
            name=name,
            resource_version=resource_version,
            labels=dict(labels or {}),
        ),
        spec=spec,
        status=status,
    )


def disk(**fields: Any) -> ObservedDisk:
    """The observation the adapter returns for :func:`disk_message`."""
    return observations.disk(disk_message(**fields), retain_source=True)


def _metadata(
    id: str, parent_id: str, name: str, resource_version: int, labels: Mapping[str, str] | None
) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata

    return ResourceMetadata(
        id=id,
        parent_id=parent_id,
        name=name,
        resource_version=resource_version,
        labels=dict(labels or {}),
    )


def network_message(
    *,
    id: str = "net-1",
    parent_id: str = "project-1",
    name: str = "default-network",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    state: str | None = "READY",
    default_route_table_id: str = "",
    pool_ids: tuple[str, ...] = (),
) -> Any:
    """A generated ``nebius.vpc.v1.Network`` with only the given fields set."""
    from nebius.api.nebius.vpc.v1 import (
        IPv4PrivateNetworkPools,
        Network,
        NetworkPool,
        NetworkSpec,
        NetworkStatus,
    )

    status = NetworkStatus(default_route_table_id=default_route_table_id)
    if state is not None:
        status.state = state
    return Network(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=NetworkSpec(
            ipv4_private_pools=IPv4PrivateNetworkPools(
                pools=[NetworkPool(id=pool) for pool in pool_ids]
            )
        ),
        status=status,
    )


def network(**fields: Any) -> ObservedNetwork:
    """The observation the adapter returns for :func:`network_message`."""
    return observations.network(network_message(**fields), retain_source=True)


Cidr = str | tuple[str, str, int]


def _subnet_cidr(value: Cidr) -> Any:
    from nebius.api.nebius.vpc.v1 import SubnetCidr

    if isinstance(value, str):
        return SubnetCidr(cidr=value)
    cidr, state, max_mask_length = value
    return SubnetCidr(cidr=cidr, state=state, max_mask_length=max_mask_length)


def subnet_message(
    *,
    id: str = "subnet-1",
    parent_id: str = "project-1",
    name: str = "subnet-1",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    state: str | None = "READY",
    network_id: str = "net-1",
    cidrs: tuple[Cidr, ...] = (),
    pools: tuple[tuple[Cidr, ...], ...] | None = None,
    use_network_pools: bool = False,
    public_cidrs: tuple[Cidr, ...] | None = None,
    route_table_id: str = "",
    attached_route_table_id: str = "",
    attached_default: bool = False,
    status_pools: tuple[tuple[str, tuple[str, ...]], ...] = (),
    status_cidrs: tuple[str, ...] = (),
) -> Any:
    """A generated ``nebius.vpc.v1.Subnet``.

    ``cidrs`` is one explicit private pool; ``pools`` gives several instead.
    ``status_pools`` are reported ``(pool_id, cidrs)`` pairs.
    """
    from nebius.api.nebius.vpc.v1 import (
        IPv4PrivateSubnetPools,
        IPv4PublicSubnetPools,
        Subnet,
        SubnetAssociatedRouteTable,
        SubnetPool,
        SubnetSpec,
        SubnetStatus,
        SubnetStatusPool,
    )

    groups = pools if pools is not None else ((cidrs,) if cidrs else ())
    subnet_pools = []
    for group in groups:
        subnet_cidrs = []
        for c in group:
            subnet_cidrs.append(_subnet_cidr(c))
        subnet_pools.append(SubnetPool(cidrs=subnet_cidrs))
    spec = SubnetSpec(
        network_id=network_id,
        route_table_id=route_table_id,
        ipv4_private_pools=IPv4PrivateSubnetPools(
            use_network_pools=use_network_pools, pools=subnet_pools
        ),
    )
    if public_cidrs is not None:
        spec.ipv4_public_pools = IPv4PublicSubnetPools(
            pools=[SubnetPool(cidrs=[_subnet_cidr(c) for c in public_cidrs])]
        )
    status = SubnetStatus(
        ipv4_private_pools=[
            SubnetStatusPool(pool_id=pool_id, cidrs=list(values))
            for pool_id, values in status_pools
        ],
    )
    # The deprecated field, set on the message itself to avoid the SDK warning.
    status.__pb2_message__.ipv4_private_cidrs.extend(status_cidrs)
    if attached_route_table_id or attached_default:
        status.route_table = SubnetAssociatedRouteTable(
            id=attached_route_table_id, default=attached_default
        )
    if state is not None:
        status.state = state
    return Subnet(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=spec,
        status=status,
    )


def subnet(**fields: Any) -> ObservedSubnet:
    """The observation the adapter returns for :func:`subnet_message`."""
    return observations.subnet(subnet_message(**fields), retain_source=True)


def pool_message(
    *,
    id: str = "pool-1",
    parent_id: str = "project-1",
    name: str = "pool-1",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    state: str | None = "READY",
    cidrs: tuple[str, ...] = (),
) -> Any:
    """A generated ``nebius.vpc.v1.Pool`` with the given requested CIDRs."""
    from nebius.api.nebius.vpc.v1 import Pool, PoolCidr, PoolSpec, PoolStatus

    status = PoolStatus()
    if state is not None:
        status.state = state
    return Pool(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=PoolSpec(cidrs=[PoolCidr(cidr=cidr) for cidr in cidrs]),
        status=status,
    )


def pool(**fields: Any) -> ObservedPool:
    """The observation the adapter returns for :func:`pool_message`."""
    return observations.pool(pool_message(**fields), retain_source=True)


def route_table_message(
    *,
    id: str = "rt-1",
    parent_id: str = "project-1",
    name: str = "route-table",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    network_id: str = "net-1",
    state: str | None = "READY",
    default: bool = False,
    subnet_ids: tuple[str, ...] = (),
) -> Any:
    """A generated ``nebius.vpc.v1.RouteTable`` with only the given fields set."""
    from nebius.api.nebius.vpc.v1 import (
        RouteTable,
        RouteTableAssignment,
        RouteTableSpec,
        RouteTableStatus,
    )

    status = RouteTableStatus(
        default=default, assignment=RouteTableAssignment(subnets=list(subnet_ids))
    )
    if state is not None:
        status.state = state
    return RouteTable(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=RouteTableSpec(network_id=network_id),
        status=status,
    )


def route_table(**fields: Any) -> ObservedRouteTable:
    """The observation the adapter returns for :func:`route_table_message`."""
    return observations.route_table(route_table_message(**fields), retain_source=True)


def route_message(
    *,
    id: str = "route-1",
    parent_id: str = "rt-1",
    name: str = "route",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    destination: str = "10.0.0.0/24",
    allocation_id: str | None = "alloc-1",
    default_egress_gateway: bool = False,
    description: str = "",
    state: str | None = "READY",
    kind: str | None = None,
) -> Any:
    """A generated ``nebius.vpc.v1.Route``.

    ``kind`` is ``"static"`` or ``"redistributed"`` and sets the status type
    through the same wire bytes on every supported SDK.
    """
    from nebius.api.nebius.vpc.v1 import (
        AllocationNextHop,
        DestinationMatch,
        NextHop,
        Route,
        RouteSpec,
        RouteStatus,
    )

    next_hop = NextHop()
    if allocation_id is not None:
        next_hop.allocation = AllocationNextHop(id=allocation_id)
    if default_egress_gateway:
        next_hop.default_egress_gateway = True
    if kind is None:
        status = RouteStatus()
    else:
        from tests.route_fixtures import simulated_route_status

        status = simulated_route_status(kind)  # type: ignore[arg-type]
    if state is not None:
        status.state = state
    return Route(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=RouteSpec(
            description=description,
            destination=DestinationMatch(cidr=destination),
            next_hop=next_hop,
        ),
        status=status,
    )


def route(**fields: Any) -> ObservedRoute:
    """The observation the adapter returns for :func:`route_message`."""
    return observations.route(route_message(**fields), retain_source=True)


def security_group_message(
    *,
    id: str = "sg-1",
    parent_id: str = "project-1",
    name: str = "security-group",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    network_id: str = "net-1",
    state: str | None = "READY",
    default: bool = False,
) -> Any:
    """A generated ``nebius.vpc.v1.SecurityGroup`` with only the given fields set."""
    from nebius.api.nebius.vpc.v1 import SecurityGroup, SecurityGroupSpec, SecurityGroupStatus

    status = SecurityGroupStatus(default=default)
    if state is not None:
        status.state = state
    return SecurityGroup(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=SecurityGroupSpec(network_id=network_id),
        status=status,
    )


def security_group(**fields: Any) -> ObservedSecurityGroup:
    """The observation the adapter returns for :func:`security_group_message`."""
    return observations.security_group(security_group_message(**fields), retain_source=True)


def security_rule_message(
    *,
    id: str = "rule-1",
    parent_id: str = "sg-1",
    name: str = "security-rule",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    access: str | int | None = "ALLOW",
    protocol: str | int | None = "TCP",
    rule_type: str | int | None = "STATEFUL",
    priority: int = 0,
    ingress_ports: tuple[int, ...] | None = (22,),
    ingress_cidrs: tuple[str, ...] = (),
    egress_cidrs: tuple[str, ...] | None = None,
    state: str | None = "READY",
) -> Any:
    """A generated ``nebius.vpc.v1.SecurityRule``; an ``int`` enum may be unknown."""
    from nebius.api.nebius.vpc.v1 import (
        RuleEgress,
        RuleIngress,
        SecurityRule,
        SecurityRuleSpec,
        SecurityRuleStatus,
    )

    spec = SecurityRuleSpec(priority=priority)
    raw = spec.__pb2_message__
    for field, value in (("access", access), ("protocol", protocol), ("type", rule_type)):
        if isinstance(value, int):
            setattr(raw, field, value)
        elif value is not None:
            setattr(spec, field, value)
    if ingress_ports is not None:
        spec.ingress = RuleIngress(
            destination_ports=list(ingress_ports), source_cidrs=list(ingress_cidrs)
        )
    elif egress_cidrs is not None:
        spec.egress = RuleEgress(destination_cidrs=list(egress_cidrs))
    status = SecurityRuleStatus()
    if state is not None:
        status.state = state
    return SecurityRule(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=spec,
        status=status,
    )


def security_rule(**fields: Any) -> ObservedSecurityRule:
    """The observation the adapter returns for :func:`security_rule_message`."""
    return observations.security_rule(security_rule_message(**fields), retain_source=True)


def service_account_message(
    *,
    id: str = "service-account-1",
    parent_id: str = "project-1",
    name: str = "service-account",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    description: str = "",
) -> Any:
    """A generated ``nebius.iam.v1.ServiceAccount``."""
    from nebius.api.nebius.iam.v1 import ServiceAccount, ServiceAccountSpec

    return ServiceAccount(
        metadata=_metadata(id, parent_id, name, resource_version, labels),
        spec=ServiceAccountSpec(description=description),
    )


def group_message(
    *,
    id: str = "group-1",
    parent_id: str = "project-1",
    name: str = "group",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
) -> Any:
    """A generated ``nebius.iam.v1.Group``."""
    from nebius.api.nebius.iam.v1 import Group, GroupSpec

    return Group(
        metadata=_metadata(id, parent_id, name, resource_version, labels), spec=GroupSpec()
    )


def group_membership_message(
    *, id: str = "membership-1", parent_id: str = "group-1", member_id: str = "service-account-1"
) -> Any:
    """A generated ``nebius.iam.v1.GroupMembership``."""
    from nebius.api.nebius.iam.v1 import GroupMembership, GroupMembershipSpec

    return GroupMembership(
        metadata=_metadata(id, parent_id, "", 1, None),
        spec=GroupMembershipSpec(member_id=member_id),
    )


def access_permit_message(
    *,
    id: str = "permit-1",
    parent_id: str = "group-1",
    resource_id: str = "project-1",
    role: str = "editor",
) -> Any:
    """A generated ``nebius.iam.v1.AccessPermit``."""
    from nebius.api.nebius.iam.v1 import AccessPermit, AccessPermitSpec

    return AccessPermit(
        metadata=_metadata(id, parent_id, "", 1, None),
        spec=AccessPermitSpec(resource_id=resource_id, role=role),
    )


def authorized_key_message(
    *,
    id: str = "key-1",
    parent_id: str = "project-1",
    name: str = "key",
    resource_version: int = 1,
    labels: Mapping[str, str] | None = None,
    service_account_id: str | None = "service-account-1",
    data: str = "",
    description: str = "",
    expires_at: tuple[int, int] | None = None,
) -> Any:
    """A generated ``nebius.iam.v1.AuthPublicKey``; ``expires_at`` is (seconds, nanos)."""
    from nebius.api.nebius.iam.v1 import Account, AuthPublicKey, AuthPublicKeySpec

    spec = AuthPublicKeySpec(data=data, description=description)
    if service_account_id is not None:
        spec.account = Account(service_account=Account.ServiceAccount(id=service_account_id))
    if expires_at is not None:
        timestamp = spec.__pb2_message__.expires_at
        timestamp.SetInParent()
        timestamp.seconds, timestamp.nanos = expires_at
    return AuthPublicKey(
        metadata=_metadata(id, parent_id, name, resource_version, labels), spec=spec
    )


def image_message(
    *,
    id: str = "computeimage-1",
    parent_id: str = "project-public-images",
    name: str = "image",
    resource_version: int = 1,
    image_family: str = "ubuntu24.04-driverless",
) -> Any:
    """A generated ``nebius.compute.v1.Image``."""
    from nebius.api.nebius.compute.v1 import Image, ImageSpec

    return Image(
        metadata=_metadata(id, parent_id, name, resource_version, None),
        spec=ImageSpec(image_family=image_family),
    )


def operation_message(
    *,
    id: str = "operation-1",
    resource_id: str = "resource-1",
    status_code: int | None = None,
    request: Any = None,
) -> Any:
    """A generated ``nebius.common.v1.Operation``; ``status_code=None`` is still running."""
    from google.rpc.status_pb2 import Status  # type: ignore[import-untyped]
    from nebius.api.nebius.common.v1 import Operation

    operation = Operation(id=id, resource_id=resource_id)
    if status_code is not None:
        operation.__pb2_message__.status.CopyFrom(Status(code=status_code))
    if request is not None:
        operation.__pb2_message__.request.Pack(request.__pb2_message__)
    return operation


def message_of(observation: Any) -> Any:
    """The generated SDK wrapper for the exact read behind ``observation``.

    SDK fakes return it so the adapter converts the same message again.
    """
    import importlib

    from nebius_vpngw.nebius.observations import source_message

    protobuf = source_message(observation)
    package, _, name = protobuf.DESCRIPTOR.full_name.rpartition(".")
    wrapper = getattr(importlib.import_module("nebius.api." + package), name)
    return wrapper(protobuf)
