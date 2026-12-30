from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError
from nebius.api.nebius.compute import v1 as compute
from tests import observed
from tests.sdk_boundary import cloud_client, issued

from nebius_vpngw.deploy.vm_ha_cloud import (
    AcceptedCloudOperation,
    AllocationObservation,
    AllocationOwner,
    AmbiguousHACloudError,
    ComputeObservation,
    InstanceCloudState,
    MissingHAComputeError,
    NebiusSDKCloudClient,
    PendingHACloudOperation,
    PermanentHACloudError,
    VMHACloudAdapter,
    VMHACloudOperationJournal,
    operation_status_lookup_unsupported,
    vm_ha_idempotency_key,
    vm_ha_request_kwargs,
)
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import FailureKind, OperationUnavailable, failure_kind
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message
from nebius_vpngw.nebius.observations import ObservedAllocation, ObservedInstance
from nebius_vpngw.nebius.prepared import PreparedRequest


class _ModernGeneratedMessage:
    """Small stand-in for the newer Nebius SDK generated-message shape."""

    def __init__(self, source: _ModernGeneratedMessage | None = None) -> None:
        self._values = (
            {"nested": {"name": "eth0"}, "repeated": [{"allocation_id": "shared-a"}]}
            if source is None
            else deepcopy(source._values)
        )


def test_clone_nebius_sdk_message_supports_modern_values_without_aliasing() -> None:
    source = _ModernGeneratedMessage()

    cloned = clone_nebius_sdk_message(source)
    cloned._values["nested"]["name"] = "changed"
    cloned._values["repeated"].clear()

    assert source._values == {
        "nested": {"name": "eth0"},
        "repeated": [{"allocation_id": "shared-a"}],
    }


def test_clone_nebius_sdk_message_rejects_unknown_representation() -> None:
    with pytest.raises(TypeError, match="Unsupported Nebius SDK"):
        clone_nebius_sdk_message(SimpleNamespace(value="ambiguous"))


def test_sdk_alias_update_preserves_live_message_fields_without_mutating_source() -> None:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import (
        Instance,
        InstanceSpec,
        IPAddress,
        IPAlias,
        NetworkInterfaceSpec,
    )

    instance = Instance(
        metadata=ResourceMetadata(
            id="instance-a", parent_id="project-a", name="gateway-a", resource_version=7
        ),
        spec=InstanceSpec(
            network_interfaces=[
                NetworkInterfaceSpec(
                    subnet_id="subnet-a",
                    name="eth0",
                    ip_address=IPAddress(allocation_id="primary-a"),
                    aliases=[IPAlias(allocation_id="shared-a")],
                )
            ]
        ),
    )
    request = MagicMock()
    request.wait.return_value = SimpleNamespace(
        id="cloud-operation-a", resource_id="instance-a", done=lambda: True, successful=lambda: True
    )
    service = MagicMock()
    service.update.return_value = request
    client = NebiusSDKCloudClient(cloud_client())

    with (
        patch.object(
            client,
            "get_instance",
            return_value=observations.instance(instance, retain_source=True),
        ),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"),
    ):
        client.set_alias_allocation(
            "instance-a", "eth0", "shared-a", False, operation_id="operation-a"
        )

    update = service.update.call_args.args[0]
    assert update.metadata.id == "instance-a"
    assert update.metadata.resource_version == 7
    assert update.spec.network_interfaces[0].name == "eth0"
    assert update.spec.network_interfaces[0].ip_address.allocation_id == "primary-a"
    assert list(update.spec.network_interfaces[0].aliases) == []
    assert [alias.allocation_id for alias in instance.spec.network_interfaces[0].aliases] == [
        "shared-a"
    ]


def _pre_boundary_alias_request(instance, name: str, desired: tuple[str, ...]):
    """The request the pre-03 alias owner built: cloned metadata and spec, one NIC's aliases."""
    from nebius.api.nebius.compute.v1 import IPAlias, UpdateInstanceRequest

    spec = clone_nebius_sdk_message(instance.spec)
    metadata = clone_nebius_sdk_message(instance.metadata)
    interfaces = list(spec.network_interfaces)
    (index,) = [i for i, nic in enumerate(interfaces) if nic.name == name]
    updated = clone_nebius_sdk_message(interfaces[index])
    updated.aliases = [IPAlias(allocation_id=value) for value in desired]
    interfaces[index] = updated
    spec.network_interfaces = interfaces
    return UpdateInstanceRequest(metadata=metadata, spec=spec)


