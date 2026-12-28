import json
from types import SimpleNamespace

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute import v1 as compute
from test_replacement import plan

from nebius_vpngw.deploy.replacement import Journal, digest
from nebius_vpngw.deploy.replacement_cloud import Cloud, CloudOperationRejected, message_digest


@pytest.mark.parametrize("settled", [False, True])
def test_public_detachment_absent_optional_message_is_success(monkeypatch, settled):
    nic = compute.NetworkInterfaceSpec()
    if not settled:
        nic.public_ip_address = compute.PublicIPAddress(allocation_id="original", static=True)
    source = compute.Instance(spec=compute.InstanceSpec(network_interfaces=[nic]))
    cloud = object.__new__(Cloud)
    updates = []
    monkeypatch.setattr(cloud, "require_stopped", lambda identifier: source)
    monkeypatch.setattr(cloud, "completed", lambda label: "source" if settled else None)

    def update(instance, label, edit):
        updates.append(label)
        edit(instance.metadata, instance.spec)

    monkeypatch.setattr(cloud, "update", update)
    cloud.detach_public("source", ("original",), "detach")
    assert source.spec.network_interfaces[0].public_ip_address is None
    assert updates == ([] if settled else ["detach"])
    source.spec.network_interfaces = [
        compute.NetworkInterfaceSpec(
            public_ip_address=compute.PublicIPAddress(allocation_id="other")
        )
    ]
    with pytest.raises(RuntimeError, match="detachment|attachment changed"):
        cloud.detach_public("source", ("original",), "detach")


@pytest.mark.parametrize("kind", ["stop", "update", "update-opaque"])
def test_lost_acceptance_receipt_replays_exact_request_before_observing_state(
    tmp_path, monkeypatch, kind
):
    desired = plan()
    captured = []
    private_user_data = "fixture-private-host-key-never-written-to-journal"
    original = compute.Instance(
        metadata=ResourceMetadata(id="compute-old", parent_id=desired.project_id),
        spec=compute.InstanceSpec(cloud_init_user_data=private_user_data),
    )
    if kind == "update-opaque":
        original.spec.__pb2_message__.MergeFromString(b"\xf8\x07\x01")
    request = (
        compute.StopInstanceRequest(id="compute-old")
        if kind == "stop"
        else compute.UpdateInstanceRequest(
            metadata=ResourceMetadata(
                id="compute-old",
                parent_id=desired.project_id,
                name="gateway-test-0",
                resource_version=7,
            ),
            spec=original.spec,
        )
    )

    def interrupted(req, **kwargs):
        captured.append((message_digest(req), kwargs["metadata"]))
        raise TimeoutError("provider accepted, response lost")

    operation = SimpleNamespace(
        id="operation-accepted",
        resource_id="compute-old",
        sync_wait=lambda **kw: None,
        successful=lambda: True,
    )

    def replay(req, **kwargs):
        captured.append((message_digest(req), kwargs["metadata"]))
        return SimpleNamespace(wait=lambda: operation)

    monkeypatch.setattr(
        compute, "InstanceServiceClient", lambda _: SimpleNamespace(stop=replay, update=replay)
    )
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(object(), journal)
        with pytest.raises(TimeoutError):
            cloud.mutate(kind, request, interrupted)
        state = journal.bundle.read_text()
        assert private_user_data not in state
        assert "cloud_init_user_data" not in state
        assert (
            next(iter(json.loads(state)["transaction"]["operations"].values()))["status"]
            == "intent"
        )
        predecessor = tmp_path / "uncertain-receipt.json"
        predecessor.write_text(state)
        predecessor.chmod(0o600)
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        cloud = Cloud(object(), journal)
        monkeypatch.setattr(cloud, "get_instance", lambda _: original)
        cloud.settle()
        assert cloud.completed(kind) == "compute-old"
        completed = journal.path.read_bytes()
        journal.import_bundle(predecessor)
        assert journal.path.read_bytes() == completed
    assert len(captured) == 2
    assert captured[0] == captured[1]


def test_recovery_does_not_replay_update_with_changed_private_user_data(tmp_path, monkeypatch):
    desired = plan()
    request = compute.UpdateInstanceRequest(
        metadata=ResourceMetadata(id="compute-old", resource_version=7),
        spec=compute.InstanceSpec(cloud_init_user_data="fixture-original"),
    )
    submitted = []
    monkeypatch.setattr(
        compute,
        "InstanceServiceClient",
        lambda _: SimpleNamespace(update=lambda *args, **kw: submitted.append(args)),
    )
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(object(), journal)
        with pytest.raises(TimeoutError):
            cloud.mutate(
                "update", request, lambda *args, **kw: (_ for _ in ()).throw(TimeoutError())
            )
        monkeypatch.setattr(
            cloud,
            "get_instance",
            lambda _: compute.Instance(
                metadata=ResourceMetadata(id="compute-old", resource_version=7),
                spec=compute.InstanceSpec(cloud_init_user_data="fixture-drift"),
            ),
        )
        with pytest.raises(RuntimeError, match="reconstruction changed"):
            cloud.settle()
    assert submitted == []


