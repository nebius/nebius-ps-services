"""Journal request bindings resolve on the supported SDK without a cloud connection."""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import grpc
import pytest
from nebius.api.nebius.common.v1.operation_pb2 import Operation
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.compute.v1.instance_service_pb2 import StopInstanceRequest
from nebius.api.nebius.vpc import v1 as vpc
from nebius.base.resolver import Constant
from nebius.sdk import SDK

from nebius_vpngw.nebius.identities import (
    ActionOperationId,
    CloudOperationId,
    CloudOperationIdError,
    IdempotencyKey,
    IdempotencyKeyError,
)
from nebius_vpngw.nebius.mutations import (
    MUTATIONS,
    LiveOperations,
    MutationBindingError,
    message_bytes,
    mutation_for_class,
)
from nebius_vpngw.nebius.operations import (
    OperationOutcome,
    OperationStatusError,
    operation_outcome,
    wait_for_terminal_outcome,
)

# Direct descriptor tests own their live operation state like a client does.
LIVE = LiveOperations(lambda: None)


@pytest.mark.parametrize("request_name", sorted(MUTATIONS))
def test_recorded_request_resolves_to_public_service_method(request_name):
    binding = MUTATIONS[request_name]
    request = binding.new_request()
    assert type(request).__name__ == request_name
    assert mutation_for_class(type(request)) is binding
    protobuf = message_bytes(request)
    restored = binding.restore(base64.b64encode(protobuf).decode())
    assert type(restored) is type(request)
    assert message_bytes(restored) == protobuf
    sdk_method = getattr(binding.service(Mock()), binding.method)
    assert type(sdk_method.__self__).__name__ == binding.resource + "ServiceClient"
    client = Mock()
    rpc = getattr(client, binding.method)
    rpc.return_value.wait.return_value = SimpleNamespace(id="op-a")
    accepted = binding.accept_on(client, request, live=LIVE, timeout=10)
    rpc.assert_called_once_with(request, timeout=10)
    assert accepted.id == "op-a" and accepted.mutation is binding


def test_descriptor_rejects_wrong_request_and_service_before_dispatch(monkeypatch):
    mutation = MUTATIONS["CreateInstanceRequest"]
    instances = compute.InstanceServiceClient(Mock())
    disks = compute.DiskServiceClient(Mock())
    send = Mock(side_effect=AssertionError("mismatched descriptor was dispatched"))
    monkeypatch.setattr(instances, "create", send)
    monkeypatch.setattr(disks, "create", send)
    with pytest.raises(MutationBindingError, match="requires CreateInstanceRequest"):
        mutation.accept_on(instances, vpc.CreateRouteRequest(), live=LIVE)
    with pytest.raises(MutationBindingError, match="requires .*InstanceService"):
        mutation.accept_on(disks, compute.CreateInstanceRequest(), live=LIVE)
    send.assert_not_called()


@pytest.mark.parametrize(
    ("done", "successful", "expected"),
    [
        (False, None, OperationOutcome.PENDING),
        (True, True, OperationOutcome.SUCCEEDED),
        (True, False, OperationOutcome.FAILED),
    ],
)
def test_acceptance_exposes_id_and_outcome_without_waiting(done, successful, expected):
    mutation = MUTATIONS["StopInstanceRequest"]
    response = SimpleNamespace(
        id="op-a",
        resource_id="vm-a",
        done=lambda: done,
        successful=Mock(return_value=successful),
        sync_wait=Mock(side_effect=AssertionError("waited for terminal operation")),
    )
    service = Mock()
    service.stop.return_value.wait.return_value = response
    accepted = mutation.accept_on(service, mutation.new_request(id="vm-a"), live=LIVE)
    assert type(accepted.id) is CloudOperationId
    assert accepted.id == "op-a"
    assert accepted.mutation is mutation
    assert operation_outcome(accepted, resource_id="vm-a") is expected
    if not done:
        response.successful.assert_not_called()
    response.sync_wait.assert_not_called()


