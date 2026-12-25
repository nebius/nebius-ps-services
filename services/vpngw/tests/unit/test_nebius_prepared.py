"""Prepared requests keep exact provider bytes private and expose immutable facts."""

from __future__ import annotations

import base64
import copy
import dataclasses
import hashlib
import traceback
from types import MappingProxyType, SimpleNamespace

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.iam import v1 as iam
from nebius.api.nebius.vpc import v1 as vpc
from tests.sdk_boundary import cloud_client, serve

from nebius_vpngw.deploy.replacement_cloud import Cloud, effect_key
from nebius_vpngw.nebius import compute_requests, network_requests, observations
from nebius_vpngw.nebius.mutations import message_bytes, message_digest
from nebius_vpngw.nebius.observations import ObservationSourceError, ObservedInstance
from nebius_vpngw.nebius.prepared import (
    InterfaceRequest,
    PreparedRequest,
    PreparedRequestError,
    RequestFacts,
    decode,
    journal_summary,
    message,
    restore_summary,
    user_data,
)

UNKNOWN = bytes.fromhex("a00607")


def _subnet() -> vpc.CreateSubnetRequest:
    return message(
        network_requests.create_subnet(
            "project-a", "gateway-subnet", "network-a", "192.0.2.0/24", route_table_id="table-a"
        )
    )


def _legacy_summary(request) -> dict:
    """The receipt fields Cloud.mutate wrote before the adapter owned them."""
    from google.protobuf.json_format import MessageToDict

    record: dict = {}
    if type(request).__name__ == "CreateInstanceRequest":
        return record
    metadata = MessageToDict(request.__pb2_message__, preserving_proto_field_name=True)
    specification = metadata.get("spec", {})
    if type(request).__name__ == "CreateAuthPublicKeyRequest":
        public_key = specification.pop("data")
        record["public_key_sha256"] = hashlib.sha256(public_key.encode()).hexdigest()
    if specification.pop("cloud_init_user_data", None):
        record["user_data_source"] = request.metadata.id
    record.update(request_type=type(request).__name__, request_metadata=metadata)
    return record


def _immutable(value, path="value") -> None:
    """Every public fact is a string, integer, tuple or frozen dataclass."""
    if isinstance(value, (str, int, bool)) or value is None:
        return
    if isinstance(value, tuple):
        for index, item in enumerate(value):
            _immutable(item, f"{path}[{index}]")
        return
    if dataclasses.is_dataclass(value):
        assert type(value).__dataclass_params__.frozen, path
        for item in dataclasses.fields(value):
            _immutable(getattr(value, item.name), f"{path}.{item.name}")
        return
    if isinstance(value, MappingProxyType):
        for key, item in value.items():
            _immutable(item, f"{path}[{key!r}]")
        return
    raise AssertionError(f"{path} is mutable or provider-owned: {type(value)!r}")


def test_prepared_request_keeps_unknown_fields_defaults_and_legacy_digest():
    request = _subnet()
    request.spec.__pb2_message__.MergeFromString(UNKNOWN)
    request.spec.ipv4_private_pools.use_network_pools = False
    prepared = PreparedRequest(request)
    assert base64.b64decode(prepared.protobuf) == message_bytes(request)
    assert prepared.sha256 == message_digest(request)
    assert base64.b64decode(prepared.protobuf).endswith(UNKNOWN)
    assert message_bytes(message(prepared)) == message_bytes(request)
    assert decode(prepared.request_type, prepared.protobuf) == prepared


