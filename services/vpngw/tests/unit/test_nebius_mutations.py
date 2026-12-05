"""Journal request bindings resolve on the supported SDK without a cloud connection."""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import grpc
import pytest
from nebius.api.nebius.common.v1.operation_pb2 import Operation
from nebius.api.nebius.compute.v1.instance_service_pb2 import StopInstanceRequest
from nebius.base.resolver import Constant
from nebius.sdk import SDK

from nebius_vpngw.nebius.mutations import MUTATIONS, message_bytes


@pytest.mark.parametrize("request_name", sorted(MUTATIONS))
def test_recorded_request_resolves_to_public_service_method(request_name):
    binding = MUTATIONS[request_name]
    request = binding.new_request()
    assert type(request).__name__ == request_name
    protobuf = message_bytes(request)
    restored = binding.restore(base64.b64encode(protobuf).decode())
    assert type(restored) is type(request)
    assert message_bytes(restored) == protobuf
    sdk_method = getattr(binding.service(Mock()), binding.method)
    assert type(sdk_method.__self__).__name__ == binding.resource + "ServiceClient"
    client = Mock()
    response = binding.bind_service(client)(request, timeout=10)
    rpc = getattr(client, binding.method)
    rpc.assert_called_once_with(request, timeout=10)
    assert response is rpc.return_value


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
                    before = len(calls)
                    submission = binding.bind(sdk)(
                        binding.new_request(id="vm"), metadata=iter(metadata), retries=2, timeout=2
                    )
                    assert len(calls) == before
                    assert submission.wait().id == "accepted"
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
