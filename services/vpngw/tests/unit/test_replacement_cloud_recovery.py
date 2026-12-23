import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute import v1 as compute
from test_replacement import plan
from tests.sdk_boundary import cloud_client, issued, serve

from nebius_vpngw.deploy.replacement import Journal, digest
from nebius_vpngw.deploy.replacement_cloud import Cloud, CloudOperationRejected
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import SubmissionUncertain
from nebius_vpngw.nebius.mutations import MUTATIONS, message_digest
from nebius_vpngw.nebius.prepared import PreparedRequest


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
    request = PreparedRequest(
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
        done=lambda: True,
        successful=lambda: True,
    )

    def replay(req, **kwargs):
        captured.append((message_digest(req), kwargs["metadata"]))
        return SimpleNamespace(wait=lambda: operation)

    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(cloud_client(), journal)
        serve(monkeypatch, interrupted)
        with pytest.raises(TimeoutError):
            cloud.mutate("stop-old" if kind == "stop" else "pin-source-public", request)
        serve(monkeypatch, replay)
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
        cloud = Cloud(cloud_client(), journal)
        monkeypatch.setattr(
            cloud,
            "get_instance",
            lambda _, retain_source=False: observations.instance(
                original, retain_source=retain_source
            ),
        )
        cloud.settle()
        label = "stop-old" if kind == "stop" else "pin-source-public"
        assert cloud.completed(label) == "compute-old"
        completed = journal.path.read_bytes()
        journal.import_bundle(predecessor)
        assert journal.path.read_bytes() == completed
    assert len(captured) == 2
    assert captured[0] == captured[1]


def test_recovery_does_not_replay_update_with_changed_private_user_data(tmp_path, monkeypatch):
    desired = plan()
    request = PreparedRequest(
        compute.UpdateInstanceRequest(
            metadata=ResourceMetadata(id="compute-old", resource_version=7),
            spec=compute.InstanceSpec(cloud_init_user_data="fixture-original"),
        )
    )
    submitted = []
    monkeypatch.setattr(
        compute,
        "InstanceServiceClient",
        lambda _: SimpleNamespace(update=lambda *args, **kw: submitted.append(args)),
    )
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(cloud_client(), journal)
        serve(monkeypatch, lambda *args, **kw: (_ for _ in ()).throw(TimeoutError()))
        with pytest.raises(TimeoutError):
            cloud.mutate("pin-source-public", request)
        monkeypatch.setattr(
            cloud,
            "get_instance",
            lambda _, retain_source=False: observations.instance(
                compute.Instance(
                    metadata=ResourceMetadata(id="compute-old", resource_version=7),
                    spec=compute.InstanceSpec(cloud_init_user_data="fixture-drift"),
                ),
                retain_source=retain_source,
            ),
        )
        with pytest.raises(RuntimeError, match="reconstruction changed"):
            cloud.settle()
    assert submitted == []


def request_error(code):
    from nebius.aio.service_error import RequestError, RequestStatusExtended

    return RequestError(RequestStatusExtended(code, "private provider detail", [], "", "", []))


@pytest.mark.parametrize("code_name", ["ABORTED", "FAILED_PRECONDITION", "INVALID_ARGUMENT"])
def test_definitive_request_rejection_is_not_replayed_forever(tmp_path, monkeypatch, code_name):
    from grpc import StatusCode

    desired = plan()
    request = PreparedRequest(
        compute.UpdateInstanceRequest(
            metadata=ResourceMetadata(id="compute-old", resource_version=7),
            spec=compute.InstanceSpec(),
        )
    )
    submitted = []

    def reject(*args, **kwargs):
        assert kwargs["retries"] == 0
        submitted.append(args)
        raise request_error(getattr(StatusCode, code_name))

    serve(monkeypatch, reject)
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        with pytest.raises(CloudOperationRejected, match="request was rejected"):
            Cloud(cloud_client(), journal).mutate("pin-source-public", request)
        record = next(iter(journal.state["transaction"]["operations"].values()))
        assert record["status"] == "rejected"
        assert record["failure"] == {"kind": "request", "code": code_name}
        assert record["submission_count"] == 1
        assert record["single_attempt"] is True
        assert "private provider detail" not in journal.path.read_text()
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        cloud = Cloud(cloud_client(), journal)
        cloud.settle(require_success=False)
        with pytest.raises(CloudOperationRejected, match="review a successor"):
            cloud.mutate("pin-source-public", request)
    assert len(submitted) == 1


