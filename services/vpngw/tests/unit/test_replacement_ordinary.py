from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute.v1 import (
    Instance,
    InstanceSpec,
    InstanceStatus,
    IPAddressStatus,
    NetworkInterfaceSpec,
    NetworkInterfaceStatus,
    PublicIPAddress,
    PublicIPAddressStatus,
    ResourcesSpec,
)
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.replacement_cloud import single_nic_status, source_spec_digest
from nebius_vpngw.deploy.replacement_ordinary import OrdinaryReplacement, projection_digest
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.prepared import PreparedRequest, message


def instance():
    return Instance(
        metadata=ResourceMetadata(id="compute-source", parent_id="project-test"),
        spec=InstanceSpec(
            resources=ResourcesSpec(platform="cpu-d3", preset="4vcpu-16gb"),
            network_interfaces=[
                NetworkInterfaceSpec(
                    name="eth0", subnet_id="subnet-test", public_ip_address=PublicIPAddress()
                )
            ],
        ),
        status=InstanceStatus(
            network_interfaces=[
                NetworkInterfaceStatus(
                    name="eth0",
                    index=0,
                    ip_address=IPAddressStatus(allocation_id="allocation-private"),
                    public_ip_address=PublicIPAddressStatus(
                        allocation_id="allocation-public", static=False
                    ),
                )
            ]
        ),
    )


@pytest.mark.parametrize("fault", [None, "dynamic", "wrong-receipt", "foreign", "detached"])
def test_replacement_needs_exact_static_private_next_hop(fault):
    from nebius_vpngw.deploy.replacement_ordinary import _reserve_primary, _verify_primary

    cloud = Mock()
    cloud.journal.project = "project-test"
    cloud.mutate.return_value = "allocation-private"
    cloud.settled_resource.return_value = (
        "different" if fault == "wrong-receipt" else "allocation-private"
    )
    cloud.labels.return_value = {"role": "candidate-primary"}
    member = {
        "logical_name": "gateway-0",
        "candidate_name": "gateway-0-r-test",
        "desired_security_groups": [{"subnet_id": "subnet-test"}],
    }
    assert _reserve_primary(cloud, member) == "allocation-private"
    label, prepared = cloud.mutate.call_args.args
    assert label == "create-candidate-primary"
    request = message(prepared)
    assert request.spec.ipv4_private.subnet_id == "subnet-test"
    assert request.metadata.name == "gateway-0-r-test-primary"
    assert dict(request.metadata.labels) == cloud.labels.return_value
    cloud.services.vpc.get_allocation.return_value = observed.allocation(
        id="allocation-private",
        parent_id="project-test",
        name=request.metadata.name,
        labels=dict(request.metadata.labels),
        family="ipv4_private",
        subnet_id="subnet-test",
        static=fault != "dynamic",
        state="ASSIGNED",
        owner=None
        if fault == "detached"
        else ("other" if fault == "foreign" else "compute-source", "eth0"),
    )
    if fault:
        with pytest.raises(RuntimeError, match="static private|creation receipt"):
            _verify_primary(cloud, member, observations.instance(instance()))
    else:
        assert (
            _verify_primary(cloud, member, observations.instance(instance()))
            == "allocation-private"
        )


def test_live_nic_status_is_authoritative_for_automatically_allocated_addresses():
    source = instance()
    assert not source.spec.network_interfaces[0].public_ip_address.allocation_id
    assert single_nic_status(observations.instance(source)).public_allocation_id == (
        "allocation-public"
    )
    source.status.network_interfaces[0].name = "unexpected"
    with pytest.raises(RuntimeError, match="authoritative NIC"):
        single_nic_status(observations.instance(source))


def test_public_retention_pin_is_the_only_source_spec_change_excluded_from_digest():
    source = instance()
    before = source_spec_digest(observations.instance(source))
    source.spec.network_interfaces[0].public_ip_address = PublicIPAddress(
        allocation_id="allocation-public", static=True
    )
    assert source_spec_digest(observations.instance(source)) == before
    source.spec.resources.preset = "8vcpu-32gb"
    assert source_spec_digest(observations.instance(source)) != before


def test_authorization_comparison_changes_only_the_physical_compute_identity():
    old = {
        "compute_id": "compute-source",
        "files": {"/home/operator/.ssh/authorized_keys": {"content": "customer key"}},
        "operators": {},
    }
    new = dict(old, compute_id="compute-candidate")
    assert projection_digest(new, "compute-source") == projection_digest(old, "compute-source")
    changed = dict(new, files={})
    assert projection_digest(changed, "compute-source") != projection_digest(old, "compute-source")


