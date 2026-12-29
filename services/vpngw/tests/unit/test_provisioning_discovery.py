from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc import v1 as vpc
from tests.sdk_boundary import cloud_client

from nebius_vpngw.config_loader import GatewayGroupSpec
from nebius_vpngw.deploy.provisioning_discovery import foundation
from nebius_vpngw.deploy.provisioning_journal import requests_from_plan
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.network_requests import create_default_route, create_subnet
from nebius_vpngw.nebius.prepared import message


def meta(identifier, name=None):
    return ResourceMetadata(
        id=identifier, name=name or identifier, parent_id="project-a", resource_version=3
    )


def fixtures(monkeypatch):
    manager = VMManager(project_id="project-a", region="eu-north1")
    spec = GatewayGroupSpec(
        name="gateway",
        instance_count=1,
        region="eu-north1",
        external_ips=[],
        vm_spec={},
        subnet={"name": "gateway-subnet", "cidr": "192.0.2.0/24"},
    )
    network = observations.network(vpc.Network(metadata=meta("network-a")), retain_source=True)
    pool = vpc.Pool(
        metadata=meta("pool-a"), spec=vpc.PoolSpec(cidrs=[vpc.PoolCidr(cidr="192.0.2.0/24")])
    )
    state = {"subnets": [], "table": None, "routes": [], "pool": pool}
    manager._resolve_gateway_network = Mock(return_value=(network, "network-a", "network"))
    manager._get_network_private_pools = Mock(
        side_effect=lambda *a, **kw: [
            ("pool-a", observations.pool(state["pool"], retain_source=True))
        ]
    )
    manager._find_gateway_subnet = Mock(
        side_effect=lambda *a, **kw: next(
            (
                observations.subnet(s, retain_source=True)
                for s in state["subnets"]
                if s.metadata.name == "gateway-subnet"
            ),
            None,
        )
    )

    def table(*_args: object) -> object:
        return None if state["table"] is None else observations.route_table(state["table"])

    manager._strict_route_table_by_id = Mock(side_effect=table)
    manager._strict_route_table_by_name = Mock(side_effect=table)
    manager._get_client = Mock(side_effect=AssertionError("planning created another SDK"))
    manager._ensure_network_pool_contains_cidr = Mock(
        side_effect=AssertionError("planning mutated a pool")
    )
    manager._ensure_default_egress_route = Mock(
        side_effect=AssertionError("planning mutated routes")
    )
    from nebius_vpngw.deploy import provisioning_discovery

    monkeypatch.setattr(
        provisioning_discovery,
        "inventory",
        lambda sdk, kind, parent: (
            tuple(observations.subnet(s, retain_source=True) for s in state["subnets"])
            if kind == "subnet"
            else tuple(observations.route(r, retain_source=True) for r in state["routes"])
        ),
    )
    monkeypatch.setattr(
        vpc,
        "RouteTableServiceClient",
        lambda sdk: SimpleNamespace(
            create=Mock(side_effect=AssertionError("planning created table"))
        ),
    )
    return manager, spec, state


def test_fresh_network_plan_has_typed_ordered_references_and_no_mutations(monkeypatch):
    manager, spec, _ = fixtures(monkeypatch)
    result = foundation(manager, cloud_client(), spec)
    assert [r.type for r in result.requests] == [
        "CreateRouteTableRequest",
        "CreateRouteRequest",
        "CreateSubnetRequest",
    ]
    assert result.subnet == "@gateway-subnet"
    assert result.requests[-1].references[0].slot == "gateway-table"
    assert message(result.requests[-1].template()).spec.route_table_id == "@gateway-table"
    assert set(result.observed) == {"network-a", "pool-a"}
    assert result.inventories == [
        {"kind": "subnet", "parent": "network-a", "ids": []},
        {"kind": "route", "parent": "@gateway-table", "ids": []},
    ]
    frozen = {
        "project_id": "project-a",
        "gateway_name": "gateway",
        "configuration_sha256": "a" * 64,
        "artifact_sha256": "b" * 64,
        "requests": [r.mapping() for r in result.requests],
        "observed": result.observed,
        "inventories": result.inventories,
        "bootstraps": {},
    }
    assert requests_from_plan(frozen) == result.requests


def test_pool_extension_is_frozen_full_copy_before_any_creation(monkeypatch):
    manager, spec, state = fixtures(monkeypatch)
    state["pool"].spec.cidrs = [vpc.PoolCidr(cidr="198.51.100.0/24")]
    state["pool"].metadata.labels = {"operator": "preserved"}
    result = foundation(manager, cloud_client(), spec)
    request = message(result.requests[0].template())
    assert result.requests[0].type == "UpdatePoolRequest"
    assert request.metadata.resource_version == 3
    assert dict(request.metadata.labels) == {"operator": "preserved"}
    assert [x.cidr for x in request.spec.cidrs] == ["198.51.100.0/24", "192.0.2.0/24"]


