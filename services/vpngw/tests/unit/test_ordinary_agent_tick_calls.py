"""SDK call count of one gateway-agent infrastructure observation (D-g).

The agent observes the VPC on every tick inside ``TICK_BUDGET_SECONDS`` (4 s),
and each SDK call is a network round trip, so the number of calls per tick is
the constraint this test guards. Before stage 3 the same single-project
observation also made 7 calls (GetNetwork, ListSubnets by project, GetPool,
(GetRouteTable, ListRoutes) per workload table, two here); reading subnets by network keeps it at 7. A
change that adds a call must raise the budget deliberately, not by accident.
"""

from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any

from nebius.api.nebius.vpc import v1 as vpc
from tests.sdk_boundary import cloud_client
from tests.unit.test_ordinary_route_infrastructure_identity import (
    NETWORK,
    PROJECT,
    _cloud,
    _install,
    _Journal,
    _local,
)

from nebius_vpngw.agent.ordinary_cloud_routes import TICK_BUDGET_SECONDS, RuntimeDiscovery
from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_observation_budget

EXPECTED_CALLS = [
    ("NetworkServiceClient.get", "GetNetworkRequest"),
    ("SubnetServiceClient.list_by_network", "ListSubnetsByNetworkRequest"),
    ("PoolServiceClient.get", "GetPoolRequest"),
    ("RouteTableServiceClient.get", "GetRouteTableRequest"),
    ("RouteServiceClient.list", "ListRoutesRequest"),
    ("RouteTableServiceClient.get", "GetRouteTableRequest"),
    ("RouteServiceClient.list", "ListRoutesRequest"),
]


def _record(calls: list[tuple[str, str]], monkeypatch: Any) -> None:
    for client in (
        "NetworkServiceClient",
        "SubnetServiceClient",
        "PoolServiceClient",
        "RouteTableServiceClient",
        "RouteServiceClient",
    ):
        original = getattr(vpc, client)

        def make(sdk: Any, original: Any = original, client: str = client) -> Any:
            real = original(sdk)

            def wrap(method: str) -> Any:
                def call(request: Any, **kwargs: Any) -> Any:
                    calls.append((f"{client}.{method}", type(request).__name__))
                    return getattr(real, method)(request, **kwargs)

                return call

            return NS(**{name: wrap(name) for name in vars(real)})

        monkeypatch.setattr(vpc, client, make)


def test_one_agent_infrastructure_observation_makes_seven_sdk_calls(monkeypatch):
    cloud = _cloud()
    _install(cloud, monkeypatch.setattr)
    calls: list[tuple[str, str]] = []
    _record(calls, monkeypatch)
    cfg = _local(("10.0.1.0/24", "10.0.3.0/24"))
    value = {
        "project": PROJECT,
        "node": "gateway-0",
        "gateway_subnet_name": "vpngw-subnet",
        "infrastructure": {"network_id": NETWORK},
        "policy": {"summarize": lambda *_args: None},
    }
    discovery = RuntimeDiscovery(cloud_client(), value, cfg, _Journal())

    with vm_ha_observation_budget(seconds=TICK_BUDGET_SECONDS):
        infrastructure = discovery.observe_infrastructure()["infrastructure"]

    assert infrastructure["network_id"] == NETWORK
    assert calls == EXPECTED_CALLS
