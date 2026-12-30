"""Accepted receipts must reach their originating service without another mutation."""

import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.common import v1 as common
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.iam import v1 as iam
from nebius.api.nebius.vpc import v1 as vpc
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.replacement_cloud import Cloud, effect_key, replacement_receipt_type
from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.deploy.vm_ha_cloud import (
    AcceptedCloudOperation,
    AmbiguousHACloudError,
    NebiusSDKCloudClient,
    VMHACloudOperationJournal,
)
from nebius_vpngw.nebius.identities import (
    CloudOperationIdError,
    OperationIdentityError,
    OperationResourceIdentityError,
)
from nebius_vpngw.nebius.mutations import message_digest
from nebius_vpngw.nebius.prepared import PreparedRequest

ROUTES = [
    (compute, "StopInstanceRequest", "InstanceServiceClient"),
    (compute, "UpdateInstanceRequest", "InstanceServiceClient"),
    (compute, "DeleteInstanceRequest", "InstanceServiceClient"),
    (compute, "CreateDiskRequest", "DiskServiceClient"),
    (compute, "DeleteDiskRequest", "DiskServiceClient"),
    (vpc, "CreateAllocationRequest", "AllocationServiceClient"),
    (vpc, "DeleteAllocationRequest", "AllocationServiceClient"),
    (vpc, "UpdateRouteRequest", "RouteServiceClient"),
    (vpc, "CreateRouteRequest", "RouteServiceClient"),
    (vpc, "DeleteRouteRequest", "RouteServiceClient"),
    (vpc, "CreateRouteTableRequest", "RouteTableServiceClient"),
    (vpc, "UpdateSubnetRequest", "SubnetServiceClient"),
    (vpc, "CreateSubnetRequest", "SubnetServiceClient"),
    (vpc, "UpdatePoolRequest", "PoolServiceClient"),
    (iam, "CreateServiceAccountRequest", "ServiceAccountServiceClient"),
    (iam, "CreateGroupRequest", "GroupServiceClient"),
    (iam, "CreateGroupMembershipRequest", "GroupMembershipServiceClient"),
    (iam, "CreateAccessPermitRequest", "AccessPermitServiceClient"),
    (iam, "CreateAuthPublicKeyRequest", "AuthPublicKeyServiceClient"),
]


def accepted_journal(request_type, *, label="effect", owner="fixture", member=0, members=1):
    """One accepted receipt in a journal whose owner binds its label's type.

    ``owner="fixture"`` approves ``request_type`` for the fixture label, as a
    feature owner's journal would for its own label; ``"replacement"`` uses the
    replacement owner's real label binding.
    """
    record = {
        "label": label,
        "status": "accepted",
        "cloud_operation_id": "opaque-operation",
        "resource_id": None,
        "request_sha256": "b" * 64,
        "submission_count": 1,
        "single_attempt": True,
    }
    if request_type is not None:
        record.update(request_type=request_type, request_metadata={})
    key = effect_key("a" * 64, member, label)
    transaction = {
        "member": 0,
        "approval": "a" * 64,
        "operations": {key: record},
        "results": {},
        "plan": {
            "operation_id": "c" * 32,
            "routes": [],
            "members": [
                {
                    "logical_name": f"gateway-{index}",
                    "compute_id": f"compute-{index}",
                    "disk_id": f"disk-{index}",
                }
                for index in range(members)
            ],
        },
    }

    def binding(key, receipt):
        if owner == "replacement":
            return replacement_receipt_type(transaction, key, receipt)
        return request_type

    journal = SimpleNamespace(
        state={"transaction": transaction}, save=Mock(), receipt_request_type=binding
    )
    return journal, record


def bound_service(monkeypatch, module, name, *, identifier="opaque-operation"):
    operation = SimpleNamespace(
        id=identifier,
        resource_id="exact-resource",
        sync_wait=Mock(),
        done=lambda: True,
        successful=lambda: True,
    )
    service = Mock()
    service.operation_service.return_value.get.return_value.wait.return_value = operation
    factory = Mock(return_value=service)
    monkeypatch.setattr(module, name, factory)
    generic = Mock(side_effect=AssertionError("unbound operation lookup"))
    monkeypatch.setattr(common, "OperationServiceClient", generic)
    return service, factory, generic


