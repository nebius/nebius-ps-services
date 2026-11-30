"""Exact reads of Nebius VPC objects.

Every read here either proves an object's identity or fails closed: a typed
``NOT_FOUND`` is the only thing that means "absent", and a result whose id,
name, or parent differs from what was asked for is an error, never a match.

Layering: this package must not import ``nebius_vpngw.deploy``, ``agent``,
``cli`` or any other vpngw module except ``nebius_vpngw.nebius_pagination``.
Callers choose how a read is issued (for example bounded VM-HA requests)
through a ``ReadPolicy``. SDK clients and requests are imported and built
inside each function so tests can monkeypatch the SDK classes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from ..nebius_pagination import collect_nebius_pages, nebius_resource_id
from .errors import (
    NebiusIdentityError,
    NebiusReadUnavailable,
    NetworkResolutionError,
    nebius_request_error_code_is,
)
from .policy import WORKSTATION_READ, ReadPolicy

DEFAULT_NETWORK_NAME = "default-network"


def _metadata_text(resource: Any, field: str) -> str:
    return str(getattr(getattr(resource, "metadata", None), field, "") or "")


def get_by_id(
    service: Any,
    request: Any,
    *,
    kind: str,
    expected_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Any:
    """Read one object by id; it must come back with that same id.

    Every failure, ``NOT_FOUND`` included, raises ``NebiusReadUnavailable``:
    a caller that holds an id cannot treat its absence as an answer.
    """

    try:
        resource = service.get(request, **policy.request_kwargs()).wait()
    except Exception as error:
        raise NebiusReadUnavailable(kind) from error
    returned_id = nebius_resource_id(resource)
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
    check failed (checked in that order: id, name, parent).
    """

    try:
        resource = service.get_by_name(request, **policy.request_kwargs()).wait()
    except Exception as error:
        if nebius_request_error_code_is(error, "NOT_FOUND"):
            return None
        raise NebiusReadUnavailable(kind) from error
    if not nebius_resource_id(resource):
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
    problems surface as ``NebiusPaginationError``. The policy's request
    options are read again for every page, so a per-request deadline shrinks
    as the pages go by.
    """

    items = collect_nebius_pages(
        lambda token: service.list(
            request_type(parent_id=project_id, page_size=1000, page_token=token),
            **policy.request_kwargs(),
        ),
        context=context,
        item_identity=nebius_resource_id,
    )
    return tuple(items)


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
    network_id = nebius_resource_id(network) or ""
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
    map to their own messages, except ``NebiusPaginationError`` from the
    network list, which propagates unchanged; its message is
    ``"<list_context> inventory is unavailable"``.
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
