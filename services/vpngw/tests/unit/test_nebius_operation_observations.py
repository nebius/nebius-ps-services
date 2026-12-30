"""Operation values are detached identity; live SDK state stays with the owning client.

Every public operation value (accepted, polled, reference, listed, evidence,
outcome) is checked on real generated messages and real SDK operation
wrappers: no SDK object, endpoint or response is reachable from it, external
mutation of the source is never silently tracked, a retained value cannot
outlive or escape its client, and RPC and construction counts are unchanged.
"""

from __future__ import annotations

import copy
import gc
import types
import weakref
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from nebius.aio.operation import Operation
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.nebius import mutations
from nebius_vpngw.nebius.client import NebiusClientClosedError
from nebius_vpngw.nebius.identities import (
    CloudOperationId,
    OperationIdentityError,
    OperationResourceIdentityError,
)
from nebius_vpngw.nebius.mutations import (
    MUTATIONS,
    AcceptedOperation,
    LiveOperations,
    Mutation,
    MutationBindingError,
    message_digest,
)
from nebius_vpngw.nebius.operations import (
    ListedOperation,
    OperationEvidence,
    OperationOutcome,
    OperationRef,
    PolledOperation,
    accepted_resource_id,
    operation_evidence,
    operation_id,
    operation_outcome,
    partition_resource_operations,
    terminal_failure_code,
    wait_bounded,
    wait_for_settlement,
    wait_for_terminal_outcome,
    wait_workstation,
)
from nebius_vpngw.nebius.pagination import nebius_resource_id
from nebius_vpngw.nebius.policy import ReadPolicy
from nebius_vpngw.nebius.prepared import PreparedRequest

STOP = MUTATIONS["StopInstanceRequest"]


def sdk_operation(
    *, id: str = "operation-1", resource_id: str = "vm-1", status_code: int | None = None
) -> Operation:
    """A real SDK operation wrapper over a generated message; it never dials out."""
    message = observed.operation_message(id=id, resource_id=resource_id, status_code=status_code)
    return Operation(STOP.service_name.lstrip("."), Mock(), message)


def settle(operation: Operation, status_code: int) -> None:
    """What the SDK waiter does: replace the wrapped message with a newer read."""
    newer = observed.operation_message(
        id=operation.id, resource_id=operation.resource_id, status_code=status_code
    )
    operation._set_new_operation(newer)