def request_error(code):
    from nebius.aio.service_error import RequestError, RequestStatusExtended

    return RequestError(RequestStatusExtended(code, "private provider detail", [], "", "", []))


@pytest.mark.parametrize("code_name", ["ABORTED", "FAILED_PRECONDITION", "INVALID_ARGUMENT"])
def test_definitive_request_rejection_is_not_replayed_forever(tmp_path, code_name):
    from grpc import StatusCode

    desired = plan()
    request = compute.UpdateInstanceRequest(
        metadata=ResourceMetadata(id="compute-old", resource_version=7),
        spec=compute.InstanceSpec(),
    )
    submitted = []

    def reject(*args, **kwargs):
        assert kwargs["retries"] == 0
        submitted.append(args)
        raise request_error(getattr(StatusCode, code_name))

    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        with pytest.raises(CloudOperationRejected, match="request was rejected"):
            Cloud(object(), journal).mutate("update", request, reject)
        record = next(iter(journal.state["transaction"]["operations"].values()))
        assert record["status"] == "rejected"
        assert record["failure"] == {"kind": "request", "code": code_name}
        assert record["submission_count"] == 1
        assert record["single_attempt"] is True
        assert "private provider detail" not in journal.path.read_text()
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        cloud = Cloud(object(), journal)
        cloud.settle(require_success=False)
        with pytest.raises(CloudOperationRejected, match="review a successor"):
            cloud.mutate("update", request, reject)
    assert len(submitted) == 1


def test_rejection_after_uncertain_submission_does_not_prove_no_effect(tmp_path):
    from grpc import StatusCode

    desired = plan()
    request = compute.StopInstanceRequest(id="compute-old")
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(object(), journal)
        with pytest.raises(TimeoutError):
            cloud.mutate("stop", request, lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
        record = next(iter(cloud.records.values()))
        assert record["submission_count"] == 1
        with pytest.raises(CloudOperationRejected):
            cloud._submit(
                record,
                next(iter(cloud.records)),
                request,
                lambda *a, **k: (_ for _ in ()).throw(request_error(StatusCode.ABORTED)),
            )
        assert record["submission_count"] == 2
        assert record["status"] == "rejected"


@pytest.mark.parametrize(
    "code_name", ["DEADLINE_EXCEEDED", "UNAVAILABLE", "UNKNOWN", "CANCELLED", "INTERNAL"]
)
def test_transport_and_cancellation_errors_remain_uncertain(tmp_path, code_name):
    from grpc import StatusCode
    from nebius.aio.service_error import RequestError

    desired = plan()
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))

        def uncertain(*args, **kwargs):
            raise request_error(getattr(StatusCode, code_name))

        with pytest.raises(RequestError):
            Cloud(object(), journal).mutate(
                "stop", compute.StopInstanceRequest(id="compute-old"), uncertain
            )
        record = next(iter(journal.state["transaction"]["operations"].values()))
        assert record["status"] == "intent"
        assert "failure" not in record


def test_terminal_operation_failure_is_durable_but_never_success(tmp_path):
    from grpc import StatusCode

    desired = plan()
    operation = SimpleNamespace(
        id="operation-failed",
        sync_wait=lambda **kwargs: None,
        successful=lambda: False,
        done=lambda: True,
        status=lambda: SimpleNamespace(code=StatusCode.ABORTED),
    )
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(object(), journal)
        with pytest.raises(CloudOperationRejected, match="operation failed"):
            cloud.mutate(
                "stop",
                compute.StopInstanceRequest(id="compute-old"),
                lambda *args, **kwargs: SimpleNamespace(wait=lambda: operation),
            )
        record = next(iter(journal.state["transaction"]["operations"].values()))
        assert record["status"] == "failed"
        assert record["cloud_operation_id"] == "operation-failed"
        cloud.settle(require_success=False)
        with pytest.raises(CloudOperationRejected):
            cloud.completed("stop")


