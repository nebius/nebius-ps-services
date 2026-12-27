"""Exact reads of Nebius VPC objects.

Every read here either proves an object's identity or fails closed: a typed
``NOT_FOUND`` is the only thing that means "absent", and a result whose id,
name, or parent differs from what was asked for is an error, never a match.

Layering: this package must not import ``nebius_vpngw.deploy``, ``agent``,
``cli`` or any other vpngw module except ``nebius_vpngw.nebius_pagination``.
Callers choose how a read is issued (bounded VM-HA request options, or a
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
from typing import Any, Literal

from ..nebius_pagination import collect_nebius_pages, nebius_resource_id
from .errors import (
    NebiusIdentityError,
    NebiusReadUnavailable,
    NetworkResolutionError,
    WorkloadProjectError,
    nebius_request_error_code_is,
)
from .policy import WORKSTATION_READ, ReadPolicy

DEFAULT_NETWORK_NAME = "default-network"


def exact_or_none(
    read: Callable[..., Any], sdk: Any, *, policy: ReadPolicy, **identity: str
) -> Any:
    """Run one exact read; return ``None`` when the object's identity mismatched.

    The caller then raises its own message outside any handler, so no package
    error is attached to it as context.
    """

    try:
        return read(sdk, policy=policy, **identity)
    except NebiusIdentityError:
        return None


def _text(owner: Any, field: str) -> str:
    return str(getattr(owner, field, "") or "")


def _metadata_text(resource: Any, field: str) -> str:
    return _text(getattr(resource, "metadata", None), field)


def _resolved(value: Any) -> Any:
    """Wait for an SDK request, so a policy runner's attempt covers the whole RPC.

    List pages are fetched as ``policy.issue(lambda kwargs:
    _resolved(service.list(..., **kwargs)))`` written inline in each
    ``collect_nebius_pages`` call (the pagination audit requires the SDK list
    call to sit lexically inside it): one ``issue`` per page, so every page
    gets fresh request options.
    """

    wait = getattr(value, "wait", None)
    return wait() if callable(wait) else value


def get_by_id(
    service: Any,
    request: Any,
    *,
    kind: str,
    expected_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any:
    """Read one object by id; it must come back with that same id.

    Without a runner, every failure, ``NOT_FOUND`` included, raises
    ``NebiusReadUnavailable``: a caller that holds an id cannot treat its
    absence as an answer. ``TimeoutError`` propagates unwrapped: it means the
    caller's own deadline (a ``ReadPolicy`` budget) expired, not that the read
    failed. With a runner, everything the runner raises propagates unwrapped:
    the runner is the error authority (it already retried what it treats as
    transient and raised ``TimeoutError`` when its deadline ran out), and its
    caller classifies the rest, for example by SDK ``RequestError`` code.
    Either way an object that does come back with another id is a
    ``NebiusIdentityError``. The id is ``metadata.id`` only, never a top-level
    ``id``.
    """

    try:
        resource = policy.issue(lambda kwargs: service.get(request, **kwargs).wait())
    except TimeoutError:
        raise
    except Exception as error:
        if policy.runner is not None:
            raise
        raise NebiusReadUnavailable(kind, cause=error) from error
    returned_id = _metadata_text(resource, "id")
    if not returned_id:
        raise NebiusIdentityError(kind, "id-missing")
    if returned_id != expected_id:
        raise NebiusIdentityError(kind, "id")
    return resource


def get_by_name_or_none(
    service: Any,
    request: Any,
    *,
    kind: str,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any | None:
    """Read one object by name; ``None`` only for a typed ``NOT_FOUND``.

    A found object must have a non-empty id, the requested name, and the
    requested project as its parent; ``NebiusIdentityError.field`` says which
    check failed (checked in that order: id, name, parent). The id is
    ``metadata.id`` only. ``TimeoutError`` (an expired caller deadline)
    propagates unwrapped, and so does any other failure a runner raises, as in
    ``get_by_id``; a typed ``NOT_FOUND`` is ``None`` with or without a runner.
    """

    try:
        resource = policy.issue(lambda kwargs: service.get_by_name(request, **kwargs).wait())
    except TimeoutError:
        raise
    except Exception as error:
        if nebius_request_error_code_is(error, "NOT_FOUND"):
            return None
        if policy.runner is not None:
            raise
        raise NebiusReadUnavailable(kind, cause=error) from error
    if not _metadata_text(resource, "id"):
        raise NebiusIdentityError(kind, "id-missing")
    if _metadata_text(resource, "name") != name:
        raise NebiusIdentityError(kind, "name")
    if _metadata_text(resource, "parent_id") != project_id:
        raise NebiusIdentityError(kind, "parent")
    return resource


def list_in_project(
    service: Any,
    request_type: Any,
    *,
    project_id: str,
    context: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[Any, ...]:
    """Read every page of one project's collection, or fail without a partial result.

    ``context`` is a fixed safe label (for example ``"Network"``); pagination
    problems surface as ``NebiusPaginationError``. Every page is its own
    ``policy.issue``, so request options are read again for every page and a
    per-request deadline shrinks as the pages go by.
    """

    return tuple(
        collect_nebius_pages(
            lambda token: policy.issue(
                lambda kwargs: _resolved(
                    service.list(
                        request_type(parent_id=project_id, page_size=1000, page_token=token),
                        **kwargs,
                    )
                )
            ),
            context=context,
            item_identity=nebius_resource_id,
        )
    )


def get_network(
    sdk: Any,
    *,
    network_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any:
    """Read one network by id and prove the returned id matches."""

    from nebius.api.nebius.vpc.v1 import GetNetworkRequest, NetworkServiceClient

    return get_by_id(
        NetworkServiceClient(sdk),
        GetNetworkRequest(id=network_id),
        kind="Network",
        expected_id=network_id,
        policy=policy,
    )


def get_pool(sdk: Any, *, pool_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    """Read one pool by id and prove the returned id matches."""

    from nebius.api.nebius.vpc.v1 import GetPoolRequest, PoolServiceClient

    return get_by_id(
        PoolServiceClient(sdk),
        GetPoolRequest(id=pool_id),
        kind="Pool",
        expected_id=pool_id,
        policy=policy,
    )


def get_subnet(sdk: Any, *, subnet_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    """Read one subnet by id and prove the returned id matches."""

    from nebius.api.nebius.vpc.v1 import GetSubnetRequest, SubnetServiceClient

    return get_by_id(
        SubnetServiceClient(sdk),
        GetSubnetRequest(id=subnet_id),
        kind="Subnet",
        expected_id=subnet_id,
        policy=policy,
    )


def get_route_table(sdk: Any, *, route_table_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    """Read one route table by id and prove the returned id matches."""

    from nebius.api.nebius.vpc.v1 import GetRouteTableRequest, RouteTableServiceClient

    return get_by_id(
        RouteTableServiceClient(sdk),
        GetRouteTableRequest(id=route_table_id),
        kind="Route table",
        expected_id=route_table_id,
        policy=policy,
    )


def get_route(sdk: Any, *, route_id: str, policy: ReadPolicy = WORKSTATION_READ) -> Any:
    """Read one route by id and prove the returned id matches."""

    from nebius.api.nebius.vpc.v1 import GetRouteRequest, RouteServiceClient

    return get_by_id(
        RouteServiceClient(sdk),
        GetRouteRequest(id=route_id),
        kind="Route",
        expected_id=route_id,
        policy=policy,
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
) -> Any:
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
) -> Any | None:
    """Read one project network by name; ``None`` when it does not exist."""

    from nebius.api.nebius.vpc.v1 import GetNetworkByNameRequest, NetworkServiceClient

    return get_by_name_or_none(
        NetworkServiceClient(sdk),
        GetNetworkByNameRequest(parent_id=project_id, name=name),
        kind="Network",
        project_id=project_id,
        name=name,
        policy=policy,
    )


def list_networks(
    sdk: Any,
    *,
    project_id: str,
    list_context: str = "Network",
    policy: ReadPolicy = WORKSTATION_READ,
) -> tuple[Any, ...]:
    """Read every network in one project.

    ``list_context`` is the fixed safe label of a pagination failure's
    message (``"<label> inventory is unavailable"``); callers keep their own.
    """

    from nebius.api.nebius.vpc.v1 import ListNetworksRequest, NetworkServiceClient

    return list_in_project(
        NetworkServiceClient(sdk),
        ListNetworksRequest,
        project_id=project_id,
        context=list_context,
        policy=policy,
    )


def get_subnet_by_name(
    sdk: Any,
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any | None:
    """Read one project subnet by name; ``None`` when it does not exist."""

    from nebius.api.nebius.vpc.v1 import GetSubnetByNameRequest, SubnetServiceClient

    return get_by_name_or_none(
        SubnetServiceClient(sdk),
        GetSubnetByNameRequest(parent_id=project_id, name=name),
        kind="Subnet",
        project_id=project_id,
        name=name,
        policy=policy,
    )


def get_route_table_by_name(
    sdk: Any,
    *,
    project_id: str,
    name: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any | None:
    """Read one project route table by name; ``None`` when it does not exist."""

    from nebius.api.nebius.vpc.v1 import GetRouteTableByNameRequest, RouteTableServiceClient

    return get_by_name_or_none(
        RouteTableServiceClient(sdk),
        GetRouteTableByNameRequest(parent_id=project_id, name=name),
        kind="Route table",
        project_id=project_id,
        name=name,
        policy=policy,
    )


def list_subnets_on(
    sdk: Any,
    *,
    network_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    list_context: str = "Subnet",
) -> tuple[Any, ...]:
    """Read every subnet on one network, from any project, in listed order.

    All pages or nothing: a pagination problem is a ``NebiusPaginationError``
    whose message is ``"<list_context> inventory is unavailable"``. A listed
    subnet whose ``spec.network_id`` is not ``network_id`` is a
    ``NebiusIdentityError("Subnet", "network")``. Every page is its own
    ``policy.issue`` with fresh request options.
    """

    from nebius.api.nebius.vpc.v1 import ListSubnetsByNetworkRequest, SubnetServiceClient

    service = SubnetServiceClient(sdk)
    subnets = tuple(
        collect_nebius_pages(
            lambda token: policy.issue(
                lambda kwargs: _resolved(
                    service.list_by_network(
                        ListSubnetsByNetworkRequest(
                            network_id=network_id, page_size=1000, page_token=token
                        ),
                        **kwargs,
                    )
                )
            ),
            context=list_context,
            item_identity=nebius_resource_id,
        )
    )
    for subnet in subnets:
        if _subnet_network_id(subnet) != network_id:
            raise NebiusIdentityError("Subnet", "network")
    return subnets


def list_routes_in(
    sdk: Any,
    *,
    route_table_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    list_context: str = "Route",
) -> tuple[Any, ...]:
    """Read every route of one route table, in listed order.

    All pages or nothing, as ``list_subnets_on``. A listed route whose
    ``metadata.parent_id`` is not ``route_table_id`` is a
    ``NebiusIdentityError("Route", "parent")``. Only this table is read.
    """

    from nebius.api.nebius.vpc.v1 import ListRoutesRequest, RouteServiceClient

    service = RouteServiceClient(sdk)
    routes = tuple(
        collect_nebius_pages(
            lambda token: policy.issue(
                lambda kwargs: _resolved(
                    service.list(
                        ListRoutesRequest(
                            parent_id=route_table_id, page_size=1000, page_token=token
                        ),
                        **kwargs,
                    )
                )
            ),
            context=list_context,
            item_identity=nebius_resource_id,
        )
    )
    for route in routes:
        if _metadata_text(route, "parent_id") != route_table_id:
            raise NebiusIdentityError("Route", "parent")
    return routes


def route_is_redistributed(route: Any) -> bool:
    """True only when the platform reports ``route`` as ``REDISTRIBUTED``.

    The VPC adds redistributed routes to every route table of the network on
    its own, so they are never table content vpngw copies, creates or retires.
    ``status.type`` is read defensively: a missing status or type, an
    unspecified type, or any value that is not exactly
    ``RouteStatus.Type.REDISTRIBUTED`` is a static route (the behavior before
    vpngw read this field).
    """

    from nebius.api.nebius.vpc.v1 import RouteStatus

    kind = getattr(getattr(route, "status", None), "type", None)
    if isinstance(kind, bool) or not isinstance(kind, int):
        return False
    return int(kind) == int(RouteStatus.Type.REDISTRIBUTED)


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


def _subnet_network_id(subnet: Any) -> str:
    return str(getattr(getattr(subnet, "spec", None), "network_id", "") or "")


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

    def selects_subnet(self, subnet: Any) -> bool:
        """Fresh selection authority; never use this to narrow consumer inventory."""
        return (
            self.owns(subnet) or _metadata_text(subnet, "parent_id") in self.additional_project_ids
        )

    def owns(self, resource: Any) -> bool:
        """True when ``resource.metadata.parent_id`` is this scope's project."""

        return bool(self.project_id) and _metadata_text(resource, "parent_id") == self.project_id

    def includes_subnet(self, subnet: Any, *, network_id: str) -> bool:
        """True when the subnet belongs in this network's attachment inventory."""

        return bool(network_id) and _subnet_network_id(subnet) == network_id


