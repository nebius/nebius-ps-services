"""HA enforced inventory and enforced sources read the VPC through the nebius package.

``ha_enforced_inventory.observe`` and ``VMManager._vm_ha_enforced_source_bindings``
list the gateway VPC's subnets with ``nebius.vpc.list_subnets_on`` (bounded
VM-HA request options on every page), and ``observe`` reads each target route
table with ``nebius.vpc.get_route_table`` as one exact read. These pin what
their callers see: the same messages and exception types as the direct SDK
reads, and (REQ-048 stage 4b) workload subnets of other projects admitted on
the VPC while their route tables must stay in the gateway project.
Fakes only (real SDK messages, fake service clients).
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import grpc
import pytest
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc import v1
from tests.route_fixtures import simulated_subnet_status
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import ha_enforced_inventory as inventory
from nebius_vpngw.deploy import ordinary_route_ownership, vm_ha_routes
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius.errors import NebiusReadUnavailable
from nebius_vpngw.nebius.pagination import NebiusPaginationError

PROJECT = "project-test"
FOREIGN = "project-other"
NETWORK = "net-1"
OTHER_NETWORK = "net-2"
INVENTORY_CROSSED = "HA table inventory crossed exact project and network authority"
TABLE_NOT_AUTHORITATIVE = "HA source table membership is not authoritative"
SOURCES_INEXACT = "Enforced routing subnet inventory lacks exact project and gateway identity"


def _status_error(code: grpc.StatusCode) -> RequestError:
    return RequestError(RequestStatusExtended(code, "message", [], "request", "trace", []))


def _subnet(
    subnet_id: str,
    cidr: str,
    *,
    name: str | None = None,
    table: str = "",
    parent: str = PROJECT,
    network: str = NETWORK,
) -> v1.Subnet:
    status = simulated_subnet_status(cidr)
    if table:
        status.route_table = v1.SubnetAssociatedRouteTable(id=table)
    return v1.Subnet(
        metadata=ResourceMetadata(id=subnet_id, parent_id=parent, name=name or subnet_id),
        spec=v1.SubnetSpec(
            network_id=network,
            route_table_id=table,
            ipv4_private_pools=v1.IPv4PrivateSubnetPools(
                pools=[v1.SubnetPool(cidrs=[v1.SubnetCidr(cidr=cidr)])]
            ),
        ),
        status=status,
    )


def _table(
    table_id: str,
    assigned: list[str],
    *,
    parent: str = PROJECT,
    network: str = NETWORK,
) -> v1.RouteTable:
    return v1.RouteTable(
        metadata=ResourceMetadata(id=table_id, parent_id=parent, name=table_id),
        spec=v1.RouteTableSpec(network_id=network),
        status=v1.RouteTableStatus(assignment=v1.RouteTableAssignment(subnets=assigned)),
    )


class _Reply:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome

    def wait(self) -> Any:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class _Cloud:
    """Scripted subnet, route-table and route clients recording every request."""

    def __init__(self) -> None:
        self.subnets: list[Any] = [
            _subnet("gw", "10.0.0.0/24", name="vpngw-subnet", table="table-gw"),
            _subnet("wl-1", "10.0.1.0/24", table="table-1"),
            _subnet("wl-3", "10.0.3.0/24", table="table-3"),
        ]
        self.tables: dict[str, Any] = {
            "table-1": _table("table-1", ["wl-1"]),
            "table-3": _table("table-3", ["wl-3"]),
        }
        self.page_size: int | None = None
        self.list_errors: dict[str, BaseException] = {}
        self.table_errors: dict[str, BaseException] = {}
        self.calls: list[tuple[str, Any, dict[str, Any]]] = []

    def list_by_network(self, request: Any, **kwargs: Any) -> _Reply:
        self.calls.append(("list_by_network", request, kwargs))
        token = request.page_token
        if token in self.list_errors:
            return _Reply(self.list_errors[token])
        listed = [s for s in self.subnets if s.spec.network_id == request.network_id]
        listed += [s for s in self.subnets if s.spec.network_id != NETWORK]  # stray items
        start = int(token or 0)
        end = len(listed) if self.page_size is None else start + self.page_size
        return _Reply(
            SimpleNamespace(
                items=listed[start:end], next_page_token=str(end) if end < len(listed) else ""
            )
        )

    def get_table(self, request: Any, **kwargs: Any) -> _Reply:
        self.calls.append(("get_table", request, kwargs))
        if request.id in self.table_errors:
            return _Reply(self.table_errors[request.id])
        return _Reply(self.tables[request.id])

    def list_routes(self, request: Any, **kwargs: Any) -> _Reply:
        self.calls.append(("list_routes", request, kwargs))
        return _Reply(SimpleNamespace(items=[], next_page_token=""))

    def methods(self, name: str) -> list[str]:
        return [call[0] for call in self.calls if call[0] == name]


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> _Cloud:
    world = _Cloud()
    monkeypatch.setattr(
        v1,
        "SubnetServiceClient",
        lambda _sdk: SimpleNamespace(list_by_network=world.list_by_network),
    )
    monkeypatch.setattr(
        v1, "RouteTableServiceClient", lambda _sdk: SimpleNamespace(get=world.get_table)
    )
    monkeypatch.setattr(
        v1, "RouteServiceClient", lambda _sdk: SimpleNamespace(list=world.list_routes)
    )
    return world


def _gateway_network(_client: Any, _spec: Any, **_kwargs: Any) -> tuple[Any, str, str]:
    return None, NETWORK, "network"


def _spec(sources: tuple[str, ...] = ("10.0.1.0/24",)) -> SimpleNamespace:
    rows = [
        {
            "connection": "remote",
            "enforced_routing": {"source_subnets": list(sources), "destinations": ["10.9.0.0/16"]},
        }
    ]
    manifests = SimpleNamespace(static_routes_json=json.dumps(rows), bgp_policy_json="[]")
    return SimpleNamespace(
        name="gw",
        additional_workload_project_ids=("project-other",),
        network_id=NETWORK,
        vm_ha=SimpleNamespace(
            cluster_id="cluster-1", generation=SimpleNamespace(logical_manifests=manifests)
        ),
    )


def _manager() -> SimpleNamespace:
    return SimpleNamespace(
        project_id=PROJECT,
        _vm_ha_journal=None,
        _resolve_gateway_network=_gateway_network,
        _gateway_subnet_settings=lambda _spec: {"name": "vpngw-subnet"},
    )


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Inventory without journals; ``freeze`` records what it was given."""

    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        inventory, "TableJournal", lambda *_a, **_k: SimpleNamespace(snapshot=lambda: None)
    )
    monkeypatch.setattr(
        ordinary_route_ownership,
        "RouteJournal",
        lambda *_a, **_k: SimpleNamespace(snapshot=lambda: None),
    )
    monkeypatch.setattr(
        vm_ha_routes,
        "LogicalStaticRouteManifest",
        SimpleNamespace(from_generation=lambda _g: SimpleNamespace(prefixes=frozenset())),
    )

    def freeze(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"frozen": True}

    monkeypatch.setattr(inventory, "freeze", freeze)
    return calls