def test_existing_exact_network_is_observation_only_and_has_no_creation_ownership(monkeypatch):
    manager, spec, state = fixtures(monkeypatch)
    request = message(create_subnet("project-a", "gateway-subnet", "network-a", "192.0.2.0/24"))
    request.spec.route_table_id = "table-a"
    state["subnets"] = [vpc.Subnet(metadata=meta("subnet-a", "gateway-subnet"), spec=request.spec)]
    state["table"] = vpc.RouteTable(
        metadata=meta("table-a"), spec=vpc.RouteTableSpec(network_id="network-a")
    )
    route = message(create_default_route("table-a"))
    route.metadata.id = "route-a"
    route.metadata.resource_version = 4
    state["routes"] = [vpc.Route(metadata=route.metadata, spec=route.spec)]
    result = foundation(manager, cloud_client(), spec)
    assert result.requests == () and result.subnet == "subnet-a"
    assert set(result.observed) == {"network-a", "subnet-a", "table-a", "route-a"}


def test_network_overlap_stops_before_any_plan_can_be_executed(monkeypatch):
    manager, spec, state = fixtures(monkeypatch)
    request = message(create_subnet("project-a", "other-subnet", "network-a", "192.0.2.0/25"))
    state["subnets"] = [
        vpc.Subnet(metadata=meta("subnet-other", "other-subnet"), spec=request.spec)
    ]
    with pytest.raises(RuntimeError, match="overlaps"):
        foundation(manager, cloud_client(), spec)


@pytest.mark.parametrize("count,groups", [(1, ()), (2, ("group-a", "group-b"))])
@pytest.mark.parametrize("retained", [False, True])
def test_member_plan_binds_image_allocations_disk_and_multiple_groups_without_private_data(
    monkeypatch, count, groups, retained
):
    from dataclasses import replace

    from grpc import StatusCode
    from nebius.aio.service_error import RequestError
    from nebius.api.nebius.compute import v1 as compute

    from nebius_vpngw.deploy import provisioning_discovery, security_groups

    manager, spec, _ = fixtures(monkeypatch)
    spec = replace(spec, instance_count=count, security_group_ids=groups)
    manager._get_vm_by_name = Mock(return_value=None)
    manager._resolve_boot_image_id = Mock(return_value="frozen-image")
    manager._get_allocation_by_name = Mock(return_value=None)
    disk = SimpleNamespace(
        get_by_name=Mock(side_effect=RequestError(SimpleNamespace(code=StatusCode.NOT_FOUND)))
    )
    monkeypatch.setattr(compute, "DiskServiceClient", lambda _: disk)
    monkeypatch.setattr(vpc, "AllocationServiceClient", lambda _: object())
    monkeypatch.setattr(
        security_groups, "effective_ids", lambda sdk, network, ids: ids or ("default-group",)
    )
    image = compute.Image(metadata=meta("frozen-image"))

    def read(sdk, kind, identifier):
        if kind == "image":
            return observations.image(image)
        group = vpc.SecurityGroup(
            metadata=meta(identifier), spec=vpc.SecurityGroupSpec(network_id="network-a")
        )
        group.status.state = "READY"
        group.status.default = not groups
        return observations.security_group(group, retain_source=True)

    monkeypatch.setattr(provisioning_discovery, "read", read)
    result = provisioning_discovery.resources(
        manager,
        cloud_client(),
        spec,
        tuple(range(count)),
        configuration_sha256="a" * 64,
        artifact_sha256="b" * 64,
        bootstraps={
            f"gateway-{index}": {"template_sha256": "c" * 64, "trust_sha256": "d" * 64}
            for index in range(count)
        },
    )
    if retained:
        original = message(
            next(r for r in requests_from_plan(result) if r.key == "disk:gateway-0").template()
        )
        owned = compute.Disk(
            metadata=meta("retained-disk", original.metadata.name), spec=original.spec
        )
        owned.metadata.labels = dict(original.metadata.labels)
        native = disk.get_by_name.side_effect

        def current(request, **_):
            if request.name == owned.metadata.name:
                return SimpleNamespace(wait=lambda: owned)
            raise native

        disk.get_by_name.side_effect = current
        result = provisioning_discovery.resources(
            manager,
            cloud_client(),
            spec,
            tuple(range(count)),
            configuration_sha256="e" * 64,
            artifact_sha256="b" * 64,
            bootstraps=result["bootstraps"],
            retained_disks={owned.metadata.name: observations.disk(owned)},
        )
        assert result["observed"]["retained-disk"]["kind"] == "disk"
    planned = requests_from_plan(result)
    assert len(planned) == 3 + 4 * count - retained
    for index in range(count):
        guest = f"gateway-{index}"
        candidate = next(r for r in planned if r.guest == guest)
        request = message(candidate.template())
        nic = request.spec.network_interfaces[0]
        assert tuple(group.id for group in nic.security_groups) == groups
        assert request.spec.boot_disk.existing_disk.id == (
            "retained-disk" if retained and index == 0 else "@disk:" + guest
        )
        assert nic.public_ip_address.allocation_id == "@public:" + guest
        assert nic.ip_address.allocation_id == "@private:" + guest
        assert not request.spec.cloud_init_user_data
        if retained and index == 0:
            assert not any(r.key == "disk:" + guest for r in planned)
        else:
            boot = message(next(r for r in planned if r.key == "disk:" + guest).template())
            assert boot.spec.source_image_id == "frozen-image"
    assert manager._resolve_boot_image_id.call_count == 1 + retained
    assert disk.get_by_name.call_count == count * (1 + retained)