@pytest.mark.parametrize("revision", [7, 0], ids=["positive", "unguarded-zero"])
@pytest.mark.parametrize("present", [True, False], ids=["attach", "detach"])
def test_ha_alias_update_submits_the_pre_boundary_request_bytes_once(
    present: bool, revision: int
) -> None:
    """The HA alias owner keeps its own compare-and-set: the read's revision, unguarded.

    Only replacement workflows refuse revision 0; this owner never did.
    """
    from nebius_vpngw.nebius.mutations import message_bytes

    message = observed.instance_message(
        id="instance-a",
        parent_id="project-a",
        resource_version=revision,
        user_data="private-user-data",
        interfaces=(
            observed.nic(
                allocation_id="primary-a",
                public_allocation_id="public-a",
                aliases=("other-a",) if present else ("other-a", "shared-a"),
                security_groups=("sg-a",),
            ),
            observed.nic(name="eth1", subnet_id="subnet-2", aliases=("untouched",)),
        ),
    )
    # Fields newer than this SDK must survive into the submitted bytes.
    message.metadata.__pb2_message__.MergeFromString(b"\xa2\x06\x03new")
    message.spec.__pb2_message__.MergeFromString(b"\xf8\x07\x01")
    desired = ("other-a", "shared-a") if present else ("other-a",)
    expected = message_bytes(_pre_boundary_alias_request(message, "eth0", desired))
    before = message.__pb2_message__.SerializeToString(deterministic=True)
    request = MagicMock()
    request.wait.return_value = SimpleNamespace(
        id="cloud-operation-a", resource_id="instance-a", done=lambda: True, successful=lambda: True
    )
    service = MagicMock()
    service.update.return_value = request
    client = NebiusSDKCloudClient(cloud_client())

    with (
        patch.object(
            client,
            "get_instance",
            return_value=observations.instance(message, retain_source=True),
        ),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"),
    ):
        client.set_alias_allocation(
            "instance-a", "eth0", "shared-a", present, operation_id="operation-a"
        )

    assert service.update.call_count == 1
    assert message_bytes(service.update.call_args.args[0]) == expected
    assert message.__pb2_message__.SerializeToString(deterministic=True) == before


@pytest.mark.parametrize("present", [True, False], ids=["already-attached", "already-absent"])
@pytest.mark.parametrize("revision", [7, 0], ids=["positive", "unguarded-zero"])
def test_ha_alias_update_with_unchanged_aliases_submits_nothing(
    present: bool, revision: int
) -> None:
    message = observed.instance_message(
        id="instance-a",
        resource_version=revision,
        interfaces=(observed.nic(aliases=("shared-a",) if present else ()),),
    )
    service = MagicMock()
    client = NebiusSDKCloudClient(cloud_client())

    with (
        patch.object(
            client,
            "get_instance",
            return_value=observations.instance(message, retain_source=True),
        ),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
    ):
        client.set_alias_allocation(
            "instance-a", "eth0", "shared-a", present, operation_id="operation-a"
        )

    service.update.assert_not_called()


def test_sdk_start_instance_uses_bounded_idempotent_mutation() -> None:
    operation = SimpleNamespace(
        id="cloud-operation-a", resource_id="instance-a", done=lambda: True, successful=lambda: True
    )
    request = MagicMock()
    request.wait.return_value = operation
    service = MagicMock()
    service.start.return_value = request
    client = NebiusSDKCloudClient(cloud_client())

    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
    ):
        client.start_instance("instance-a", "operation-a")

    submitted = service.start.call_args.args[0]
    assert submitted.id == "instance-a"
    assert service.start.call_args.kwargs["metadata"] == (("x-idempotency-key", "operation-a"),)
    wait.assert_called_once()
    assert wait.call_args.args[0].id == "cloud-operation-a"


def test_vm_ha_request_key_encodes_only_provider_invalid_action_ids() -> None:
    controller_id = "boot-a:1:stop-former-owner:node-a"
    encoded = hashlib.sha256(controller_id.encode("utf-8")).hexdigest()

    assert vm_ha_idempotency_key("already-valid-key-7") == "already-valid-key-7"
    assert vm_ha_idempotency_key(controller_id) == encoded
    assert vm_ha_idempotency_key(controller_id + "-other") != encoded
    assert "metadata" not in vm_ha_request_kwargs()
    assert vm_ha_request_kwargs(controller_id)["metadata"] == (("x-idempotency-key", encoded),)


def test_sdk_stop_encodes_provider_key_but_retains_action_journal_identity(
    tmp_path: Path,
) -> None:
    controller_id = "boot-a:1:stop-former-owner:node-a"
    cloud_operation_id = "cloud-operation-a"
    operation = SimpleNamespace(
        id=cloud_operation_id, resource_id="instance-a", done=lambda: True, successful=lambda: True
    )
    request = MagicMock()
    request.wait.return_value = operation
    service = MagicMock()
    service.stop.return_value = request
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    accepted = _keyed_stop(
        AcceptedCloudOperation(controller_id, "stop-instance", cloud_operation_id)
    )

    def interrupted_wait(**_options):
        assert journal.load() == accepted
        raise RuntimeError("injected post-acceptance interruption")

    operation.sync_wait = interrupted_wait
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        pytest.raises(OperationUnavailable) as interrupted,
    ):
        client.stop_instance("instance-a", controller_id)
    assert interrupted.value.operation_id == cloud_operation_id
    assert isinstance(interrupted.value.__cause__, RuntimeError)

    encoded = hashlib.sha256(controller_id.encode("utf-8")).hexdigest()
    assert service.stop.call_args.kwargs["metadata"] == (("x-idempotency-key", encoded),)
    assert journal.load() == accepted


