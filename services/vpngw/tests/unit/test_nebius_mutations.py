"""Journal mutations dispatch through the real SDK without a cloud connection."""

import asyncio
import base64
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import Mock

import grpc
import pytest
from nebius.aio.channel import NoCredentials
from nebius.api.nebius.common.v1.operation_pb2 import Operation
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc
from nebius.base.resolver import Constant
from nebius.sdk import SDK

from nebius_vpngw.nebius import sdk as sdk_module
from nebius_vpngw.nebius.client import BearerToken, NebiusClient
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
from nebius_vpngw.nebius.prepared import PreparedRequest, decode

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


@dataclass(frozen=True)
class WireCall:
    payload: bytes
    keys: tuple[str, ...]
    review_tags: tuple[str, ...]


class MutationEndpoint:
    """One simulated provider RPC with effects keyed by wire idempotency key."""

    def __init__(self):
        self.calls: list[WireCall] = []
        self.effects: dict[str, str] = {}

    def accept(self, payload, context):
        headers = context.invocation_metadata()
        keys = tuple(value for name, value in headers if name == "x-idempotency-key")
        tags = tuple(value for name, value in headers if name == "x-review-tag")
        self.calls.append(WireCall(payload, keys, tags))
        if len(keys) != 1 or not keys[0]:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "expected one nonempty wire key")

        (key,) = keys
        if key not in self.effects:
            self.effects[key] = f"operation-{len(self.effects) + 1}"
        if len(self.calls) == 1:
            context.abort(grpc.StatusCode.UNAVAILABLE, "synthetic lost acknowledgement")
        return Operation(id=self.effects[key])


@pytest.fixture(scope="module")
def mutation_wire():
    endpoints = {}
    services = defaultdict(dict)
    for name, binding in MUTATIONS.items():
        endpoint = endpoints[name] = MutationEndpoint()
        services[binding.service_name.lstrip(".")][binding.method.capitalize()] = (
            grpc.unary_unary_rpc_method_handler(
                endpoint.accept, response_serializer=Operation.SerializeToString
            )
        )

    with ThreadPoolExecutor(max_workers=1) as workers:
        server = grpc.server(workers)
        server.add_generic_rpc_handlers(
            tuple(
                grpc.method_handlers_generic_handler(service, methods)
                for service, methods in services.items()
            )
        )
        port = server.add_insecure_port("127.0.0.1:0")
        assert port
        server.start()
        try:
            loop = asyncio.new_event_loop()

            def build_sdk(*, explicit_token):
                assert explicit_token is None
                return SDK(
                    event_loop=loop,
                    resolver=Constant(f"127.0.0.1:{port}"),
                    options=[
                        ("nebius.insecure", True),
                        ("grpc.enable_retries", 0),
                        ("grpc.enable_http_proxy", 0),
                    ],
                    credentials=NoCredentials(),
                )

            try:
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(sdk_module, "build_route_read_sdk", build_sdk)
                    with NebiusClient.open(BearerToken()) as client:
                        yield client.operations, endpoints
                assert not asyncio.all_tasks(loop)
            finally:
                loop.close()
        finally:
            assert server.stop(0).wait(timeout=2)


@pytest.mark.parametrize("request_name", sorted(MUTATIONS))
def test_bound_mutation_idempotency_on_sdk_wire(request_name, mutation_wire):
    operations, endpoints = mutation_wire
    endpoint = endpoints[request_name]
    binding = MUTATIONS[request_name]
    request = binding.new_request()
    if binding.method in ("create", "update"):
        request.metadata.name = "wire-test-resource"
    else:
        request.id = "wire-test-resource"
    prepared = PreparedRequest(request)
    payload = message_bytes(request)
    review = (("x-review-tag", "reviewed"),)
    options = {"retries": 2, "timeout": 5}
    first_key = IdempotencyKey("execution-a")
    second_key = IdempotencyKey("execution-b")

    accepted = operations.submit(prepared, idempotency_key=first_key, metadata=review, **options)
    duplicate = operations.submit(
        decode(prepared.request_type, prepared.protobuf),
        metadata=iter((*review, ("x-idempotency-key", first_key))),
        **options,
    )
    assert endpoint.calls == [WireCall(payload, (first_key,), ("reviewed",))] * 3
    assert endpoint.effects == {first_key: accepted.id}
    assert duplicate.id == accepted.id

    fresh = operations.submit(prepared, idempotency_key=second_key, metadata=review, **options)
    assert endpoint.calls[-1] == WireCall(payload, (second_key,), ("reviewed",))
    assert endpoint.effects == {first_key: accepted.id, second_key: fresh.id}
    assert fresh.id != accepted.id

    generated = [operations.submit(prepared, metadata=review, **options) for _ in range(2)]
    assert len(endpoint.calls) == 6
    (generated_first,), (generated_second,) = (call.keys for call in endpoint.calls[-2:])
    assert generated_first and generated_second
    assert len({first_key, second_key, generated_first, generated_second}) == 4
    assert endpoint.calls[-2:] == [
        WireCall(payload, (key,), ("reviewed",)) for key in (generated_first, generated_second)
    ]
    assert endpoint.effects == {
        first_key: accepted.id,
        second_key: fresh.id,
        generated_first: generated[0].id,
        generated_second: generated[1].id,
    }
    receipts = (accepted, fresh, *generated)
    assert len({receipt.id for receipt in receipts}) == 4
    assert all(receipt.mutation is binding for receipt in (*receipts, duplicate))
