"""Exact reads of Nebius VPC objects.

Operational reads here prove resource identity or fail closed: a typed
``NOT_FOUND`` is the only thing that means "absent", and a result whose id,
name, or parent differs from what was asked for is an error, never a match.
For support diagnostics, route_evidence_page returns the provider's first page
with its continuation token.

This module depends only on sibling modules and the SDK. Callers choose
how a read is issued (bounded VM-HA request options, or a
runner that owns retries inside a deadline) through a ``ReadPolicy``; every
SDK request here goes through ``ReadPolicy.issue``, one request at a time, so
each page of a list gets fresh options. A failed single-object read is a
``NebiusReadUnavailable`` without a runner; with a runner, the runner's own
exception propagates unchanged for the caller to classify. SDK clients and
requests are imported and built inside each function so tests can monkeypatch
the SDK classes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from . import observations
from .errors import (
    NebiusIdentityError,
    NebiusReadUnavailable,
    NetworkResolutionError,
    WorkloadProjectError,
)
from .observations import (
    Observed,
    ObservedNetwork,
    ObservedPool,
    ObservedRoute,
    ObservedRouteTable,
    ObservedSubnet,
)
from .pagination import EvidencePage, collect_nebius_pages, nebius_resource_id
from .policy import WORKSTATION_READ, ReadPolicy
from .reads import (
    field_text,
    get_by_id,
    get_by_name_or_none,
    list_by_parent,
    metadata_text,
    resolve_response,
)

DEFAULT_NETWORK_NAME = "default-network"
_Observed = TypeVar("_Observed")


def exact_or_none(
    read: Callable[..., _Observed], *, policy: ReadPolicy, **identity: str
) -> _Observed | None:
    """Run one exact read; return ``None`` when the object's identity mismatched.

    The caller then raises its own message outside any handler, so no package
    error is attached to it as context.
    """

    try:
        return read(policy=policy, **identity)
    except NebiusIdentityError:
        return None


def get_network(
    sdk: Any,
    *,
    network_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedNetwork:
    """Read one network by id and prove the returned id matches.

    ``retain_source`` keeps the exact read for a support export.
    """

    from nebius.api.nebius.vpc.v1 import GetNetworkRequest, NetworkServiceClient

    return observations.network(
        get_by_id(
            NetworkServiceClient(sdk),
            GetNetworkRequest(id=network_id),
            kind="Network",
            expected_id=network_id,
            policy=policy,
        ),
        retain_source=retain_source,
    )


def get_pool(
    sdk: Any,
    *,
    pool_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedPool:
    """Read one pool by id and prove the returned id matches.

    ``retain_source`` keeps the exact read for a same-read pool update.
    """

    from nebius.api.nebius.vpc.v1 import GetPoolRequest, PoolServiceClient

    return observations.pool(
        get_by_id(
            PoolServiceClient(sdk),
            GetPoolRequest(id=pool_id),
            kind="Pool",
            expected_id=pool_id,
            policy=policy,
        ),
        retain_source=retain_source,
    )


def get_subnet(
    sdk: Any,
    *,
    subnet_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedSubnet:
    """Read one subnet by id and prove the returned id matches.

    ``retain_source`` keeps the exact read for a same-read subnet update or
    a support export.
    """

    from nebius.api.nebius.vpc.v1 import GetSubnetRequest, SubnetServiceClient

    return observations.subnet(
        get_by_id(
            SubnetServiceClient(sdk),
            GetSubnetRequest(id=subnet_id),
            kind="Subnet",
            expected_id=subnet_id,
            policy=policy,
        ),
        retain_source=retain_source,
    )


def get_route_table(
    sdk: Any,
    *,
    route_table_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedRouteTable:
    """Read one route table by id and prove the returned id matches.

    ``retain_source`` keeps the exact read for a support export.
    """

    from nebius.api.nebius.vpc.v1 import GetRouteTableRequest, RouteTableServiceClient

    return observations.route_table(
        get_by_id(
            RouteTableServiceClient(sdk),
            GetRouteTableRequest(id=route_table_id),
            kind="Route table",
            expected_id=route_table_id,
            policy=policy,
        ),
        retain_source=retain_source,
    )


def get_route(
    sdk: Any,
    *,
    route_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedRoute:
    """Read one route by id and prove the returned id matches.

    ``retain_source`` keeps the exact read for a copy or restoration.
    """

    from nebius.api.nebius.vpc.v1 import RouteServiceClient

    return read_route(
        RouteServiceClient(sdk), route_id=route_id, policy=policy, retain_source=retain_source
    )


def read_route(
    service: Any, *, route_id: str, policy: ReadPolicy, retain_source: bool = False
) -> ObservedRoute:
    from nebius.api.nebius.vpc.v1 import GetRouteRequest

    return observations.route(
        get_by_id(
            service,
            GetRouteRequest(id=route_id),
            kind="Route",
            expected_id=route_id,
            policy=policy,
        ),
        retain_source=retain_source,
    )


_VPC_OBJECT_READS: dict[str, Callable[..., Any]] = {
    "network": lambda sdk, identifier, policy: get_network(
        sdk, network_id=identifier, policy=policy
    ),
    "pool": lambda sdk, identifier, policy: get_pool(sdk, pool_id=identifier, policy=policy),
    "subnet": lambda sdk, identifier, policy: get_subnet(sdk, subnet_id=identifier, policy=policy),
    "table": lambda sdk, identifier, policy: get_route_table(
        sdk, route_table_id=identifier, policy=policy
    ),
    "route": lambda sdk, identifier, policy: get_route(sdk, route_id=identifier, policy=policy),
}

VPC_OBJECT_KINDS = frozenset(_VPC_OBJECT_READS)


def get_vpc_object(
    sdk: Any, kind: str, identifier: str, *, policy: ReadPolicy = WORKSTATION_READ
) -> Observed:
    """Read one VPC object by its provisioning kind name and id, exactly.

    ``kind`` is one of ``VPC_OBJECT_KINDS`` (``"network"``, ``"pool"``,
    ``"subnet"``, ``"table"``, ``"route"``); any other kind is a
    ``ValueError`` before any read. Same contract as ``get_network``.
    """

    try:
        reader = _VPC_OBJECT_READS[kind]
    except KeyError:
        raise ValueError("Unknown VPC object kind") from None
    return reader(sdk, identifier, policy)


def get_network_by_name(
    sdk: Any,
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> ObservedNetwork | None:
    """Read one project network by name; ``None`` when it does not exist."""

    from nebius.api.nebius.vpc.v1 import GetNetworkByNameRequest, NetworkServiceClient

    found = get_by_name_or_none(
        NetworkServiceClient(sdk),
        GetNetworkByNameRequest(parent_id=project_id, name=name),
        kind="Network",
        project_id=project_id,
        name=name,
        policy=policy,
    )
    return observations.network(found) if found is not None else None


def list_networks(
    sdk: Any,
    *,
    project_id: str,
    list_context: str = "Network",
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[ObservedNetwork, ...]:
    """Read every network in one project.

    ``list_context`` is the fixed safe label of a pagination failure's
    message (``"<label> inventory is unavailable"``); callers keep their own.
    """

    from nebius.api.nebius.vpc.v1 import ListNetworksRequest, NetworkServiceClient

    return tuple(
        observations.network(item)
        for item in list_by_parent(
            NetworkServiceClient(sdk),
            ListNetworksRequest,
            parent_id=project_id,
            context=list_context,
            policy=policy,
        )
    )


def get_subnet_by_name(
    sdk: Any,
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
    retain_source: bool = False,
) -> ObservedSubnet | None:
    """Read one project subnet by name; ``None`` when it does not exist."""

    from nebius.api.nebius.vpc.v1 import GetSubnetByNameRequest, SubnetServiceClient

    found = get_by_name_or_none(
        SubnetServiceClient(sdk),
        GetSubnetByNameRequest(parent_id=project_id, name=name),
        kind="Subnet",
        project_id=project_id,
        name=name,
        policy=policy,
    )
    return observations.subnet(found, retain_source=retain_source) if found is not None else None


def get_route_table_by_name(
    sdk: Any,
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> ObservedRouteTable | None:
    """Read one project route table by name; ``None`` when it does not exist."""

    from nebius.api.nebius.vpc.v1 import GetRouteTableByNameRequest, RouteTableServiceClient

    found = get_by_name_or_none(
        RouteTableServiceClient(sdk),
        GetRouteTableByNameRequest(parent_id=project_id, name=name),
        kind="Route table",
        project_id=project_id,
        name=name,
        policy=policy,
    )
    return observations.route_table(found) if found is not None else None


def list_subnets_on(
    sdk: Any,
    *,
    network_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    list_context: str = "Subnet",
    retain_source: bool = False,
) -> tuple[ObservedSubnet, ...]:
    """Read every subnet on one network, from any project, in listed order.

    All pages or nothing: a pagination problem is a ``NebiusPaginationError``
    whose message is ``"<list_context> inventory is unavailable"``. A listed
    subnet whose ``spec.network_id`` is not ``network_id`` is a
    ``NebiusIdentityError("Subnet", "network")``. Every page is its own
    ``policy.issue`` with fresh request options.
    """

    from nebius.api.nebius.vpc.v1 import ListSubnetsByNetworkRequest, SubnetServiceClient

    service = SubnetServiceClient(sdk)
    subnets = collect_nebius_pages(
        lambda token: policy.issue(
            lambda kwargs: resolve_response(
                service.list_by_network(
                    ListSubnetsByNetworkRequest(
                        network_id=network_id, page_size=1000, page_token=token
                    ),
                    **kwargs,
                )
            ),
            kind="Subnet",
            action="list",
            service=getattr(service, "__service_name__", None),
            resource_id=network_id,
        ),
        context=list_context,
        item_identity=nebius_resource_id,
    )
    observed = tuple(
        observations.subnet(subnet, retain_source=retain_source) for subnet in subnets
    )
    if any(subnet.network_id != network_id for subnet in observed):
        raise NebiusIdentityError("Subnet", "network")
    return observed


def list_route_tables(
    sdk: Any, *, project_id: str, page_size: int, context: str, policy: ReadPolicy
) -> tuple[ObservedRouteTable, ...]:
    from nebius.api.nebius.vpc.v1 import ListRouteTablesRequest, RouteTableServiceClient

    tables = tuple(
        observations.route_table(table)
        for table in list_by_parent(
            RouteTableServiceClient(sdk),
            ListRouteTablesRequest,
            parent_id=project_id,
            page_size=page_size,
            context=context,
            policy=policy,
        )
    )
    if any(table.parent_id != project_id for table in tables):
        raise NebiusIdentityError("Route table", "parent")
    return tables


def _route_page_reader(
    sdk: Any, route_table_id: str, page_size: int, policy: ReadPolicy
) -> Callable[[str], Any]:
    from nebius.api.nebius.vpc.v1 import ListRoutesRequest, RouteServiceClient

    service = RouteServiceClient(sdk)

    def fetch_page(token: str) -> Any:
        return policy.issue(
            lambda options: resolve_response(
                service.list(
                    ListRoutesRequest(
                        parent_id=route_table_id, page_size=page_size, page_token=token
                    ),
                    **options,
                )
            ),
            kind="Route",
            action="list",
            service=getattr(service, "__service_name__", None),
            resource_id=route_table_id,
        )

    return fetch_page


def route_evidence_page(sdk: Any, *, route_table_id: str, policy: ReadPolicy) -> EvidencePage:
    """Read the first route page with its continuation token for REQ-041 diagnostics."""
    fetch_page = _route_page_reader(sdk, route_table_id, 1000, policy)
    return EvidencePage.of(fetch_page(""))


def list_routes_in(
    sdk: Any,
    *,
    route_table_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    list_context: str = "Route",
    page_size: int = 1000,
    retain_source: bool = False,
) -> tuple[ObservedRoute, ...]:
    """Read every route of one route table, in listed order.

    All pages or nothing, as ``list_subnets_on``. A listed route whose
    ``metadata.parent_id`` is not ``route_table_id`` is a
    ``NebiusIdentityError("Route", "parent")``. Only this table is read.
    """

    routes = collect_nebius_pages(
        _route_page_reader(sdk, route_table_id, page_size, policy),
        context=list_context,
        item_identity=nebius_resource_id,
    )
    observed = tuple(observations.route(route, retain_source=retain_source) for route in routes)
    if any(route.parent_id != route_table_id for route in observed):
        raise NebiusIdentityError("Route", "parent")
    return observed


def route_table_isolated(
    subnet_id: str, *, table_is_default: bool, consumers: Iterable[str]
) -> bool:
    """The one-table-per-subnet rule (stage 4a, every mode).

    A subnet's route table is isolated when it is not the VPC default table
    and the subnet is its only consumer, whatever the table is called (a
    table created outside vpngw counts). ``consumers`` is every subnet id the
    caller proved uses the table; an empty ``subnet_id`` is never isolated.
    Pure: no reads.
    """

    return bool(subnet_id) and not table_is_default and set(consumers) == {subnet_id}


# The installed-agent capability a gateway advertises (``--agent-capabilities``)
# when its route owner observes workload subnets of other projects under the
# REQ-048 rule below. A workstation refuses to plan route effects that depend
# on such subnets against a gateway without it (version skew).
DETACHED_ROUTE_RECEIPTS_CAPABILITY = "ordinary-detached-route-receipts-v1"
CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY = "same-tenant-workload-subnets-v1"


@dataclass(frozen=True)
class Scope:
    """Which projects vpngw may act in.

    ``project_id`` is the gateway project: it must own the network, pools,
    route tables, allocations, Compute and the gateway subnet (``owns``). A
    subnet attached to the gateway VPC belongs in the inventory regardless of
    its project (``includes_subnet``), so all consumers of shared tables count.
    The operator checks selected workload projects before granting authority.
    """

    project_id: str
    additional_project_ids: tuple[str, ...] = ()

    def selects_subnet(self, subnet: ObservedSubnet) -> bool:
        """Fresh selection authority; never use this to narrow consumer inventory."""
        return self.owns(subnet) or subnet.parent_id in self.additional_project_ids

    def owns(self, resource: Observed | None) -> bool:
        """True when the observed resource's parent is this scope's project."""

        return (
            resource is not None
            and bool(self.project_id)
            and resource.parent_id == self.project_id
        )

    def includes_subnet(self, subnet: ObservedSubnet, *, network_id: str) -> bool:
        """True when the subnet belongs in this network's attachment inventory."""

        return bool(network_id) and subnet.network_id == network_id