def test_prepared_request_is_detached_and_cannot_be_replaced():
    request = _subnet()
    prepared = PreparedRequest(request)
    before = (prepared.sha256, prepared.facts)
    request.metadata.parent_id = "project-b"
    request.spec.ipv4_private_pools.pools[0].cidrs[0].cidr = "198.51.100.0/24"
    assert (prepared.sha256, prepared.facts) == before
    decoded = message(prepared)
    decoded.metadata.parent_id = "project-c"
    assert (prepared.sha256, prepared.facts) == before
    assert message(prepared).metadata.parent_id == "project-a"
    for attempt in (
        lambda: setattr(prepared, "_request_type", "UpdateSubnetRequest"),
        lambda: setattr(prepared, "request_type", "UpdateSubnetRequest"),
        lambda: delattr(prepared, "_payload"),
    ):
        with pytest.raises(AttributeError):
            attempt()
    with pytest.raises(TypeError):
        dataclasses.replace(prepared, request_type="UpdateSubnetRequest")
    assert copy.copy(prepared) is prepared
    assert copy.deepcopy(prepared) is prepared
    _immutable(prepared.facts)
    assert "192.0.2.0" not in repr(prepared)


def test_wire_compatible_request_type_is_bound_to_its_generated_class():
    create = PreparedRequest(_subnet())
    update = decode("UpdateSubnetRequest", create.protobuf)
    assert create.sha256 == update.sha256
    assert (create.request_type, update.request_type) == (
        "CreateSubnetRequest",
        "UpdateSubnetRequest",
    )
    assert create != update
    with pytest.raises(TypeError):
        PreparedRequest(vpc.SubnetSpec(network_id="network-a"))
    with pytest.raises(PreparedRequestError):
        decode("NotARequest", create.protobuf)
    with pytest.raises(PreparedRequestError):
        decode(create.request_type, base64.b64encode(b"\xff").decode())


def test_accepted_receipt_cannot_reopen_on_a_wire_compatible_other_service(tmp_path):
    create = PreparedRequest(_subnet())
    journal = SimpleNamespace(
        project="project-a",
        gateway="gateway",
        state={
            "transaction": {
                "approval": "a" * 64,
                "member": 0,
                "operations": {
                    effect_key("a" * 64, 0, "subnet"): {
                        "label": "subnet",
                        "request_sha256": create.sha256,
                        "status": "accepted",
                        "cloud_operation_id": "operation-a",
                        "resource_id": None,
                        "submission_count": 1,
                        "single_attempt": True,
                        "request_type": "CreateSubnetRequest",
                    }
                },
            }
        },
        save=lambda: pytest.fail("a mismatched receipt was journaled"),
    )
    cloud = Cloud(
        cloud_client(),
        journal,
        restore_request=lambda _: decode("UpdateSubnetRequest", create.protobuf),
    )
    with pytest.raises(RuntimeError, match="receipt type differs"):
        cloud.settle()


def test_request_facts_cover_admission_fields_from_the_same_bytes():
    instance = compute_requests.instance(
        project="project-a",
        name="gateway-0",
        platform="cpu-d3",
        preset="4vcpu-16gb",
        disk_id="disk-a",
        interfaces=(
            compute_requests.NetworkInterfaceIntent(
                name="eth0",
                subnet_id="subnet-a",
                public_allocation_id="public-a",
                private_allocation_id="private-a",
                security_group_ids=("group-a",),
            ),
        ),
        cloud_init="#cloud-config\nbootstrap-token",
        labels={"b": "2", "a": "1"},
    )
    assert instance.facts == RequestFacts(
        resource_id="",
        parent_id="project-a",
        name="gateway-0",
        labels=(("a", "1"), ("b", "2")),
        network_id="",
        route_table_id="",
        cidrs=(),
        interfaces=(InterfaceRequest("eth0", "subnet-a", "private-a", "public-a"),),
        member_id="",
        grant=("", ""),
        resource_version=0,
        spec_sha256=hashlib.sha256(message_bytes(message(instance).spec)).hexdigest(),
    )
    assert user_data(instance) == "#cloud-config\nbootstrap-token"
    assert "bootstrap-token" not in repr(instance) + repr(instance.facts)
    subnet = PreparedRequest(_subnet())
    assert (subnet.facts.network_id, subnet.facts.route_table_id, subnet.facts.cidrs) == (
        "network-a",
        "table-a",
        ("192.0.2.0/24",),
    )
    permit = PreparedRequest(
        iam.CreateAccessPermitRequest(
            metadata=ResourceMetadata(parent_id="group-a"),
            spec=iam.AccessPermitSpec(resource_id="project-a", role="editor"),
        )
    )
    membership = PreparedRequest(
        iam.CreateGroupMembershipRequest(
            metadata=ResourceMetadata(parent_id="group-a"),
            spec=iam.GroupMembershipSpec(member_id="account-a"),
        )
    )
    assert permit.facts.grant == ("project-a", "editor")
    assert membership.facts.member_id == "account-a"
    assert compute_requests.delete_disk("disk-a").resource_id == "disk-a"
    for value in (instance, subnet, permit, membership):
        _immutable(value.facts)