@pytest.mark.parametrize("module,request_type,service_name", ROUTES)
def test_accepted_receipt_routes_to_origin_without_resubmission(
    monkeypatch, module, request_type, service_name
):
    service, factory, generic = bound_service(monkeypatch, module, service_name)
    journal, record = accepted_journal(request_type)
    sdk = SimpleNamespace(sync_close=lambda: None)
    Cloud(cloud_client(sdk), journal).settle()
    factory.assert_called_once_with(sdk)
    generic.assert_not_called()
    assert [call[0] for call in service.mock_calls] == [
        "operation_service",
        "operation_service().get",
        "operation_service().get().wait",
    ]
    assert service.operation_service.return_value.get.call_args.args[0].id == "opaque-operation"
    assert record["status"] == "settled" and record["resource_id"] == "exact-resource"
    assert record["submission_count"] == 1


@pytest.mark.parametrize("owner", ["provisioning", "replacement"])
def test_secret_free_compute_creation_receipt_uses_its_owner(monkeypatch, owner):
    service, _, generic = bound_service(monkeypatch, compute, "InstanceServiceClient")
    label = "compute:gateway-0" if owner == "provisioning" else "create-candidate"
    journal, record = accepted_journal(None, label=label, owner=owner)
    request = compute.CreateInstanceRequest()
    request.spec.cloud_init_user_data = "private-bootstrap-must-stay-out-of-receipt"
    record["request_sha256"] = message_digest(request)
    restore = Mock(return_value=PreparedRequest(request)) if owner == "provisioning" else None
    Cloud(cloud_client(), journal, restore_request=restore).settle()
    generic.assert_not_called()
    service.operation_service.assert_called_once_with()
    assert record["status"] == "settled" and record["submission_count"] == 1
    assert "request_metadata" not in record and "request_type" not in record
    assert request.spec.cloud_init_user_data not in str(journal.state)
    if restore is not None:
        restore.assert_called_once_with(record)


@pytest.mark.parametrize("request_type", [None, "UnknownRequest"])
def test_missing_or_unknown_operation_origin_grants_no_lookup(monkeypatch, request_type):
    _, factory, generic = bound_service(monkeypatch, compute, "InstanceServiceClient")
    journal, _ = accepted_journal(request_type)
    before = deepcopy(journal.state)
    with pytest.raises(RuntimeError, match="(operation service|approved owner) binding"):
        Cloud(cloud_client(), journal).settle()
    assert journal.state == before
    factory.assert_not_called()
    generic.assert_not_called()
    journal.save.assert_not_called()


def test_changed_secret_free_creation_request_cannot_select_operation_service(monkeypatch):
    _, factory, generic = bound_service(monkeypatch, compute, "InstanceServiceClient")
    journal, _ = accepted_journal(None)
    before = deepcopy(journal.state)
    with pytest.raises(RuntimeError, match="request reconstruction changed"):
        Cloud(
            cloud_client(),
            journal,
            restore_request=lambda _: PreparedRequest(compute.CreateInstanceRequest()),
        ).settle()
    assert journal.state == before
    factory.assert_not_called()
    generic.assert_not_called()


def test_replacement_creation_label_without_a_planned_member_key_grants_no_lookup(monkeypatch):
    _, factory, generic = bound_service(monkeypatch, compute, "InstanceServiceClient")
    journal, _ = accepted_journal(None, label="create-candidate", owner="replacement", member=1)
    before = deepcopy(journal.state)
    with pytest.raises(RuntimeError, match="does not bind its label and member"):
        Cloud(cloud_client(), journal).settle()
    assert journal.state == before
    factory.assert_not_called()
    generic.assert_not_called()