def _read_workload_project(service: Any, project_id: str, *, policy: ReadPolicy) -> Any:
    from nebius.api.nebius.iam.v2 import GetProjectRequest

    return get_by_id(
        service,
        GetProjectRequest(id=project_id),
        kind="Project",
        expected_id=project_id,
        policy=policy,
    )


def verify_workload_tenants(
    sdk: Any, gateway_project: str, subnets: Iterable[ObservedSubnet], *, policy: ReadPolicy
) -> None:
    """Verify selected subnet owners using the operator SDK, once per distinct project."""
    from nebius.api.nebius.iam.v2 import ProjectServiceClient

    workload_projects: set[str] = set()
    for subnet in subnets:
        project = subnet.parent_id
        if not project or not gateway_project:
            raise ValueError("Cannot verify workload subnet tenant without its owning project")
        if project != gateway_project:
            workload_projects.add(project)

    if not workload_projects:
        return

    projects = ProjectServiceClient(sdk)

    def tenant_of(project: str) -> str:
        try:
            resource = _read_workload_project(projects, project, policy=policy)
        except (NebiusReadUnavailable, NebiusIdentityError) as error:
            raise RuntimeError(f"Cannot verify tenant of project {project} through IAM") from error
        tenant = metadata_text(resource, "parent_id")
        if not tenant:
            raise RuntimeError(f"IAM project {project} has no parent tenant")
        return tenant

    gateway_tenant = tenant_of(gateway_project)
    for project in sorted(workload_projects):
        if tenant_of(project) != gateway_tenant:
            raise ValueError(f"Workload project {project} belongs to a different tenant")