def journal(step="stop-old"):
    return SimpleNamespace(
        state={
            "transaction": {
                "member": 0,
                "plan": {
                    "operation_id": "a" * 64,
                    "members": [{"logical_name": "gateway-0", "compute_id": "compute-source"}],
                },
                "results": {"0:prepare": {"compute_id": "compute-candidate"}},
            }
        }
    )


def test_pre_cutover_preparation_failure_never_stops_source(monkeypatch):
    from nebius_vpngw.deploy import replacement_ordinary as module

    ports = OrdinaryReplacement.__new__(OrdinaryReplacement)
    ports.services = cloud_client()
    cloud = Mock()
    monkeypatch.setattr(module, "Cloud", lambda *_args: cloud)
    ports._prepared = Mock(side_effect=RuntimeError("candidate became active or drifted"))
    with pytest.raises(RuntimeError, match="candidate"):
        ports.execute(journal(), step="stop-old", effect_id="effect")
    cloud.stop.assert_not_called()


def test_group_admission_waits_for_every_member_service_proof():
    ports = OrdinaryReplacement.__new__(OrdinaryReplacement)
    state = journal()
    state.state["transaction"]["plan"]["members"].append({"logical_name": "gateway-1"})
    ports._serving = Mock(side_effect=[{}, RuntimeError("second member drifted")])
    ports._verify_access = Mock()
    with pytest.raises(RuntimeError, match="second member"):
        ports.finish(state)
    ports._verify_access.assert_not_called()


def test_route_drift_cannot_be_overwritten_at_cutover(monkeypatch):
    from nebius.api.nebius.vpc import v1

    from nebius_vpngw.deploy import replacement_routes as routes
    from nebius_vpngw.deploy.ordinary_route_ownership import snapshot
    from nebius_vpngw.deploy.ordinary_route_plan import request_record
    from nebius_vpngw.nebius.mutations import message_digest

    route = v1.Route(
        metadata=ResourceMetadata(
            id="route-exact", parent_id="table-exact", name="vpngw-10.20.0.0-24", resource_version=2
        ),
        spec=v1.RouteSpec(
            description="customer-maintained description",
            destination=v1.DestinationMatch(cidr="10.20.0.0/24"),
            next_hop=v1.NextHop(allocation=v1.AllocationNextHop(id="allocation-old")),
        ),
    )
    approved = {
        "id": "route-exact",
        "parent_id": "table-exact",
        "name": route.metadata.name,
        "revision": 1,
        "labels": {},
        "spec_sha256": message_digest(route.spec),
        "allocation_id": "allocation-old",
        "ownership": {"snapshot": snapshot(observations.route(route)), "instance_index": 0},
        "create": request_record(
            PreparedRequest(v1.CreateRouteRequest(metadata=route.metadata, spec=route.spec))
        ),
    }
    scope = {"network": "network", "consumers": []}
    approved["create"]["table_scope"] = scope
    monkeypatch.setattr(routes, "_table_scope", lambda *_: scope)
    service = SimpleNamespace(get=lambda *_args, **_kwargs: SimpleNamespace(wait=lambda: route))
    monkeypatch.setattr(v1, "RouteServiceClient", lambda _: service)
    cloud = SimpleNamespace(
        services=cloud_client(),
        completed=lambda _label: None,
        mutate=Mock(),
        settle=Mock(),
        require_receipts=Mock(),
        records={},
        journal=SimpleNamespace(project="project-test", gateway="gateway"),
    )
    with pytest.raises(RuntimeError, match="changed before"):
        routes.rebind(cloud, (approved,), "allocation-old", "allocation-new")
    cloud.mutate.assert_not_called()
    assert route.spec.next_hop.allocation.id == "allocation-old"