def test_a_prior_members_creation_receipt_settles_under_its_own_key(monkeypatch):
    """Settlement from a later member keeps each receipt's own member binding."""
    service, _, generic = bound_service(monkeypatch, compute, "InstanceServiceClient")
    journal, record = accepted_journal(
        None, label="create-candidate", owner="replacement", member=0, members=2
    )
    Cloud(cloud_client(), journal, member_index=1).settle()
    generic.assert_not_called()
    service.operation_service.assert_called_once_with()
    assert record["status"] == "settled" and "request_type" not in record


def test_unavailable_accepted_lookup_preserves_receipt_and_submission_count(monkeypatch):
    service, _, generic = bound_service(monkeypatch, compute, "DiskServiceClient")
    service.operation_service.return_value.get.return_value.wait.side_effect = TimeoutError()
    journal, _ = accepted_journal("CreateDiskRequest")
    before = deepcopy(journal.state)
    with pytest.raises(TimeoutError):
        Cloud(cloud_client(), journal).settle()
    assert journal.state == before
    journal.save.assert_not_called()
    generic.assert_not_called()
    service.create.assert_not_called()


@pytest.mark.parametrize(
    "kind", ["stop-instance", "start-instance", "set-alias-present", "set-alias-absent"]
)
def test_ha_accepted_compute_operation_uses_bound_read_only_lookup(tmp_path, monkeypatch, kind):
    service, _, generic = bound_service(monkeypatch, compute, "InstanceServiceClient")
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = AcceptedCloudOperation("action-original", kind, "opaque-operation")
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    options = Mock(side_effect=AssertionError("accepted mutation was resubmitted"))
    client._mutate(
        action_operation_id=accepted.action_operation_id,
        kind=kind,
        request=Mock(),
        request_options=options,
        expected_resource_id="exact-resource",
    )
    assert journal.load() is None
    generic.assert_not_called()
    options.assert_not_called()
    service.start.assert_not_called()
    service.stop.assert_not_called()
    service.operation_service.assert_called_once_with()


def test_ha_wrong_operation_response_retains_receipt(tmp_path, monkeypatch):
    bound_service(monkeypatch, compute, "InstanceServiceClient", identifier="foreign-operation")
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = AcceptedCloudOperation("action-original", "stop-instance", "opaque-operation")
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    with pytest.raises(AmbiguousHACloudError, match="operation identity"):
        client.finalize_accepted_operation(accepted, "exact-resource")
    assert journal.load() == accepted


@pytest.mark.parametrize(
    ("returned_operation", "returned_instance", "error_type"),
    [
        ("foreign-operation", "vm-expected", OperationIdentityError),
        ("opaque-operation", "vm-foreign", OperationResourceIdentityError),
    ],
)
def test_start_recovery_distinguishes_operation_and_resource_identity(
    tmp_path, monkeypatch, returned_operation, returned_instance, error_type
):
    service, _, generic = bound_service(
        monkeypatch, compute, "InstanceServiceClient", identifier=returned_operation
    )
    lookup = service.operation_service.return_value.get
    response = lookup.return_value.wait.return_value
    response.resource_id = returned_instance
    response.done = Mock(side_effect=AssertionError("inspected status before proving identity"))
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = AcceptedCloudOperation("action-original", "start-instance", "opaque-operation")
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    with pytest.raises(AmbiguousHACloudError) as caught:
        client.observe_accepted_start(accepted, "vm-expected")
    assert type(caught.value.__cause__) is error_type
    assert journal.load() == accepted
    assert not (tmp_path / "rearm-operation-result.json").exists()
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == accepted.cloud_operation_id
    response.done.assert_not_called()
    generic.assert_not_called()
    service.start.assert_not_called()


@pytest.mark.parametrize("value", [None, "", 7, "two operations"])
def test_malformed_accepted_journal_does_not_grant_dispatch(tmp_path, monkeypatch, value):
    service, factory, _ = bound_service(monkeypatch, compute, "InstanceServiceClient")
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    journal.save(AcceptedCloudOperation("action-original", "start-instance", "opaque-operation"))
    record = json.loads(journal.path.read_text())
    record["cloud_operation_id"] = value
    journal.path.write_text(json.dumps(record))
    before = journal.path.read_bytes()
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    with pytest.raises(CloudOperationIdError):
        client.submit_start("vm", "action-original")
    assert journal.path.read_bytes() == before
    factory.assert_not_called()
    service.start.assert_not_called()


