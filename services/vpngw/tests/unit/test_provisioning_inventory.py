from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute.v1 import (
    CreateInstanceRequest,
    Instance,
    InstanceSpec,
    InstanceStatus,
    ResourcesSpec,
)
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.provisioning_inventory import inventory, matches, read, snapshot
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import NebiusReadUnavailable
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message
from nebius_vpngw.nebius.pagination import NebiusPaginationError
from nebius_vpngw.nebius.prepared import PreparedRequest, message


def fixture():
    desired = CreateInstanceRequest(
        metadata=ResourceMetadata(name="gateway-0", parent_id="project-a"),
        spec=InstanceSpec(resources=ResourcesSpec(platform="cpu-d3", preset="4vcpu-16gb")),
    )
    actual = Instance(
        metadata=ResourceMetadata(
            id="compute-a", parent_id="project-a", name="gateway-0", resource_version=2
        ),
        spec=clone_nebius_sdk_message(desired.spec),
        status=InstanceStatus(),
    )
    return desired, actual


def test_empty_server_messages_do_not_hide_nonempty_or_unknown_spec_changes():
    desired, actual = fixture()
    actual.spec.__pb2_message__.gpu_cluster.SetInParent()
    assert matches(observations.instance(actual), PreparedRequest(desired))
    original = snapshot("compute", observations.instance(actual))
    actual.spec.__pb2_message__.MergeFromString(b"\xf8\x07\x01")
    assert not matches(observations.instance(actual), PreparedRequest(desired))
    assert snapshot("compute", observations.instance(actual)) != original


@pytest.mark.parametrize("change", ["name", "parent", "identity", "revision", "labels", "spec"])
def test_readback_requires_exact_intent(change):
    desired, actual = fixture()
    desired.metadata.id = "compute-a"
    if change == "name":
        actual.metadata.name = "another"
    elif change == "parent":
        actual.metadata.parent_id = "project-b"
    elif change == "identity":
        actual.metadata.id = "compute-b"
    elif change == "revision":
        actual.metadata.resource_version = 0
    elif change == "labels":
        actual.metadata.labels = {"unreviewed": "label"}
    else:
        actual.spec.resources.preset = "8vcpu-32gb"
    assert not matches(observations.instance(actual), PreparedRequest(desired))


def test_execution_read_uses_exact_id_and_bounded_request_options(monkeypatch):
    _, actual = fixture()
    getter = Mock(return_value=SimpleNamespace(wait=lambda: actual))
    monkeypatch.setattr(
        "nebius.api.nebius.compute.v1.InstanceServiceClient",
        lambda _: SimpleNamespace(get=getter),
    )
    assert read(cloud_client(), "compute", "compute-a") == observations.instance(actual)
    assert getter.call_args.args[0].id == "compute-a"
    assert 0 < getter.call_args.kwargs["timeout"] <= 30
    with pytest.raises(RuntimeError, match="different resource"):
        read(cloud_client(), "compute", "compute-b")


def subnet_fixture():
    from nebius.api.nebius.vpc.v1 import AddressBlockState, IPv4PublicSubnetPools, Subnet

    from nebius_vpngw.nebius.network_requests import create_subnet

    desired = message(create_subnet("project-a", "gateway-subnet", "network-a", "192.0.2.0/28"))
    actual = Subnet(
        metadata=ResourceMetadata(
            id="subnet-a", name="gateway-subnet", parent_id="project-a", resource_version=2
        ),
        spec=clone_nebius_sdk_message(desired.spec),
    )
    actual.spec.ipv4_public_pools = IPv4PublicSubnetPools(use_network_pools=True)
    cidr = actual.spec.ipv4_private_pools.pools[0].cidrs[0]
    cidr.max_mask_length = 32
    cidr.state = AddressBlockState.AVAILABLE
    return desired, actual


def test_subnet_readback_accepts_documented_defaults_without_changing_request():
    from nebius_vpngw.nebius.mutations import message_digest

    desired, actual = subnet_fixture()
    original = message_digest(desired)
    assert matches(observations.subnet(actual), PreparedRequest(desired))
    assert message_digest(desired) == original


@pytest.mark.parametrize(
    "change", ["cidr", "mask", "state", "public-policy", "private-policy", "table", "unknown"]
)
def test_subnet_defaults_do_not_hide_explicit_policy_or_unrecognized_fields(change):
    from nebius.api.nebius.vpc.v1 import AddressBlockState, IPv4PublicSubnetPools

    desired, actual = subnet_fixture()
    cidr = actual.spec.ipv4_private_pools.pools[0].cidrs[0]
    if change == "cidr":
        cidr.cidr = "192.0.2.16/28"
    elif change == "mask":
        cidr.max_mask_length = 30
    elif change == "state":
        cidr.state = AddressBlockState.DISABLED
    elif change == "public-policy":
        desired.spec.ipv4_public_pools = IPv4PublicSubnetPools(use_network_pools=False)
    elif change == "private-policy":
        actual.spec.ipv4_private_pools.use_network_pools = True
    elif change == "table":
        actual.spec.route_table_id = "table-unapproved"
    else:
        actual.spec.__pb2_message__.MergeFromString(b"\xf8\x07\x01")
    assert not matches(observations.subnet(actual), PreparedRequest(desired))