@pytest.mark.parametrize(
    ("mutation", "alias_present"),
    (
        ("stop", None),
        ("start", None),
        ("set-alias", True),
        ("set-alias", False),
    ),
)
def test_sdk_mutations_share_provider_key_encoding(
    mutation: str,
    alias_present: bool | None,
) -> None:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import (
        Instance,
        InstanceSpec,
        IPAlias,
        NetworkInterfaceSpec,
    )

    controller_id = "boot-a:1:stop-former-owner:node-a"
    operation = SimpleNamespace(
        id="cloud-operation-a", resource_id="instance-a", done=lambda: True, successful=lambda: True
    )
    request = MagicMock()
    request.wait.return_value = operation
    service = MagicMock()
    service.stop.return_value = request
    service.start.return_value = request
    service.update.return_value = request
    client = NebiusSDKCloudClient(cloud_client())
    instance = Instance(
        metadata=ResourceMetadata(id="instance-a", resource_version=7),
        spec=InstanceSpec(
            network_interfaces=[
                NetworkInterfaceSpec(
                    name="eth0",
                    aliases=[] if alias_present else [IPAlias(allocation_id="shared-a")],
                )
            ]
        ),
    )

    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch.object(
            client,
            "get_instance",
            return_value=observations.instance(instance, retain_source=True),
        ),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"),
    ):
        if mutation == "stop":
            client.stop_instance("instance-a", controller_id)
            submitted = service.stop
        elif mutation == "start":
            client.start_instance("instance-a", controller_id)
            submitted = service.start
        else:
            assert alias_present is not None
            client.set_alias_allocation(
                "instance-a",
                "eth0",
                "shared-a",
                alias_present,
                operation_id=controller_id,
            )
            submitted = service.update

    encoded = hashlib.sha256(controller_id.encode("utf-8")).hexdigest()
    assert submitted.call_args.kwargs["metadata"] == (("x-idempotency-key", encoded),)


def test_sdk_read_uses_remaining_deadline_budget() -> None:
    request = MagicMock()
    request.wait.return_value = observed.instance_message(id="instance-a")
    service = MagicMock()
    service.get.return_value = request
    client = NebiusSDKCloudClient(cloud_client(), request_timeout_provider=lambda: 4.5)

    with patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service):
        client.get_instance("instance-a")

    assert service.get.call_args.kwargs == pytest.approx(
        {
            "auth_timeout": 4.3,
            "per_retry_timeout": 4.3,
            "retries": 1,
            "timeout": 4.3,
        },
        abs=0.01,
    )


def test_sdk_read_rejects_expired_deadline_before_submission() -> None:
    service = MagicMock()
    client = NebiusSDKCloudClient(cloud_client(), request_timeout_provider=lambda: 0.0)

    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        pytest.raises(TimeoutError, match="deadline has expired"),
    ):
        client.get_instance("instance-a")

    service.get.assert_not_called()


def _keyed_stop(receipt: AcceptedCloudOperation) -> AcceptedCloudOperation:
    request = PreparedRequest(compute.StopInstanceRequest(id="instance-a"))
    return replace(
        receipt, dispatch_sha256=receipt.dispatch_digest(request, receipt.action_operation_id)
    )


def _accepted_operation() -> AcceptedCloudOperation:
    return AcceptedCloudOperation(
        action_operation_id="a" * 64,
        kind="stop-instance",
        cloud_operation_id="cloud-operation-1",
    )


def _request_error(code: StatusCode) -> RequestError:
    return RequestError(SimpleNamespace(code=code))  # type: ignore[arg-type]


def _compute_service(
    *, submitted: object | None = None, lookup: object | None = None, lookup_error=None
) -> MagicMock:
    """The generated Compute service double: the one external SDK boundary."""
    service = MagicMock()
    if submitted is not None:
        service.stop.return_value.wait.return_value = submitted
    get = service.operation_service.return_value.get
    if lookup_error is not None:
        get.side_effect = lookup_error
    elif lookup is not None:
        get.return_value.wait.return_value = lookup
    return service


def _sdk(service: MagicMock):
    return patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service)


def _mutate_stop(client: NebiusSDKCloudClient, accepted: AcceptedCloudOperation, **kwargs) -> None:
    client._mutate(
        action_operation_id=accepted.action_operation_id,
        kind=accepted.kind,
        request=PreparedRequest(compute.StopInstanceRequest(id="instance-a")),
        request_options=lambda: vm_ha_request_kwargs(accepted.action_operation_id),
        expected_resource_id="instance-a",
        **kwargs,
    )


def test_nonblocking_stop_journals_before_status_and_survives_restart(tmp_path: Path) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    operation = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=MagicMock(),
        successful=MagicMock(return_value=True),
        sync_wait=MagicMock(),
    )

    def pending_after_journal() -> bool:
        assert journal.load() == accepted
        return False

    operation.done.side_effect = pending_after_journal
    service = MagicMock()
    service.stop.return_value.wait.return_value = operation
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
        pytest.raises(PendingHACloudOperation),
    ):
        client.request_stop_instance("instance-a", accepted.action_operation_id)

    service.stop.assert_called_once()
    assert service.stop.call_args.args[0].id == "instance-a"
    assert service.stop.call_args.kwargs["metadata"] == (
        ("x-idempotency-key", vm_ha_idempotency_key(accepted.action_operation_id)),
    )
    wait.assert_not_called()
    operation.sync_wait.assert_not_called()
    operation.successful.assert_not_called()

    restarted = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    service.operation_service.return_value.get.return_value.wait.return_value = operation
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        pytest.raises(PendingHACloudOperation),
    ):
        restarted.request_stop_instance("instance-a", accepted.action_operation_id)

    service.stop.assert_called_once()
    lookup = service.operation_service.return_value.get
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == accepted.cloud_operation_id
    assert journal.load() == accepted

    operation.done.side_effect = None
    operation.done.return_value = True
    reopened = issued(operation)
    with patch.object(restarted, "_resume_operation", return_value=reopened) as resume:
        restarted.poll_pending_action(
            accepted.action_operation_id, accepted.kind, expected_resource_id="instance-a"
        )
        restarted.poll_pending_action(
            accepted.action_operation_id, accepted.kind, expected_resource_id="instance-a"
        )

    resume.assert_called_once_with(accepted.cloud_operation_id, accepted.kind)
    operation.sync_wait.assert_not_called()
    operation.successful.assert_called_once_with()
    assert journal.load() is None