def _observe(prefixes: tuple[str, ...] = ("10.0.1.0/24", "10.0.3.0/24")) -> Any:
    return inventory.observe(
        _manager(), cloud_client(), _spec(), list(prefixes), allocation="alloc-1"
    )


def _bounded(kwargs: dict[str, Any]) -> bool:
    return set(kwargs) == {"timeout", "auth_timeout", "per_retry_timeout", "retries"} and (
        kwargs["retries"] == 3
    )


# --- ha_enforced_inventory.observe -------------------------------------------------


def test_inventory_lists_every_page_by_network_with_bounded_options(cloud, frozen) -> None:
    cloud.page_size = 1

    observed = _observe()

    listings = [call for call in cloud.calls if call[0] == "list_by_network"]
    assert [(r.network_id, r.page_token, r.page_size) for _, r, _ in listings] == [
        (NETWORK, "", 1000),
        (NETWORK, "1", 1000),
        (NETWORK, "2", 1000),
    ]
    assert all(_bounded(kwargs) for _, _, kwargs in listings)
    assert [(t.workload_subnet_id, t.route_table_id) for t in observed["targets"]] == [
        ("wl-1", "table-1"),
        ("wl-3", "table-3"),
    ]
    assert frozen[0]["consumers"] == {"table-1": {"wl-1"}, "table-3": {"wl-3"}}
    assert observed["sources"] == {"remote": ("wl-1",)}


def test_inventory_reads_each_target_table_once_exactly_with_bounded_options(cloud, frozen) -> None:
    _observe()

    reads = [call for call in cloud.calls if call[0] == "get_table"]
    assert [request.id for _, request, _ in reads] == ["table-1", "table-3"]
    assert all(_bounded(kwargs) for _, _, kwargs in reads)


