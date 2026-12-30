from types import SimpleNamespace

import pytest
from grpc import StatusCode
from nebius.api.nebius.compute import v1 as compute
from tests.sdk_boundary import cloud_client, serve

from nebius_vpngw.deploy.repair_cloud import CloudJournal
from nebius_vpngw.deploy.repair_cloud_retry import RepairCloud
from nebius_vpngw.deploy.replacement_cloud import CloudOperationRejected
from nebius_vpngw.nebius.prepared import PreparedRequest


def owner(tmp_path):
    journal = CloudJournal(
        tmp_path / "repair",
        operation="a" * 32,
        intent={"project": "project-fixture", "targets": [{"compute": "compute-retained"}]},
    )
    return RepairCloud(cloud_client(), journal, member_index=0, operation_scope=journal.operation)


def operation(identifier, *, success):
    return SimpleNamespace(
        id=identifier,
        resource_id="compute-retained",
        sync_wait=lambda **kwargs: None,
        successful=lambda: success,
        done=lambda: True,
        status=lambda: SimpleNamespace(code=StatusCode.OK if success else StatusCode.ABORTED),
    )


def test_confirmed_repair_retries_terminal_failure_with_new_key_and_preserves_evidence(
    tmp_path, monkeypatch
):
    cloud = owner(tmp_path)
    keys = []
    request = PreparedRequest(compute.StopInstanceRequest(id="compute-retained"))

    def submit(_request, **kwargs):
        keys.append(kwargs["metadata"])
        return SimpleNamespace(
            wait=lambda: operation("operation-" + str(len(keys)), success=len(keys) > 1)
        )

    serve(monkeypatch, submit)
    with pytest.raises(CloudOperationRejected):
        cloud.mutate("repair-stop-gateway-0-1", request)
    failed = next(iter(cloud.records.values())).copy()
    assert cloud.mutate("repair-stop-gateway-0-1", request) == "compute-retained"
    assert keys[0] != keys[1]
    assert len(cloud.records) == 2
    assert next(iter(cloud.records.values())) == failed
    assert failed["status"] == "failed" and failed["cloud_operation_id"] == "operation-1"
    assert cloud.completed("repair-stop-gateway-0-1") == "compute-retained"
    assert cloud.mutate("repair-stop-gateway-0-1", request) == "compute-retained"
    assert len(keys) == 2


def test_settlement_accepts_newly_observed_terminal_failure_without_faking_success(
    tmp_path, monkeypatch
):
    cloud = owner(tmp_path)
    request = PreparedRequest(compute.StopInstanceRequest(id="compute-retained"))
    accepted = operation("operation-accepted", success=False)
    monkeypatch.setattr(
        accepted, "sync_wait", lambda **kwargs: (_ for _ in ()).throw(TimeoutError())
    )
    serve(monkeypatch, lambda *_a, **_k: SimpleNamespace(wait=lambda: accepted))
    with pytest.raises(TimeoutError):
        cloud.mutate("repair-stop-gateway-0-1", request)
    assert next(iter(cloud.records.values()))["status"] == "accepted"
    serve(
        monkeypatch,
        lambda *_a, **_k: accepted,
        operation_get=lambda *_a, **_k: SimpleNamespace(
            wait=lambda: operation("operation-accepted", success=False)
        ),
    )
    cloud.settle()
    assert next(iter(cloud.records.values()))["status"] == "failed"
    assert cloud.completed("repair-stop-gateway-0-1") is None


def test_uncertain_receipt_does_not_gain_new_retry_identity(tmp_path, monkeypatch):
    cloud = owner(tmp_path)
    keys = []

    def unavailable(_request, **kwargs):
        keys.append(kwargs["metadata"])
        raise TimeoutError("provider response unavailable")

    request = PreparedRequest(compute.StopInstanceRequest(id="compute-retained"))
    serve(monkeypatch, unavailable)
    with pytest.raises(TimeoutError):
        cloud.mutate("repair-stop-gateway-0-1", request)
    with pytest.raises(TimeoutError):
        cloud.mutate("repair-stop-gateway-0-1", request)
    assert keys[0] == keys[1]
    assert len(cloud.records) == 1
    assert next(iter(cloud.records.values()))["status"] == "intent"


@pytest.mark.parametrize("code", [StatusCode.ABORTED, StatusCode.PERMISSION_DENIED])
def test_rejected_replay_blocks_new_repair_identity_even_after_reopen(tmp_path, monkeypatch, code):
    from tests.unit.test_replacement_cloud_recovery import request_error

    keys = []
    request = PreparedRequest(compute.StopInstanceRequest(id="compute-retained"))

    def submit(_request, **kwargs):
        keys.append(kwargs["metadata"])
        if len(keys) == 1:
            raise TimeoutError("lost acknowledgement")
        if len(keys) == 2:
            raise request_error(code)
        return SimpleNamespace(wait=lambda: operation("unexpected-operation", success=True))

    serve(monkeypatch, submit)
    cloud = owner(tmp_path)
    with pytest.raises(TimeoutError):
        cloud.mutate("repair-stop-gateway-0-1", request)
    with pytest.raises(RuntimeError, match="original repair request"):
        cloud.mutate("repair-stop-gateway-0-1", request)
    reopened = owner(tmp_path)
    with pytest.raises(RuntimeError, match="original repair request"):
        reopened.settle()
    with pytest.raises(RuntimeError, match="original repair request"):
        reopened.mutate("repair-stop-gateway-0-2", request)
    assert len(keys) == 2 and keys[0] == keys[1]
    (receipt,) = reopened.records.values()
    assert receipt["status"] == "rejected" and receipt["submission_count"] == 2


def test_proven_first_rejection_allows_fresh_repair_attempt(tmp_path, monkeypatch):
    from tests.unit.test_replacement_cloud_recovery import request_error

    keys = []
    request = PreparedRequest(compute.StopInstanceRequest(id="compute-retained"))

    def submit(_request, **kwargs):
        keys.append(kwargs["metadata"])
        if len(keys) == 1:
            raise request_error(StatusCode.ABORTED)
        return SimpleNamespace(wait=lambda: operation("retry", success=True))

    serve(monkeypatch, submit)
    cloud = owner(tmp_path)
    with pytest.raises(CloudOperationRejected):
        cloud.mutate("repair-stop-gateway-0-1", request)
    assert owner(tmp_path).mutate("repair-stop-gateway-0-1", request) == "compute-retained"
    assert len(keys) == 2 and keys[0] != keys[1]