def test_nonblocking_stop_accepts_immediate_terminal_success(tmp_path: Path) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    operation = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: True,
    )
    service = MagicMock()
    service.stop.return_value.wait.return_value = operation
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
    ):
        client.request_stop_instance("instance-a", accepted.action_operation_id)

    assert journal.load() is None
    wait.assert_not_called()


def test_nonblocking_stop_retains_terminal_receipt_without_resource_identity(
    tmp_path: Path,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    operation = SimpleNamespace(
        id=accepted.cloud_operation_id,
        done=lambda: True,
        successful=MagicMock(return_value=True),
    )
    service = MagicMock()
    service.stop.return_value.wait.return_value = operation
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
        pytest.raises(AmbiguousHACloudError, match="resource identity"),
    ):
        client.request_stop_instance("instance-a", accepted.action_operation_id)

    service.stop.assert_called_once()
    operation.successful.assert_not_called()
    wait.assert_not_called()
    assert journal.load() == accepted


@pytest.mark.parametrize(
    ("operation_id", "resource_id", "done", "successful", "error"),
    (
        ("foreign-operation", "instance-a", True, True, AmbiguousHACloudError),
        ("cloud-operation-1", "foreign-instance", False, True, AmbiguousHACloudError),
        ("cloud-operation-1", "foreign-instance", True, True, AmbiguousHACloudError),
        ("cloud-operation-1", None, False, True, AmbiguousHACloudError),
        ("cloud-operation-1", None, True, True, AmbiguousHACloudError),
        ("cloud-operation-1", "instance-a", "unknown", True, AmbiguousHACloudError),
        ("cloud-operation-1", "instance-a", True, False, PermanentHACloudError),
    ),
)
def test_nonblocking_poll_retains_receipt_on_failed_or_ambiguous_operation(
    tmp_path: Path,
    operation_id: str,
    resource_id: str | None,
    done: object,
    successful: bool,
    error: type[Exception],
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    operation = SimpleNamespace(
        id=operation_id,
        resource_id=resource_id,
        done=lambda: done,
        successful=lambda: successful,
    )
    service = _compute_service(lookup=operation)
    with _sdk(service), pytest.raises(error):
        client.poll_pending_action(
            accepted.action_operation_id, accepted.kind, expected_resource_id="instance-a"
        )

    lookup = service.operation_service.return_value.get
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == accepted.cloud_operation_id
    assert journal.load() == accepted


def test_nonblocking_stop_never_replays_an_unsupported_operation_lookup(tmp_path: Path) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    service = MagicMock()
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch.object(
            client, "_resume_operation", side_effect=_request_error(StatusCode.UNIMPLEMENTED)
        ) as resume,
        pytest.raises(RequestError),
    ):
        client.request_stop_instance("instance-a", accepted.action_operation_id)

    resume.assert_called_once_with(accepted.cloud_operation_id, accepted.kind)
    service.stop.assert_not_called()
    assert journal.load() == accepted


@pytest.mark.parametrize(
    ("action_id", "kind"),
    (("b" * 64, "stop-instance"), ("a" * 64, "set-alias-present")),
)
def test_nonblocking_poll_rejects_controller_receipt_mismatch(
    tmp_path: Path, action_id: str, kind: str
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    with (
        patch.object(client, "_resume_operation") as resume,
        pytest.raises(PermanentHACloudError, match="does not match"),
    ):
        client.poll_pending_action(action_id, kind, expected_resource_id="instance-a")

    resume.assert_not_called()
    assert journal.load() == accepted


def test_nonblocking_stop_requires_a_durable_journal_before_submission() -> None:
    client = NebiusSDKCloudClient(cloud_client())
    service = MagicMock()
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        pytest.raises(PermanentHACloudError, match="durable action journal"),
    ):
        client.request_stop_instance("instance-a", "a" * 64)

    service.stop.assert_not_called()


@pytest.mark.parametrize(
    ("state", "stopped", "submit_count"),
    (
        (InstanceCloudState.STOPPED, True, 0),
        (InstanceCloudState.RUNNING, False, 1),
        (InstanceCloudState.STOPPING, False, 0),
        (InstanceCloudState.TRANSITIONAL, False, 0),
    ),
)
def test_adapter_request_stop_observes_once_without_polling(
    state: InstanceCloudState, stopped: bool, submit_count: int
) -> None:
    stopper = MagicMock()
    sleeper = MagicMock()
    adapter = VMHACloudAdapter(
        instance_reader=MagicMock(),
        instance_stopper=stopper,
        allocation_reader=MagicMock(),
        alias_allocation_setter=MagicMock(),
        sleeper=sleeper,
    )
    with patch.object(adapter, "_read_instance", return_value=SimpleNamespace(state=state)) as read:
        assert adapter.request_stop("instance-a", "a" * 64) is stopped

    read.assert_called_once_with("instance-a")
    assert stopper.call_count == submit_count
    if submit_count:
        stopper.assert_called_once_with("instance-a", "a" * 64)
    sleeper.assert_not_called()