def verify_workload_projects(
    sdk: Any,
    *,
    gateway_project: str,
    additional_project_ids: Iterable[str],
    tenant_id: str,
    region_id: str,
    network: ObservedNetwork,
    subnets: Iterable[ObservedSubnet] | None = None,
    policy: ReadPolicy = WORKSTATION_READ,
) -> None:
    """Admit opt-in projects and exact resources in their common default region.

    Project.region is only a default for preview multi-regional projects.
    Get-by-name without a region searches that default region. Correlating its
    ID with the selected resource proves actual location without guessing from
    IDs or widening gateway runtime IAM. Called only by the operator.
    """
    from nebius.api.nebius.iam.v2 import ProjectServiceClient

    additional = frozenset(additional_project_ids)
    if not additional:
        return
    if not gateway_project or not tenant_id or not region_id:
        raise WorkloadProjectError(
            "Cross-project workloads require an exact tenant, project and region"
        )
    scope = Scope(gateway_project, tuple(sorted(additional)))
    network_id = network.id
    if not network_id or not scope.owns(network):
        raise WorkloadProjectError("Gateway VPC must belong to project_id")
    projects = ProjectServiceClient(sdk)
    for project_id in sorted({gateway_project, *additional}):
        project = _read_workload_project(projects, project_id, policy=policy)
        if metadata_text(project, "parent_id") != tenant_id:
            raise WorkloadProjectError("Workload projects must belong to the configured tenant")
        if field_text(getattr(project, "spec", None), "region") != region_id:
            raise WorkloadProjectError(
                "Workload projects must use the configured common default region"
            )
    regional_network = get_network_by_name(
        sdk,
        project_id=gateway_project,
        name=network.name,
        policy=policy,
    )
    if regional_network is None or regional_network.id != network.id:
        raise WorkloadProjectError("Gateway VPC is not in the configured region")
    if subnets is None:
        subnets = tuple(
            s
            for s in list_subnets_on(
                sdk,
                network_id=network_id,
                policy=policy,
                list_context="Cross-project workload preflight",
            )
            if scope.selects_subnet(s)
        )
    for subnet in subnets:
        if not scope.selects_subnet(subnet) or subnet.network_id != network.id:
            raise WorkloadProjectError("Workload subnet is outside the configured projects or VPC")
        if scope.owns(subnet):
            continue
        regional_subnet = get_subnet_by_name(
            sdk, project_id=subnet.parent_id, name=subnet.name, policy=policy
        )
        if regional_subnet is None or regional_subnet.id != subnet.id:
            raise WorkloadProjectError("Workload subnet is not in the configured region")


