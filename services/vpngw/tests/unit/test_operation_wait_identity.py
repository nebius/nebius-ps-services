"""A real SDK waiter must not settle a journal using another operation’s terminal reply."""

import asyncio
import gc
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import grpc
import pytest
from nebius.api.nebius.common.v1.operation_pb2 import Operation
from nebius.api.nebius.common.v1.operation_service_pb2 import GetOperationRequest
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.compute.v1.instance_service_pb2 import StopInstanceRequest
from nebius.base.resolver import Constant
from nebius.sdk import SDK
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.provisioning_journal import ProvisioningJournal
from nebius_vpngw.deploy.provisioning_plan import Request
from nebius_vpngw.deploy.replacement_cloud import Cloud
from nebius_vpngw.deploy.vm_ha_cloud import (
    NebiusSDKCloudClient,
    VMHACloudOperationJournal,
)
from nebius_vpngw.nebius.client import CliProfile, NebiusClient
from nebius_vpngw.nebius.operations import OperationIdentityError
from nebius_vpngw.nebius.sdk import _OperationGetCall

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "accepted_journals"


def test_operation_get_callbacks_keep_identity_checks_and_cancellation() -> None:
    async def exercise():
        pending = asyncio.get_running_loop().create_future()
        call = _OperationGetCall(pending, "accepted")
        observed = []
        call.add_done_callback(observed.append)
        assert not call.done()
        pending.set_result(Operation(id="foreign"))
        await asyncio.sleep(0)
        assert observed == [call]
        with pytest.raises(OperationIdentityError):
            await observed[0]
        assert call.done() and not call.cancelled() and not call.cancel()

        pending = asyncio.get_running_loop().create_future()
        call = _OperationGetCall(pending, "accepted")
        assert call.cancel() and pending.cancelled()
        with pytest.raises(asyncio.CancelledError):
            await call

    asyncio.run(exercise())


def operation_handler(get):
    return grpc.method_handlers_generic_handler(
        "nebius.common.v1.OperationService",
        {
            "Get": grpc.unary_unary_rpc_method_handler(
                get,
                request_deserializer=GetOperationRequest.FromString,
                response_serializer=Operation.SerializeToString,
            )
        },
    )


@contextmanager
def local_client(monkeypatch, *handlers):
    with ThreadPoolExecutor(max_workers=2) as workers:
        server = grpc.server(workers)
        server.add_generic_rpc_handlers(handlers)
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        loop = asyncio.new_event_loop()
        monkeypatch.delenv("NEBIUS_PROFILE", raising=False)
        monkeypatch.delenv("NEBIUS_ENDPOINT", raising=False)
        monkeypatch.setattr(
            "nebius.sdk.SDK",
            partial(
                SDK,
                event_loop=loop,
                resolver=Constant(f"127.0.0.1:{port}"),
                options=[("nebius.insecure", True)],
            ),
        )
        client = NebiusClient.open(CliProfile(explicit_token="local-fixture"))
        try:
            yield client
        finally:
            client.close()
            assert not [task for task in asyncio.all_tasks(loop) if not task.done()]
            loop.close()
            assert server.stop(0).wait(timeout=2)


@pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
@pytest.mark.parametrize("origin", ["route", "instance"])
@pytest.mark.parametrize("reply", ["valid", "foreign-terminal", "foreign-pending"])
def test_cold_receipt_validates_identity_after_sdk_poll(tmp_path, monkeypatch, origin, reply):
    root = tmp_path.resolve() / "state"
    root.mkdir(mode=0o700)
    recovery = root / "recovery.json"
    recovery.write_bytes((FIXTURES / f"{origin}.json").read_bytes())
    recovery.chmod(0o600)
    expected = f"accepted-{origin}"
    reads = []

    def get(request, context):
        reads.append(request.id)
        terminal = len(reads) > 1 and reply != "foreign-pending"
        identifier = "foreign" if len(reads) > 1 and reply != "valid" else expected
        if len(reads) > 2:
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, "unexpected extra Get")
        response = Operation(id=identifier, resource_id=f"created-{origin}")
        if terminal:
            response.status.code = 0
        return response

    with local_client(monkeypatch, operation_handler(get)) as client:
        with ProvisioningJournal("project-a", "gateway", root=root) as journal:
            tx = journal.state["transaction"]
            recipe = Request.parse(tx["plan"]["requests"][0])
            request = recipe.resolve({}, bootstrap="synthetic bootstrap" if recipe.guest else None)
            cloud = Cloud(
                client,
                journal,
                operation_scope=tx["execution_id"],
                restore_request=lambda _: request,
            )
            if reply != "valid":
                with pytest.raises(OperationIdentityError):
                    cloud.settle()
            else:
                cloud.settle()
        with ProvisioningJournal("project-a", "gateway", root=root) as reopened:
            (record,) = reopened.state["transaction"]["operations"].values()
            assert record["cloud_operation_id"] == expected
            assert record["submission_count"] == 1
            assert record["status"] == ("settled" if reply == "valid" else "accepted")
        assert reads == [expected, expected]
    # Collect the completed gRPC call here so cleanup errors fail this case.
    gc.collect()


def test_interceptor_preserves_mutation_receipt_and_transient_get_retry(tmp_path, monkeypatch):
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    stops = []
    reads = []

    def stop(request, _context):
        stops.append(request.id)
        return Operation(id="accepted", resource_id=request.id)

    def get(request, context):
        reads.append(request.id)
        receipt = journal.load()
        assert receipt is not None and receipt.cloud_operation_id == request.id
        if len(reads) == 1:
            context.abort(grpc.StatusCode.UNAVAILABLE, "temporary read failure")
        response = Operation(id=request.id, resource_id="vm")
        response.status.code = 0
        return response

    instance = grpc.method_handlers_generic_handler(
        "nebius.compute.v1.InstanceService",
        {
            "Stop": grpc.unary_unary_rpc_method_handler(
                stop,
                request_deserializer=StopInstanceRequest.FromString,
                response_serializer=Operation.SerializeToString,
            ),
        },
    )
    with local_client(monkeypatch, instance, operation_handler(get)) as client:
        NebiusSDKCloudClient(client, operation_journal=journal).stop_instance("vm", "action")
    assert stops == ["vm"]
    assert reads == ["accepted", "accepted"]
    assert journal.load() is None


@pytest.mark.parametrize("predecessor", [False, True])
def test_destroy_rejects_wait_error_carrying_foreign_terminal_result(monkeypatch, predecessor):
    from types import SimpleNamespace

    from nebius_vpngw.deploy.destroy import NebiusDestroyBackend
    from nebius_vpngw.deploy.vm_manager import VMManager

    operation = SimpleNamespace(id="accepted", done=lambda: True, successful=lambda: True)

    def wait(**_options):
        operation.id = "other"
        raise TimeoutError()

    operation.sync_wait = wait
    endpoint = SimpleNamespace(get=lambda request, **kw: operation)
    service = SimpleNamespace(operation_service=lambda: endpoint)
    backend = object.__new__(NebiusDestroyBackend)
    backend.vm_manager = VMManager
    backend.client = cloud_client()
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _sdk: service)
    with pytest.raises(OperationIdentityError, match="identity changed"):
        if predecessor:
            backend.resume_prior_vm_ha_operation(
                "replace-failed-gateway-1-delete-compute", "accepted"
            )
        else:
            backend.resume_operation("compute", "accepted")