@pytest.mark.parametrize("value", [None, "unknown"])
def test_accepted_operation_does_not_turn_unreadable_success_into_an_outcome(value):
    mutation = MUTATIONS["StopInstanceRequest"]
    service = Mock()
    service.stop.return_value.wait.return_value = SimpleNamespace(
        id="op-a", done=lambda: True, successful=lambda: value
    )
    accepted = mutation.accept_on(service, mutation.new_request(id="vm-a"), live=LIVE)
    with pytest.raises(OperationStatusError, match="success status"):
        operation_outcome(accepted)
    with pytest.raises(RuntimeError, match="status is unavailable"):
        wait_for_terminal_outcome(accepted, wait=lambda _: None, context="Test operation")


@pytest.mark.parametrize("value", [None, "", "op\nother", 7, ActionOperationId("local-action")])
def test_invalid_sdk_operation_id_is_rejected(value):
    mutation = MUTATIONS["StopInstanceRequest"]
    service = Mock()
    service.stop.return_value.wait.return_value = SimpleNamespace(id=value)
    with pytest.raises(CloudOperationIdError):
        mutation.accept_on(service, mutation.new_request(id="vm-a"), live=LIVE)


def test_action_id_cannot_be_dispatched_as_a_wire_key():
    mutation = MUTATIONS["StopInstanceRequest"]
    service = Mock()
    with pytest.raises(IdempotencyKeyError):
        mutation.accept_on(
            service,
            mutation.new_request(id="vm-a"),
            live=LIVE,
            metadata=(("x-idempotency-key", ActionOperationId("local")),),
        )
    assert IdempotencyKey("approved") == "approved"
    service.stop.assert_not_called()


def test_bound_mutations_preserve_owner_key_across_retry_and_fresh_submission():
    calls = []

    def stop(request, context):
        headers = context.invocation_metadata()
        keys = [value for name, value in headers if name == "x-idempotency-key"]
        tags = [value for name, value in headers if name == "x-review-tag"]
        calls.append((request.id, keys, tags))
        if len(calls) == 1:
            context.abort(grpc.StatusCode.UNAVAILABLE, "synthetic transient failure")
        return Operation(id="accepted", resource_id=request.id)

    rpc = grpc.unary_unary_rpc_method_handler(
        stop,
        request_deserializer=StopInstanceRequest.FromString,
        response_serializer=Operation.SerializeToString,
    )
    with ThreadPoolExecutor(max_workers=2) as workers:
        server = grpc.server(workers)
        server.add_generic_rpc_handlers(
            (
                grpc.method_handlers_generic_handler(
                    "nebius.compute.v1.InstanceService", {"Stop": rpc}
                ),
            )
        )
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        try:
            for supplied in [True, True, False]:
                loop = asyncio.new_event_loop()
                sdk = SDK(
                    event_loop=loop,
                    resolver=Constant(f"127.0.0.1:{port}"),
                    options=[("nebius.insecure", True)],
                    credentials="synthetic",
                )
                try:
                    binding = MUTATIONS["StopInstanceRequest"]
                    metadata = [("x-review-tag", "reviewed")]
                    if supplied:
                        metadata.append(("x-idempotency-key", "owner-key"))
                    accepted = binding.accept(
                        sdk,
                        binding.new_request(id="vm"),
                        live=LIVE,
                        metadata=iter(metadata),
                        retries=2,
                        timeout=2,
                    )
                    assert accepted.id == "accepted"
                finally:
                    sdk.sync_close(timeout=2)
                    assert not [task for task in asyncio.all_tasks(loop) if not task.done()]
                    loop.close()
        finally:
            assert server.stop(0).wait(timeout=2)

    assert len(calls) == 4
    assert calls[:3] == [("vm", ["owner-key"], ["reviewed"])] * 3
    vm, keys, tags = calls[3]
    assert vm == "vm" and tags == ["reviewed"]
    assert len(keys) == 1 and keys[0] and keys[0] != "owner-key"
