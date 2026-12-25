"""Features hand the adapter only prepared requests and read registry strings.

The transitional acceptance of generated requests is gone: every entry point
that admits a cloud effect refuses an unprepared value before it writes a
receipt or reaches a provider. Registry lookups expose only the method and
resource strings, and stay importable without the SDK on a guest.
"""

from __future__ import annotations

import copy
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute import v1 as compute
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.provisioning_plan import Request
from nebius_vpngw.deploy.replacement_cloud import Cloud
from nebius_vpngw.nebius import prepared
from nebius_vpngw.nebius.mutations import MUTATIONS, request_method, request_resource
from nebius_vpngw.nebius.prepared import PreparedRequest


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_registry_strings_match_the_former_binding_reads(name):
    assert request_method(name) == MUTATIONS[name].method
    assert request_resource(name) == MUTATIONS[name].resource
    assert type(request_method(name)) is str and type(request_resource(name)) is str


@pytest.mark.parametrize("name", ["UnknownRequest", "", "createinstancerequest"])
def test_unknown_request_types_fail_exactly_as_the_registry_lookup(name):
    with pytest.raises(KeyError) as legacy:
        _ = MUTATIONS[name].method
    with pytest.raises(KeyError) as current:
        request_method(name)
    assert current.value.args == legacy.value.args
    assert MUTATIONS.get(name) is None and request_resource(name) is None
    assert request_resource(None) is None


def test_unhashable_request_type_still_fails_as_the_registry_lookup():
    with pytest.raises(TypeError):
        MUTATIONS.get(["CreateInstanceRequest"])  # type: ignore[call-overload]
    with pytest.raises(TypeError):
        request_resource(["CreateInstanceRequest"])


def test_guest_imports_need_no_sdk_or_protobuf():
    probe = (
        "import sys\n"
        "import nebius_vpngw.deploy.provisioning_plan\n"
        "import nebius_vpngw.deploy.provisioning_journal\n"
        "import nebius_vpngw.deploy.provisioning_execute\n"
        "import nebius_vpngw.deploy.repair_retirement\n"
        "from nebius_vpngw.nebius.mutations import request_method, request_resource\n"
        "assert request_method('CreateDiskRequest') == 'create'\n"
        "assert request_resource('DeleteRouteRequest') == 'Route'\n"
        "loaded = sorted(name for name in sys.modules if name == 'nebius'"
        " or name.startswith(('nebius.', 'google.protobuf', 'grpc')))\n"
        "print(','.join(loaded))\n"
    )
    loaded = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True, timeout=60
    ).stdout.strip()
    assert loaded == ""


def test_transitional_acceptance_is_gone():
    assert not hasattr(prepared, "as_prepared")
    assert not hasattr(prepared, "digest")


RAW = compute.StopInstanceRequest(id="compute-a")


def test_cloud_effects_refuse_an_unprepared_request_before_any_receipt_or_rpc():
    state = {"transaction": {"member": 0, "approval": "a" * 64, "operations": {}}}
    journal = SimpleNamespace(state=state, save=Mock())
    services = Mock()
    cloud = Cloud(services, journal)
    before = copy.deepcopy(state)
    with pytest.raises(TypeError, match="adapter-prepared request"):
        cloud.mutate("stop", RAW)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="adapter-prepared request"):
        cloud.pending_compute("stop", RAW)  # type: ignore[arg-type]
    restoring = Cloud(services, journal, restore_request=lambda _record: RAW)  # type: ignore[arg-type,return-value]
    with pytest.raises(TypeError, match="adapter-prepared request"):
        restoring._restore({"label": "stop"})
    assert state == before
    journal.save.assert_not_called()
    assert services.mock_calls == []


def test_submission_refuses_an_unprepared_request_before_the_provider(monkeypatch):
    service = Mock()
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _sdk: service)
    operations = cloud_client().operations
    with pytest.raises(TypeError, match="adapter-prepared request"):
        operations.submit(RAW)  # type: ignore[arg-type]
    assert service.mock_calls == []
    service.stop.return_value.wait.return_value = SimpleNamespace(id="operation-a")
    accepted = operations.submit(PreparedRequest(RAW))
    assert accepted.id == "operation-a"
    assert service.stop.call_count == 1