def test_observation_snapshot_binds_intent_not_provider_revision_bookkeeping():
    from nebius.api.nebius.vpc.v1 import Network, NetworkSpec

    network = Network(
        metadata=ResourceMetadata(
            id="network-a", name="gateway-network", parent_id="project-a", resource_version=30
        ),
        spec=NetworkSpec(),
    )
    before = snapshot("network", observations.network(network))
    network.metadata.resource_version = 31
    network.metadata.__pb2_message__.updated_at.seconds = 100
    assert snapshot("network", observations.network(network)) == before
    network.metadata.labels = {"unapproved": "change"}
    assert snapshot("network", observations.network(network)) != before


def test_snapshot_keeps_unknown_metadata_and_positive_revision_requirement():
    _, actual = fixture()
    before = snapshot("compute", observations.instance(actual))
    actual.metadata.__pb2_message__.MergeFromString(b"\xf8\x07\x01")
    assert snapshot("compute", observations.instance(actual)) != before
    actual.metadata.resource_version = 0
    with pytest.raises(RuntimeError, match="versioned"):
        snapshot("compute", observations.instance(actual))


def test_private_allocation_readback_accepts_default_prefix_but_not_changed_scope():
    from nebius.api.nebius.vpc.v1 import Allocation

    from nebius_vpngw.nebius.allocations import create_allocation_request
    from nebius_vpngw.nebius.observations import allocation as observe
    from nebius_vpngw.nebius.prepared import message

    desired = create_allocation_request("project-a", "gateway-ip", "subnet-a", public=False)
    original = desired.sha256
    actual = Allocation(
        metadata=ResourceMetadata(
            id="allocation-a", name="gateway-ip", parent_id="project-a", resource_version=1
        ),
        spec=clone_nebius_sdk_message(message(desired).spec),
    )
    actual.spec.ipv4_private.cidr = "/32"
    assert matches(observe(actual), desired)
    assert desired.sha256 == original
    actual.spec.ipv4_private.subnet_id = "unapproved-subnet"
    assert not matches(observe(actual), desired)
    actual.spec.ipv4_private.subnet_id = "subnet-a"
    actual.spec.ipv4_private.cidr = "/28"
    assert not matches(observe(actual), desired)


def _page(items, token=""):
    return SimpleNamespace(wait=lambda: SimpleNamespace(items=items, next_page_token=token))


def _subnet(identifier, network_id, parent_id="other-project"):
    return observed.subnet_message(id=identifier, parent_id=parent_id, network_id=network_id)


_OBSERVED_KINDS = {
    "network": (observed.network_message, observations.network),
    "pool": (observed.pool_message, observations.pool),
    "subnet": (observed.subnet_message, observations.subnet),
    "table": (observed.route_table_message, observations.route_table),
    "route": (observed.route_message, observations.route),
}


def _found(kind, identifier):
    """A generated read of ``kind``."""
    return _OBSERVED_KINDS[kind][0](id=identifier)


def test_subnet_inventory_lists_every_subnet_on_the_vpc_in_any_project(monkeypatch):
    seen = []

    def list_by_network(request, **options):
        seen.append((request.network_id, request.page_token, options))
        if not request.page_token:
            return _page([_subnet("subnet-a", "network-a", "project-a")], "next")
        return _page([_subnet("subnet-b", "network-a", "project-b")])

    monkeypatch.setattr(
        "nebius.api.nebius.vpc.v1.SubnetServiceClient",
        lambda _: SimpleNamespace(list_by_network=list_by_network),
    )

    found = inventory(cloud_client(), "subnet", "network-a")

    assert [item.id for item in found] == ["subnet-a", "subnet-b"]
    assert [(network, token) for network, token, _ in seen] == [
        ("network-a", ""),
        ("network-a", "next"),
    ]
    assert all(0 < options["timeout"] <= 30 for _, _, options in seen)