@pytest.mark.parametrize(
    "drift",
    [
        None,
        "operation",
        "resource",
        "status",
        "pending",
        "request",
        "disk",
        "primary",
        "management",
        "ambiguous",
        "unknown",
        "absent",
    ],
)
def test_private_candidate_lost_reply_needs_exact_compute_history(monkeypatch, drift):
    from unittest.mock import Mock

    from google.protobuf.any_pb2 import Any
    from grpc import StatusCode
    from tests.unit.test_vm_ha_cloud import _request_error

    from nebius_vpngw.deploy.replacement_cloud import effect_key

    mapping = plan().mapping()
    member = mapping["members"][0]
    member["desired_security_groups"] = [
        dict(
            name="eth0", subnet_id="subnet", network_id="network", explicit_ids=[], effective_ids=[]
        )
    ]
    tx = dict(member=0, approval=digest(mapping), plan=mapping, operations={})
    journal = SimpleNamespace(
        project=mapping["project_id"], state=dict(transaction=tx), save=Mock()
    )
    cloud = Cloud(object(), journal)
    for name, kind, identifier in (
        ("create-candidate-boot", "Disk", "disk"),
        ("create-management-allocation", "Allocation", "public"),
        ("create-candidate-primary", "Allocation", "private"),
    ):
        tx["operations"][effect_key(tx["approval"], 0, name)] = dict(
            label=name,
            request_type=f"Create{kind}Request",
            status="settled",
            resource_id=identifier,
        )
    meta = dict(
        parent_id=journal.project,
        name=member["candidate_name"],
        labels=cloud.labels(member["logical_name"], "candidate"),
    )
    spec = compute.InstanceSpec(
        boot_disk=compute.AttachedDiskSpec(existing_disk=compute.ExistingDisk(id="disk")),
        network_interfaces=[
            compute.NetworkInterfaceSpec(
                name="eth0",
                subnet_id="subnet",
                ip_address=compute.IPAddress(allocation_id="private"),
                public_ip_address=compute.PublicIPAddress(allocation_id="public"),
            )
        ],
        cloud_init_user_data="synthetic-bootstrap",
    )
    request = compute.CreateInstanceRequest(metadata=ResourceMetadata(**meta), spec=spec)
    submit = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        cloud.mutate("create-candidate", request, submit)
    record = tx["operations"][effect_key(tx["approval"], 0, "create-candidate")]
    assert "synthetic-bootstrap" not in json.dumps(record)
    packed = Any()
    packed.Pack(
        (compute.CreateInstanceRequest() if drift == "request" else request).__pb2_message__
    )
    op = SimpleNamespace(
        id="op",
        resource_id="other" if drift == "resource" else "vm",
        request=packed,
        HasField=lambda key: drift != "pending",
        status=SimpleNamespace(code=1 if drift == "status" else 0),
    )
    ops = [op]
    if drift == "ambiguous":
        ops.append(SimpleNamespace(**{**vars(op), "id": "duplicate"}))
    if drift == "unknown":
        ops = []
    if drift == "operation":
        record.update(status="accepted", cloud_operation_id="another")
    nic = SimpleNamespace(
        name="eth0",
        ip_address=SimpleNamespace(allocation_id="other" if drift == "primary" else "private"),
        public_ip_address=SimpleNamespace(
            allocation_id="other" if drift == "management" else "public"
        ),
    )
    vm = SimpleNamespace(
        metadata=ResourceMetadata(id="vm", **meta),
        spec=compute.InstanceSpec(
            boot_disk=compute.AttachedDiskSpec(
                existing_disk=compute.ExistingDisk(id="other" if drift == "disk" else "disk")
            ),
            network_interfaces=spec.network_interfaces,
        ),
        status=SimpleNamespace(network_interfaces=[nic]),
    )
    service = Mock()
    service.get_by_name.return_value.wait.return_value = vm
    if drift == "absent":
        service.get_by_name.return_value.wait.side_effect = _request_error(StatusCode.NOT_FOUND)
    service.operation_service.return_value.list.return_value.wait.return_value = SimpleNamespace(
        operations=ops, next_page_token=""
    )
    service.operation_service.return_value.get.return_value.wait.side_effect = _request_error(
        StatusCode.UNIMPLEMENTED
    )
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: service)
    journal.save.reset_mock()
    if drift:
        with pytest.raises(RuntimeError):
            cloud.mutate("create-candidate", request, submit)
        assert record["status"] in ("accepted", "intent")
        journal.save.assert_not_called()
    else:
        assert cloud.observe_compute_completion("create-candidate") == "vm"
        journal.save.assert_not_called()
        assert cloud.mutate("create-candidate", request, submit) == "vm"
        assert record["status"] == "settled" and record["cloud_operation_id"] == "op"
        journal.save.assert_called_once()
    assert submit.call_count == 1


def test_unsubmitted_candidate_name_must_be_free(tmp_path, monkeypatch):
    from unittest.mock import Mock

    desired = plan()
    service = Mock()
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _: service)
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(None, journal)
        with pytest.raises(RuntimeError, match="occupied"):
            cloud.require_candidate_absent()
        assert not cloud.records
        service.create.assert_not_called()