@pytest.mark.parametrize("table", ["table-foreign", "table-1", ""])
def test_inventory_admits_an_unselected_subnet_of_another_project(cloud, frozen, table) -> None:
    """Another project's subnet on the VPC is a table consumer, never a refusal."""
    cloud.subnets.append(_subnet("foreign", "10.0.7.0/24", table=table, parent=FOREIGN))
    if table == "table-1":
        cloud.tables["table-1"] = _table("table-1", ["wl-1", "foreign"])

    observed = _observe()

    assert [t.workload_subnet_id for t in observed["targets"]] == ["wl-1", "wl-3"]
    assert observed["sources"] == {"remote": ("wl-1",)}
    expected = {"wl-1", "foreign"} if table == "table-1" else {"wl-1"}
    assert frozen[0]["consumers"]["table-1"] == expected


@pytest.mark.usefixtures("workload_iam")
def test_inventory_targets_a_selected_subnet_of_another_project(cloud, frozen) -> None:
    cloud.subnets.append(_subnet("foreign", "10.0.7.0/24", table="table-7", parent=FOREIGN))
    cloud.tables["table-7"] = _table("table-7", ["foreign"])

    observed = _observe(("10.0.1.0/24", "10.0.3.0/24", "10.0.7.0/24"))

    assert [(t.project_id, t.workload_subnet_id) for t in observed["targets"]] == [
        (PROJECT, "foreign"),
        (PROJECT, "wl-1"),
        (PROJECT, "wl-3"),
    ]
    assert "foreign" in frozen[0]["subnets"]


@pytest.mark.usefixtures("workload_iam")
def test_inventory_refuses_a_selected_subnet_on_another_projects_table(cloud, frozen) -> None:
    from nebius_vpngw.deploy.recovery import ForeignRouteTable

    cloud.subnets.append(_subnet("foreign", "10.0.7.0/24", table="table-7", parent=FOREIGN))
    cloud.tables["table-7"] = _table("table-7", ["foreign"], parent=FOREIGN)

    with pytest.raises(ForeignRouteTable):
        _observe(("10.0.1.0/24", "10.0.3.0/24", "10.0.7.0/24"))

    assert frozen == []


def test_inventory_subnet_listed_on_another_network_is_the_same_failure(cloud, frozen) -> None:
    cloud.subnets.append(_subnet("stray", "10.5.0.0/24", network=OTHER_NETWORK))

    with pytest.raises(RuntimeError) as raised:
        _observe()

    assert type(raised.value) is RuntimeError
    assert str(raised.value) == INVENTORY_CROSSED
    assert raised.value.__cause__ is None and raised.value.__context__ is None
    assert cloud.methods("get_table") == []


def test_inventory_subnet_page_failure_keeps_its_pagination_context(cloud, frozen) -> None:
    failure = _status_error(grpc.StatusCode.UNAVAILABLE)
    cloud.page_size = 1
    cloud.list_errors["1"] = failure

    with pytest.raises(NebiusPaginationError) as raised:
        _observe()

    assert str(raised.value) == "HA enforced source subnets inventory is unavailable"
    assert raised.value.__cause__ is failure


@pytest.mark.parametrize(
    "returned",
    [
        _table("table-other", ["wl-1"]),
        _table("", ["wl-1"]),
        _table("table-1", ["wl-1"], network=OTHER_NETWORK),
        _table("table-1", ["wl-1", "ghost"]),
        _table("table-1", []),
    ],
    ids=["other-id", "no-id", "other-network", "extra", "missing"],
)
def test_inventory_route_table_mismatch_is_not_authoritative(cloud, frozen, returned) -> None:
    cloud.tables["table-1"] = returned

    with pytest.raises(RuntimeError) as raised:
        _observe()

    assert type(raised.value) is RuntimeError
    assert str(raised.value) == TABLE_NOT_AUTHORITATIVE
    assert raised.value.__cause__ is None and raised.value.__context__ is None


def test_inventory_assigned_subnet_requesting_another_table_is_not_authoritative(
    cloud, frozen
) -> None:
    cloud.subnets[1].spec.route_table_id = "table-next"

    with pytest.raises(RuntimeError, match=f"^{TABLE_NOT_AUTHORITATIVE}$"):
        _observe()


@pytest.mark.parametrize(
    "failure",
    [
        _status_error(grpc.StatusCode.UNAVAILABLE),
        _status_error(grpc.StatusCode.NOT_FOUND),
        TimeoutError("deadline"),
    ],
)
def test_inventory_route_table_failure_preserves_provider_or_deadline(cloud, frozen, failure) -> None:
    cloud.table_errors["table-1"] = failure

    expected = TimeoutError if isinstance(failure, TimeoutError) else NebiusReadUnavailable
    with pytest.raises(expected) as raised:
        _observe()

    if isinstance(failure, TimeoutError):
        assert raised.value is failure
    else:
        assert raised.value.__cause__ is failure
    assert cloud.methods("get_table") == ["get_table"]  # one attempt, no retries added