class World:
    """A compute service whose submissions and operation endpoint count every RPC."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: Counter[str] = Counter()
        self.accepted = sdk_operation()
        self.polled: dict[str, Operation] = {}
        self.listed: list[Any] = []
        world = self

        class Endpoint:
            def get(self, request: Any, **_options: Any) -> Any:
                world.calls["get"] += 1
                return SimpleNamespace(wait=lambda: world.polled[request.id])

            def list(self, request: Any, **_options: Any) -> Any:
                world.calls["list"] += 1
                return SimpleNamespace(
                    wait=lambda: SimpleNamespace(operations=world.listed, next_page_token="")
                )

        self.endpoint = Endpoint()

        class Service:
            def stop(self, _request: Any, **_options: Any) -> Any:
                world.calls["stop"] += 1
                return SimpleNamespace(wait=lambda: world.accepted)

            def operation_service(self) -> Any:
                world.calls["operation_service"] += 1
                return world.endpoint

        self.service = Service()
        monkeypatch.setattr(compute, "InstanceServiceClient", lambda _sdk: self.service)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    return World(monkeypatch)


# --- detached values ---------------------------------------------------------

_SKIPPED = (type, types.ModuleType, types.FunctionType, types.BuiltinFunctionType)
_VALUES = (
    AcceptedOperation,
    PolledOperation,
    OperationRef,
    ListedOperation,
    OperationEvidence,
    OperationOutcome,
    Mutation,
    CloudOperationId,
    mutations._Token,
    weakref.ReferenceType,
    str,
    int,
    bool,
    bytes,
    tuple,
    dict,
    type(None),
)


def reachable(value: Any) -> list[Any]:
    """Everything the garbage collector can reach from ``value``.

    A weak reference is a leaf: it keeps nothing alive.
    """
    seen: set[int] = set()
    found, pending = [], [value]
    while pending:
        item = pending.pop()
        if id(item) in seen or isinstance(item, _SKIPPED):
            continue
        seen.add(id(item))
        found.append(item)
        pending.extend(gc.get_referents(item))
    return found


def assert_detached(value: Any, *live: Any) -> None:
    for item in reachable(value):
        module = type(item).__module__
        assert not module.startswith(("nebius.", "google.", "grpc")), (value, item)
        assert isinstance(item, _VALUES), (value, type(item))
        assert not any(item is other for other in live), (value, item)
        assert not isinstance(item, (LiveOperations, mutations._LiveOperation))


def public_surface(world: World) -> tuple[Any, dict[str, Any]]:
    client = cloud_client()
    operations = client.operations
    world.polled["operation-1"] = sdk_operation(status_code=0)
    world.polled["operation-2"] = sdk_operation(id="operation-2", status_code=13)
    world.listed = [
        observed.operation_message(
            id="operation-2",
            resource_id="vm-1",
            status_code=13,
            request=compute.StopInstanceRequest(id="vm-1"),
        )
    ]
    accepted = operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    reference = operations.ref("StopInstanceRequest", "operation-1")
    reopened = reference.poll_once(ReadPolicy())
    inventory = operations.for_resource("StopInstanceRequest")
    polled = inventory.poll("operation-2", ReadPolicy(), resource_id="vm-1")
    (listed,) = inventory.list_for_resource("vm-1", page_size=10, context="VM", request_kwargs=dict)
    values = {
        "accepted": accepted,
        "reference": reference,
        "reopened": reopened,
        "polled": polled,
        "listed": listed,
        "evidence": operation_evidence(reopened),
        "outcome": operation_outcome(accepted),
        "resource_id": accepted_resource_id(polled),
        "operation_id": operation_id(polled),
        "failure_code": terminal_failure_code(polled),
    }
    return client, values


def test_every_public_operation_value_is_detached_from_the_sdk(world):
    client, values = public_surface(world)
    sources = (world.accepted, world.endpoint, world.service, *world.polled.values())
    for value in values.values():
        assert_detached(value, *sources, *world.listed, client)
    assert values["outcome"] is OperationOutcome.PENDING
    assert values["evidence"] == OperationEvidence(CloudOperationId("operation-1"), True, 0)
    assert values["resource_id"] == "vm-1"
    assert values["failure_code"] == "INTERNAL"
    assert values["listed"] == ListedOperation(
        id="operation-2",
        resource_id="vm-1",
        status_code=13,
        _request=values["listed"]._request,
    )
    for value in (values["accepted"], values["reference"], values["polled"]):
        assert copy.copy(value) is value and copy.deepcopy(value) is value
        assert "resource_id" not in repr(value) and "Mock" not in repr(value)


def test_returned_values_never_keep_a_live_sdk_operation_alive(world):
    client, values = public_surface(world)
    retained = {
        name: weakref.ref(operation)
        for name, operation in (("accepted", world.accepted), *world.polled.items())
    }
    world.accepted = None
    world.polled.clear()
    gc.collect()
    assert all(ref() is not None for ref in retained.values())
    del values
    gc.collect()
    assert all(ref() is None for ref in retained.values())
    assert client.operations is not None


def test_listed_operations_copy_wire_facts_and_ignore_later_source_edits(world):
    client = cloud_client()
    request = compute.StopInstanceRequest(id="vm-1")
    source = observed.operation_message(id="operation-1", resource_id="vm-1", request=request)
    world.listed = [source]
    inventory = client.operations.for_resource("StopInstanceRequest")
    (listed,) = inventory.list_for_resource("vm-1", page_size=1, context="VM", request_kwargs=dict)
    before = (listed.id, listed.resource_id, listed.status_code, listed._request)
    source.__pb2_message__.id = "operation-other"
    source.__pb2_message__.resource_id = "vm-other"
    source.__pb2_message__.status.code = 13
    other = compute.StopInstanceRequest(id="vm-other")
    source.__pb2_message__.request.Pack(other.__pb2_message__)
    assert (listed.id, listed.resource_id, listed.status_code, listed._request) == before
    assert listed.request_sha256("StopInstanceRequest") == message_digest(request)
    assert not listed.terminal


@pytest.mark.parametrize("edit", ["status", "resource_id", "id"])
def test_external_mutation_of_a_live_operation_fails_closed(world, edit):
    client = cloud_client()
    world.polled["operation-1"] = sdk_operation()
    accepted = client.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    polled = client.operations.for_resource("StopInstanceRequest").poll(
        "operation-1", ReadPolicy(), resource_id="vm-1"
    )
    assert operation_outcome(accepted) is OperationOutcome.PENDING
    for source in (world.accepted, world.polled["operation-1"]):
        raw = source.raw().__pb2_message__
        if edit == "status":
            raw.status.code = 0
        else:
            setattr(raw, edit, "changed")
    sync_wait = Mock()
    world.accepted.sync_wait = world.polled["operation-1"].sync_wait = sync_wait
    for value in (accepted, polled):
        assert value.id in {"operation-1"}
        for read in (
            operation_outcome,
            accepted_resource_id,
            operation_id,
            terminal_failure_code,
            wait_bounded,
            wait_workstation,
        ):
            if read is operation_outcome and value is polled:
                continue
            with pytest.raises(OperationIdentityError, match="changed outside the adapter"):
                read(value)
    sync_wait.assert_not_called()


def test_the_adapter_waiter_may_settle_a_live_operation(world):
    client = cloud_client()
    accepted = client.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    source = world.accepted
    source.sync_wait = lambda **_options: settle(source, 0)
    assert operation_outcome(accepted) is OperationOutcome.PENDING
    wait_bounded(accepted, timeout=1)
    assert operation_outcome(accepted) is OperationOutcome.SUCCEEDED
    assert accepted_resource_id(accepted) == "vm-1"
    raw = source.raw().__pb2_message__
    raw.status.code = 13
    with pytest.raises(OperationIdentityError, match="changed outside the adapter"):
        operation_outcome(accepted)


def test_a_failed_adapter_wait_still_reads_its_own_terminal_state(world):
    client = cloud_client()
    accepted = client.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    source = world.accepted

    def interrupted(**_options: Any) -> None:
        settle(source, 13)
        raise TimeoutError("interrupted")

    source.sync_wait = interrupted
    with pytest.raises(RuntimeError, match="timed out"):
        wait_bounded(accepted)
    assert operation_outcome(accepted) is OperationOutcome.FAILED


# --- binding -----------------------------------------------------------------


def test_retained_values_refuse_use_after_close_before_any_rpc(world):
    world.polled["operation-1"] = sdk_operation()
    with cloud_client() as client:
        operations = client.operations
        accepted = operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
        reference = operations.ref("StopInstanceRequest", "operation-1")
        polled = operations.for_resource("StopInstanceRequest").poll(
            "operation-1", ReadPolicy(), resource_id="vm-1"
        )
    sync_wait = Mock()
    world.accepted.sync_wait = world.polled["operation-1"].sync_wait = sync_wait
    before = Counter(world.calls)
    for call in (
        lambda: wait_bounded(accepted),
        lambda: wait_workstation(accepted),
        lambda: wait_bounded(polled),
        lambda: wait_workstation(polled),
        lambda: wait_for_settlement(polled, wait=wait_workstation, pending_error="pending"),
        lambda: reference.poll_once(ReadPolicy()),
    ):
        with pytest.raises(NebiusClientClosedError):
            call()
    assert world.calls == before
    sync_wait.assert_not_called()


@pytest.mark.parametrize(
    "rebind",
    [
        lambda ref: replace(ref, mutation=MUTATIONS["CreateRouteRequest"]),
        lambda ref: replace(ref, mutation=MUTATIONS["DeleteInstanceRequest"]),
        lambda ref: replace(ref, identifier=CloudOperationId("operation-other")),
    ],
    ids=["other-service", "other-method", "other-id"],
)
def test_a_rebound_reference_is_refused_before_any_rpc(world, rebind):
    client = cloud_client()
    reference = client.operations.ref("StopInstanceRequest", "operation-1")
    rebound = rebind(reference)
    before = Counter(world.calls)
    with pytest.raises(MutationBindingError, match="rebound"):
        rebound.poll_once(ReadPolicy())
    assert world.calls == before


def test_rebound_or_forged_operation_values_are_refused_before_any_wait(world):
    client = cloud_client()
    world.polled["operation-1"] = sdk_operation()
    accepted = client.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    polled = client.operations.for_resource("StopInstanceRequest").poll(
        "operation-1", ReadPolicy(), resource_id="vm-1"
    )
    sync_wait = Mock()
    world.accepted.sync_wait = world.polled["operation-1"].sync_wait = sync_wait
    stranger = LiveOperations(lambda: None)
    forged = (
        replace(accepted, id=CloudOperationId("operation-other")),
        replace(accepted, mutation=MUTATIONS["StartInstanceRequest"]),
        replace(polled, id=CloudOperationId("operation-other")),
        AcceptedOperation(STOP, CloudOperationId("operation-1"), mutations._Token(stranger)),
        PolledOperation(CloudOperationId("operation-1"), "vm-1", mutations._Token(stranger)),
    )
    for value in forged:
        for call in (wait_bounded, wait_workstation, accepted_resource_id, operation_id):
            with pytest.raises(MutationBindingError):
                call(value)
    sync_wait.assert_not_called()


def test_cold_reopen_binds_only_the_persisted_service_and_id(world):
    world.polled["operation-1"] = sdk_operation(status_code=0)
    with cloud_client() as first:
        first.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    del first
    gc.collect()
    # The reopening client is owned for the whole recovery: values refer to
    # their client only weakly, so collection between steps must not orphan them.
    second = cloud_client()
    reopened = second.operations.ref("StopInstanceRequest", "operation-1")
    gc.collect()
    assert world.calls["get"] == 0
    polled = reopened.poll_once(ReadPolicy())
    gc.collect()
    assert world.calls["get"] == 1
    assert operation_outcome(polled) is OperationOutcome.SUCCEEDED
    assert polled.mutation is STOP and polled.id == "operation-1"
    second.close()
    gc.collect()
    with pytest.raises(NebiusClientClosedError):
        operation_outcome(polled)
    assert world.calls["get"] == 1


def _retained_after_close(world: World) -> tuple[Any, tuple[Any, ...]]:
    """A closed client, still referenced, and its accepted, reopened and polled values."""
    world.accepted = sdk_operation(status_code=0)
    world.polled["operation-1"] = sdk_operation(status_code=0)
    with cloud_client() as client:
        operations = client.operations
        accepted = operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
        reopened = operations.ref("StopInstanceRequest", "operation-1").poll_once(ReadPolicy())
        polled = operations.for_resource("StopInstanceRequest").poll(
            "operation-1", ReadPolicy(), resource_id="vm-1"
        )
        # Each value reads as terminal while its client is open.
        for value in (accepted, reopened):
            assert operation_outcome(value) is OperationOutcome.SUCCEEDED
        assert accepted_resource_id(polled) == "vm-1"
    gc.collect()
    return client, (accepted, reopened, polled)


def _terminal_recovery(value: Any) -> Any:
    return wait_for_terminal_outcome(value, wait=wait_workstation, context="Closed recovery")


def _recovery_ignoring_wait(value: Any) -> Any:
    return wait_for_terminal_outcome(value, wait=lambda _value: None, context="Closed recovery")


def _recovery_after_transport_error(value: Any) -> Any:
    def lost(_value: Any) -> None:
        raise OSError("transport lost")

    return wait_for_terminal_outcome(value, wait=lost, context="Closed recovery")


@pytest.mark.parametrize(
    "inspect",
    [
        operation_id,
        accepted_resource_id,
        terminal_failure_code,
        wait_bounded,
        wait_workstation,
        _terminal_recovery,
        _recovery_ignoring_wait,
        _recovery_after_transport_error,
        lambda value: wait_for_settlement(value, wait=wait_workstation, pending_error="pending"),
        lambda value: wait_for_settlement(value, wait=lambda _v: None, pending_error="pending"),
    ],
    ids=[
        "id",
        "resource",
        "failure-code",
        "wait-bounded",
        "wait-workstation",
        "terminal-recovery",
        "recovery-without-wait",
        "recovery-after-transport-error",
        "settlement",
        "settlement-without-wait",
    ],
)
def test_every_retained_live_value_fails_closed_after_close(world, inspect):
    _client, retained = _retained_after_close(world)
    sync_wait = Mock()
    world.accepted.sync_wait = world.polled["operation-1"].sync_wait = sync_wait
    before = Counter(world.calls)
    for value in retained:
        with pytest.raises(NebiusClientClosedError):
            inspect(value)
    assert world.calls == before
    sync_wait.assert_not_called()


@pytest.mark.parametrize("inspect", [operation_outcome, operation_evidence])
def test_accepted_outcome_reads_fail_closed_after_close(world, inspect):
    _client, (accepted, reopened, _polled) = _retained_after_close(world)
    before = Counter(world.calls)
    for value in (accepted, reopened):
        with pytest.raises(NebiusClientClosedError):
            inspect(value)
    assert world.calls == before


@pytest.mark.parametrize(("code", "outcome"), [(0, "SUCCEEDED"), (13, "FAILED")])
def test_terminal_recovery_after_a_transport_error_while_open(world, code, outcome):
    client = cloud_client()
    accepted = client.operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    source = world.accepted

    def interrupted(**_options: Any) -> None:
        settle(source, code)
        raise OSError("transport lost after the terminal read")

    source.sync_wait = interrupted
    result = wait_for_terminal_outcome(accepted, wait=wait_workstation, context="Open recovery")
    assert result is OperationOutcome[outcome]
    assert world.calls == Counter(stop=1)


# --- resource-scoped polls ---------------------------------------------------


def _resource_poll(world: World) -> tuple[Any, Any, Operation]:
    """A resource-scoped poll, with the client that owns it kept by the caller."""
    client = cloud_client()
    source = sdk_operation()
    world.polled["operation-1"] = source
    polled = client.operations.for_resource("StopInstanceRequest").poll(
        "operation-1", ReadPolicy(), resource_id="vm-1"
    )
    return client, polled, source


@pytest.mark.parametrize(
    "raised", [None, TimeoutError, OSError], ids=["returned", "timeout", "transport"]
)
@pytest.mark.parametrize("waiter", [wait_bounded, wait_workstation])
def test_a_resource_poll_refuses_another_resource_after_its_wait(world, waiter, raised):
    _client, polled, source = _resource_poll(world)

    def moved(**_options: Any) -> None:
        source._set_new_operation(
            observed.operation_message(id=source.id, resource_id="vm-2", status_code=0)
        )
        if raised is not None:
            raise raised("waiter failed after the read")

    source.sync_wait = moved
    with pytest.raises(OperationResourceIdentityError):
        waiter(polled)
    # A caller inspecting the value after the failed wait never sees success.
    for inspect in (
        accepted_resource_id,
        operation_id,
        terminal_failure_code,
        lambda value: wait_for_settlement(value, wait=lambda _v: None, pending_error="pending"),
        lambda value: wait_for_terminal_outcome(value, wait=lambda _v: None, context="Moved"),
    ):
        with pytest.raises(OperationResourceIdentityError):
            inspect(polled)


def test_a_resource_poll_refuses_a_response_missing_its_resource(world):
    _client, polled, source = _resource_poll(world)
    source.sync_wait = lambda **_options: source._set_new_operation(
        observed.operation_message(id=source.id, resource_id="", status_code=0)
    )
    with pytest.raises(OperationResourceIdentityError):
        wait_bounded(polled)
    with pytest.raises(OperationResourceIdentityError):
        wait_for_settlement(polled, wait=lambda _v: None, pending_error="pending")


def test_a_terminal_failure_on_the_same_resource_still_settles(world):
    _client, polled, source = _resource_poll(world)
    source.sync_wait = lambda **_options: settle(source, 13)
    wait_for_settlement(polled, wait=wait_bounded, pending_error="pending")
    assert terminal_failure_code(polled) == "INTERNAL"
    assert accepted_resource_id(polled) == "vm-1"


# --- unchanged call and construction counts ----------------------------------


def test_rpc_and_construction_counts_are_unchanged(world):
    client = cloud_client()
    operations = client.operations
    world.polled["operation-1"] = sdk_operation(status_code=0)
    world.listed = [observed.operation_message(id="operation-1", resource_id="vm-1")]
    accepted = operations.submit(PreparedRequest(compute.StopInstanceRequest(id="vm-1")))
    assert world.calls == Counter(stop=1)
    reference = operations.ref("StopInstanceRequest", "operation-1")
    assert world.calls == Counter(stop=1, operation_service=1)
    reference.poll_once(ReadPolicy())
    assert world.calls == Counter(stop=1, operation_service=1, get=1)
    inventory = operations.for_resource("StopInstanceRequest")
    inventory.list_for_resource("vm-1", page_size=1, context="VM", request_kwargs=dict)
    inventory.poll("operation-1", ReadPolicy(), resource_id="vm-1")
    assert world.calls == Counter(stop=1, operation_service=2, get=2, list=1)
    for inspect in (operation_outcome, accepted_resource_id, operation_id):
        inspect(accepted)
    assert world.calls == Counter(stop=1, operation_service=2, get=2, list=1)


# --- equivalence with the former readers -------------------------------------


def _legacy_partition(operations: tuple[Any, ...], identifier: str) -> tuple[list[str], list[str]]:
    """partition_resource_operations at 8fba540f, over generated items."""
    completed: list[str] = []
    pending: list[str] = []
    for item in operations:
        item_id = nebius_resource_id(item)
        if not item_id or str(getattr(item, "resource_id", "")) != identifier:
            raise OperationIdentityError(
                "Provider operation inventory has ambiguous resource identity"
            )
        item_id = str(CloudOperationId(item_id))
        if getattr(item, "status", None) is None:
            pending.append(item_id)
        else:
            completed.append(item_id)
    return completed, pending


def _legacy_creation(item: Any) -> tuple[str, str, bool, int | None, str | None]:
    """ordinary_route_execute.recover_lost_creations' reads at 8fba540f."""
    raw = getattr(item, "__pb2_message__", item)
    created = MUTATIONS["CreateRouteRequest"].new_request()
    digest = message_digest(created) if raw.request.Unpack(created.__pb2_message__) else None
    terminal = raw.HasField("status")
    return raw.id, raw.resource_id, terminal, raw.status.code if terminal else None, digest


