"""Network, Subnet and Pool observations: exact, detached and legacy-equivalent.

Each legacy construction below is the pre-observation code path written out
against the generated message, so byte and digest equivalence is proven on the
real serializer rather than on the code under test.
"""

from __future__ import annotations

import ipaddress
import pickle
from types import SimpleNamespace

import pytest
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from nebius.api.nebius.vpc.v1 import PoolCidr, UpdatePoolRequest, UpdateSubnetRequest, network_pb2
from tests import legacy_provisioning, observed
from tests.unit.test_nebius_observations import _immutable

from nebius_vpngw.deploy.route_manager import RouteManager
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius import network_requests, observations, provisioning
from nebius_vpngw.nebius.mutations import (
    MUTATIONS,
    clone_nebius_sdk_message,
    message_bytes,
    message_digest,
)
from nebius_vpngw.nebius.observations import (
    AddressBlock,
    ObservationSourceError,
    SubnetPools,
    SubnetStatusPool,
)
from nebius_vpngw.nebius.prepared import PreparedRequest, message

UNKNOWN_FIELD = bytes.fromhex("c03e07")  # field 1000, varint 7


def _opaque(message):
    """Unknown fields at the root and in every reviewed submessage."""
    for part in (message, message.metadata, message.spec, message.status):
        part.__pb2_message__.MergeFromString(UNKNOWN_FIELD)
    message.metadata.__pb2_message__.updated_at.seconds = 1_700_000_000
    return message


def _full_subnet():
    message = observed.subnet_message(
        id="subnet-a",
        parent_id="project-a",
        name="workloads",
        resource_version=6,
        labels={"b": "2", "a": "1"},
        network_id="net-a",
        pools=((("10.0.1.0/24", "AVAILABLE", 28), "10.0.2.0/24"), ("not-a-cidr",)),
        public_cidrs=(("203.0.113.0/28", "DISABLED", 0),),
        route_table_id="rt-spec",
        attached_route_table_id="rt-attached",
        attached_default=True,
        status_pools=(("pool-x", ("10.0.1.0/24", "10.0.2.0/24")),),
        status_cidrs=("10.9.0.0/24",),
    )
    message.spec.ipv4_private_pools.pools[0].cidrs[0].__pb2_message__.MergeFromString(UNKNOWN_FIELD)
    return _opaque(message)


def _full_network():
    return _opaque(
        observed.network_message(
            id="net-a",
            parent_id="project-a",
            name="shared",
            resource_version=4,
            labels={"team": "net"},
            default_route_table_id="rt-default",
            pool_ids=("pool-a", "pool-b"),
        )
    )


def _full_pool():
    message = observed.pool_message(
        id="pool-a",
        parent_id="project-a",
        name="private",
        resource_version=7,
        labels={"keep": "yes"},
        cidrs=("10.0.0.0/8", "172.16.0.0/16"),
    )
    message.spec.cidrs[0].max_mask_length = 28
    return _opaque(message)


def _serialized(message) -> bytes:
    return message.__pb2_message__.SerializeToString(deterministic=True)