@pytest.mark.parametrize("state", (InstanceCloudState.ERROR, InstanceCloudState.UNKNOWN))
def test_adapter_request_stop_refuses_ambiguous_state(state: InstanceCloudState) -> None:
    stopper = MagicMock()
    adapter = VMHACloudAdapter(
        instance_reader=MagicMock(),
        instance_stopper=stopper,
        allocation_reader=MagicMock(),
        alias_allocation_setter=MagicMock(),
    )
    with (
        patch.object(adapter, "_read_instance", return_value=SimpleNamespace(state=state)),
        pytest.raises(AmbiguousHACloudError),
    ):
        adapter.request_stop("instance-a", "a" * 64)

    stopper.assert_not_called()


def test_adapter_request_stop_preserves_typed_pending_without_repeating() -> None:
    stopper = MagicMock(side_effect=PendingHACloudOperation("accepted"))
    sleeper = MagicMock()
    adapter = VMHACloudAdapter(
        instance_reader=MagicMock(),
        instance_stopper=stopper,
        allocation_reader=MagicMock(),
        alias_allocation_setter=MagicMock(),
        sleeper=sleeper,
    )
    with (
        patch.object(
            adapter,
            "_read_instance",
            return_value=SimpleNamespace(state=InstanceCloudState.RUNNING),
        ),
        pytest.raises(PendingHACloudOperation),
    ):
        adapter.request_stop("instance-a", "a" * 64)

    stopper.assert_called_once_with("instance-a", "a" * 64)
    sleeper.assert_not_called()


def test_operation_status_lookup_unsupported_is_exact() -> None:
    assert operation_status_lookup_unsupported(_request_error(StatusCode.UNIMPLEMENTED))
    assert not operation_status_lookup_unsupported(_request_error(StatusCode.UNAVAILABLE))
    assert not operation_status_lookup_unsupported(RuntimeError("UNIMPLEMENTED"))
    assert failure_kind(_request_error(StatusCode.ALREADY_EXISTS)) is FailureKind.ALREADY_EXISTS


def test_cloud_adapter_classifies_not_found_as_exact_missing_compute() -> None:
    adapter = VMHACloudAdapter(
        instance_reader=lambda _instance_id: (_ for _ in ()).throw(
            _request_error(StatusCode.NOT_FOUND)
        ),
        instance_stopper=lambda *_args: None,
        allocation_reader=lambda _allocation_id: None,
        alias_allocation_setter=lambda *_args: None,
    )

    with pytest.raises(MissingHAComputeError):
        adapter._read_instance("retired-compute")


def test_cloud_adapter_allows_missing_former_only_with_exact_candidate_ownership() -> None:
    allocation_id = "shared-a"
    former_owner = AllocationOwner("retired-compute", "eth0")
    candidate_owner = AllocationOwner("owner-compute", "eth0")
    exact_allocation = AllocationObservation(allocation_id, candidate_owner)
    candidate = ComputeObservation(
        instance_id=candidate_owner.instance_id,
        state=InstanceCloudState.RUNNING,
        resource_version="7",
        nic_allocations=(("eth0", "primary-a"),),
        nic_alias_allocations=(("eth0", (allocation_id,)),),
    )
    adapter = VMHACloudAdapter(
        instance_reader=lambda _instance_id: None,
        instance_stopper=lambda *_args: None,
        allocation_reader=lambda _allocation_id: None,
        alias_allocation_setter=lambda *_args: None,
    )
    adapter._read_allocation = MagicMock(side_effect=[exact_allocation, exact_allocation])

    def read_instance(instance_id: str) -> ComputeObservation:
        if instance_id == former_owner.instance_id:
            raise MissingHAComputeError("retired Compute is absent")
        return candidate

    adapter._read_instance = MagicMock(side_effect=read_instance)

    observed = adapter.observe_cluster(
        allocation_id=allocation_id,
        former_owner=former_owner,
        candidate=candidate_owner,
        allow_missing_former=True,
    )

    assert observed.former.state is InstanceCloudState.UNKNOWN
    assert observed.former_attachment_absent is True
    assert observed.candidate_attachment_exact is True

    adapter._read_allocation = MagicMock(
        side_effect=[
            AllocationObservation(allocation_id, former_owner),
            AllocationObservation(allocation_id, former_owner),
        ]
    )
    with pytest.raises(PermanentHACloudError, match="exact candidate ownership"):
        adapter.observe_cluster(
            allocation_id=allocation_id,
            former_owner=former_owner,
            candidate=candidate_owner,
            allow_missing_former=True,
        )

    adapter._read_allocation = MagicMock(side_effect=[exact_allocation])
    with pytest.raises(MissingHAComputeError):
        adapter.observe_cluster(
            allocation_id=allocation_id,
            former_owner=former_owner,
            candidate=candidate_owner,
        )