def test_inventory_maps_a_foreign_subnet_and_route_to_the_existing_error(monkeypatch):
    monkeypatch.setattr(
        "nebius.api.nebius.vpc.v1.SubnetServiceClient",
        lambda _: SimpleNamespace(
            list_by_network=lambda *_a, **_k: _page([_subnet("subnet-a", "network-b")])
        ),
    )
    foreign_route = observed.route_message(id="route-a", parent_id="table-b")
    monkeypatch.setattr(
        "nebius.api.nebius.vpc.v1.RouteServiceClient",
        lambda _: SimpleNamespace(list=lambda *_a, **_k: _page([foreign_route])),
    )

    with pytest.raises(RuntimeError, match="Provisioning inventory contains a foreign resource"):
        inventory(cloud_client(), "subnet", "network-a")
    with pytest.raises(RuntimeError, match="Provisioning inventory contains a foreign resource"):
        inventory(cloud_client(), "route", "table-a")
    with pytest.raises(ValueError, match="Unknown provisioning inventory"):
        inventory(cloud_client(), "disk", "parent")


def test_inventory_pagination_failure_keeps_the_provisioning_context(monkeypatch):
    def broken(*_args, **_kwargs):
        raise OSError("unavailable")

    monkeypatch.setattr(
        "nebius.api.nebius.vpc.v1.RouteServiceClient",
        lambda _: SimpleNamespace(list=broken),
    )

    with pytest.raises(
        NebiusPaginationError, match="Provisioning inventory inventory is unavailable"
    ):
        inventory(cloud_client(), "route", "table-a")


@pytest.mark.parametrize(
    ("kind", "client"),
    [
        ("network", "NetworkServiceClient"),
        ("pool", "PoolServiceClient"),
        ("subnet", "SubnetServiceClient"),
        ("table", "RouteTableServiceClient"),
        ("route", "RouteServiceClient"),
    ],
)
def test_vpc_reads_are_exact_bounded_and_map_identity_and_failure(monkeypatch, kind, client):
    found = _found(kind, "object-a")
    getter = Mock(return_value=SimpleNamespace(wait=lambda: found))
    monkeypatch.setattr(f"nebius.api.nebius.vpc.v1.{client}", lambda _: SimpleNamespace(get=getter))

    result = read(cloud_client(), kind, "object-a")
    assert result == _OBSERVED_KINDS[kind][1](found)
    assert getter.call_args.args[0].id == "object-a"
    assert 0 < getter.call_args.kwargs["timeout"] <= 30
    with pytest.raises(
        RuntimeError, match="Provisioning observation returned a different resource"
    ):
        read(cloud_client(), kind, "object-b")
    with pytest.raises(
        RuntimeError, match="Provisioning observation returned a different resource"
    ):
        read(cloud_client(), kind, "")

    failure = OSError("unavailable")
    getter.side_effect = failure
    with pytest.raises(NebiusReadUnavailable) as caught:
        read(cloud_client(), kind, "object-a")
    assert caught.value.__cause__ is failure


@pytest.mark.parametrize("kind", ["network", "pool", "subnet", "table", "route"])
def test_vpc_read_with_an_expired_observation_budget_raises_timeout_unwrapped(monkeypatch, kind):
    from nebius_vpngw.deploy import vm_ha_cloud

    def expired():
        raise TimeoutError("VM-HA observation deadline exceeded")

    getter = Mock()
    for client in (
        "NetworkServiceClient",
        "PoolServiceClient",
        "SubnetServiceClient",
        "RouteTableServiceClient",
        "RouteServiceClient",
    ):
        monkeypatch.setattr(
            f"nebius.api.nebius.vpc.v1.{client}", lambda _: SimpleNamespace(get=getter)
        )
    token = vm_ha_cloud._OBSERVATION_DEADLINE.set(expired)
    try:
        with pytest.raises(TimeoutError, match="observation deadline exceeded") as caught:
            read(cloud_client(), kind, "object-a")
    finally:
        vm_ha_cloud._OBSERVATION_DEADLINE.reset(token)

    assert not isinstance(caught.value, NebiusReadUnavailable)
    getter.assert_not_called()


@pytest.mark.parametrize(
    ("kind", "client"),
    [("network", "NetworkServiceClient"), ("subnet", "SubnetServiceClient")],
)
def test_vpc_read_does_not_accept_a_resource_without_its_id(monkeypatch, kind, client):
    unidentified = _found(kind, "")
    getter = Mock(return_value=SimpleNamespace(wait=lambda: unidentified))
    monkeypatch.setattr(f"nebius.api.nebius.vpc.v1.{client}", lambda _: SimpleNamespace(get=getter))

    with pytest.raises(
        RuntimeError, match="Provisioning observation returned a different resource"
    ):
        read(cloud_client(), kind, "object-a")


def test_unknown_resource_kind_fails_before_cloud_access():
    with pytest.raises(KeyError) as failure:
        read(cloud_client(), "unregistered", "object-a")
    assert failure.value.args == ("unregistered",)