def test_subnet_observation_is_exact_minimal_and_detached() -> None:
    message = _full_subnet()
    before = _serialized(message)
    subnet = observations.subnet(message, retain_source=True)

    assert (subnet.id, subnet.parent_id, subnet.name) == ("subnet-a", "project-a", "workloads")
    assert subnet.labels == (("a", "1"), ("b", "2"))
    assert subnet.resource_version == 6
    assert (subnet.state, subnet.network_id, subnet.route_table_id) == ("READY", "net-a", "rt-spec")
    assert (subnet.attached_route_table_id, subnet.attached_route_table_default) == (
        "rt-attached",
        True,
    )
    assert subnet.private_pools == SubnetPools(
        use_network_pools=False,
        pools=(
            (
                AddressBlock(cidr="10.0.1.0/24", state="AVAILABLE", max_mask_length=28),
                AddressBlock(cidr="10.0.2.0/24", state="STATE_UNSPECIFIED", max_mask_length=0),
            ),
            (AddressBlock(cidr="not-a-cidr", state="STATE_UNSPECIFIED", max_mask_length=0),),
        ),
    )
    assert subnet.public_pools == SubnetPools(
        use_network_pools=False,
        pools=((AddressBlock(cidr="203.0.113.0/28", state="DISABLED", max_mask_length=0),),),
    )
    assert subnet.status_private_pools == (
        SubnetStatusPool(pool_id="pool-x", cidrs=("10.0.1.0/24", "10.0.2.0/24")),
    )
    assert subnet.status_private_cidrs == ("10.9.0.0/24",)
    _immutable(subnet)
    with pytest.raises(AttributeError):
        subnet.route_table_id = "other"  # type: ignore[misc]

    # Later edits of the read never reach the observation or its retained source.
    message.spec.route_table_id = "changed"
    message.spec.ipv4_private_pools.pools[0].cidrs[0].cidr = "192.0.2.0/24"
    message.status.ipv4_private_pools[0].cidrs.append("10.3.0.0/24")
    assert subnet.route_table_id == "rt-spec"
    assert subnet.private_pools.pools[0][0].cidr == "10.0.1.0/24"
    assert subnet.status_private_pools[0].cidrs == ("10.0.1.0/24", "10.0.2.0/24")
    assert observations.source_message(subnet).SerializeToString(deterministic=True) == before
    assert pickle.loads(pickle.dumps(subnet)) == subnet


def test_network_and_pool_observations_are_exact_minimal_and_detached() -> None:
    network_message = _full_network()
    network_bytes = _serialized(network_message)
    network = observations.network(network_message, retain_source=True)
    assert (network.id, network.parent_id, network.name) == ("net-a", "project-a", "shared")
    assert (network.state, network.default_route_table_id) == ("READY", "rt-default")
    assert network.private_pool_ids == ("pool-a", "pool-b")
    # The current schema has no pool_id, so no legacy value is invented.
    assert network.legacy_private_pool_ids is None

    pool_message = _full_pool()
    pool_bytes = _serialized(pool_message)
    pool = observations.pool(pool_message, retain_source=True)
    assert (pool.id, pool.parent_id, pool.resource_version) == ("pool-a", "project-a", 7)
    # No owner decides on a pool's provider state, so the observation omits it.
    assert not hasattr(pool, "state")
    assert pool.cidrs == (
        AddressBlock(cidr="10.0.0.0/8", state="STATE_UNSPECIFIED", max_mask_length=28),
        AddressBlock(cidr="172.16.0.0/16", state="STATE_UNSPECIFIED", max_mask_length=0),
    )

    network_message.status.default_route_table_id = "changed"
    pool_message.spec.cidrs[0].cidr = "192.0.2.0/24"
    assert network.default_route_table_id == "rt-default"
    assert pool.cidrs[0].cidr == "10.0.0.0/8"
    for value, original in ((network, network_bytes), (pool, pool_bytes)):
        _immutable(value)
        assert pickle.loads(pickle.dumps(value)) == value
        assert observations.source_message(value).SerializeToString(deterministic=True) == original


@pytest.mark.parametrize(
    ("kind", "build", "convert"),
    [
        ("network", _full_network, observations.network),
        ("subnet", _full_subnet, observations.subnet),
        ("pool", _full_pool, observations.pool),
    ],
)
def test_fingerprints_and_provisioning_snapshots_match_the_legacy_digests(kind, build, convert):
    message = build()
    value = convert(message, retain_source=True)

    assert value.fingerprint.spec_sha256 == message_digest(message.spec)
    assert value.fingerprint.status_sha256 == message_digest(message.status)
    # The former generated-read snapshot, on the same frozen intent.
    for status in (False, True):
        assert provisioning.snapshot(kind, value, status=status) == (
            legacy_provisioning.snapshot(kind, message, status=status)
        )


def _legacy_update_parts(resource, project):
    metadata = clone_nebius_sdk_message(resource.metadata)
    if not metadata.id or metadata.parent_id != project or metadata.resource_version <= 0:
        raise RuntimeError("Network update requires exact project identity and positive revision")
    return metadata, clone_nebius_sdk_message(resource.spec)