def _instance() -> compute.Instance:
    return compute.Instance(
        metadata=ResourceMetadata(
            id="compute-a",
            parent_id="project-a",
            name="gateway-0",
            resource_version=4,
            labels={"owner": "vpngw"},
        ),
        spec=compute.InstanceSpec(
            cloud_init_user_data="#cloud-config\nsecret",
            network_interfaces=[
                compute.NetworkInterfaceSpec(
                    name="eth0",
                    subnet_id="subnet-a",
                    public_ip_address=compute.PublicIPAddress(allocation_id="public-a"),
                )
            ],
        ),
    )


def _summary_cases():
    update = compute_requests.UPDATE_INSTANCE.new_request(
        metadata=_instance().metadata, spec=_instance().spec
    )
    update.spec.__pb2_message__.MergeFromString(UNKNOWN)
    key = iam.CreateAuthPublicKeyRequest(
        metadata=ResourceMetadata(parent_id="account-a"),
        spec=iam.AuthPublicKeySpec(data="ssh-ed25519 AAAA operator"),
    )
    route = message(
        network_requests.allocation_route(
            table="table-a",
            name="route-a",
            cidr="10.0.0.0/24",
            allocation_id="allocation-a",
            labels={"z": "1", "a": "2"},
        )
    )
    delete = compute_requests.DELETE_INSTANCE.new_request(id="compute-a")
    create = message(
        compute_requests.instance(
            project="project-a",
            name="gateway-0",
            platform="cpu-d3",
            preset=None,
            disk_id="disk-a",
            interfaces=(),
            cloud_init="#cloud-config\nsecret",
        )
    )
    return [update, key, route, delete, create]


@pytest.mark.parametrize("metadata", [None, 5, False, [], "", ["private-journal-marker"]])
def test_only_a_mapping_can_be_restored_as_a_journal_summary(metadata):
    with pytest.raises(PreparedRequestError, match="summary must be a mapping") as raised:
        restore_summary("StopInstanceRequest", metadata)

    assert "private-journal-marker" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize(
    ("request_type", "metadata"),
    [
        ("StopInstanceRequest", {"id": 5}),
        ("CreateRouteRequest", {"private-journal-marker": "unknown"}),
        ("UpdateInstanceRequest", {"metadata": {"resource_version": "private-journal-marker"}}),
    ],
)
def test_malformed_summary_has_a_safe_adapter_error(request_type, metadata):
    with pytest.raises(PreparedRequestError, match="summary cannot be decoded") as raised:
        restore_summary(request_type, metadata)

    assert raised.value.__cause__ is not None
    assert "private-journal-marker" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize("index", range(5))
def test_journal_summary_matches_the_former_receipt_bytes(index):
    import json

    request = _summary_cases()[index]
    prepared = PreparedRequest(request)
    summary = journal_summary(prepared)
    fields = summary.record_fields()
    expected = _legacy_summary(request)
    assert fields == expected
    # Journals persist sorted keys; protobuf map iteration order is unspecified.
    assert json.dumps(fields, sort_keys=True, separators=(",", ":")) == json.dumps(
        expected, sort_keys=True, separators=(",", ":")
    )
    text = json.dumps(fields)
    assert "secret" not in text and "AAAA" not in text
    if summary.request_metadata is not None:
        _immutable(summary.request_metadata)
        fields["request_metadata"]["changed"] = True
        assert "changed" not in summary.request_metadata
        private = "user_data_source" in fields or "public_key_sha256" in fields
        if not private and not message_bytes(request).endswith(UNKNOWN):
            assert restore_summary(prepared.request_type, summary.request_metadata) == prepared