@dataclass(frozen=True)
class VpcObservation:
    """One fresh, frozen read of a VPC's subnets for one command or one agent tick.

    Built per call by ``observe_vpc_subnets`` and never cached or reused
    across commands or ticks (REQ-009): a later decision reads again.
    ``subnets`` is every subnet on the VPC, from any project, as listed;
    callers narrow it with ``subnets_in(scope)``.
    """

    network_id: str
    subnets: tuple[ObservedSubnet, ...]

    def subnets_in(self, scope: Scope) -> tuple[ObservedSubnet, ...]:
        """The subnets ``scope`` includes on this VPC, any project, in listed order."""

        return tuple(
            subnet
            for subnet in self.subnets
            if scope.includes_subnet(subnet, network_id=self.network_id)
        )

    def effective_route_table_id(
        self, subnet: ObservedSubnet, *, default_route_table_id: str
    ) -> str:
        """The route table a subnet uses, or a ``NebiusIdentityError`` while that is unsettled.

        Ordinary route discovery uses ``status.route_table.id`` or the VPC
        default; this adds a fail-closed check on ``spec.route_table_id``, the
        table the subnet has been asked to use:

        - status and spec both set and different: the attachment is settling,
          so the answer is unknown (``NebiusIdentityError("Subnet",
          "route-table")``);
        - status set (spec empty or equal): that table;
        - status empty and spec set: the attachment has not landed yet, the
          same error;
        - both empty: ``default_route_table_id``, which must be non-empty,
          else the same error.
        """

        status_table = subnet.attached_route_table_id
        spec_table = subnet.route_table_id
        if spec_table and spec_table != status_table:
            raise NebiusIdentityError("Subnet", "route-table")
        if status_table:
            return status_table
        if not default_route_table_id:
            raise NebiusIdentityError("Subnet", "route-table")
        return default_route_table_id

    def route_table_consumers(
        self, route_table_id: str, *, default_route_table_id: str
    ) -> frozenset[str]:
        """Ids of every subnet on the VPC, any project, whose effective table is this one.

        Not narrowed by any scope: a table is shared if any subnet uses it.
        Every subnet on the VPC is evaluated, so one subnet whose route table
        is unsettled (``effective_route_table_id`` raises) makes the whole
        answer fail closed, even when that subnet is in another project or
        would not have used this table. A consuming subnet without an id is a
        ``NebiusIdentityError("Subnet", "id-missing")``, never silently left
        out. An empty ``route_table_id`` is a ``ValueError``.
        """

        if not route_table_id:
            raise ValueError("route_table_id is required")
        consumers: set[str] = set()
        for subnet in self.subnets:
            effective = self.effective_route_table_id(
                subnet, default_route_table_id=default_route_table_id
            )
            if effective != route_table_id:
                continue
            if not subnet.id:
                raise NebiusIdentityError("Subnet", "id-missing")
            consumers.add(subnet.id)
        return frozenset(consumers)

    def route_table_isolated_for(
        self, subnet: ObservedSubnet, *, scope: Scope, default_route_table_id: str
    ) -> bool:
        """``route_table_isolated`` for ``subnet``'s effective table, from this observation.

        ``table_is_default`` is whether that table is the VPC default
        (``default_route_table_id``). The consumers are the subnets ``scope``
        includes whose effective table is the same one: every subnet attached
        to the VPC, of any project (REQ-048). An unsettled attachment of any
        in-scope subnet, or a consuming subnet without an id, raises
        ``NebiusIdentityError`` as ``effective_route_table_id`` and
        ``route_table_consumers`` do. No further reads.
        """

        table = self.effective_route_table_id(subnet, default_route_table_id=default_route_table_id)
        consumers: set[str] = set()
        for candidate in self.subnets_in(scope):
            effective = self.effective_route_table_id(
                candidate, default_route_table_id=default_route_table_id
            )
            if effective != table:
                continue
            if not candidate.id:
                raise NebiusIdentityError("Subnet", "id-missing")
            consumers.add(candidate.id)
        return route_table_isolated(
            subnet.id,
            table_is_default=bool(default_route_table_id) and table == default_route_table_id,
            consumers=consumers,
        )