@pytest.mark.parametrize(
    "failure",
    [
        "changed-owner",
        "unowned",
        "foreign-owner",
        "missing-alias",
        "missing-local",
        "local-unknown",
        "permission",
        "unavailable",
    ],
)
def test_missing_peer_cannot_hide_uncertain_or_incomplete_ownership(failure: str) -> None:
    former = AllocationOwner("former", "eth0")
    local = AllocationOwner("local", "eth0")
    reads = 0

    def allocation_reader(_allocation_id: str) -> ObservedAllocation:
        nonlocal reads
        reads += 1
        owner = local
        if failure == "foreign-owner" or (failure == "changed-owner" and reads == 2):
            owner = former
        return observed.allocation(
            id="shared",
            family="ipv4_private",
            state="ALLOCATED" if failure == "unowned" else "ASSIGNED",
            owner=None if failure == "unowned" else (owner.instance_id, "eth0"),
        )

    def instance_reader(instance_id: str) -> ObservedInstance:
        if instance_id == former.instance_id:
            code = {
                "permission": StatusCode.PERMISSION_DENIED,
                "unavailable": StatusCode.UNAVAILABLE,
            }.get(failure, StatusCode.NOT_FOUND)
            raise _request_error(code)
        if failure == "missing-local":
            raise _request_error(StatusCode.NOT_FOUND)
        message = observed.instance_message(
            id=instance_id,
            resource_version=7,
            interfaces=(
                observed.nic(
                    allocation_id="primary",
                    aliases=() if failure == "missing-alias" else ("shared",),
                ),
            ),
        )
        if failure == "local-unknown":
            message.status.__pb2_message__.state = 99  # A state this SDK does not name.
        return observations.instance(message)

    mutations = MagicMock()
    adapter = VMHACloudAdapter(
        instance_reader=instance_reader,
        allocation_reader=allocation_reader,
        instance_stopper=mutations,
        alias_allocation_setter=mutations,
    )
    from nebius_vpngw.deploy.vm_ha_cloud import HACloudError

    with pytest.raises(HACloudError):
        adapter.observe_cluster(
            allocation_id="shared",
            former_owner=former,
            candidate=local,
            allow_missing_former=True,
        )
    mutations.assert_not_called()


def test_cloud_mutation_replay_reuses_encoded_provider_key(
    tmp_path: Path,
) -> None:
    controller_id = "boot-a:1:stop-former-owner:node-a"
    accepted = AcceptedCloudOperation(
        action_operation_id=controller_id,
        kind="stop-instance",
        cloud_operation_id="cloud-operation-a",
    )
    accepted = _keyed_stop(accepted)
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    journal.save(accepted)
    operation = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: True,
    )
    request = MagicMock()
    request.wait.return_value = operation
    service = MagicMock()
    service.stop.return_value = request
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)

    with (
        patch.object(
            client,
            "_resume_operation",
            side_effect=_request_error(StatusCode.UNIMPLEMENTED),
        ),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"),
    ):
        client.stop_instance("instance-a", controller_id)

    encoded = hashlib.sha256(controller_id.encode("utf-8")).hexdigest()
    assert service.stop.call_args.kwargs["metadata"] == (("x-idempotency-key", encoded),)
    assert journal.load() is None


def test_cloud_operation_journal_is_private_and_compare_and_clear(tmp_path: Path) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "operations" / "accepted.json")
    accepted = _accepted_operation()

    journal.save(accepted)

    assert journal.load() == accepted
    assert journal.path.stat().st_mode & 0o777 == 0o600
    assert journal.path.parent.stat().st_mode & 0o777 == 0o700
    with pytest.raises(ValueError, match="another VM-HA cloud operation"):
        journal.save(
            AcceptedCloudOperation(
                action_operation_id="b" * 64,
                kind=accepted.kind,
                cloud_operation_id=accepted.cloud_operation_id,
            )
        )
    with pytest.raises(ValueError, match="changed"):
        journal.clear(
            AcceptedCloudOperation(
                action_operation_id=accepted.action_operation_id,
                kind=accepted.kind,
                cloud_operation_id="foreign-operation",
            )
        )

    journal.clear(accepted)

    assert journal.load() is None