@pytest.mark.parametrize("assigned", [False, True])
@pytest.mark.parametrize("submitted", [0, 1])
def test_temporary_delete_rechecks_assignment_on_transport_replay(
    tmp_path, monkeypatch, submitted, assigned
):
    from unittest.mock import Mock

    from nebius.api.nebius.vpc import v1 as vpc

    desired = plan()
    service = Mock()
    monkeypatch.setattr(vpc, "AllocationServiceClient", lambda _: service)
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        tx = journal.state["transaction"]
        tx["pending"] = "verify-retired"
        tx["results"]["0:prepare"] = {"temporary_allocation_id": "temporary"}
        cloud = Cloud(object(), journal)
        allocation = vpc.Allocation(
            metadata=ResourceMetadata(
                id="temporary",
                parent_id=desired.project_id,
                labels=cloud.labels(desired.members[0].logical_name, "temporary-management"),
            ),
            status=vpc.AllocationStatus(state=vpc.AllocationStatus.State.ALLOCATED),
        )
        service.get.return_value.wait.return_value = allocation
        service.delete.side_effect = TimeoutError("interrupted")
        with pytest.raises(TimeoutError):
            cloud.mutate(
                "delete-temporary-allocation",
                vpc.DeleteAllocationRequest(id="temporary"),
                service.delete,
            )
        record = next(iter(tx["operations"].values()))
        record["submission_count"] = submitted
        journal.save()
        service.delete.reset_mock()
        if assigned:
            allocation.status.assignment = vpc.Assignment(
                load_balancer=vpc.LoadBalancerAssignment()
            )
        else:
            allocation.metadata.labels = {}
        with pytest.raises(RuntimeError, match="unassigned|ownership changed"):
            cloud.settle()
        service.delete.assert_not_called()


@pytest.mark.parametrize("applied", [False, True])
def test_owner_intent_waits_for_locked_publication_even_on_indirect_replay(
    tmp_path, monkeypatch, applied
):
    from unittest.mock import Mock

    from test_vm_ha_prepared_replacement import active_state
    from test_vm_ha_prepared_replacement import plan as ha_plan

    from nebius_vpngw.deploy.replacement import Member, Plan

    mapping = ha_plan(active_state())
    desired = Plan(**{**mapping, "members": tuple(Member(**m) for m in mapping["members"])})
    service = Mock()
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _: service)
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        admission = Mock()
        cloud = Cloud(object(), journal, member_index=0, admit_request=admission)
        name = desired.members[0].logical_name
        vm = compute.Instance(
            metadata=ResourceMetadata(
                id="new",
                parent_id=desired.project_id,
                name=name,
                labels=cloud.labels(name, "committed"),
                resource_version=2,
            ),
            spec=compute.InstanceSpec(),
        )
        monkeypatch.setattr(cloud, "get_instance", lambda _: vm)

        def publish(revision):
            cloud.rename(
                "new",
                name,
                logical=name,
                role="active",
                label="complete-candidate",
                locked_owner_revision=revision,
            )

        service.update.side_effect = TimeoutError("interrupted")
        with pytest.raises(TimeoutError):
            publish("2")
        if applied:
            vm.metadata.labels = cloud.labels(name, "active")
            vm.metadata.resource_version = 3
        else:
            next(iter(cloud.records.values()))["submission_count"] = 0
        service.update.reset_mock()
        cloud.settle()
        assert cloud.completed("complete-candidate") is None
        service.update.assert_not_called()
        with pytest.raises(RuntimeError, match="locked Compute revision"):
            publish(None)
        admission.side_effect = RuntimeError("lost lock")
        with pytest.raises(RuntimeError, match="lost lock"):
            publish(str(vm.metadata.resource_version))
        service.update.assert_not_called()
        admission.side_effect = None

        def accepted(request, **kwargs):
            assert request.metadata.resource_version == 2
            vm.metadata.labels = cloud.labels(name, "active")
            return SimpleNamespace(
                wait=lambda: SimpleNamespace(
                    id="accepted",
                    resource_id="new",
                    successful=lambda: True,
                    sync_wait=lambda **kwargs: None,
                )
            )

        service.update.side_effect = accepted
        publish(str(vm.metadata.resource_version))
        assert cloud.completed("complete-candidate") == "new"
        service.update.assert_called_once()


def test_oversized_replacement_never_overwrites_the_readable_checkpoint(tmp_path):
    from nebius_vpngw.deploy.operator_guest import LIMIT

    desired = plan()
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        image = journal.bundle.read_bytes()
        journal.state["transaction"]["results"]["oversized"] = "x" * LIMIT
        with pytest.raises(RuntimeError, match="size limit"):
            journal.save()
        assert journal.bundle.read_bytes() == image
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        assert "oversized" not in journal.state["transaction"]["results"]