def test_provisioning_templates_refuse_an_unprepared_request():
    with pytest.raises(TypeError, match="adapter-prepared request"):
        Request.freeze("stop", RAW)  # type: ignore[arg-type]
    disk = PreparedRequest(
        compute.CreateDiskRequest(
            metadata=ResourceMetadata(name="gateway-0-boot", parent_id="project-a"),
            spec=compute.DiskSpec(source_image_id="frozen-image"),
        )
    )
    assert Request.freeze("disk", disk).template() == disk


def _builder_outputs() -> dict[str, PreparedRequest]:
    from nebius_vpngw.nebius import allocations, compute_requests, iam, network_requests
    from nebius_vpngw.nebius import security_groups as sg

    route = network_requests.allocation_route(
        table="table-a", name="route-a", cidr="10.0.0.0/24", allocation_id="alloc-a"
    )
    subnet = network_requests.create_subnet(
        "project-a", "subnet-a", "network-a", "192.0.2.0/24", route_table_id="table-a"
    )
    labels = {"owner": "vpngw"}
    return {
        "create_subnet": subnet,
        "create_table": network_requests.create_table("project-a", "table-b", "network-a"),
        "create_default_route": network_requests.create_default_route("table-a"),
        "allocation_route": route,
        "route_in_table": network_requests.route_in_table(
            route, "table-b", name="route-b", labels=labels, allocation_id="alloc-b"
        ),
        "route_via_allocation": network_requests.route_via_allocation(route, "alloc-c"),
        "delete_route": network_requests.delete_route("route-a"),
        "stop_instance": compute_requests.stop_instance("compute-a"),
        "start_instance": compute_requests.start_instance("compute-a"),
        "delete_instance": compute_requests.delete_instance("compute-a"),
        "delete_disk": compute_requests.delete_disk("disk-a"),
        "create_allocation": allocations.create_allocation_request(
            "project-a", "alloc-a", "subnet-a", public=False
        ),
        "delete_allocation": allocations.delete_allocation_request("alloc-a"),
        "create_security_group": sg.create_security_group_request(
            "project-a", "group-a", network_id="network-a"
        ),
        "delete_security_rule": sg.delete_security_rule_request("rule-a"),
        "create_service_account": iam.create_service_account_request(
            "project-a", "sa-a", labels=labels, description="VPNGW"
        ),
        "create_membership": iam.create_membership_request("group-a", "sa-a"),
        "create_access_permit": iam.create_access_permit_request(
            "group-a", "project-a", role="editor"
        ),
    }


def _plain(value: object, path: str) -> None:
    import dataclasses

    if value is None or isinstance(value, (str, int, bool)):
        return
    if isinstance(value, tuple):
        for index, item in enumerate(value):
            _plain(item, f"{path}[{index}]")
        return
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        assert type(value).__dataclass_params__.frozen, path  # type: ignore[attr-defined]
        for item in dataclasses.fields(value):
            _plain(getattr(value, item.name), f"{path}.{item.name}")
        return
    raise AssertionError(f"{path} is mutable or provider-owned: {type(value)!r}")


@pytest.mark.parametrize("name", sorted(_builder_outputs()))
def test_every_builder_returns_a_detached_immutable_prepared_value(name):
    value = _builder_outputs()[name]
    assert type(value) is PreparedRequest
    assert not hasattr(value, "__dict__")
    for attribute in ("request_type", "sha256", "protobuf", "resource_id", "parent_id", "name"):
        assert type(getattr(value, attribute)) is str, attribute
    _plain(value.facts, f"{name}.facts")
    # Private slots hold only bytes and plain values, never a generated message.
    for slot in PreparedRequest.__slots__:
        held = object.__getattribute__(value, slot)
        assert isinstance(held, (bytes, str)) or slot == "_facts", slot
    with pytest.raises(AttributeError):
        value._payload = b""  # type: ignore[misc]
    assert copy.deepcopy(value) is value
    # A decoded message is a fresh copy: editing it leaves the value unchanged.
    decoded = prepared.message(value)
    before = (value.sha256, value.facts)
    decoded.__pb2_message__.Clear()
    assert (value.sha256, value.facts) == before
    assert prepared.message(value) is not decoded