def observe_vpc_subnets(
    sdk: Any,
    *,
    network_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    list_context: str = "Subnet",
    retain_source: bool = False,
) -> VpcObservation:
    """Read a fresh ``VpcObservation`` of one VPC: every subnet on it, any project.

    One ``list_subnets_on`` read and nothing else (no route table or route
    reads); its errors propagate unchanged. ``retain_source`` keeps each
    exact read for a same-read subnet update.
    """

    return VpcObservation(
        network_id=network_id,
        subnets=list_subnets_on(
            sdk,
            network_id=network_id,
            policy=policy,
            list_context=list_context,
            retain_source=retain_source,
        ),
    )


@dataclass(frozen=True)
class NetworkSelection:
    """The one network a gateway uses, as read and checked."""

    network: ObservedNetwork
    network_id: str
    name: str
    source: Literal["explicit", "default-network", "only-network"]


def _listed_network_name(network: ObservedNetwork) -> str:
    return network.name or "unknown"


def _selection(
    network: ObservedNetwork,
    *,
    project_id: str,
    source: Literal["explicit", "default-network", "only-network"],
) -> NetworkSelection:
    network_id = network.id
    if not network_id:
        raise NetworkResolutionError("missing-id", source=source)
    if network.parent_id != project_id:
        raise NetworkResolutionError("foreign-project", source=source, network_id=network_id)
    return NetworkSelection(
        network=network,
        network_id=network_id,
        name=network.name,
        source=source,
    )