def test_inventory_membership_is_the_attached_table_without_default_fallback(cloud, frozen) -> None:
    # A subnet with nothing attached is not counted as a consumer of any
    # table, the VPC default included: membership is ``status.route_table.id``.
    cloud.subnets[1].status.route_table = v1.SubnetAssociatedRouteTable(id="table-default")
    cloud.subnets[1].spec.route_table_id = ""
    cloud.subnets.append(_subnet("unattached", "10.0.8.0/24"))
    cloud.tables["table-default"] = _table("table-default", ["wl-1"])

    observed = _observe()

    assert [t.route_table_id for t in observed["targets"]] == ["table-default", "table-3"]
    assert frozen[0]["consumers"]["table-default"] == {"wl-1"}


# --- VMManager._vm_ha_enforced_source_bindings ------------------------------------


def _sources(
    sources: tuple[str, ...] = ("10.0.1.0/24",), targeted: tuple[str, ...] = ()
) -> dict[str, tuple[str, ...]]:
    targets = [
        SimpleNamespace(workload_subnet_id=subnet) for subnet in targeted
    ]  # only the subnet ids are read
    return VMManager._vm_ha_enforced_source_bindings(  # type: ignore[arg-type]
        _manager(), cloud_client(), _spec(sources), targets
    )


def test_enforced_sources_list_every_page_by_network_with_bounded_options(cloud) -> None:
    cloud.page_size = 2

    assert _sources() == {"remote": ("wl-1",)}
    assert [(r.network_id, r.page_token) for _, r, _ in cloud.calls] == [
        (NETWORK, ""),
        (NETWORK, "2"),
    ]
    assert all(_bounded(kwargs) for _, _, kwargs in cloud.calls)


@pytest.mark.parametrize(
    "extra",
    [
        _subnet("stray", "10.5.0.0/24", network=OTHER_NETWORK),
        _subnet("gw-2", "10.0.9.0/24", name="vpngw-subnet"),
    ],
    ids=["other-network", "ambiguous-gateway"],
)
def test_enforced_sources_fail_closed_with_the_same_message(cloud, extra) -> None:
    cloud.subnets.append(extra)

    with pytest.raises(RuntimeError) as raised:
        _sources()

    assert type(raised.value) is RuntimeError
    assert str(raised.value) == SOURCES_INEXACT
    assert raised.value.__cause__ is None and raised.value.__context__ is None


@pytest.mark.parametrize(
    "extra",
    [
        _subnet("foreign", "10.0.7.0/24", table="table-foreign", parent=FOREIGN),
        _subnet("foreign", "10.0.7.0/24", parent=FOREIGN),
        _subnet("foreign", "10.0.7.0/24", name="vpngw-subnet", parent=FOREIGN),
    ],
    ids=["foreign-project", "foreign-unattached", "foreign-named-like-the-gateway-subnet"],
)
def test_enforced_sources_admit_subnets_of_other_projects_on_the_vpc(cloud, extra) -> None:
    cloud.subnets.append(extra)

    assert _sources() == {"remote": ("wl-1",)}


@pytest.mark.usefixtures("workload_iam")
def test_an_enforced_source_of_another_project_must_be_a_route_target(cloud) -> None:
    cloud.subnets.append(_subnet("foreign", "10.0.7.0/24", table="table-7", parent=FOREIGN))

    assert _sources(("10.0.7.0/24",), targeted=("foreign",)) == {"remote": ("foreign",)}
    with pytest.raises(ValueError, match="must match actual whole workload subnet CIDRs"):
        _sources(("10.0.7.0/24",))


def test_enforced_sources_without_gateway_subnet_fail_closed(cloud) -> None:
    cloud.subnets.pop(0)

    with pytest.raises(RuntimeError, match=f"^{SOURCES_INEXACT}$"):
        _sources()


def test_enforced_sources_page_failure_keeps_its_pagination_context(cloud) -> None:
    failure = _status_error(grpc.StatusCode.PERMISSION_DENIED)
    cloud.list_errors[""] = failure

    with pytest.raises(NebiusPaginationError) as raised:
        _sources()

    assert str(raised.value) == "Enforced route sources inventory is unavailable"
    assert raised.value.__cause__ is failure