def _observe(read: compute.Instance) -> ObservedInstance:
    return observations.instance(read, retain_source=True)


def test_update_restoration_recovers_unknown_fields_and_private_data_from_the_same_read():
    read = _instance()
    read.spec.__pb2_message__.MergeFromString(UNKNOWN)
    current = _observe(read)
    prepared = compute_requests.attach_public_addresses(current, ("public-b",))
    fields = journal_summary(prepared).record_fields()
    assert fields["user_data_source"] == "compute-a"
    restored = compute_requests.restore_instance_update(
        fields["request_metadata"],
        request_sha256=prepared.sha256,
        user_data_source=fields["user_data_source"],
        current=current,
    )
    assert restored == prepared
    other = _instance()
    other.metadata.id = "compute-b"
    with pytest.raises(RuntimeError, match="same resource identity"):
        compute_requests.restore_instance_update(
            fields["request_metadata"],
            request_sha256=prepared.sha256,
            user_data_source=fields["user_data_source"],
            current=_observe(other),
        )
    changed = _observe(_instance())
    with pytest.raises(RuntimeError, match="reconstruction changed"):
        compute_requests.restore_instance_update(
            fields["request_metadata"],
            request_sha256=prepared.sha256,
            user_data_source=fields["user_data_source"],
            current=changed,
        )
    # A projection without its retained read cannot restore private data.
    with pytest.raises(ObservationSourceError):
        compute_requests.restore_instance_update(
            fields["request_metadata"],
            request_sha256=prepared.sha256,
            user_data_source=fields["user_data_source"],
            current=observations.instance(read),
        )


def test_update_builders_preserve_every_other_field_and_require_a_revision():
    read = _instance()
    read.spec.__pb2_message__.MergeFromString(UNKNOWN)
    before = message_bytes(read)
    current = _observe(read)
    renamed = message(
        compute_requests.rename_instance(current, "gateway-next", {"role": "candidate"})
    )
    assert message_bytes(read) == before
    assert renamed.metadata.name == "gateway-next"
    assert dict(renamed.metadata.labels) == {"owner": "vpngw", "role": "candidate"}
    assert message_bytes(renamed.spec) == message_bytes(read.spec)
    detached = message(compute_requests.detach_public_addresses(current, ("public-a",)))
    assert not detached.spec.network_interfaces[0].public_ip_address
    assert message_bytes(detached.spec).endswith(UNKNOWN)
    with pytest.raises(RuntimeError, match="attachment changed"):
        compute_requests.detach_public_addresses(current, ("public-b",))
    read.metadata.resource_version = 0
    with pytest.raises(RuntimeError, match="positive Compute revision"):
        compute_requests.pin_public_address(_observe(read), "public-a")


def test_submission_dispatches_the_exact_bytes_once_with_the_recorded_key(monkeypatch):
    request = message(
        network_requests.allocation_route(
            table="table-a",
            name="route-a",
            cidr="10.0.0.0/24",
            allocation_id="allocation-a",
            labels={"z": "1", "a": "2"},
        )
    )
    request.__pb2_message__.MergeFromString(UNKNOWN)
    prepared = PreparedRequest(request)
    received = []

    def submit(request, **options):
        received.append((request, options))
        return SimpleNamespace(wait=lambda: SimpleNamespace(id="operation-a"))

    serve(monkeypatch, submit)
    accepted = cloud_client().operations.submit(
        prepared, metadata=(("x-idempotency-key", "key-a"),), retries=0
    )
    [(sent, options)] = received
    assert accepted.id == "operation-a"
    assert type(sent) is vpc.CreateRouteRequest
    assert message_bytes(sent) == base64.b64decode(prepared.protobuf)
    assert PreparedRequest(sent) == prepared
    assert options["retries"] == 0
    assert [value for name, value in options["metadata"] if name == "x-idempotency-key"] == [
        "key-a"
    ]