def _require_gateway_subnet_in(
    sdk: Any,
    selection: NetworkSelection,
    *,
    project_id: str,
    subnet_name: str,
    policy: ReadPolicy,
) -> None:
    try:
        subnet = get_subnet_by_name(sdk, project_id=project_id, name=subnet_name, policy=policy)
    except NebiusIdentityError as error:
        raise NetworkResolutionError("gateway-subnet-inexact") from error
    except NebiusReadUnavailable as error:
        raise NetworkResolutionError("gateway-subnet-unavailable") from error
    if subnet is None:
        return
    subnet_network_id = subnet.network_id
    if subnet_network_id != selection.network_id:
        raise NetworkResolutionError("gateway-subnet-elsewhere", network_id=subnet_network_id)


def resolve_gateway_network(
    sdk: Any,
    *,
    project_id: str,
    network_id: str | None,
    gateway_subnet_name: str | None = None,
    list_context: str = "Network",
    policy: ReadPolicy = WORKSTATION_READ,
) -> NetworkSelection:
    """Select the gateway network in REQ-009's order, or fail closed.

    An explicit ``network_id`` is read and must be exact. Without one,
    ``default-network`` wins, then the project's only network; none or
    several is an error, never a guess. The selected network must have an
    id and belong to ``project_id``.

    When ``gateway_subnet_name`` is given on the implicit path, an existing
    subnet of that name must already sit in the selected network (the D1
    fail-closed rule): selection never follows the subnet to another VPC.

    Every failure is a ``NetworkResolutionError`` whose ``reason`` callers
    map to their own messages, except these, which propagate unchanged:
    ``NebiusPaginationError`` from the network list (its message is
    ``"<list_context> inventory is unavailable"``), ``TimeoutError`` (an
    expired deadline), and, under a runner policy, whatever the runner raises
    for a failed read.
    """

    if network_id:
        try:
            network = get_network(sdk, network_id=network_id, policy=policy)
        except NebiusIdentityError as error:
            if error.field == "id-missing":
                raise NetworkResolutionError("missing-id", source="explicit") from error
            raise NetworkResolutionError("explicit-inexact", source="explicit") from error
        except NebiusReadUnavailable as error:
            raise NetworkResolutionError("explicit-unreadable", source="explicit") from error
        return _selection(network, project_id=project_id, source="explicit")

    try:
        default = get_network_by_name(
            sdk, project_id=project_id, name=DEFAULT_NETWORK_NAME, policy=policy
        )
    except NebiusIdentityError as error:
        if error.field == "id-missing":
            raise NetworkResolutionError("missing-id", source="default-network") from error
        if error.field == "parent":
            raise NetworkResolutionError("foreign-project", source="default-network") from error
        raise NetworkResolutionError("default-inexact", source="default-network") from error
    except NebiusReadUnavailable as error:
        raise NetworkResolutionError("default-unavailable", source="default-network") from error

    if default is not None:
        selection = _selection(default, project_id=project_id, source="default-network")
    else:
        networks = list_networks(
            sdk, project_id=project_id, list_context=list_context, policy=policy
        )
        if not networks:
            raise NetworkResolutionError("no-networks")
        if len(networks) > 1:
            raise NetworkResolutionError(
                "ambiguous",
                names=tuple(sorted(_listed_network_name(network) for network in networks)),
            )
        selection = _selection(networks[0], project_id=project_id, source="only-network")

    if gateway_subnet_name is not None:
        _require_gateway_subnet_in(
            sdk,
            selection,
            project_id=project_id,
            subnet_name=gateway_subnet_name,
            policy=policy,
        )
    return selection


def other_network_names(
    sdk: Any,
    *,
    project_id: str,
    selected_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[str, ...]:
    """Name every other network in the project, for the D1 selection warning."""

    return tuple(
        sorted(
            _listed_network_name(network)
            for network in list_networks(sdk, project_id=project_id, policy=policy)
            if network.id != selected_id
        )
    )