def _route_request(name: str) -> Any:
    from nebius.api.nebius.common.v1 import ResourceMetadata

    return vpc.CreateRouteRequest(metadata=ResourceMetadata(parent_id="table-1", name=name))


LISTED = [
    {"id": "op-a", "resource_id": "route-1"},
    {"id": "op-b", "resource_id": "route-1", "status_code": 0},
    {"id": "op-c", "resource_id": "route-1", "status_code": 13},
    {"id": "op-d", "resource_id": "route-1", "request": _route_request("r")},
    {"id": "op-e", "resource_id": "route-1", "status_code": 0, "request": _route_request("s")},
    {"id": "op-f", "resource_id": "route-1", "request": compute.StopInstanceRequest(id="vm")},
    {"id": "op-g", "resource_id": "route-2", "status_code": 6},
    {"id": "", "resource_id": "route-1"},
]


@pytest.mark.parametrize("fields", LISTED, ids=[str(item["id"]) or "no-id" for item in LISTED])
def test_listed_operation_matches_the_former_generated_reads(fields):
    from nebius_vpngw.nebius.operations import _listed

    item = observed.operation_message(**fields)
    listed = _listed(item)
    legacy = _legacy_creation(item)
    assert (
        listed.id,
        listed.resource_id,
        listed.terminal,
        listed.status_code,
        listed.request_sha256("CreateRouteRequest"),
    ) == legacy
    for identifier in ("route-1", "route-2"):
        try:
            expected: Any = _legacy_partition((item,), identifier)
        except OperationIdentityError as error:
            expected = str(error)
        try:
            actual: Any = partition_resource_operations((listed,), identifier)
        except OperationIdentityError as error:
            actual = str(error)
        assert actual == expected