@pytest.mark.parametrize("identifier", ["opaque-operation", "foreign-operation"])
@pytest.mark.parametrize(
    ("action", "request_name"),
    [
        ("create", "CreateRouteRequest"),
        ("delete", "DeleteRouteRequest"),
        ("restore", "CreateRouteRequest"),
    ],
)
def test_ha_route_receipt_uses_origin_and_exact_operation_identity(
    monkeypatch, identifier, action, request_name
):
    service, _, generic = bound_service(
        monkeypatch, vpc, "RouteServiceClient", identifier=identifier
    )
    backend = NebiusSDKRouteBackend(cloud_client())
    if identifier == "foreign-operation":
        with pytest.raises(RuntimeError, match="operation identity"):
            backend._resume_operation("opaque-operation", action)
    else:
        operation = backend._resume_operation("opaque-operation", action)
        assert operation.id == identifier
        assert operation.mutation.request_name == request_name
    generic.assert_not_called()
    service.operation_service.assert_called_once_with()
    service.create.assert_not_called()
    service.delete.assert_not_called()


@pytest.mark.parametrize("successful", [True, False])
def test_rearm_port_reopens_terminal_outcome_before_separate_ack(tmp_path, monkeypatch, successful):
    from nebius_vpngw.agent.vm_ha_rearm import (
        REARM_CHECKPOINT_PATH,
        RearmCheckpoint,
        SDKRearmCloudPort,
        _write_checkpoint,
    )
    from nebius_vpngw.deploy.vm_ha_cloud import PermanentHACloudError

    path = tmp_path / "rearm-cloud-operation.json"
    binding = SimpleNamespace(nodes=[SimpleNamespace(node_id="node", compute_id="vm")])

    def reopen():
        return SDKRearmCloudPort(
            cloud_client(), journal=VMHACloudOperationJournal(path), binding=binding
        )

    _write_checkpoint(
        tmp_path / REARM_CHECKPOINT_PATH.name,
        RearmCheckpoint("promotion", "node", "revision", "action", "starting", 0.0),
    )
    operation = SimpleNamespace(
        id="opaque",
        resource_id="vm",
        done=lambda: True,
        successful=lambda: successful,
        sync_wait=Mock(side_effect=AssertionError("nonblocking Start waited")),
    )
    service = Mock()
    service.start.return_value.wait.return_value = operation
    lookup = service.operation_service.return_value.get
    lookup.return_value.wait.return_value = operation
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: service)
    original = reopen()
    if successful:
        original.start_instance("vm", "action")
        # Even re-entry through submission while already terminal retains acceptance.
        reopen().start_instance("vm", "action")
    else:
        with pytest.raises(PermanentHACloudError):
            original.start_instance("vm", "action")

    accepted = AcceptedCloudOperation("action", "start-instance", "opaque")
    assert reopen().accepted_operation() == accepted
    if successful:
        reopen().finalize_accepted_start(accepted)
    else:
        with pytest.raises(PermanentHACloudError):
            reopen().finalize_accepted_start(accepted)

    result = json.loads((tmp_path / "rearm-operation-result.json").read_text())
    assert result["cloud_operation_id"] == accepted.cloud_operation_id
    assert result["successful"] is successful

    calls_before_restart = lookup.call_count
    assert calls_before_restart == (2 if successful else 1)
    assert lookup.call_args.args[0].id == "opaque"
    after_crash = reopen()
    assert after_crash.accepted_operation() == accepted
    if successful:
        after_crash.finalize_accepted_start(accepted)
    else:
        with pytest.raises(PermanentHACloudError):
            after_crash.finalize_accepted_start(accepted)
    assert lookup.call_count == calls_before_restart
    assert after_crash.accepted_operation() == accepted
    after_crash.acknowledge_accepted_start(accepted)
    assert reopen().accepted_operation() is None
    service.start.assert_called_once()
    operation.sync_wait.assert_not_called()