def test_retirement_requires_service_proof_before_any_delete(monkeypatch):
    from nebius_vpngw.deploy.replacement_cloud import Cloud

    cloud = Cloud.__new__(Cloud)
    cloud.settle = Mock()
    cloud.get_instance = Mock()
    cloud.mutate = Mock()
    proof = Mock(side_effect=RuntimeError("fresh candidate proof failed"))
    with pytest.raises(RuntimeError, match="fresh candidate"):
        cloud.retire("compute-source", "disk-source", owned_disk=True, candidate_verified=proof)
    cloud.get_instance.assert_not_called()
    cloud.mutate.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        None,
        "old-compute",
        "old-disk",
        "temporary-visible",
        "temporary-unknown",
        "artifact",
        "configuration",
        "unsettled",
    ],
)
def test_terminal_receipt_requires_current_service_and_exact_cleanup_without_mutations(
    tmp_path, monkeypatch, failure
):
    import hashlib

    import grpc
    from nebius.aio.service_error import RequestError, RequestStatusExtended
    from nebius.api.nebius.vpc import v1 as vpc

    from nebius_vpngw.deploy import replacement_ordinary as module

    ports = OrdinaryReplacement.__new__(OrdinaryReplacement)
    ports.wheel = tmp_path / "candidate.whl"
    ports.wheel.write_bytes(b"exact artifact")
    ports.instances = {"gateway": object()}
    ports.services = cloud_client()
    ports.manager = SimpleNamespace(
        _get_disk_by_id=Mock(return_value=object() if failure == "old-disk" else None)
    )
    ports._serving = Mock(return_value={"compute_id": "candidate", "boot_id": "boot"})
    cloud = SimpleNamespace(
        get_instance=Mock(return_value=object() if failure == "old-compute" else None)
    )
    monkeypatch.setattr(module, "Cloud", lambda *args, **kwargs: cloud)
    monkeypatch.setattr(module, "configuration_digest", lambda *args: "b" * 64)

    def get(*args, **kwargs):
        if failure == "temporary-visible":
            return SimpleNamespace(wait=lambda: object())
        code = (
            grpc.StatusCode.UNAVAILABLE
            if failure == "temporary-unknown"
            else grpc.StatusCode.NOT_FOUND
        )
        raise RequestError(RequestStatusExtended(code, "provider evidence", [], "", "", []))

    monkeypatch.setattr(vpc, "AllocationServiceClient", lambda sdk: SimpleNamespace(get=get))
    state = SimpleNamespace(
        state={
            "transaction": {
                "phase": "complete",
                "pending": None,
                "approval": "a" * 64,
                "operations": {"uncertain": {"status": "intent"}} if failure == "unsettled" else {},
                "results": {"0:prepare": {"temporary_allocation_id": "temporary"}},
                "plan": {
                    "operation_id": "c" * 64,
                    "artifact_sha256": "d" * 64
                    if failure == "artifact"
                    else hashlib.sha256(b"exact artifact").hexdigest(),
                    "configuration_sha256": "e" * 64 if failure == "configuration" else "b" * 64,
                    "members": [{"compute_id": "old", "disk_id": "old-disk", "owned_disk": True}],
                },
            }
        },
        save=Mock(),
    )
    if failure:
        with pytest.raises((RuntimeError, RequestError)):
            ports.terminal_receipt(state)
    else:
        assert ports.terminal_receipt(state)["members"] == [
            {"compute_id": "candidate", "boot_id": "boot"}
        ]
    state.save.assert_not_called()


@pytest.mark.parametrize("condition", ["free", "interface", "load-balancer", "empty", "unknown"])
def test_temporary_allocation_cleanup_requires_unassigned_sdk_status(monkeypatch, condition):
    import grpc
    from nebius.aio.service_error import RequestError, RequestStatusExtended
    from nebius.api.nebius.vpc import v1 as vpc

    from nebius_vpngw.deploy import replacement_ordinary as module

    status = vpc.AllocationStatus(state=vpc.AllocationStatus.State.ALLOCATED)
    if condition == "interface":
        status.assignment = vpc.Assignment(
            network_interface=vpc.NetworkInterfaceAssignment(instance_id="other")
        )
    elif condition == "load-balancer":
        status.assignment = vpc.Assignment(load_balancer=vpc.LoadBalancerAssignment())
    elif condition == "empty":
        status.assignment = vpc.Assignment()
    elif condition == "unknown":
        status = vpc.AllocationStatus()
    labels = {"role": "temporary-management"}
    allocation = vpc.Allocation(metadata=ResourceMetadata(id="temp", labels=labels), status=status)
    service = Mock()
    service.get.return_value.wait.side_effect = [
        allocation,
        RequestError(RequestStatusExtended(grpc.StatusCode.NOT_FOUND, "absent", [], "", "", [])),
    ]
    monkeypatch.setattr(vpc, "AllocationServiceClient", lambda sdk: service)
    cloud = Mock()
    cloud.labels.return_value = labels
    cloud.services = cloud_client()
    monkeypatch.setattr(module, "Cloud", lambda *args: cloud)
    ports = OrdinaryReplacement.__new__(OrdinaryReplacement)
    ports.services = cloud.services
    ports.result = Mock(return_value={"temporary_allocation_id": "temp"})
    ports.member = Mock(return_value={"logical_name": "gateway"})
    if condition == "free":
        ports._cleanup(object())
        cloud.mutate.assert_called_once()
        assert cloud.mutate.call_args.args[1].resource_id == "temp"
        assert service.get.call_count == 2
    else:
        with pytest.raises(RuntimeError, match="not confirmed unassigned"):
            ports._cleanup(object())
        cloud.mutate.assert_not_called()