def _legacy_extend_pool(pool, project, cidr):
    metadata, spec = _legacy_update_parts(pool, project)
    spec.cidrs = [*spec.cidrs, PoolCidr(cidr=cidr)]
    return UpdatePoolRequest(metadata=metadata, spec=spec)


def _legacy_attach_table(subnet, project, table):
    metadata, spec = _legacy_update_parts(subnet, project)
    spec.route_table_id = table
    return UpdateSubnetRequest(metadata=metadata, spec=spec)


def _legacy_subnet_update(subnet):
    return MUTATIONS["UpdateSubnetRequest"].new_request(
        metadata=clone_nebius_sdk_message(subnet.metadata),
        spec=clone_nebius_sdk_message(subnet.spec),
    )


def _same(prepared, legacy) -> None:
    assert isinstance(prepared, PreparedRequest)
    rebuilt = message(prepared)
    assert type(rebuilt) is type(legacy)
    assert prepared.request_type == type(legacy).__name__
    assert message_bytes(rebuilt) == message_bytes(legacy)
    assert prepared.sha256 == message_digest(legacy)


def test_network_updates_are_byte_identical_to_the_legacy_clone_construction() -> None:
    pool_message = _full_pool()
    subnet_message = _full_subnet()
    pool = observations.pool(pool_message, retain_source=True)
    subnet = observations.subnet(subnet_message, retain_source=True)

    _same(
        network_requests.extend_pool(pool, "project-a", "192.168.0.0/24"),
        _legacy_extend_pool(pool_message, "project-a", "192.168.0.0/24"),
    )
    _same(
        network_requests.attach_table(subnet, "project-a", "rt-new"),
        _legacy_attach_table(subnet_message, "project-a", "rt-new"),
    )
    _same(network_requests.subnet_update(subnet), _legacy_subnet_update(subnet_message))

    # Rollback guidance: an approved update rebound to the current exact revision.
    approved = _legacy_attach_table(subnet_message, "project-a", "rt-old")
    approved.metadata.resource_version = 2
    legacy = clone_nebius_sdk_message(approved)
    legacy.metadata = clone_nebius_sdk_message(subnet_message.metadata)
    _same(network_requests.at_subnet_revision(PreparedRequest(approved), subnet), legacy)

    # The reads themselves are untouched by any builder.
    assert _serialized(subnet_message) == observations.source_message(subnet).SerializeToString(
        deterministic=True
    )


@pytest.mark.parametrize(
    "build",
    [
        lambda: network_requests.extend_pool(
            observations.pool(_full_pool()), "project-a", "192.168.0.0/24"
        ),
        lambda: network_requests.attach_table(
            observations.subnet(_full_subnet()), "project-a", "rt-new"
        ),
        lambda: network_requests.subnet_update(observations.subnet(_full_subnet())),
        lambda: network_requests.at_subnet_revision(
            PreparedRequest(UpdateSubnetRequest()), observations.subnet(_full_subnet())
        ),
    ],
)
def test_network_updates_never_rebuild_a_request_from_a_projection(build) -> None:
    with pytest.raises(ObservationSourceError):
        build()


def _legacy_pool_group_to_dict(pool_group):
    pools = []
    result = {"use_network_pools": bool(pool_group.use_network_pools), "pools": pools}
    for pool in pool_group.pools:
        cidrs = []
        for cidr_obj in pool.cidrs:
            if not cidr_obj.cidr:
                continue
            entry = {"cidr": str(cidr_obj.cidr)}
            if cidr_obj.max_mask_length:
                entry["max_mask_length"] = int(cidr_obj.max_mask_length)
            entry["state"] = str(cidr_obj.state.name).lower()
            cidrs.append(entry)
        if cidrs:
            pools.append({"cidrs": cidrs})
    return result


def _legacy_explicit_cidrs(message):
    group = message.spec.ipv4_private_pools
    if group.use_network_pools:
        return []
    networks = []
    for pool in group.pools:
        for cidr_obj in pool.cidrs:
            if not cidr_obj.cidr:
                continue
            network = RouteManager._parse_ipv4_network(str(cidr_obj.cidr))
            if network is not None:
                networks.append(network)
    return networks