def verify_workload_tenants(
    sdk: Any, gateway_project: str, subnets: Iterable[Any], *, policy: ReadPolicy
) -> None:
    """Verify selected subnet owners using the operator SDK, once per distinct project."""
    from nebius.api.nebius.iam.v2 import GetProjectRequest, ProjectServiceClient

    workload_projects: set[str] = set()
    for subnet in subnets:
        project = _metadata_text(subnet, "parent_id")
        if not project or not gateway_project:
            raise ValueError("Cannot verify workload subnet tenant without its owning project")
        if project != gateway_project:
            workload_projects.add(project)

    if not workload_projects:
        return

    projects = ProjectServiceClient(sdk)

    def tenant_of(project: str) -> str:
        try:
            resource = get_by_id(
                projects,
                GetProjectRequest(id=project),
                kind="Project",
                expected_id=project,
                policy=policy,
            )
        except (NebiusReadUnavailable, NebiusIdentityError) as error:
            raise RuntimeError(f"Cannot verify tenant of project {project} through IAM") from error
        tenant = _metadata_text(resource, "parent_id")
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
    network: Any,
    subnets: Iterable[Any] | None = None,
    policy: ReadPolicy = WORKSTATION_READ,
) -> None:
    """Admit opt-in projects and exact resources in their common default region.

    Project.region is only a default for preview multi-regional projects.
    Get-by-name without a region searches that default region. Correlating its
    ID with the selected resource proves actual location without guessing from
    IDs or widening gateway runtime IAM. Called only by the operator.
    """
    from nebius.api.nebius.iam.v2 import GetProjectRequest, ProjectServiceClient

    additional = frozenset(additional_project_ids)
    if not additional:
        return
    if not gateway_project or not tenant_id or not region_id:
        raise WorkloadProjectError(
            "Cross-project workloads require an exact tenant, project and region"
        )
    scope = Scope(gateway_project, tuple(sorted(additional)))
    network_id = nebius_resource_id(network)
    if not network_id or not scope.owns(network):
        raise WorkloadProjectError("Gateway VPC must belong to project_id")
    projects = ProjectServiceClient(sdk)
    for project_id in sorted({gateway_project, *additional}):
        project = get_by_id(
            projects,
            GetProjectRequest(id=project_id),
            kind="Project",
            expected_id=project_id,
            policy=policy,
        )
        if _metadata_text(project, "parent_id") != tenant_id:
            raise WorkloadProjectError("Workload projects must belong to the configured tenant")
        if _text(getattr(project, "spec", None), "region") != region_id:
            raise WorkloadProjectError(
                "Workload projects must use the configured common default region"
            )
    regional_network = get_network_by_name(
        sdk,
        project_id=gateway_project,
        name=_metadata_text(network, "name"),
        policy=policy,
    )
    if regional_network is None or nebius_resource_id(regional_network) != nebius_resource_id(
        network
    ):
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
        if not scope.selects_subnet(subnet) or _subnet_network_id(subnet) != nebius_resource_id(
            network
        ):
            raise WorkloadProjectError("Workload subnet is outside the configured projects or VPC")
        if scope.owns(subnet):
            continue
        regional_subnet = get_subnet_by_name(
            sdk,
            project_id=_metadata_text(subnet, "parent_id"),
            name=_metadata_text(subnet, "name"),
            policy=policy,
        )
        if regional_subnet is None or nebius_resource_id(regional_subnet) != nebius_resource_id(
            subnet
        ):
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
    subnets: tuple[Any, ...]

    def subnets_in(self, scope: Scope) -> tuple[Any, ...]:
        """The subnets ``scope`` includes on this VPC, any project, in listed order."""

        return tuple(
            subnet
            for subnet in self.subnets
            if scope.includes_subnet(subnet, network_id=self.network_id)
        )

    def effective_route_table_id(self, subnet: Any, *, default_route_table_id: str) -> str:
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

        status_table = _text(getattr(getattr(subnet, "status", None), "route_table", None), "id")
        spec_table = _text(getattr(subnet, "spec", None), "route_table_id")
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
            subnet_id = nebius_resource_id(subnet)
            if not subnet_id:
                raise NebiusIdentityError("Subnet", "id-missing")
            consumers.add(subnet_id)
        return frozenset(consumers)

    def route_table_isolated_for(
        self, subnet: Any, *, scope: Scope, default_route_table_id: str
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
            candidate_id = nebius_resource_id(candidate)
            if not candidate_id:
                raise NebiusIdentityError("Subnet", "id-missing")
            consumers.add(candidate_id)
        return route_table_isolated(
            nebius_resource_id(subnet) or "",
            table_is_default=bool(default_route_table_id) and table == default_route_table_id,
            consumers=consumers,
        )


def observe_vpc_subnets(
    sdk: Any,
    *,
    network_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
    list_context: str = "Subnet",
) -> VpcObservation:
    """Read a fresh ``VpcObservation`` of one VPC: every subnet on it, any project.

    One ``list_subnets_on`` read and nothing else (no route table or route
    reads); its errors propagate unchanged.
    """

    return VpcObservation(
        network_id=network_id,
        subnets=list_subnets_on(
            sdk, network_id=network_id, policy=policy, list_context=list_context
        ),
    )


@dataclass(frozen=True)
class NetworkSelection:
    """The one network a gateway uses, as read and checked."""

    network: Any
    network_id: str
    name: str
    source: Literal["explicit", "default-network", "only-network"]


def _listed_network_name(network: Any) -> str:
    name = getattr(getattr(network, "metadata", None), "name", "")
    return name if isinstance(name, str) and name else "unknown"


def _selection(
    network: Any,
    *,
    project_id: str,
    source: Literal["explicit", "default-network", "only-network"],
) -> NetworkSelection:
    network_id = _metadata_text(network, "id")
    if not network_id:
        raise NetworkResolutionError("missing-id", source=source)
    if _metadata_text(network, "parent_id") != project_id:
        raise NetworkResolutionError("foreign-project", source=source, network_id=network_id)
    return NetworkSelection(
        network=network,
        network_id=network_id,
        name=_metadata_text(network, "name"),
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
    subnet_network_id = str(getattr(getattr(subnet, "spec", None), "network_id", "") or "")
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
            if nebius_resource_id(network) != selected_id
        )
    )