def test_cloud_mutation_persists_before_wait_and_resumes_without_resubmit(
    tmp_path: Path,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _keyed_stop(_accepted_operation())
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    submitted_operation = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: True,
    )
    service = _compute_service(submitted=submitted_operation)

    def fail_after_acceptance(operation: object) -> None:
        assert operation.id == submitted_operation.id  # type: ignore[attr-defined]
        assert journal.load() == accepted
        raise RuntimeError("operation wait interrupted")

    with (
        _sdk(service),
        patch(
            "nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation",
            side_effect=fail_after_acceptance,
        ),
        pytest.raises(RuntimeError, match="interrupted"),
    ):
        _mutate_stop(client, accepted)

    assert journal.load() == accepted
    service.stop.assert_called_once()

    resumed_client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    resumed = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: True,
    )
    service = _compute_service(lookup=resumed)
    with (
        _sdk(service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
    ):
        _mutate_stop(resumed_client, accepted)

    lookup = service.operation_service.return_value.get
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == accepted.cloud_operation_id
    wait.assert_called_once()
    assert wait.call_args.args[0].id == accepted.cloud_operation_id
    service.stop.assert_not_called()
    assert journal.load() is None


@pytest.mark.parametrize("changed_request", [False, True])
def test_unsupported_lookup_cannot_replay_unproven_cloud_acceptance(
    tmp_path: Path, changed_request: bool
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = AcceptedCloudOperation("action-a", "stop-instance", "cloud-a")
    if changed_request:
        accepted = _keyed_stop(accepted)
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    service = _compute_service(
        submitted=SimpleNamespace(id="another-id"),
        lookup_error=_request_error(StatusCode.UNIMPLEMENTED),
    )
    with _sdk(service), pytest.raises(AmbiguousHACloudError, match="dispatch"):
        client.stop_instance("instance-b", accepted.action_operation_id)
    service.stop.assert_not_called()
    assert journal.load() == accepted


def test_cloud_mutation_replays_same_idempotent_request_when_lookup_is_unsupported(
    tmp_path: Path,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _keyed_stop(_accepted_operation())
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    replayed_operation = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: True,
    )
    service = _compute_service(
        submitted=replayed_operation, lookup_error=_request_error(StatusCode.UNIMPLEMENTED)
    )

    with (
        _sdk(service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
    ):
        _mutate_stop(client, accepted)

    service.stop.assert_called_once()
    wait.assert_called_once()
    assert wait.call_args.args[0].id == accepted.cloud_operation_id
    assert journal.load() is None


def test_cloud_mutation_rejects_changed_operation_identity_during_idempotent_replay(
    tmp_path: Path,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _keyed_stop(_accepted_operation())
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    service = _compute_service(
        submitted=SimpleNamespace(id="different-operation"),
        lookup_error=_request_error(StatusCode.UNIMPLEMENTED),
    )

    with (
        _sdk(service),
        pytest.raises(AmbiguousHACloudError, match="different cloud operation identity"),
    ):
        _mutate_stop(client, accepted)

    assert journal.load() == accepted


@pytest.mark.parametrize(
    ("action_operation_id", "kind"),
    (("b" * 64, "stop-instance"), ("a" * 64, "set-alias-present")),
)
def test_cloud_mutation_rejects_a_different_pending_operation(
    tmp_path: Path,
    action_operation_id: str,
    kind: str,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    service = _compute_service()

    with _sdk(service), pytest.raises(PermanentHACloudError, match="different accepted"):
        client._mutate(
            action_operation_id=action_operation_id,
            kind=kind,
            request=PreparedRequest(compute.StopInstanceRequest(id="instance-a")),
            request_options=lambda: {},
            expected_resource_id="instance-a",
        )

    service.stop.assert_not_called()
    service.operation_service.return_value.get.assert_not_called()
    assert journal.load() == accepted


def test_cloud_mutation_retains_receipt_when_operation_finishes_unsuccessfully(
    tmp_path: Path,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _keyed_stop(_accepted_operation())
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)

    class FailedOperation:
        id = accepted.cloud_operation_id
        resource_id = "instance-a"

        def sync_wait(self, **_kwargs: object) -> None:
            return None

        def done(self) -> bool:
            return True

        def successful(self) -> bool:
            return False

    service = _compute_service(submitted=FailedOperation())

    with _sdk(service), pytest.raises(PermanentHACloudError, match="finished unsuccessfully"):
        _mutate_stop(client, accepted)

    assert journal.load() == accepted


def test_finalize_accepted_operation_uses_exact_lookup_and_compare_clear(
    tmp_path: Path,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    operation = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: True,
    )
    service = _compute_service(lookup=operation)

    with (
        _sdk(service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
    ):
        client.finalize_accepted_operation(accepted, "instance-a")

    lookup = service.operation_service.return_value.get
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == accepted.cloud_operation_id
    wait.assert_called_once()
    assert wait.call_args.args[0].id == accepted.cloud_operation_id
    assert journal.load() is None


def test_finalize_accepted_operation_never_adopts_changed_identity(tmp_path: Path) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    changed = AcceptedCloudOperation(
        action_operation_id=accepted.action_operation_id,
        kind=accepted.kind,
        cloud_operation_id="changed-operation",
    )

    service = _compute_service()
    with _sdk(service), pytest.raises(PermanentHACloudError, match="identity changed"):
        client.finalize_accepted_operation(changed, "instance-a")

    service.operation_service.return_value.get.assert_not_called()
    assert journal.load() == accepted


def test_finalize_accepted_operation_retains_unavailable_or_failed_operation(
    tmp_path: Path,
) -> None:
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = _accepted_operation()
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)

    with (
        _sdk(_compute_service(lookup_error=RuntimeError("unavailable"))),
        pytest.raises(RuntimeError, match="unavailable"),
    ):
        client.finalize_accepted_operation(accepted, "instance-a")
    assert journal.load() == accepted

    failed = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: False,
    )
    with (
        _sdk(_compute_service(lookup=failed)),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"),
        pytest.raises(PermanentHACloudError, match="finished unsuccessfully"),
    ):
        client.finalize_accepted_operation(accepted, "instance-a")
    assert journal.load() == accepted


def test_observation_budget_is_cumulative_nested_and_resets_after_failure():
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_observation_budget, vm_ha_request_kwargs

    now = [100.0]
    with pytest.raises(TimeoutError), vm_ha_observation_budget(clock=lambda: now[0]):
        assert vm_ha_request_kwargs()["timeout"] == 30
        now[0] += 12
        assert vm_ha_request_kwargs()["timeout"] == 18
        with vm_ha_observation_budget(clock=lambda: now[0]):
            now[0] += 10
            kwargs = vm_ha_request_kwargs()
            assert kwargs["timeout"] == kwargs["auth_timeout"] == kwargs["per_retry_timeout"] == 8
        now[0] += 8
        vm_ha_request_kwargs()
    assert vm_ha_request_kwargs()["timeout"] == 30


def test_observation_budget_rejects_overdue_success():
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_observation_budget

    now = [0.0]
    with pytest.raises(TimeoutError), vm_ha_observation_budget(clock=lambda: now[0]):
        now[0] = 30.0


@pytest.mark.parametrize("kind", ["stop-instance", "set-alias-absent", "set-alias-present"])
def test_pending_postcondition_settlement_preserves_exact_receipt(tmp_path, kind):
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    original = _accepted_operation()
    accepted = AcceptedCloudOperation(
        original.action_operation_id, kind, original.cloud_operation_id
    )
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    service = _compute_service()
    with _sdk(service):
        for action_id, action_kind in (
            (None, None),
            ("different-action", kind),
            (accepted.action_operation_id, "start-instance"),
        ):
            with pytest.raises(PermanentHACloudError, match="pending controller action"):
                client.settle_pending_action(action_id, action_kind, "instance-a")
            assert journal.load() == accepted
    service.operation_service.return_value.get.assert_not_called()
    with (
        _sdk(_compute_service(lookup_error=RuntimeError("not yet confirmed"))),
        pytest.raises(RuntimeError, match="not yet confirmed"),
    ):
        client.settle_pending_action(accepted.action_operation_id, kind, "instance-a")
    assert journal.load() == accepted
    for wrong_target in ("another-vm", ""):
        foreign = SimpleNamespace(
            id=accepted.cloud_operation_id,
            resource_id=wrong_target,
            done=lambda: True,
            successful=lambda: True,
        )
        with (
            _sdk(_compute_service(lookup=foreign)),
            patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"),
            pytest.raises(AmbiguousHACloudError),
        ):
            client.settle_pending_action(accepted.action_operation_id, kind, "instance-a")
        assert journal.load() == accepted
    confirmed = SimpleNamespace(
        id=accepted.cloud_operation_id,
        resource_id="instance-a",
        done=lambda: True,
        successful=lambda: True,
    )
    service = _compute_service(lookup=confirmed)
    with _sdk(service), patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"):
        client.settle_pending_action(accepted.action_operation_id, kind, "instance-a")
        client.settle_pending_action(accepted.action_operation_id, kind, "instance-a")
    lookup = service.operation_service.return_value.get
    lookup.assert_called_once()
    assert lookup.call_args.args[0].id == accepted.cloud_operation_id
    assert journal.load() is None


def test_accepted_start_pending_or_foreign_never_retires_or_resubmits(tmp_path):
    journal = VMHACloudOperationJournal(tmp_path / "rearm-cloud-operation.json")
    accepted = AcceptedCloudOperation("action-a", "start-instance", "cloud-a")
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    pending, foreign = (
        issued(
            SimpleNamespace(id="cloud-a", resource_id=owner, done=lambda: False),
            "StartInstanceRequest",
        )
        for owner in ("vm-a", "foreign")
    )
    with patch.object(client, "_resume_operation", side_effect=[pending, foreign]):
        with pytest.raises(PendingHACloudOperation):
            client.observe_accepted_start(accepted, "vm-a")
        with pytest.raises(AmbiguousHACloudError):
            client.observe_accepted_start(accepted, "vm-a")
    assert journal.load() == accepted
    assert not (tmp_path / "rearm-operation-result.json").exists()


def test_start_submission_has_one_sdk_attempt_and_no_completion_waiter(tmp_path):
    journal = VMHACloudOperationJournal(tmp_path / "rearm-cloud-operation.json")
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    operation = SimpleNamespace(id="cloud-a", resource_id="vm-a", done=lambda: False)
    service = MagicMock()
    service.start.return_value.wait.return_value = operation
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation") as wait,
        pytest.raises(PendingHACloudOperation),
    ):
        client.submit_start("vm-a", "action-a")
    assert service.start.call_args.kwargs["retries"] == 1
    wait.assert_not_called()
    assert journal.load().cloud_operation_id == "cloud-a"


def test_blocking_alias_update_must_match_its_compute_target(tmp_path):
    journal = VMHACloudOperationJournal(tmp_path / "accepted.json")
    accepted = replace(_accepted_operation(), kind="set-alias-present")
    journal.save(accepted)
    client = NebiusSDKCloudClient(cloud_client(), operation_journal=journal)
    service = _compute_service(
        lookup=SimpleNamespace(
            id=accepted.cloud_operation_id,
            resource_id="another-vm",
            done=lambda: True,
            successful=lambda: True,
        )
    )
    with (
        _sdk(service),
        patch("nebius_vpngw.deploy.vm_ha_cloud.wait_vm_ha_operation"),
        pytest.raises(AmbiguousHACloudError),
    ):
        client._mutate(
            action_operation_id=accepted.action_operation_id,
            kind=accepted.kind,
            request=MagicMock(),
            request_options=MagicMock(),
            expected_resource_id="instance-a",
        )
    assert journal.load() == accepted
