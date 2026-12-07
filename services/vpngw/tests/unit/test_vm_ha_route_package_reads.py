"""VM-HA route listing and target selection read the VPC through the nebius package.

``NebiusSDKRouteBackend._raw_routes`` lists a table's routes with
``nebius.vpc.list_routes_in`` under a ``read_vm_ha_cloud`` runner, and
``VMManager._resolve_vm_ha_route_targets`` lists the VPC's subnets with
``nebius.vpc.list_subnets_on``. These pin what their callers see. Fakes only.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import grpc
import pytest
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.vpc import v1

from nebius_vpngw.deploy import route_manager, vm_ha_cloud
from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius.errors import NebiusIdentityError
from nebius_vpngw.nebius_pagination import NebiusPaginationError
from nebius_vpngw.schema import VMHARouteTarget

PROJECT = "project-test"
NETWORK = "net-1"


def _status_error(code: grpc.StatusCode) -> RequestError:
    return RequestError(RequestStatusExtended(code, "message", [], "request", "trace", []))


class _Reply:
    def __init__(self, outcome: Any, events: list[str]) -> None:
        self.outcome = outcome
        self.events = events

    def wait(self) -> Any:
        self.events.append("wait")
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class _RouteService:
    """A route client whose list replies are scripted per page token."""

    def __init__(self, pages: dict[str, list[Any]], events: list[str]) -> None:
        self.pages = pages
        self.events = events
        self.requests: list[tuple[Any, dict[str, Any]]] = []

    def list(self, request: Any, **kwargs: Any) -> _Reply:
        self.events.append(f"list:{request.page_token}")
        self.requests.append((request, kwargs))
        return _Reply(self.pages[request.page_token].pop(0), self.events)


def _route(route_id: str, parent: str = "table-a") -> SimpleNamespace:
    return SimpleNamespace(metadata=SimpleNamespace(id=route_id, parent_id=parent))


def _page(*routes: Any, token: str = "") -> SimpleNamespace:
    return SimpleNamespace(items=list(routes), next_page_token=token)


@pytest.fixture
def routes(monkeypatch: pytest.MonkeyPatch):
    events: list[str] = []
    service = _RouteService({}, events)
    monkeypatch.setattr(v1, "RouteServiceClient", lambda _sdk: service)

    def runner(read: Any) -> Any:
        events.append("runner:enter")
        try:
            return vm_ha_cloud.read_vm_ha_cloud(read, sleep=lambda _delay: None)
        finally:
            events.append("runner:exit")

    monkeypatch.setattr(route_manager, "read_vm_ha_cloud", runner)
    return SimpleNamespace(service=service, events=events, backend=NebiusSDKRouteBackend(object()))


# --- _raw_routes ------------------------------------------------------------------


def test_raw_routes_reads_every_page_inside_its_own_runner_call(routes) -> None:
    routes.service.pages = {
        "": [_page(_route("r1"), _route("r2"), token="t2")],
        "t2": [_page(_route("r3"), token="t3")],
        "t3": [_page(_route("r4"))],
    }

    listed = routes.backend._raw_routes("table-a")

    assert [route.metadata.id for route in listed] == ["r1", "r2", "r3", "r4"]
    assert routes.events == [
        event
        for token in ("", "t2", "t3")
        for event in ("runner:enter", f"list:{token}", "wait", "runner:exit")
    ]
    assert [(request.parent_id, request.page_size) for request, _ in routes.service.requests] == [
        ("table-a", 1000)
    ] * 3
    assert all(kwargs["retries"] == 1 for _, kwargs in routes.service.requests)


def test_raw_routes_retries_a_transient_page_inside_the_runner(routes) -> None:
    routes.service.pages = {
        "": [_page(_route("r1"), token="t2")],
        "t2": [_status_error(grpc.StatusCode.UNAVAILABLE), _page(_route("r2"))],
    }

    listed = routes.backend._raw_routes("table-a")

    assert [route.metadata.id for route in listed] == ["r1", "r2"]
    assert routes.events.count("runner:enter") == 2  # one runner call per page
    assert [request.page_token for request, _ in routes.service.requests] == ["", "t2", "t2"]


@pytest.mark.parametrize(
    "failure",
    [
        _status_error(grpc.StatusCode.NOT_FOUND),
        _status_error(grpc.StatusCode.PERMISSION_DENIED),
        ValueError("unexpected reply"),
    ],
)
def test_a_failed_page_is_the_unchanged_pagination_error(routes, failure) -> None:
    routes.service.pages = {"": [_page(_route("r1"), token="t2")], "t2": [failure]}

    with pytest.raises(NebiusPaginationError) as raised:
        routes.backend._raw_routes("table-a")

    assert type(raised.value) is NebiusPaginationError
    assert str(raised.value) == "VM HA route inventory is unavailable"
    assert raised.value.__cause__ is failure


def test_a_page_that_runs_out_the_deadline_is_a_pagination_error_from_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [0.0]
    events: list[str] = []
    unavailable = _status_error(grpc.StatusCode.UNAVAILABLE)
    service = _RouteService({"": [unavailable] * 50}, events)
    monkeypatch.setattr(v1, "RouteServiceClient", lambda _sdk: service)
    monkeypatch.setattr(
        route_manager,
        "vm_ha_observation_budget",
        lambda: vm_ha_cloud.vm_ha_observation_budget(seconds=1, clock=lambda: now[0]),
    )
    monkeypatch.setattr(
        route_manager,
        "read_vm_ha_cloud",
        lambda read: vm_ha_cloud.read_vm_ha_cloud(
            read,
            clock=lambda: now[0],
            sleep=lambda delay: now.__setitem__(0, now[0] + delay),
            jitter=lambda: 0.0,
        ),
    )

    with pytest.raises(NebiusPaginationError) as raised:
        NebiusSDKRouteBackend(object())._raw_routes("table-a")

    assert str(raised.value) == "VM HA route inventory is unavailable"
    assert type(raised.value.__cause__) is TimeoutError
    assert str(raised.value.__cause__) == "VM-HA cloud read deadline exceeded"
    assert 1 < len(service.requests) < 50


def test_an_expired_caller_budget_is_a_bare_timeout_before_any_page(routes) -> None:
    now = [0.0]
    with (
        pytest.raises(TimeoutError) as raised,
        vm_ha_cloud.vm_ha_observation_budget(seconds=1, clock=lambda: now[0]),
    ):
        now[0] = 2.0
        routes.backend._raw_routes("table-a")

    assert type(raised.value) is TimeoutError
    assert routes.service.requests == []


@pytest.mark.parametrize("parent", ["table-b", ""])
def test_a_listed_route_of_another_table_fails_the_listing(routes, parent) -> None:
    # New with stage 3 (malformed responses only): list_routes_in checks that
    # every listed route's parent is the requested table. That is reported as
    # the listing's usual failure, so callers see the same exception type.
    routes.service.pages = {"": [_page(_route("r1"), _route("r2", parent))]}

    with pytest.raises(NebiusPaginationError) as raised:
        routes.backend._raw_routes("table-a")

    assert str(raised.value) == "VM HA route inventory is unavailable"
    assert isinstance(raised.value.__cause__, NebiusIdentityError)


# --- VMManager._resolve_vm_ha_route_targets ----------------------------------------


def _subnet(
    subnet_id: str,
    name: str,
    cidr: str,
    table: str,
    *,
    project: str = PROJECT,
    network: str = NETWORK,
    spec_table: str = "",
) -> SimpleNamespace:
    return SimpleNamespace(
        metadata=SimpleNamespace(id=subnet_id, name=name, parent_id=project),
        spec=SimpleNamespace(
            network_id=network,
            route_table_id=spec_table,
            ipv4_private_pools=SimpleNamespace(
                use_network_pools=False,
                pools=[SimpleNamespace(cidrs=[SimpleNamespace(cidr=cidr)])],
            ),
        ),
        status=SimpleNamespace(
            ipv4_private_pools=[SimpleNamespace(cidrs=[cidr])],
            route_table=SimpleNamespace(id=table, default=False),
        ),
    )


GATEWAY = _subnet("subnet-gw", "vpngw-subnet", "172.16.30.0/28", "rt-gw")
LOCAL_A = _subnet("subnet-a", "work-a", "10.20.1.0/24", "rt-a")
LOCAL_B = _subnet("subnet-b", "work-b", "10.20.2.0/24", "rt-b")
SINGLE_PROJECT_TARGETS = (
    VMHARouteTarget(
        project_id=PROJECT, network_id=NETWORK, workload_subnet_id="subnet-a", route_table_id="rt-a"
    ),
    VMHARouteTarget(
        project_id=PROJECT, network_id=NETWORK, workload_subnet_id="subnet-b", route_table_id="rt-b"
    ),
)


class _SubnetService:
    def __init__(self, listing: list[Any]) -> None:
        self.listing = listing
        self.requests: list[tuple[Any, dict[str, Any]]] = []

    def list_by_network(self, request: Any, **kwargs: Any) -> SimpleNamespace:
        self.requests.append((request, kwargs))
        start = int(request.page_token or "0")
        end = start + 2
        page = SimpleNamespace(
            items=self.listing[start:end],
            next_page_token=str(end) if end < len(self.listing) else "",
        )
        return SimpleNamespace(wait=lambda: page)


def _resolve(monkeypatch: pytest.MonkeyPatch, listing: list[Any]):
    service = _SubnetService(listing)
    monkeypatch.setattr(v1, "SubnetServiceClient", lambda _sdk: service)
    manager = VMManager(project_id=PROJECT, region="eu-north1")
    monkeypatch.setattr(
        manager,
        "_resolve_gateway_network",
        lambda _client, _spec: (object(), NETWORK, "default-network", service),
    )
    monkeypatch.setattr(manager, "_gateway_subnet_settings", lambda _spec: {"name": "vpngw-subnet"})
    targets = manager._resolve_vm_ha_route_targets(object(), object(), ["10.20.0.0/16"])
    return targets, service


def test_targets_list_every_subnet_page_on_the_vpc_with_bounded_options(monkeypatch) -> None:
    targets, service = _resolve(monkeypatch, [GATEWAY, LOCAL_A, LOCAL_B])

    assert targets == SINGLE_PROJECT_TARGETS
    # Two observations (the binding reread), two pages each.
    assert [
        (request.network_id, request.page_size, request.page_token)
        for request, _ in service.requests
    ] == [(NETWORK, 1000, ""), (NETWORK, 1000, "2")] * 2
    assert all(
        kwargs == {"timeout": 30.0, "auth_timeout": 30.0, "per_retry_timeout": 10.0, "retries": 3}
        for _, kwargs in service.requests
    )


def test_a_foreign_project_subnet_that_does_not_match_leaves_the_targets_identical(
    monkeypatch,
) -> None:
    foreign = _subnet(
        "subnet-f", "work-a", "10.40.0.0/24", "rt-f", project="project-other"
    )  # same name as a local subnet, outside local_prefixes

    targets, _ = _resolve(monkeypatch, [GATEWAY, LOCAL_A, foreign, LOCAL_B])

    assert targets == SINGLE_PROJECT_TARGETS
    assert [target.model_dump_json() for target in targets] == [
        target.model_dump_json() for target in SINGLE_PROJECT_TARGETS
    ]


@pytest.mark.usefixtures("workload_iam")
def test_a_matching_foreign_project_subnet_still_fails_closed_at_verification(
    monkeypatch,
) -> None:
    # Unchanged from before stage 3: target selection sees every subnet on
    # the VPC (no Scope filter, which would silently drop this one) and stamps
    # the gateway project on each target; verify_target then rejects the
    # foreign subnet's target, so a cross-project VPC still fails closed.
    foreign = _subnet("subnet-f", "foreign-work", "10.20.3.0/24", "rt-f", project="project-other")

    targets, _ = _resolve(monkeypatch, [GATEWAY, LOCAL_A, foreign, LOCAL_B])

    foreign_target = VMHARouteTarget(
        project_id=PROJECT, network_id=NETWORK, workload_subnet_id="subnet-f", route_table_id="rt-f"
    )
    assert targets == (*SINGLE_PROJECT_TARGETS, foreign_target)

    table = SimpleNamespace(
        metadata=SimpleNamespace(id="rt-f", parent_id=PROJECT),
        spec=SimpleNamespace(network_id=NETWORK),
    )
    monkeypatch.setattr(
        v1,
        "SubnetServiceClient",
        lambda _sdk: SimpleNamespace(get=lambda *_a, **_k: SimpleNamespace(wait=lambda: foreign)),
    )
    monkeypatch.setattr(
        v1,
        "RouteTableServiceClient",
        lambda _sdk: SimpleNamespace(get=lambda *_a, **_k: SimpleNamespace(wait=lambda: table)),
    )
    with pytest.raises(RuntimeError, match="^VM-HA route target membership changed$"):
        NebiusSDKRouteBackend(object()).verify_target(foreign_target)


def test_target_tables_still_come_from_the_attached_status_table(monkeypatch) -> None:
    # Unchanged: target selection reads status.route_table.id only (the
    # stricter effective-table rule is not applied here). A pending spec
    # change is caught later by verify_target's explicit-table check.
    settling = _subnet("subnet-a", "work-a", "10.20.1.0/24", "rt-a", spec_table="rt-new")
    unattached = _subnet("subnet-b", "work-b", "10.20.2.0/24", "", spec_table="rt-b")

    targets, _ = _resolve(monkeypatch, [GATEWAY, settling])

    assert [target.route_table_id for target in targets] == ["rt-a"]
    with pytest.raises(ValueError, match="no exact attached route-table ID"):
        _resolve(monkeypatch, [GATEWAY, unattached])


def test_a_listed_subnet_on_another_network_fails_the_listing(monkeypatch) -> None:
    # New with stage 3 (malformed responses only): list_subnets_on checks that
    # every subnet listed for the VPC is on it. Before, selection skipped such
    # a subnet silently; it is now the listing's usual failure.
    stray = _subnet("subnet-o", "work-o", "10.20.9.0/24", "rt-o", network="net-2")

    with pytest.raises(NebiusPaginationError) as raised:
        _resolve(monkeypatch, [GATEWAY, LOCAL_A, stray])

    assert str(raised.value) == "VM HA route subnet inventory is unavailable"
    assert isinstance(raised.value.__cause__, NebiusIdentityError)