def test_rejection_after_uncertain_submission_does_not_prove_no_effect(tmp_path, monkeypatch):
    from grpc import StatusCode

    desired = plan()
    request = PreparedRequest(compute.StopInstanceRequest(id="compute-old"))
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(cloud_client(), journal)
        serve(monkeypatch, lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
        with pytest.raises(TimeoutError):
            cloud.mutate("stop-old", request)
        record = next(iter(cloud.records.values()))
        assert record["submission_count"] == 1
        serve(monkeypatch, lambda *a, **k: (_ for _ in ()).throw(request_error(StatusCode.ABORTED)))
        with pytest.raises(CloudOperationRejected):
            cloud._submit(record, next(iter(cloud.records)), request)
        assert record["submission_count"] == 2
        assert record["status"] == "rejected"


@pytest.mark.parametrize(
    "code_name", ["DEADLINE_EXCEEDED", "UNAVAILABLE", "UNKNOWN", "CANCELLED", "INTERNAL"]
)
def test_transport_and_cancellation_errors_remain_uncertain(tmp_path, monkeypatch, code_name):
    from grpc import StatusCode
    from nebius.aio.service_error import RequestError

    desired = plan()
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))

        def uncertain(*args, **kwargs):
            raise request_error(getattr(StatusCode, code_name))

        serve(monkeypatch, uncertain)
        with pytest.raises(SubmissionUncertain) as raised:
            Cloud(cloud_client(), journal).mutate(
                "stop-old", PreparedRequest(compute.StopInstanceRequest(id="compute-old"))
            )
        assert isinstance(raised.value.__cause__, RequestError)
        assert raised.value.code == code_name
        record = next(iter(journal.state["transaction"]["operations"].values()))
        assert record["status"] == "intent"
        assert "failure" not in record


def test_terminal_operation_failure_is_durable_but_never_success(tmp_path, monkeypatch):
    from grpc import StatusCode

    desired = plan()
    operation = SimpleNamespace(
        id="operation-failed",
        # A stop operation reports the instance it acted on.
        resource_id="compute-old",
        sync_wait=lambda **kwargs: None,
        successful=lambda: False,
        done=lambda: True,
        status=lambda: SimpleNamespace(code=StatusCode.ABORTED),
    )
    with Journal(desired.project_id, desired.gateway_name, root=tmp_path / "state") as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(cloud_client(), journal)
        serve(monkeypatch, lambda *args, **kwargs: SimpleNamespace(wait=lambda: operation))
        with pytest.raises(CloudOperationRejected, match="operation failed"):
            cloud.mutate("stop-old", PreparedRequest(compute.StopInstanceRequest(id="compute-old")))
        record = next(iter(journal.state["transaction"]["operations"].values()))
        assert record["status"] == "failed"
        assert record["cloud_operation_id"] == "operation-failed"
        cloud.settle(require_success=False)
        with pytest.raises(CloudOperationRejected):
            cloud.completed("stop-old")


@pytest.mark.parametrize(("done", "code"), [(False, "ABORTED"), (True, "OK"), (True, None)])
def test_unconfirmed_operation_failure_keeps_accepted_receipt(tmp_path, monkeypatch, done, code):
    desired = plan()
    operation = SimpleNamespace(
        id="accepted",
        resource_id="compute-old",
        sync_wait=lambda **_kwargs: None,
        successful=lambda: False,
        done=lambda: done,
        status=lambda: SimpleNamespace(code=SimpleNamespace(name=code)),
    )
    root = tmp_path / "state"
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        journal.start(desired, digest(desired.mapping()))
        cloud = Cloud(cloud_client(), journal)
        serve(monkeypatch, lambda *args, **kwargs: SimpleNamespace(wait=lambda: operation))
        with pytest.raises(
            RuntimeError, match="Replacement cloud operation is not confirmed successful"
        ):
            cloud.mutate("stop-old", PreparedRequest(compute.StopInstanceRequest(id="compute-old")))
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        record = next(iter(journal.state["transaction"]["operations"].values()))
        assert record["status"] == "accepted"
        assert record["cloud_operation_id"] == "accepted"
        assert "failure" not in record


def _replacement_cloud(record: dict, *, request, operations):
    journal = SimpleNamespace(
        state={"transaction": {"member": 0, "approval": "a" * 64, "operations": {"k": record}}},
        save=Mock(),
    )
    return Cloud(
        SimpleNamespace(operations=operations), journal, restore_request=lambda _: request
    ), journal


def test_accepted_receipt_type_must_match_its_approved_request() -> None:
    route = PreparedRequest(MUTATIONS["CreateRouteRequest"].new_request())
    record = {
        "label": "route",
        "status": "accepted",
        "cloud_operation_id": "operation-route",
        # Tampered: same bytes, but a type that would reopen on the Disk service.
        "request_type": "CreateDiskRequest",
        "request_sha256": route.sha256,
    }
    operations = Mock()
    cloud, journal = _replacement_cloud(record, request=route, operations=operations)

    with pytest.raises(RuntimeError, match="differs from its approved request"):
        cloud.settle()

    operations.ref.assert_not_called()
    assert record["status"] == "accepted"
    journal.save.assert_not_called()


def test_unreadable_terminal_status_keeps_the_replacement_receipt_accepted() -> None:
    route = PreparedRequest(MUTATIONS["CreateRouteRequest"].new_request())
    record = {
        "label": "route",
        "status": "accepted",
        "cloud_operation_id": "operation-route",
        "request_type": "CreateRouteRequest",
        "request_sha256": route.sha256,
    }

    def unreadable():
        raise RuntimeError("status unavailable")

    operation = SimpleNamespace(
        id="operation-route",
        resource_id="route-created",
        done=lambda: True,
        successful=unreadable,
        status=lambda: SimpleNamespace(code=SimpleNamespace(name="INTERNAL")),
        sync_wait=Mock(),
    )
    cloud, journal = _replacement_cloud(record, request=route, operations=Mock())

    with pytest.raises(RuntimeError, match="not confirmed successful"):
        cloud._finish("key", record, issued(operation, "CreateRouteRequest"), None)

    assert record["status"] == "accepted"
    assert "failure" not in record
    journal.save.assert_not_called()