def _legacy_status_cidrs(message):
    status = message.status
    cidrs = []
    for pool in status.ipv4_private_pools:
        for cidr in pool.cidrs:
            cidrs.append(cidr)
    if not cidrs:
        cidrs = list(status.__pb2_message__.ipv4_private_cidrs)
    return [
        network
        for cidr in cidrs
        if (network := RouteManager._parse_ipv4_network(str(cidr))) is not None
    ]


_SUBNETS = (
    _full_subnet,
    lambda: observed.subnet_message(),
    lambda: observed.subnet_message(cidrs=("10.0.0.0/24",), use_network_pools=True),
    lambda: observed.subnet_message(
        cidrs=("2001:db8::/64", "", ("10.1.0.0/24", "DISABLED", 26)),
        status_cidrs=("10.8.0.0/24", "bogus"),
    ),
    lambda: observed.subnet_message(status_pools=(("p", ()),), status_cidrs=("10.7.0.0/24",)),
)


@pytest.mark.parametrize("build", _SUBNETS)
def test_subnet_consumers_read_the_same_values_as_the_legacy_getters(build) -> None:
    message = build()
    subnet = observations.subnet(message, retain_source=True)

    assert RouteManager._subnet_pool_group_to_dict(
        subnet.private_pools
    ) == _legacy_pool_group_to_dict(message.spec.ipv4_private_pools)
    assert RouteManager._subnet_pool_group_to_dict(
        subnet.public_pools
    ) == _legacy_pool_group_to_dict(message.spec.ipv4_public_pools)
    assert RouteManager._extract_explicit_subnet_cidrs(subnet) == _legacy_explicit_cidrs(message)
    assert VMManager._extract_explicit_subnet_networks(subnet) == [
        network
        for network in _legacy_explicit_cidrs(message)
        if isinstance(network, ipaddress.IPv4Network)
    ]
    assert RouteManager._extract_status_subnet_cidrs(subnet) == _legacy_status_cidrs(message)
    assert RouteManager._subnet_uses_network_pools(subnet) is bool(
        message.spec.ipv4_private_pools.use_network_pools
    )


def _legacy_schema_network(references):
    """A Network from a schema whose pool references still define ``pool_id``."""
    pool = descriptor_pool.DescriptorPool()
    added: set[str] = set()

    def add(file) -> None:
        if file.name in added:
            return
        added.add(file.name)
        for dependency in file.dependencies:
            add(dependency)
        proto = descriptor_pb2.FileDescriptorProto()
        file.CopyToProto(proto)
        if file.name == network_pb2.DESCRIPTOR.name:
            target = next(item for item in proto.message_type if item.name == "NetworkPool")
            target.field.add(
                name="pool_id",
                number=1000,
                type=descriptor_pb2.FieldDescriptorProto.TYPE_STRING,
                label=descriptor_pb2.FieldDescriptorProto.LABEL_OPTIONAL,
            )
        pool.Add(proto)

    add(network_pb2.DESCRIPTOR)
    value = message_factory.GetMessageClass(pool.FindMessageTypeByName("nebius.vpc.v1.Network"))()
    value.metadata.id = "net-legacy"
    value.metadata.parent_id = "project-a"
    value.metadata.resource_version = 1
    for legacy, current in references:
        item = value.spec.ipv4_private_pools.pools.add()
        item.pool_id = legacy
        item.id = current
    return SimpleNamespace(__pb2_message__=value)


def test_pool_references_prefer_a_legacy_pool_id_only_when_the_schema_defines_it() -> None:
    references = (("older-a", "pool-a"), ("", "pool-b"), ("older-c", ""), ("", ""))
    network = observations.network(_legacy_schema_network(references))

    assert network.legacy_private_pool_ids == ("older-a", "", "older-c", "")
    assert network.private_pool_ids == ("pool-a", "pool-b", "", "")
    legacy = [older or current for older, current in references if older or current]
    assert [
        pool_id for pool_id in VMManager._network_private_pool_ids(network) if pool_id
    ] == legacy