def test_partition_of_a_whole_inventory_matches_the_former_reader():
    from nebius_vpngw.nebius.operations import _listed

    items = [observed.operation_message(**fields) for fields in LISTED[:6]]
    listed = tuple(_listed(item) for item in items)
    assert partition_resource_operations(listed, "route-1") == _legacy_partition(
        tuple(items), "route-1"
    )


def _legacy_operation_resource_id(operation: Any, identify_resource: Any) -> str:
    """operation_resource_id at 8fba540f."""
    resource = getattr(getattr(operation, "result", None), "resource", None)
    return identify_resource(resource) or str(getattr(operation, "resource_id", "") or "")


def _legacy_destroy_id(resource: Any) -> str:
    if resource is None:
        return ""
    value = getattr(resource, "id", None) or getattr(
        getattr(resource, "metadata", None), "id", None
    )
    return str(value or "")


def _legacy_vm_manager_id(resource: Any) -> str | None:
    value = getattr(resource, "id", None) or getattr(
        getattr(resource, "metadata", None), "id", None
    )
    return str(value) if value else None


def _legacy_replacement_id(resource: Any) -> str:
    return str(getattr(getattr(resource, "metadata", None), "id", "") or "")


@pytest.mark.parametrize("resource_id", ["vm-1", ""])
def test_accepted_resource_id_matches_every_former_owner_reader(world, resource_id):
    world.accepted = sdk_operation(resource_id=resource_id)
    accepted = cloud_client().operations.submit(
        PreparedRequest(compute.StopInstanceRequest(id="vm-1"))
    )
    assert not hasattr(world.accepted, "result")
    for legacy in (_legacy_destroy_id, _legacy_vm_manager_id, _legacy_replacement_id):
        assert accepted_resource_id(accepted) == _legacy_operation_resource_id(
            world.accepted, legacy
        )


@pytest.mark.parametrize(
    "raw",
    [sdk_operation(), SimpleNamespace(id="operation-1", done=lambda: True, sync_wait=Mock())],
    ids=["sdk-operation", "duck-typed"],
)
def test_operation_helpers_refuse_raw_provider_objects(raw):
    for call in (
        operation_id,
        accepted_resource_id,
        operation_outcome,
        operation_evidence,
        terminal_failure_code,
        wait_bounded,
        wait_workstation,
        lambda value: wait_for_settlement(value, wait=wait_workstation, pending_error="pending"),
    ):
        with pytest.raises(TypeError, match="adapter-issued"):
            call(raw)
    if isinstance(raw, SimpleNamespace):
        raw.sync_wait.assert_not_called()
