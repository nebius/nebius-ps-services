from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import os
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError
from tests import observed
from tests.sdk_boundary import cloud_client, issued

from nebius_vpngw.config_loader import GatewayGroupSpec
from nebius_vpngw.deploy.vm_ha_cloud import (
    AllocationOwner,
    vm_ha_observation_budget,
    wait_vm_ha_operation,
)
from nebius_vpngw.deploy.vm_ha_identity import (
    LEGACY_VM_HA_SSH_HOST_KEY_PATH,
    FormerVMHAProvenance,
    LegacyVMHAIdentity,
    parse_provisioning_marker,
    recover_product_host_key,
    render_provisioning_marker,
)
from nebius_vpngw.deploy.vm_ha_lifecycle import (
    VMHALifecycleJournal,
    VMHALifecycleMember,
    VMHALifecycleState,
    VMHALifecycleStatus,
    VMHALifecycleStore,
    VMHAMigrationTransaction,
    normalize_vm_ha_observation,
    vm_ha_missing_standby_disk_name,
    vm_ha_missing_standby_replacement_effect,
    vm_ha_passive_replacement_binding_key,
)
from nebius_vpngw.deploy.vm_manager import (
    VMManager,
    VMProvisioningConfig,
    VMProvisioningResult,
    validate_vm_ha_shared_allocation,
)
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.client import NebiusClient
from nebius_vpngw.nebius.errors import NebiusReadUnavailable, OperationUnavailable
from nebius_vpngw.nebius.identities import OperationIdentityError
from nebius_vpngw.nebius.observations import ObservedAllocation, ObservedInstance
from nebius_vpngw.nebius.services import CloudServices
from nebius_vpngw.schema import VMHARole, VMHARouteTarget
from nebius_vpngw.vm_ha_credentials import (
    VMHACredentialIdentity,
    VMHACredentialSet,
)


def _route_targets() -> tuple[VMHARouteTarget, ...]:
    return (
        VMHARouteTarget(
            project_id="project-1",
            network_id="network-1",
            workload_subnet_id="workload-subnet-1",
            route_table_id="route-table-1",
        ),
    )


def _runtime_credentials() -> VMHACredentialSet:
    return VMHACredentialSet(
        nodes=(
            VMHACredentialIdentity(
                node_id="node-a",
                source_path=Path("/operator/nebius-credentials.json"),
                credential_sha256="d" * 64,
                service_account_id="service-account-a",
                authorized_key_id="authorized-key-a",
                project_id="project-1",
                service_account_name="gateway-ha",
            ),
            VMHACredentialIdentity(
                node_id="node-b",
                source_path=Path("/operator/nebius-credentials.json"),
                credential_sha256="d" * 64,
                service_account_id="service-account-a",
                authorized_key_id="authorized-key-a",
                project_id="project-1",
                service_account_name="gateway-ha",
            ),
        )
    )


@pytest.mark.parametrize("cycle", (1, 9, 10, 11, 99, 100, 1000))
@pytest.mark.parametrize("name", ("gateway-1", "10-gateway-1"))
@pytest.mark.parametrize("kind", ("failed", "missing"))
def test_replacement_effects_resolve_exact_member_at_decimal_boundaries(cycle, name, kind):
    from nebius_vpngw.deploy.vm_ha_lifecycle import (
        vm_ha_missing_standby_replacement_effect,
        vm_ha_passive_replacement_effect,
    )

    builder = (
        vm_ha_passive_replacement_effect
        if kind == "failed"
        else vm_ha_missing_standby_replacement_effect
    )
    manager = object.__new__(VMManager)
    observation = {"members": [{"instance_name": "owner"}, {"instance_name": name}]}
    actions = ["create-compute", "create-boot-disk"]
    if kind == "failed":
        actions.extend(("delete-compute", "delete-boot-disk"))
    for action in actions:
        effect = builder(name, cycle, action)
        assert manager._vm_ha_effect_member_index(effect, observation) == 1
        paths = manager._vm_ha_effect_permitted_paths(effect, observation)
        assert all(path == "/members/1" or path.startswith("/members/1/") for path in paths)
        if action == "create-compute":
            assert "/members/1/state" in paths
        elif action == "delete-compute":
            assert "/members/1/*" in paths
        else:
            assert paths == ()


def test_missing_standby_preflight_uses_fresh_disk_name_and_retained_allocations() -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    manager._get_client = Mock(return_value=cloud_client())
    manager._require_ha_compute_absent = Mock()
    manager._get_vm_by_name_for_vm_ha_preflight = Mock(return_value=None)
    manager._get_ha_disk_by_name = Mock(return_value=None)
    cloud = object()
    manager._optional_cloud = Mock(return_value=cloud)
    manager._require_retained_allocation = Mock()

    manager.validate_missing_vm_ha_standby_replacement(
        _ha_spec(),
        ["10.0.0.0/8"],
        target_instance_name="gateway-1",
        retired_compute_id="compute-retired",
        replacement_disk_name="gateway-1-boot-r2-abcdef012345",
        primary_allocation_id="primary-1",
        public_allocation_id="public-1",
    )

    manager._require_ha_compute_absent.assert_called_once_with("compute-retired")
    manager._get_vm_by_name_for_vm_ha_preflight.assert_called_once_with(
        manager._get_client.return_value,
        "gateway-1",
    )
    manager._get_ha_disk_by_name.assert_called_once_with(
        manager._get_client.return_value,
        "gateway-1-boot-r2-abcdef012345",
    )
    assert manager._require_retained_allocation.call_args_list == [
        call(
            cloud,
            "primary-1",
            require_detached=True,
        ),
        call(
            cloud,
            "public-1",
            require_detached=True,
        ),
    ]


def _install_missing_standby_replacement_journal(
    manager: VMManager,
    tmp_path: Path,
    *,
    cycle: int = 1,
) -> tuple[VMHALifecycleJournal, str]:
    members = (
        VMHALifecycleMember(
            0,
            "gateway-0",
            "node-a",
            "active",
            "compute-0",
            "eth0",
            "203.0.113.10",
            "11",
            "disk-0",
            "subnet-1",
            "primary-0",
            "public-0",
            ("shared-private",),
        ),
        VMHALifecycleMember(
            1,
            "gateway-1",
            "node-b",
            "passive",
            "compute-retired",
            "eth0",
            "203.0.113.11",
            "12",
            "disk-retired",
            "subnet-1",
            "primary-1",
            "public-1",
        ),
    )
    initial = VMHALifecycleState.start_provisioning(
        project_id="project-1",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_name="gateway-cluster-shared-private-ip",
        members=members,
        operation_id="initial-operation",
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest="b" * 64,
        current_state_digest="c" * 64,
        initial_resource_bindings={
            **{
                vm_ha_passive_replacement_binding_key(kind, "gateway-1", previous): value
                for previous in range(1, cycle)
                for kind, value in {
                    "approval": f"{previous + 32:064x}",
                    "retired-compute": f"retired-compute-{previous}",
                    "retired-disk": f"retired-disk-{previous}",
                    "compute": "compute-retired",
                    "disk": "disk-retired",
                }.items()
            },
            "compute:gateway-0": "compute-0",
            "compute:gateway-1": "compute-retired",
            "disk:gateway-0": "disk-0",
            "disk:gateway-1": "disk-retired",
            "primary-allocation:gateway-0:eth0": "primary-0",
            "primary-allocation:gateway-1:eth0": "primary-1",
            "public-allocation:gateway-0:eth0": "public-0",
            "public-allocation:gateway-1:eth0": "public-1",
            "shared-allocation-id": "shared-private",
            "shared-allocation-owner-compute": "compute-0",
            "shared-allocation-owner-nic": "eth0",
        },
    )
    active = replace(
        initial,
        status=VMHALifecycleStatus.ACTIVE,
        allocation_id="shared-private",
        route_runtime_id="route-runtime",
        route_targets=tuple(target.model_dump_json() for target in _route_targets()),
    )
    observation = {
        "members": [
            {
                "aliases": ["shared-private"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "11",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "present": True,
                "state": "running",
            },
            {"instance_name": "gateway-1", "present": False},
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }
    disk_name = vm_ha_missing_standby_disk_name(
        gateway_name="gateway",
        instance_name="gateway-1",
        predecessor_sha256=active.record_sha256,
        cycle=cycle,
    )
    replacement = VMHALifecycleState.start_missing_standby_replacement(
        active,
        target_instance_name="gateway-1",
        replacement_cycle=cycle,
        replacement_disk_name=disk_name,
        operation_id="d" * 64,
        approval_digest="e" * 64,
        desired_state_digest="b" * 64,
        current_state_digest="f" * 64,
        current_observation=observation,
    )
    config_path = tmp_path / "gateway.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    store = VMHALifecycleStore(config_path)
    store.write_verified(replacement)
    journal = VMHALifecycleJournal(store, replacement)
    manager.set_vm_ha_lifecycle_journal(journal)
    return journal, disk_name


@pytest.mark.parametrize("cycle", (1, 9, 10, 11, 100))
@pytest.mark.parametrize(
    "action,service,resource_id",
    (
        ("create-boot-disk", "DiskServiceClient", "disk-new"),
        ("create-compute", "InstanceServiceClient", "compute-new"),
    ),
)
def test_replacement_accepted_operation_resumes_from_disk_with_real_effect_guard(
    tmp_path, cycle, action, service, resource_id
):
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal, _ = _install_missing_standby_replacement_journal(manager, tmp_path, cycle=cycle)
    observation = {
        "members": [
            {
                "aliases": ["shared-private"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "11",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "present": True,
                "state": "running",
            },
            {"instance_name": "gateway-1", "present": False},
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }
    effect = vm_ha_missing_standby_replacement_effect("gateway-1", cycle, action)
    with patch.object(manager, "_stable_vm_ha_effect_observation", return_value=observation):
        operation_id = manager._begin_vm_ha_effect(effect)
    journal.record_cloud_operation(effect, "accepted-operation")
    store = VMHALifecycleStore(tmp_path / "gateway.yaml")
    loaded = store.read(expected_project_id="project-1", expected_gateway_name="gateway")
    resumed = VMManager(project_id="project-1", region="eu-north1")
    resumed.set_vm_ha_lifecycle_journal(VMHALifecycleJournal(store, loaded))
    resumed._get_client = Mock(return_value=cloud_client())
    accepted = SimpleNamespace(
        id="accepted-operation",
        resource_id=resource_id,
        sync_wait=Mock(),
        done=lambda: True,
        successful=Mock(return_value=True),
    )
    operation_service = Mock(get=Mock(return_value=Mock(wait=Mock(return_value=accepted))))
    cloud_service = Mock(operation_service=Mock(return_value=operation_service))
    with (
        patch.object(resumed, "_stable_vm_ha_effect_observation", return_value=observation),
        patch(f"nebius.api.nebius.compute.v1.{service}", return_value=cloud_service),
    ):
        assert resumed._begin_vm_ha_effect(effect) == operation_id
    assert operation_service.get.call_args.args[0].id == "accepted-operation"
    accepted.sync_wait.assert_called_once()
    assert resumed._vm_ha_accepted_resource_ids[effect] == resource_id
    assert (
        resumed._vm_ha_journal.state.transaction.observation_guard
        == loaded.transaction.observation_guard
    )
    assert not cloud_service.create.called


@pytest.mark.parametrize("drift", [None, "name", "parent_id", "id", "absent"])
def test_provision_boot_disk_resumes_accepted_create_without_prior_binding(tmp_path, drift):
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    effect = "provision-gateway-0-boot-disk"
    observation = {
        "members": [
            {"instance_name": "gateway-0", "present": False},
            {"instance_name": "gateway-1", "present": False},
        ],
        "routes": [],
        "route_targets": [],
        "shared_allocation": {"present": False},
    }
    journal.begin(
        effect,
        observation=observation,
        permitted_paths=manager._vm_ha_effect_permitted_paths(effect, observation),
    )
    journal.record_cloud_operation(effect, "accepted-disk-operation")
    state = journal.store.read(expected_project_id="project-1", expected_gateway_name="gateway")
    resumed = VMManager(project_id="project-1", region="eu-north1")
    resumed.set_vm_ha_lifecycle_journal(VMHALifecycleJournal(journal.store, state))
    resumed._stable_vm_ha_effect_observation = Mock(return_value=observation)
    assert resumed._vm_ha_resource_binding("disk:gateway-0") is None
    client = cloud_client()
    resumed._get_client = Mock(return_value=client)

    disk_service = Mock()
    disk_service.operation_service.return_value.get.return_value.wait.return_value = (
        SimpleNamespace(
            id="accepted-disk-operation",
            resource_id="disk-accepted",
            done=lambda: True,
            successful=lambda: True,
            sync_wait=Mock(),
        )
    )
    fields = {"id": "disk-accepted"}
    if drift and drift != "absent":
        fields[drift] = "foreign"
    disk_service.get.return_value.wait.return_value = observed.disk_message(**fields)
    if drift == "absent":
        disk_service.get.side_effect = RequestError(SimpleNamespace(code=StatusCode.NOT_FOUND))

    with patch("nebius.api.nebius.compute.v1.DiskServiceClient", return_value=disk_service):
        args = (client, _ha_spec(), "gateway-0", Mock(), False)
        if drift:
            with pytest.raises(RuntimeError, match="boot disk identity changed|inexact identity"):
                resumed._ensure_boot_disk(*args)
            assert resumed._vm_ha_journal.state.transaction.accepted_cloud_operation_id == (
                "accepted-disk-operation"
            )
            assert resumed._vm_ha_resource_binding("disk:gateway-0") is None
        else:
            assert resumed._ensure_boot_disk(*args) == "disk-accepted"
            assert resumed._vm_ha_resource_binding("disk:gateway-0") == "disk-accepted"
            assert effect in resumed._vm_ha_journal.state.transaction.completed_effects
    assert disk_service.get.call_args.args[0].id == "disk-accepted"
    disk_service.create.assert_not_called()
    disk_service.get_by_name.assert_not_called()


def _unsupported_operation_lookup(service, resource_id, receipt_id, case):
    from google.protobuf.any_pb2 import Any
    from tests.unit.test_vm_ha_cloud import _request_error

    endpoint = service.operation_service.return_value
    endpoint.get.side_effect = _request_error(StatusCode.UNIMPLEMENTED)
    record = SimpleNamespace(
        id="different-operation" if case == "wrong-operation" else receipt_id,
        resource_id="different-resource" if case == "wrong-resource" else resource_id,
        status=SimpleNamespace(code=7 if case == "failed" else 0),
        HasField=lambda key: key == "status" and case != "pending",
        request=Any(),
    )
    endpoint.list.return_value.wait.return_value = SimpleNamespace(
        operations=[record, record] if case == "duplicate" else [record], next_page_token=""
    )
    return endpoint


def _recovery_lookup(service, identifier, operation_id, case):
    endpoint = _unsupported_operation_lookup(service, identifier, operation_id, case)
    if case == "get-wrong-resource":
        endpoint.get.side_effect = None
        endpoint.get.return_value.wait.return_value = SimpleNamespace(
            id=operation_id,
            resource_id="foreign",
            sync_wait=Mock(),
            done=lambda: True,
            successful=lambda: True,
        )
    elif case == "missing":
        endpoint.list.return_value.wait.return_value.operations = []
    return endpoint


def _recovery_failure(case):
    return {
        "duplicate": "inventory is unavailable",
        "renamed": "still exists",
        "still-present": "still exists after deletion",
        "not-attached": "accepted attachment is not visible",
        "denied": "could not be classified",
        "get-wrong-resource": "resource identity changed",
    }.get(case, "cannot prove the accepted operation")


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("success", None),
        ("wrong-operation", "cannot prove the accepted creation"),
        ("wrong-resource", "cannot prove the accepted creation"),
        ("pending", "cannot prove the accepted creation"),
        ("failed", "cannot prove the accepted creation"),
        ("duplicate", "inventory is unavailable"),
        ("shape", "foreign resource shape"),
        ("changed", "target changed identity"),
        ("absent", "needs a visible boot disk"),
    ],
)
def test_accepted_boot_disk_recovers_through_originating_disk_history(tmp_path, case, error):
    from tests.unit.test_vm_ha_cloud import _request_error

    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    effect = "provision-gateway-0-boot-disk"
    observation = {
        "members": [
            {"instance_name": "gateway-0", "present": False},
            {"instance_name": "gateway-1", "present": False},
        ],
        "routes": [],
        "route_targets": [],
        "shared_allocation": {"present": False},
    }
    journal.begin(
        effect,
        observation=observation,
        permitted_paths=manager._vm_ha_effect_permitted_paths(effect, observation),
    )
    journal.record_cloud_operation(effect, "disk-operation")
    manager._stable_vm_ha_effect_observation = Mock(return_value=observation)
    client = cloud_client()
    manager._get_client = Mock(return_value=client)
    service = Mock()
    endpoint = _unsupported_operation_lookup(service, "disk-created", "disk-operation", case)
    disk = observed.disk_message(
        id="disk-created",
        source_image_id="image-1",
        size_bytes=(21 if case == "shape" else 20) * 1024**3,
        block_size_bytes=4096,
    )
    service.get_by_name.return_value.wait.return_value = disk
    service.get.return_value.wait.return_value = disk
    if case == "absent":
        service.get_by_name.side_effect = _request_error(StatusCode.NOT_FOUND)
    elif case == "changed":
        foreign = observed.disk_message(
            id="different-disk",
            source_image_id="image-1",
            size_bytes=20 * 1024**3,
            block_size_bytes=4096,
        )
        service.get_by_name.return_value.wait.side_effect = [disk, foreign]
        service.get.return_value.wait.side_effect = [disk, foreign]

    spec = _ha_spec()
    spec.vm_spec["image_id"] = "image-1"
    provisioning = SimpleNamespace(disk_gb=20, disk_type="NETWORK_SSD", disk_block_bytes=4096)
    with patch("nebius.api.nebius.compute.v1.DiskServiceClient", return_value=service):
        args = (client, spec, "gateway-0", provisioning, False)
        if error:
            with pytest.raises(RuntimeError, match=error):
                manager._ensure_boot_disk(*args)
            assert journal.state.transaction.accepted_cloud_operation_id == "disk-operation"
            assert manager._vm_ha_resource_binding("disk:gateway-0") is None
        else:
            assert manager._ensure_boot_disk(*args) == "disk-created"
            assert manager._vm_ha_resource_binding("disk:gateway-0") == "disk-created"
            assert effect in journal.state.transaction.completed_effects
    if case in {"shape", "absent"}:
        endpoint.list.assert_not_called()
    else:
        assert endpoint.list.call_args.args[0].resource_id == "disk-created"
    service.create.assert_not_called()


def _disk_intent_runner(tmp_path):
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    manager._stable_vm_ha_effect_observation = Mock(
        return_value={
            "members": [
                {"instance_name": "gateway-0", "present": False},
                {"instance_name": "gateway-1", "present": False},
            ],
            "route_targets": [],
            "routes": [],
            "shared_allocation": {"present": False},
        }
    )
    manager._resolve_boot_image_id = Mock(return_value="image-first")
    provisioning = Mock(
        boot_image="ubuntu", disk_gb=20, disk_type="NETWORK_SSD", disk_block_bytes=4096
    )
    return manager, journal, provisioning


@pytest.mark.parametrize("recreate", [False, True])
def test_ha_disk_submission_conflict_cannot_bind_a_named_disk(tmp_path, recreate):
    from tests.unit.test_vm_ha_cloud import _request_error

    manager, journal, provisioning = _disk_intent_runner(tmp_path)
    manager._wait_for_boot_disk_deletion = Mock(return_value=True)
    service = Mock()
    service.create.return_value.wait.side_effect = _request_error(StatusCode.ALREADY_EXISTS)
    service.get_by_name.return_value.wait.return_value = observed.disk_message(id="disk-foreign")
    with (
        patch("nebius.api.nebius.compute.v1.DiskServiceClient", return_value=service),
        pytest.raises(RuntimeError, match="name is occupied"),
    ):
        manager._ensure_boot_disk(cloud_client(), _ha_spec(), "gateway-0", provisioning, recreate)
    assert manager._vm_ha_resource_binding("disk:gateway-0") is None
    assert journal.state.transaction.pending_effect == "provision-gateway-0-boot-disk"
    service.create.assert_called_once()
    service.get_by_name.assert_not_called()
    manager._wait_for_boot_disk_deletion.assert_not_called()


@pytest.mark.parametrize("drift", [None, "size", "unproven"])
def test_ha_disk_lost_acknowledgement_preserves_exact_request_on_reopen(tmp_path, drift):
    manager, journal, provisioning = _disk_intent_runner(tmp_path)
    effect = "provision-gateway-0-boot-disk"
    attempts = []

    def lost(_cloud, request, _name, key):
        attempts.append((request.sha256, key))
        raise TimeoutError("lost reply")

    args = (cloud_client(), _ha_spec(), "gateway-0", provisioning, False)
    if drift == "unproven":
        manager._begin_vm_ha_effect(effect)
    else:
        manager._submit_boot_disk_create = lost
        with pytest.raises(RuntimeError, match="creation failed"):
            manager._ensure_boot_disk(*args)

    state = journal.store.read(expected_project_id="project-1", expected_gateway_name="gateway")
    resumed = VMManager(project_id="project-1", region="eu-north1")
    resumed.set_vm_ha_lifecycle_journal(VMHALifecycleJournal(journal.store, state))
    resumed._stable_vm_ha_effect_observation = manager._stable_vm_ha_effect_observation
    resumed._resolve_boot_image_id = Mock(return_value="image-new")
    resumed._submit_boot_disk_create = lost
    if drift == "size":
        provisioning.disk_gb += 1
    if drift:
        with pytest.raises(RuntimeError, match="boot disk request"):
            resumed._ensure_boot_disk(*args)
        assert len(attempts) == int(drift == "size")
    else:
        with pytest.raises(RuntimeError, match="creation failed"):
            resumed._ensure_boot_disk(*args)
        assert len(attempts) == 2 and attempts[0] == attempts[1]
    resumed._resolve_boot_image_id.assert_not_called()
    assert resumed._vm_ha_resource_binding("disk:gateway-0") is None


def test_accepted_boot_disk_wait_conflict_cannot_adopt_by_name_or_create_again(tmp_path):
    from tests.unit.test_vm_ha_cloud import _request_error

    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    manager._stable_vm_ha_effect_observation = Mock(
        return_value={
            "members": [
                {"instance_name": "gateway-0", "present": False},
                {"instance_name": "gateway-1", "present": False},
            ],
            "route_targets": [],
            "routes": [],
            "shared_allocation": {"present": False},
        }
    )
    manager._resolve_boot_image_id = Mock(return_value="image-1")
    provisioning = Mock(disk_gb=20, disk_type="NETWORK_SSD", disk_block_bytes=4096)
    disk_service = Mock()
    disk_service.create.return_value.wait.return_value = SimpleNamespace(
        id="accepted-disk-operation",
        resource_id="disk-accepted",
        sync_wait=Mock(side_effect=_request_error(StatusCode.ALREADY_EXISTS)),
    )
    cloud = cloud_client()
    with (
        patch("nebius.api.nebius.compute.v1.DiskServiceClient", return_value=disk_service),
        pytest.raises(OperationUnavailable, match="Cloud operation wait failed"),
    ):
        manager._ensure_boot_disk(cloud, _ha_spec(), "gateway-0", provisioning, False)

    assert journal.state.transaction.accepted_cloud_operation_id == "accepted-disk-operation"
    assert manager._vm_ha_resource_binding("disk:gateway-0") is None
    disk_service.create.assert_called_once()
    disk_service.get_by_name.assert_not_called()


@pytest.mark.parametrize("oversized_cloud_init", [False, True])
def test_missing_standby_executor_creates_only_fresh_disk_and_non_owner_compute(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    oversized_cloud_init: bool,
) -> None:
    spec = replace(_ha_spec(), security_group_ids=("sg-first", "sg-second"))
    verify_groups = Mock()
    monkeypatch.setattr("nebius_vpngw.deploy.security_groups.verify_desired", verify_groups)
    manager = VMManager(project_id="project-1", region="eu-north1")
    _journal, disk_name = _install_missing_standby_replacement_journal(manager, tmp_path)
    client = object()
    disk_client = Mock()
    cloud = object()
    provisioning = VMProvisioningConfig(
        subnet_id="subnet-1",
        num_nics=1,
        platform="cpu-d3",
        preset=None,
        boot_image="ubuntu",
        disk_gb=20,
        disk_type="NETWORK_SSD",
        disk_block_bytes=4096,
        cloud_init="#cloud-config\n",
        security_group_ids=spec.security_group_ids,
    )
    disk = SimpleNamespace(id="disk-new")
    compute = SimpleNamespace(id="compute-new")

    manager._get_client = Mock(return_value=client)
    manager._verify_vm_ha_transaction_preconditions = Mock()
    manager._require_ha_compute_absent = Mock()
    manager._get_vm_by_name_for_vm_ha_preflight = Mock(side_effect=[None, None])
    manager._prepare_gateway_ssh_enrollment_cloud_inits = Mock(
        return_value={"gateway-1": "#cloud-config\nreplacement\n"}
    )
    if oversized_cloud_init:
        manager._prepare_gateway_ssh_enrollment_cloud_inits.side_effect = lambda *_args: (
            VMManager._render_gateway_ssh_enrollment_cloud_init(
                "#cloud-config\nwrite_files:\n  - content: |\n            Port 22\n" + "x" * 32768,
                SimpleNamespace(cloud_init_entries=lambda: ""),
            )
        )
    manager._build_vm_provisioning_config = Mock(return_value=provisioning)
    manager._optional_cloud = Mock(return_value=cloud)
    manager._require_retained_allocation = Mock()
    manager._begin_vm_ha_effect = Mock(side_effect=["disk-operation", "compute-operation"])
    manager._complete_vm_ha_effect = Mock()
    manager._get_ha_disk_by_name = Mock(side_effect=[None, disk])
    manager._get_disk_by_id = Mock()
    manager._resolve_boot_image_id = Mock(return_value="image-1")
    manager._build_boot_disk_create_request = Mock(wraps=manager._build_boot_disk_create_request)

    def submit_disk(*_args, **_kwargs) -> str:
        manager._vm_ha_accepted_resource_ids["replace-missing-gateway-1-create-boot-disk"] = (
            "disk-new"
        )
        return "disk-new"

    manager._submit_boot_disk_create = Mock(side_effect=submit_disk)

    def create_compute(*_args, **_kwargs) -> bool:
        manager._vm_ha_accepted_resource_ids["replace-missing-gateway-1-create-compute"] = (
            "compute-new"
        )
        return True

    manager._create_instance_with_fallback = Mock(side_effect=create_compute)
    manager._get_ha_instance_by_name = Mock(return_value=compute)
    manager._vm_public_ip_from_object = Mock(return_value="203.0.113.11")
    manager._wait_for_vm_ha_member_ssh = Mock()
    manager.set_ha_private_alias = Mock()
    runtime_binding = object()
    manager._build_vm_ha_runtime_binding = Mock(return_value=runtime_binding)

    with patch(
        "nebius.api.nebius.compute.v1.DiskServiceClient",
        return_value=disk_client,
    ):
        if oversized_cloud_init:
            with pytest.raises(ValueError, match="cloud-init.*32768"):
                manager.replace_missing_vm_ha_standby(
                    spec, ["10.0.0.0/8"], approval_digest="e" * 64
                )
            manager._begin_vm_ha_effect.assert_not_called()
            manager._submit_boot_disk_create.assert_not_called()
            manager._create_instance_with_fallback.assert_not_called()
            manager.set_ha_private_alias.assert_not_called()
            disk_client.delete.assert_not_called()
            return
        result = manager.replace_missing_vm_ha_standby(
            spec,
            ["10.0.0.0/8"],
            approval_digest="e" * 64,
        )

    disk_request_call = manager._build_boot_disk_create_request.call_args
    assert disk_request_call.args[0] == disk_name
    assert disk_name != "gateway-1-boot"
    create_call = manager._create_instance_with_fallback.call_args
    assert create_call.args[1] == "gateway-1"
    assert create_call.args[3] == "disk-new"
    assert create_call.args[4] == ["public-1"]
    assert manager._private_alloc_ids["gateway-1"] == ["primary-1"]
    manager._require_ha_compute_absent.assert_called_once_with("compute-retired")
    manager._get_disk_by_id.assert_not_called()
    manager.set_ha_private_alias.assert_not_called()
    assert not disk_client.delete.called
    assert isinstance(result, VMProvisioningResult)
    assert result.vm_ha_runtime_binding is runtime_binding
    assert verify_groups.call_count == 1
    assert verify_groups.call_args.args[2] == ("sg-first", "sg-second")


def test_missing_standby_executor_rejects_foreign_disk_after_accepted_create(
    tmp_path: Path,
) -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal, _disk_name = _install_missing_standby_replacement_journal(manager, tmp_path)
    create_disk_effect = "replace-missing-gateway-1-create-boot-disk"
    journal.begin(create_disk_effect)
    journal.record_cloud_operation(create_disk_effect, "cloud-disk-operation")
    provisioning = VMProvisioningConfig(
        subnet_id="subnet-1",
        num_nics=1,
        platform="cpu-d3",
        preset=None,
        boot_image="ubuntu",
        disk_gb=20,
        disk_type="NETWORK_SSD",
        disk_block_bytes=4096,
        cloud_init="#cloud-config\n",
    )

    manager._get_client = Mock(return_value=cloud_client())
    manager._verify_vm_ha_transaction_preconditions = Mock()
    manager._require_ha_compute_absent = Mock()
    manager._get_vm_by_name_for_vm_ha_preflight = Mock(return_value=None)
    manager._prepare_gateway_ssh_enrollment_cloud_inits = Mock(
        return_value={"gateway-1": "#cloud-config\nreplacement\n"}
    )
    manager._build_vm_provisioning_config = Mock(return_value=provisioning)
    manager._optional_cloud = Mock(return_value=object())
    manager._require_retained_allocation = Mock()

    def resume_disk_effect(_effect: str, *, read_created=None, initial_bindings=None) -> str:
        assert initial_bindings is None
        manager._vm_ha_accepted_resource_ids[create_disk_effect] = "disk-accepted"
        return "disk-operation"

    manager._begin_vm_ha_effect = Mock(side_effect=resume_disk_effect)
    manager._get_ha_disk_by_name = Mock(return_value=SimpleNamespace(id="disk-foreign"))
    manager._submit_boot_disk_create = Mock()

    with pytest.raises(RuntimeError, match="fresh standby disk identity is invalid"):
        manager.replace_missing_vm_ha_standby(
            _ha_spec(),
            ["10.0.0.0/8"],
            approval_digest="e" * 64,
        )

    manager._submit_boot_disk_create.assert_not_called()


def test_missing_standby_executor_adopts_accepted_compute_allocation_owner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = replace(_ha_spec(), security_group_ids=("sg-first", "sg-second"))
    verify_groups = Mock()
    monkeypatch.setattr("nebius_vpngw.deploy.security_groups.verify_desired", verify_groups)
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal, _disk_name = _install_missing_standby_replacement_journal(manager, tmp_path)
    create_disk_effect = "replace-missing-gateway-1-create-boot-disk"
    create_compute_effect = "replace-missing-gateway-1-create-compute"
    disk_binding = vm_ha_passive_replacement_binding_key("disk", "gateway-1", 1)
    journal.begin(create_disk_effect)
    journal.complete(create_disk_effect, resource_updates={disk_binding: "disk-new"})
    journal.begin(create_compute_effect)
    journal.record_cloud_operation(create_compute_effect, "cloud-compute-operation")
    provisioning = VMProvisioningConfig(
        subnet_id="subnet-1",
        num_nics=1,
        platform="cpu-d3",
        preset=None,
        boot_image="ubuntu",
        disk_gb=20,
        disk_type="NETWORK_SSD",
        disk_block_bytes=4096,
        cloud_init="#cloud-config\n",
        security_group_ids=spec.security_group_ids,
    )
    client = object()
    cloud = object()
    compute = SimpleNamespace(id="compute-new")

    manager._get_client = Mock(return_value=client)
    manager._verify_vm_ha_transaction_preconditions = Mock()
    manager._require_ha_compute_absent = Mock()
    manager._get_vm_by_name_for_vm_ha_preflight = Mock(return_value=compute)
    manager._prepare_gateway_ssh_enrollment_cloud_inits = Mock(
        return_value={"gateway-1": "#cloud-config\nreplacement\n"}
    )
    manager._build_vm_provisioning_config = Mock(return_value=provisioning)
    manager._optional_cloud = Mock(return_value=cloud)
    manager._require_retained_allocation = Mock()

    def resume_compute(_effect: str) -> str:
        manager._vm_ha_accepted_resource_ids[create_compute_effect] = "compute-new"
        return "compute-operation"

    manager._begin_vm_ha_effect = Mock(side_effect=resume_compute)
    manager._get_ha_disk_by_name = Mock(return_value=SimpleNamespace(id="disk-new"))
    manager._create_instance_with_fallback = Mock()
    manager._complete_vm_ha_effect = Mock()
    manager._vm_public_ip_from_object = Mock(return_value="203.0.113.11")
    manager._wait_for_vm_ha_member_ssh = Mock()
    manager._get_ha_instance_by_name = Mock(return_value=compute)
    manager._build_vm_ha_runtime_binding = Mock(return_value=object())

    manager.replace_missing_vm_ha_standby(
        spec,
        ["10.0.0.0/8"],
        approval_digest="e" * 64,
    )

    expected_owner = AllocationOwner("compute-new", "eth0")
    assert manager._require_retained_allocation.call_args_list == [
        call(
            cloud,
            "primary-1",
            require_detached=False,
            expected_owner=expected_owner,
        ),
        call(
            cloud,
            "public-1",
            require_detached=False,
            expected_owner=expected_owner,
        ),
    ]
    manager._begin_vm_ha_effect.assert_called_once_with(create_compute_effect)
    manager._create_instance_with_fallback.assert_not_called()
    assert verify_groups.call_count == 1
    assert verify_groups.call_args.args[2] == ("sg-first", "sg-second")


def _public_allocation(
    ip: str,
    *,
    alloc_id: str = "alloc-1",
    name: str = "vpngw-public-ip",
    subnet_id: str = "subnet-1",
    attached: bool = False,
    use_cidr_only: bool = False,
    spec_cidr_only: bool = False,
    assignment_instance_id: str | None = None,
    state: str | None = None,
    resource_version: int = 1,
    parent_id: str = "project-1",
    family: str = "ipv4_public",
    allocated_ip: str | None = None,
) -> ObservedAllocation:
    """A public allocation as the adapter observes it.

    ``attached`` models a non-NIC assignment. By default the spec has no CIDR,
    and only the status details carry the address.
    """
    cidr = "/32" if spec_cidr_only else f"{ip}/32" if use_cidr_only else ""
    return observed.allocation(
        id=alloc_id,
        name=name,
        parent_id=parent_id,
        family=family,
        resource_version=resource_version,
        subnet_id=subnet_id,
        cidr=cidr,
        state=state or ("ASSIGNED" if assignment_instance_id is not None else "ALLOCATED"),
        allocated_cidr=f"{allocated_ip or ip}/32",
        owner=(assignment_instance_id, "eth0") if assignment_instance_id is not None else None,
        load_balancer_id="instance-1" if attached else None,
    )


def _reader(allocation: ObservedAllocation) -> SimpleNamespace:
    """An SDK Allocation service fake whose ``get`` returns the exact message."""
    message = observed.message_of(allocation)
    return SimpleNamespace(get=Mock(return_value=SimpleNamespace(wait=lambda: message)))


def test_allocation_ip_from_obj_accepts_ipv4_public_cidr() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")

    alloc = _public_allocation("89.169.123.157", use_cidr_only=True)

    assert vm_mgr._allocation_ip_from_obj(alloc) == "89.169.123.157"


def test_allocation_ip_from_obj_skips_placeholder_spec_cidr_and_uses_status_details() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")

    alloc = _public_allocation("204.12.170.147", spec_cidr_only=True)

    assert vm_mgr._allocation_ip_from_obj(alloc) == "204.12.170.147"


def test_allocation_is_attached_accepts_assignment_network_interface() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")

    alloc = _public_allocation("204.12.170.147", assignment_instance_id="computeinstance-1")

    assert vm_mgr._allocation_is_attached(alloc)


def test_allocation_state_uses_sdk_enum_name_instead_of_integer_value() -> None:
    from nebius.api.nebius.vpc.v1 import AllocationStatus

    allocation = observed.allocation(state=AllocationStatus.State.ALLOCATED)

    assert VMManager._allocation_state(allocation) == "ALLOCATED"


def _allocation_cloud(monkeypatch: pytest.MonkeyPatch, service: object) -> CloudServices:
    """Typed services over a fake SDK whose Allocation service is ``service``."""
    from nebius.api.nebius.vpc import v1 as vpc_api

    monkeypatch.setattr(vpc_api, "AllocationServiceClient", lambda sdk: service)
    return cloud_client()


def test_prepared_public_allocation_accepts_assigned_intended_gateway_attachment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    allocation = _public_allocation(
        "203.0.113.20",
        assignment_instance_id="compute-1",
    )
    cloud = _allocation_cloud(
        monkeypatch,
        _reader(allocation),
    )

    observed, address = vm_mgr._validate_prepared_public_allocation(
        cloud,
        allocation,
        subnet_id="subnet-1",
        desired_ip="203.0.113.20",
        expected_attachment=("compute-1", "eth0"),
    )

    assert observed == allocation
    assert address == "203.0.113.20"


@pytest.mark.parametrize(
    ("state", "assignment_instance_id"),
    (("ASSIGNED", None), ("ALLOCATED", "compute-1")),
)
def test_prepared_public_allocation_rejects_inconsistent_stable_state_and_assignment(
    state: str,
    assignment_instance_id: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    allocation = _public_allocation(
        "203.0.113.20",
        assignment_instance_id=assignment_instance_id,
        state=state,
    )
    cloud = _allocation_cloud(
        monkeypatch,
        _reader(allocation),
    )

    with pytest.raises(RuntimeError, match="not stably allocated"):
        vm_mgr._validate_prepared_public_allocation(
            cloud,
            allocation,
            subnet_id="subnet-1",
            desired_ip="203.0.113.20",
            expected_attachment=("compute-1", "eth0"),
        )


def test_sdk_client_explicit_token_overrides_conflicting_ambient_token(monkeypatch) -> None:
    monkeypatch.setenv("NEBIUS_IAM_TOKEN", "ambient-token")
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        auth_token="selected-token",
    )

    with patch("nebius_vpngw.nebius.sdk.build_operator_sdk_client") as build_client:
        client = vm_mgr._get_client()

    assert isinstance(client, NebiusClient)
    build_client.assert_called_once_with(explicit_token="selected-token")
    assert os.environ["NEBIUS_IAM_TOKEN"] == "ambient-token"


def test_sdk_client_cli_profile_uses_renewable_cli_credentials(monkeypatch) -> None:
    monkeypatch.setenv("NEBIUS_IAM_TOKEN", "ambient-token")
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")

    with patch("nebius_vpngw.nebius.sdk.build_operator_sdk_client") as build_client:
        client = vm_mgr._get_client()
        cached_client = vm_mgr._get_client()

    assert isinstance(client, NebiusClient)
    assert cached_client is client
    build_client.assert_called_once_with(explicit_token=None)
    assert os.environ["NEBIUS_IAM_TOKEN"] == "ambient-token"


def test_vm_manager_close_without_sdk_is_idempotent(capsys) -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")

    manager.close()
    manager.close()

    assert capsys.readouterr().err == ""


def test_vm_manager_context_closes_one_reused_sdk_exactly_once() -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    sdk = MagicMock()
    manager._nebius_client = cloud_client(sdk)

    with manager as entered:
        assert entered is manager
        first = manager._get_client()
        assert manager._get_client() is first

    manager.close()
    sdk.sync_close.assert_called_once_with()


def test_vm_manager_rejects_sdk_acquisition_after_close() -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    manager.close()

    with pytest.raises(RuntimeError, match="VMManager is closed"):
        manager._get_client()
    with pytest.raises(RuntimeError, match="VMManager is closed"):
        manager.__enter__()


def test_vm_manager_cleanup_failure_is_sanitized_and_non_fatal(capsys) -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    sdk = MagicMock()
    sdk.sync_close.side_effect = RuntimeError("secret SDK detail")
    manager._nebius_client = cloud_client(sdk)

    with manager:
        pass

    captured = capsys.readouterr()
    assert captured.err == "[VMManager] Warning: failed to close Nebius SDK resources.\n"
    assert "secret SDK detail" not in captured.err
    sdk.sync_close.assert_called_once_with()


def test_vm_manager_cleanup_failure_preserves_body_exception(capsys) -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    sdk = MagicMock()
    sdk.sync_close.side_effect = RuntimeError("cleanup detail")
    manager._nebius_client = cloud_client(sdk)

    with pytest.raises(ValueError, match="body failure"), manager:
        raise ValueError("body failure")

    assert capsys.readouterr().err == (
        "[VMManager] Warning: failed to close Nebius SDK resources.\n"
    )
    sdk.sync_close.assert_called_once_with()


def test_vm_manager_cleanup_failure_ignores_broken_stderr(monkeypatch) -> None:
    class BrokenStderr:
        def write(self, _value: str) -> int:
            raise OSError("stderr unavailable")

    successful = VMManager(project_id="project-1", region="eu-north1")
    successful_sdk = MagicMock()
    successful_sdk.sync_close.side_effect = RuntimeError("cleanup detail")
    successful._nebius_client = cloud_client(successful_sdk)

    failing = VMManager(project_id="project-1", region="eu-north1")
    failing_sdk = MagicMock()
    failing_sdk.sync_close.side_effect = RuntimeError("cleanup detail")
    failing._nebius_client = cloud_client(failing_sdk)

    with monkeypatch.context() as scoped:
        scoped.setattr(sys, "stderr", BrokenStderr())
        with successful:
            pass
        with pytest.raises(ValueError, match="body failure"), failing:
            raise ValueError("body failure")

    successful_sdk.sync_close.assert_called_once_with()
    failing_sdk.sync_close.assert_called_once_with()


def test_vm_ha_member_preflight_classifies_typed_unauthenticated() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    provider_error = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.UNAUTHENTICATED)
    )
    request = MagicMock()
    request.wait.side_effect = provider_error
    service = MagicMock()
    service.get_by_name.return_value = request

    with (
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(RuntimeError, match="cloud authentication failed") as raised,
    ):
        vm_mgr._get_vm_by_name_for_vm_ha_preflight(cloud_client(), "gateway-0")

    assert isinstance(raised.value.__cause__, NebiusReadUnavailable)
    assert raised.value.__cause__.__cause__ is provider_error


def test_vm_ha_member_preflight_classifies_typed_not_found_as_absent() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    provider_error = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.NOT_FOUND)
    )
    request = MagicMock()
    request.wait.side_effect = provider_error
    service = MagicMock()
    service.list.return_value.wait.return_value = SimpleNamespace(items=[], next_page_token="")
    service.get_by_name.return_value = request

    with patch(
        "nebius.api.nebius.compute.v1.InstanceServiceClient",
        return_value=service,
    ):
        result = vm_mgr._get_vm_by_name_for_vm_ha_preflight(cloud_client(), "gateway-0")

    assert result is None


def test_vm_ha_member_preflight_rejects_late_absence_before_replacement_lookup() -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    now = 0.0

    def wait() -> None:
        nonlocal now
        now = 1.1
        raise RequestError(SimpleNamespace(code=StatusCode.NOT_FOUND))  # type: ignore[arg-type]

    service = MagicMock()
    service.get_by_name.return_value.wait.side_effect = wait
    service.list.return_value.wait.return_value = SimpleNamespace(items=[], next_page_token="")
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        cloud_client() as client,
        pytest.raises(RuntimeError, match="could not be classified") as raised,
        vm_ha_observation_budget(seconds=1, clock=lambda: now),
    ):
        manager._get_vm_by_name_for_vm_ha_preflight(client, "gateway-0")

    assert isinstance(raised.value.__cause__, TimeoutError)
    service.get_by_name.assert_called_once()
    service.list.assert_not_called()


def test_vm_ha_member_preflight_rejects_untyped_not_found_text() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    provider_error = RuntimeError("NOT_FOUND from an untyped provider boundary")
    request = MagicMock()
    request.wait.side_effect = provider_error
    service = MagicMock()
    service.get_by_name.return_value = request

    with (
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(RuntimeError, match="could not be classified") as raised,
    ):
        vm_mgr._get_vm_by_name_for_vm_ha_preflight(cloud_client(), "gateway-0")

    assert isinstance(raised.value.__cause__, NebiusReadUnavailable)
    assert raised.value.__cause__.__cause__ is provider_error


@pytest.mark.parametrize(
    "provider_error",
    [
        RequestError(SimpleNamespace(code=StatusCode.PERMISSION_DENIED)),  # type: ignore[arg-type]
        RequestError(SimpleNamespace(code=StatusCode.UNAVAILABLE)),  # type: ignore[arg-type]
        RuntimeError("NOT_FOUND from an untyped provider boundary"),
    ],
)
def test_ordinary_instance_existence_fails_closed_on_unclassified_exact_read(
    provider_error: Exception,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    request = MagicMock()
    request.wait.side_effect = provider_error
    service = MagicMock()
    service.get_by_name.return_value = request

    with (
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(RuntimeError, match="could not be classified") as raised,
    ):
        vm_mgr._instance_exists(cloud_client(), "gateway-0")

    assert isinstance(raised.value.__cause__, NebiusReadUnavailable)
    assert raised.value.__cause__.__cause__ is provider_error


@pytest.mark.parametrize(
    "provider_error",
    [
        RequestError(SimpleNamespace(code=StatusCode.PERMISSION_DENIED)),  # type: ignore[arg-type]
        RequestError(SimpleNamespace(code=StatusCode.UNAVAILABLE)),  # type: ignore[arg-type]
        RuntimeError("NOT_FOUND from an untyped provider boundary"),
    ],
)
def test_ordinary_boot_disk_lookup_failure_cannot_fall_back_to_creation(
    provider_error: Exception,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    request = MagicMock()
    request.wait.side_effect = provider_error
    service = MagicMock()
    service.get_by_name.return_value = request
    provisioning = VMProvisioningConfig(
        subnet_id="subnet-1",
        num_nics=1,
        platform="cpu-d3",
        preset=None,
        boot_image="ubuntu",
        disk_gb=20,
        disk_type="NETWORK_SSD",
        disk_block_bytes=4096,
        cloud_init="#cloud-config\n",
    )

    with (
        patch(
            "nebius.api.nebius.compute.v1.DiskServiceClient",
            return_value=service,
        ),
        pytest.raises(RuntimeError, match="could not be classified") as raised,
    ):
        vm_mgr._ensure_boot_disk(
            cloud_client(),
            SimpleNamespace(vm_ha=None, vm_spec={}),
            "gateway-0",
            provisioning,
            recreate=False,
        )

    assert isinstance(raised.value.__cause__, NebiusReadUnavailable)
    assert raised.value.__cause__.__cause__ is provider_error
    service.create.assert_not_called()


def test_list_allocations_by_ip_waits_for_request_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    alloc = _public_allocation("204.12.170.147", spec_cidr_only=True)

    class FakeRequest:
        def wait(self):
            return SimpleNamespace(items=[observed.message_of(alloc)], next_page_token="")

    cloud = _allocation_cloud(
        monkeypatch, SimpleNamespace(list=lambda request, **kw: FakeRequest())
    )

    mapping = vm_mgr._list_allocations_by_ip(cloud)

    assert mapping == {"204.12.170.147": alloc}


def test_list_allocations_by_ip_reads_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    first = _public_allocation(
        "204.12.170.147",
        alloc_id="allocation-first",
        spec_cidr_only=True,
    )
    second = _public_allocation(
        "204.12.170.148",
        alloc_id="allocation-second",
        spec_cidr_only=True,
    )

    def list_page(request, **kwargs):
        if not request.page_token:
            page = SimpleNamespace(items=[observed.message_of(first)], next_page_token="next")
        else:
            page = SimpleNamespace(items=[observed.message_of(second)], next_page_token="")
        return SimpleNamespace(wait=lambda: page)

    mapping = vm_mgr._list_allocations_by_ip(
        _allocation_cloud(monkeypatch, SimpleNamespace(list=list_page)), fail_closed=True
    )

    assert mapping == {
        "204.12.170.147": first,
        "204.12.170.148": second,
    }


def test_strict_preparation_does_not_create_after_transitional_inventory_read_failure() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    transitional = _public_allocation(
        "203.0.113.10",
        alloc_id="allocation-releasing",
        name="gateway-0-eth0-ip",
        state="DELETING",
    )
    calls = 0

    def list_allocations(_request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return SimpleNamespace(
                wait=lambda: SimpleNamespace(
                    items=[observed.message_of(transitional)],
                    next_page_token="",
                )
            )
        raise OSError("inventory unavailable")

    cloud = SimpleNamespace(list=list_allocations)
    spec = GatewayGroupSpec(
        ingress_policies={i: {"peer_ips": []} for i in range(2)},
        name="gateway",
        instance_count=1,
        region="eu-north1",
        external_ips=[["203.0.113.10"]],
        vm_spec={"num_nics": 1},
    )
    create = Mock()

    with (
        patch(
            "nebius.api.nebius.vpc.v1.AllocationServiceClient",
            return_value=cloud,
        ),
        patch.object(vm_mgr, "_preparation_instance_ids", return_value={0: None}),
        patch.object(vm_mgr, "_hydrate_allocation", side_effect=lambda _client, item: item),
        patch.object(vm_mgr, "_create_prepared_public_allocation", create),
        patch("nebius_vpngw.deploy.vm_manager.time.sleep") as sleep,
        pytest.raises(RuntimeError, match="could not be listed"),
    ):
        vm_mgr._prepare_public_allocations_for_subnet(
            cloud_client(),
            spec,
            "subnet-1",
            instance_indices={0},
            desired_external_ips=[["203.0.113.10"]],
            require_unattached=False,
            strict=True,
        )

    create.assert_not_called()
    sleep.assert_called_once_with(2)
    assert calls == 2


def test_interactive_allocation_inventory_filters_and_binds_exact_gateway_attachments() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    vm_mgr._nebius_client = cloud_client(MagicMock())
    spec = GatewayGroupSpec(
        ingress_policies={i: {"peer_ips": []} for i in range(2)},
        name="gateway",
        instance_count=2,
        region="eu-north1",
        external_ips=[],
        vm_spec={"num_nics": 1},
    )
    unattached = _public_allocation(
        "203.0.113.10",
        alloc_id="allocation-unattached",
        name="reserved-a",
    )
    assigned = _public_allocation(
        "203.0.113.20",
        alloc_id="allocation-assigned",
        name="reserved-b",
        assignment_instance_id="compute-1",
    )
    foreign_subnet = _public_allocation(
        "203.0.113.30",
        alloc_id="allocation-foreign-subnet",
        subnet_id="subnet-2",
    )
    foreign_owner = _public_allocation(
        "203.0.113.40",
        alloc_id="allocation-foreign-owner",
        assignment_instance_id="compute-other",
    )
    allocations = {item.id: item for item in (unattached, assigned, foreign_subnet, foreign_owner)}
    cloud = SimpleNamespace(
        list=Mock(
            return_value=SimpleNamespace(
                wait=lambda: SimpleNamespace(
                    items=[observed.message_of(item) for item in allocations.values()],
                    next_page_token="",
                )
            )
        ),
        get=Mock(
            side_effect=lambda request: SimpleNamespace(
                wait=lambda: observed.message_of(allocations[request.id])
            )
        ),
    )
    instances = {
        name: observed.instance_message(id=f"compute-{index}", name=name)
        for index, name in enumerate(("gateway-0", "gateway-1"))
    }
    instance_client = SimpleNamespace(
        get_by_name=Mock(
            side_effect=lambda request: SimpleNamespace(wait=lambda: instances[request.name])
        )
    )

    with (
        patch(
            "nebius.api.nebius.vpc.v1.AllocationServiceClient",
            return_value=cloud,
        ),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=instance_client,
        ),
    ):
        candidates = vm_mgr.list_eligible_public_allocations(
            spec,
            subnet_id="subnet-1",
        )

    assert [candidate.address for candidate in candidates] == [
        "203.0.113.10",
        "203.0.113.20",
    ]
    assert candidates[0].assigned_instance_index is None
    assert candidates[1].assigned_instance_index == 1
    assert candidates[1].assigned_nic_index == 0


def test_interactive_allocation_inventory_fails_closed_on_list_error() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    vm_mgr._nebius_client = cloud_client(MagicMock())
    spec = GatewayGroupSpec(
        ingress_policies={i: {"peer_ips": []} for i in range(2)},
        name="gateway",
        instance_count=1,
        region="eu-north1",
        external_ips=[],
        vm_spec={"num_nics": 1},
    )
    cloud = SimpleNamespace(
        list=Mock(side_effect=OSError("inventory unavailable")),
    )
    instance_client = SimpleNamespace(
        get_by_name=Mock(
            return_value=SimpleNamespace(
                wait=lambda: observed.instance_message(id="compute-0", name="gateway-0")
            )
        )
    )

    with (
        patch(
            "nebius.api.nebius.vpc.v1.AllocationServiceClient",
            return_value=cloud,
        ),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=instance_client,
        ),
        pytest.raises(RuntimeError, match="inventory is unavailable"),
    ):
        vm_mgr.list_eligible_public_allocations(spec, subnet_id="subnet-1")


@pytest.mark.parametrize("failure_phase", ("client-construction", "create-submission"))
def test_ordinary_provisioning_allocation_failure_does_not_use_an_alternate_client(failure_phase):
    manager = VMManager(project_id="project-1", region="eu-north1")
    desired_ip = "203.0.113.17"
    legacy = Mock()
    legacy.get_by_address.return_value = _public_allocation(desired_ip)
    sdk = SimpleNamespace(vpc=SimpleNamespace(allocation=legacy), sync_close=lambda: None)
    typed = Mock()
    typed.list.return_value = SimpleNamespace(items=[], next_page_token="")
    typed.get_by_name.side_effect = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.NOT_FOUND)
    )
    typed.create.side_effect = TypeError("typed allocation submission failed")
    spec = GatewayGroupSpec(
        name="gateway",
        instance_count=1,
        region="eu-north1",
        external_ips=[[desired_ip]],
        vm_spec={"num_nics": 1},
    )
    provisioning = VMProvisioningConfig(
        subnet_id="subnet-1",
        num_nics=1,
        platform="cpu-d3",
        preset=None,
        boot_image="ubuntu",
        disk_gb=20,
        disk_type="NETWORK_SSD",
        disk_block_bytes=4096,
        cloud_init="#cloud-config\n",
    )

    with (
        patch(
            "nebius.api.nebius.vpc.v1.AllocationServiceClient",
            return_value=typed,
            side_effect=TypeError("typed Allocation service is unavailable")
            if failure_phase == "client-construction"
            else None,
        ) as factory,
        patch.object(manager, "_get_client", return_value=cloud_client(sdk)),
        patch.object(manager, "_discover_existing_instances", return_value=[]),
        patch.object(manager, "_instance_exists", return_value=False),
        patch.object(manager, "_build_vm_provisioning_config", return_value=provisioning),
        patch.object(manager, "_ensure_boot_disk", return_value="disk-1"),
        patch.object(manager, "_ensure_private_allocation", return_value=("private", None)),
        patch.object(manager, "_create_instance_with_fallback", return_value=True) as create_vm,
        patch.object(manager, "_get_vm_by_name", return_value=object()),
        patch(
            "nebius_vpngw.deploy.security_groups.capture",
            return_value=(SimpleNamespace(subnet_id="subnet-1", explicit_ids=()),),
        ),
    ):
        assert manager.ensure_group(spec) == {}

    assert legacy.mock_calls == []
    # Each typed call resolves its service from the one SDK; none uses another.
    assert factory.call_args_list
    assert all(item == call(sdk) for item in factory.call_args_list)
    create_vm.assert_called_once()
    assert create_vm.call_args.args[-2] == []
    if failure_phase == "client-construction":
        assert typed.mock_calls == []
    else:
        typed.create.assert_called_once()
        assert typed.create.call_args.args[0].spec.ipv4_public.cidr == desired_ip
        assert typed.mock_calls[-1][0] == "get_by_name"


def test_ensure_public_allocation_reuses_existing_requested_ip_from_project_lookup() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    desired_ip = "89.169.123.157"
    existing_alloc = _public_allocation(desired_ip, name="vpngw-public-ip")

    with (
        patch.object(vm_mgr, "_list_allocations_by_ip", return_value={desired_ip: existing_alloc}),
        patch.object(vm_mgr, "_get_allocation_by_id", return_value=existing_alloc),
    ):
        alloc_name, alloc_obj = vm_mgr._ensure_public_allocation(
            cloud=object(),
            inst_name="nebius-vpn-gw-0",
            nic_name="eth0",
            subnet_id="subnet-1",
            desired_ip=desired_ip,
            preserved_alloc_id=None,
        )

    assert alloc_name == "nebius-vpn-gw-0-eth0-ip"
    assert alloc_obj is existing_alloc


def test_ensure_public_allocation_rejects_requested_ip_when_allocation_is_attached() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    desired_ip = "89.169.123.157"
    attached_alloc = _public_allocation(desired_ip, attached=True)

    with (
        patch.object(vm_mgr, "_list_allocations_by_ip", return_value={desired_ip: attached_alloc}),
        patch.object(vm_mgr, "_get_allocation_by_id", return_value=attached_alloc),
        pytest.raises(RuntimeError, match="already attached"),
    ):
        vm_mgr._ensure_public_allocation(
            cloud=object(),
            inst_name="nebius-vpn-gw-0",
            nic_name="eth0",
            subnet_id="subnet-1",
            desired_ip=desired_ip,
            preserved_alloc_id=None,
        )


@pytest.mark.parametrize("bound", (False, True))
def test_vm_ha_reuses_explicit_preallocated_public_address(tmp_path, bound):
    manager = VMManager(project_id="project-1", region="eu-north1")
    existing = _public_allocation("203.0.113.7", name="operator-reserved-address")
    _install_vm_ha_journal(manager, tmp_path)
    with (
        patch.object(manager, "_list_allocations_by_ip", return_value={"203.0.113.7": existing}),
        patch.object(manager, "_get_allocation_by_id", return_value=existing),
        patch.object(
            manager,
            "_create_public_allocation_via_client",
            side_effect=AssertionError("selected allocation must be reused"),
        ),
    ):
        _, allocation = manager._ensure_public_allocation(
            cloud=object(),
            inst_name="gateway-1",
            nic_name="eth0",
            subnet_id="subnet-1",
            desired_ip="203.0.113.7",
            preserved_alloc_id=None,
            approved_allocation_id="alloc-1" if bound else None,
            operation_id="operation-1",
        )
    assert allocation is existing


@pytest.mark.parametrize(
    "defect", ("project", "subnet", "private", "address", "attached", "state", "lookup")
)
def test_vm_ha_selected_public_allocation_fails_closed(tmp_path, defect):
    manager = VMManager(project_id="project-1", region="eu-north1")
    defects = {
        "project": {"parent_id": "foreign-project"},
        "subnet": {"subnet_id": "foreign-subnet"},
        "private": {"family": "ipv4_private"},
        "address": {"allocated_ip": "203.0.113.8"},
        "attached": {"attached": True},
        "state": {"state": "DELETING"},
    }
    existing = _public_allocation(
        "203.0.113.7", name="operator-reserved-address", **defects.get(defect, {})
    )
    _install_vm_ha_journal(manager, tmp_path)
    with (
        patch.object(
            manager,
            "_list_allocations_by_ip",
            return_value={"203.0.113.7": existing},
            side_effect=RuntimeError("inventory unavailable") if defect == "lookup" else None,
        ) as lookup,
        patch.object(manager, "_get_allocation_by_id", return_value=existing),
        patch.object(
            manager,
            "_create_public_allocation_via_client",
            side_effect=AssertionError("unsafe allocation must not create"),
        ),
        pytest.raises(RuntimeError),
    ):
        manager._ensure_public_allocation(
            cloud=object(),
            inst_name="gateway-1",
            nic_name="eth0",
            subnet_id="subnet-1",
            desired_ip="203.0.113.7",
            preserved_alloc_id=None,
            operation_id="operation-1",
        )
    assert lookup.call_args.kwargs == {"fail_closed": True}


def test_vm_ha_public_allocation_resolves_typed_already_exists_by_exact_shape(
    tmp_path, monkeypatch
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)
    desired_ip = "89.169.123.157"
    existing = _public_allocation(
        desired_ip,
        alloc_id="public-1",
        name="nebius-vpn-gw-1-eth0-ip",
    )
    error = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.ALREADY_EXISTS)
    )
    client = _allocation_cloud(
        monkeypatch,
        SimpleNamespace(
            create=lambda *_args, **_kwargs: SimpleNamespace(
                wait=lambda: (_ for _ in ()).throw(error)
            )
        ),
    )

    with (
        patch.object(vm_mgr, "_list_allocations_by_ip", return_value={}),
        patch.object(
            vm_mgr,
            "_find_ha_allocation_by_name",
            return_value=existing,
        ),
        patch.object(vm_mgr, "_get_allocation_by_id", return_value=existing),
    ):
        alloc_name, alloc_obj = vm_mgr._ensure_public_allocation(
            cloud=client,
            inst_name="nebius-vpn-gw-1",
            nic_name="eth0",
            subnet_id="subnet-1",
            desired_ip=desired_ip,
            preserved_alloc_id=None,
            operation_id="operation-1",
        )

    assert alloc_name == "nebius-vpn-gw-1-eth0-ip"
    assert alloc_obj is existing


def test_vm_ha_public_allocation_reuses_approved_id_without_configured_ip(
    tmp_path,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(
        vm_mgr,
        tmp_path,
        bindings={"public-allocation:gateway-0:eth0": "public-0"},
    )
    existing = _public_allocation(
        "89.169.123.157",
        alloc_id="public-0",
        name="gateway-0-eth0-ip",
    )

    with (
        patch.object(vm_mgr, "_get_allocation_by_id", return_value=existing),
        patch.object(
            vm_mgr,
            "_create_public_allocation_via_client",
            side_effect=AssertionError("approved retained allocation must not be recreated"),
        ),
    ):
        alloc_name, alloc_obj = vm_mgr._ensure_public_allocation(
            cloud=object(),
            inst_name="gateway-0",
            nic_name="eth0",
            subnet_id="subnet-1",
            desired_ip=None,
            preserved_alloc_id=None,
            approved_allocation_id="public-0",
            operation_id="operation-1",
        )

    assert alloc_name == "gateway-0-eth0-ip"
    assert alloc_obj is existing


def test_vm_ha_public_allocation_rejects_foreign_shape_after_already_exists(
    tmp_path, monkeypatch
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)
    desired_ip = "89.169.123.157"
    foreign = _public_allocation(
        desired_ip,
        name="nebius-vpn-gw-1-eth0-ip",
        subnet_id="foreign-subnet",
    )
    error = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.ALREADY_EXISTS)
    )
    client = _allocation_cloud(
        monkeypatch,
        SimpleNamespace(
            create=lambda *_args, **_kwargs: SimpleNamespace(
                wait=lambda: (_ for _ in ()).throw(error)
            )
        ),
    )

    with (
        patch.object(vm_mgr, "_list_allocations_by_ip", return_value={}),
        patch.object(
            vm_mgr,
            "_find_ha_allocation_by_name",
            return_value=foreign,
        ),
        patch.object(vm_mgr, "_get_allocation_by_id", return_value=foreign),
        pytest.raises(RuntimeError, match="foreign resource shape"),
    ):
        vm_mgr._ensure_public_allocation(
            cloud=client,
            inst_name="nebius-vpn-gw-1",
            nic_name="eth0",
            subnet_id="subnet-1",
            desired_ip=desired_ip,
            preserved_alloc_id=None,
            operation_id="operation-1",
        )


def test_resolve_prepared_public_allocation_prefers_requested_ip_over_stale_name() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    desired_ip = "89.169.123.157"
    desired_alloc = _public_allocation(desired_ip, name="vpngw-public-ip")
    stale_named_alloc = _public_allocation(
        "89.169.123.158",
        alloc_id="alloc-2",
        name="nebius-vpn-gw-0-eth0-ip",
    )

    with (
        patch.object(vm_mgr, "_get_allocation_by_id", return_value=desired_alloc),
        patch.object(
            vm_mgr, "_get_allocation_by_name", return_value=stale_named_alloc
        ) as by_name_mock,
    ):
        alloc_obj, _ = vm_mgr._resolve_prepared_public_allocation(
            cloud=object(),
            subnet_id="subnet-1",
            alloc_name="nebius-vpn-gw-0-eth0-ip",
            desired_ip=desired_ip,
            allocations_by_ip={desired_ip: desired_alloc},
        )

    assert alloc_obj is desired_alloc
    by_name_mock.assert_not_called()


def test_resolve_prepared_public_allocation_rejects_named_allocation_with_different_ip() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    desired_ip = "89.169.123.157"
    stale_named_alloc = _public_allocation(
        "89.169.123.158",
        name="nebius-vpn-gw-0-eth0-ip",
    )

    with (
        patch.object(vm_mgr, "_list_allocations_by_ip", return_value={}),
        patch.object(vm_mgr, "_get_allocation_by_id", return_value=stale_named_alloc),
        patch.object(vm_mgr, "_get_allocation_by_name", return_value=stale_named_alloc),
        pytest.raises(RuntimeError, match="has IP 89.169.123.158"),
    ):
        vm_mgr._resolve_prepared_public_allocation(
            cloud=object(),
            subnet_id="subnet-1",
            alloc_name="nebius-vpn-gw-0-eth0-ip",
            desired_ip=desired_ip,
            allocations_by_ip={},
        )


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("case", ["exact", "subnet", "private", "address", "untyped", "denied"])
def test_public_preparation_reconciles_delayed_allocation_on_typed_conflict(strict, case):
    from tests.unit.test_vm_ha_cloud import _request_error

    manager = VMManager(project_id="project-1", region="eu-north1")
    name = "gateway-0-eth0-ip"
    address = "203.0.113.20"
    cloud = cloud_client()
    service = Mock()
    failure = (
        RuntimeError("already exists: duplicate allocation in immutable subnet")
        if case == "untyped"
        else _request_error(
            StatusCode.PERMISSION_DENIED if case == "denied" else StatusCode.ALREADY_EXISTS,
        )
    )
    service.create.return_value.wait.side_effect = failure
    visible = observed.allocation_message(
        id="allocation-1",
        name=name,
        family="ipv4_private" if case == "private" else "ipv4_public",
        subnet_id="subnet-foreign" if case == "subnet" else "subnet-1",
        cidr=f"{'203.0.113.21' if case == 'address' else address}/32",
        state="ALLOCATED",
    )
    service.get_by_name.side_effect = [
        _request_error(StatusCode.NOT_FOUND),
        Mock(wait=Mock(return_value=visible)),
    ]
    service.get.return_value.wait.return_value = visible
    expected_error = {
        "address": "has IP 203.0.113.21",
        "subnet": "cannot be moved",
        "private": "foreign resource shape",
        "untyped": "Failed to create public IP allocation",
        "denied": "Failed to create public IP allocation",
    }.get(case)

    with patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service):
        args = (cloud, "subnet-1", name, address, {})
        if expected_error:
            with pytest.raises(RuntimeError, match=expected_error):
                manager._create_prepared_public_allocation(*args, strict=strict)
        else:
            resolved = manager._create_prepared_public_allocation(*args, strict=strict)
            assert resolved.id == "allocation-1"
            assert manager._allocation_ip_from_obj(resolved) == address

    service.create.assert_called_once()
    assert service.get_by_name.call_count == (1 if case in {"untyped", "denied"} else 2)


def test_strict_pool_extension_reuses_cidr_visible_on_exact_read():
    manager = VMManager(project_id="project-1", region="eu-north1")
    cloud = Mock()
    cloud.vpc.get_pool.side_effect = [
        observed.pool(cidrs=("10.0.0.0/8",)),
        observed.pool(cidrs=("10.0.0.0/8", "192.168.1.0/24")),
    ]
    manager._ensure_network_pool_contains_cidr(
        cloud,
        observed.network(id="network-1", parent_id="project-1", pool_ids=("pool-1",)),
        ipaddress.IPv4Network("192.168.1.0/24"),
        strict=True,
    )
    assert cloud.vpc.get_pool.call_count == 2
    cloud.operations.submit.assert_not_called()


def test_gateway_route_table_attachment_retry_does_not_submit_again():
    manager = VMManager(project_id="project-1", region="eu-north1")
    cloud = Mock()
    cloud.vpc.get_subnet.side_effect = [
        observed.subnet(id="subnet-1", network_id="network-1"),
        RuntimeError("updated subnet is temporarily unavailable"),
        observed.subnet(id="subnet-1", network_id="network-1", route_table_id="route-table-1"),
    ]
    route_table = Mock()
    cloud.operations.submit.return_value = issued(
        SimpleNamespace(
            id="attach-op", sync_wait=Mock(), done=lambda: True, successful=lambda: True
        ),
        "UpdateSubnetRequest",
    )
    with (
        patch.object(manager, "_strict_route_table_by_name", return_value=route_table),
        patch.object(manager, "_strict_route_table_by_id", return_value=route_table),
        patch.object(manager, "_validate_preparation_route_table", return_value="route-table-1"),
        patch.object(manager, "_route_table_attached_subnets", return_value=set()),
        patch.object(manager, "_ensure_default_egress_route") as ensure_default,
    ):
        with pytest.raises(RuntimeError, match="attachment could not be reread"):
            manager._reconcile_vpngw_route_table(cloud, "subnet-1")
        manager._reconcile_vpngw_route_table(cloud, "subnet-1")
    cloud.operations.submit.assert_called_once()
    assert ensure_default.call_args.kwargs["require_exclusive_before_create"]


@pytest.mark.parametrize("path", ["prepare", "strict", "public", "private"])
def test_allocation_wait_identity_change_cannot_reconcile_by_name(path) -> None:
    manager = VMManager(project_id="project-1", region="eu-north1")
    operation = SimpleNamespace(id="op-original")
    operation.sync_wait = lambda: setattr(operation, "id", "op-foreign")
    cloud = Mock()
    cloud.operations.submit.return_value = issued(operation, "CreateAllocationRequest")
    existing = _public_allocation("203.0.113.20")
    with patch.object(manager, "_get_allocation_by_name") as lookup:
        lookup.side_effect = [existing] if path in {"prepare", "strict"} else [None, existing]
        with pytest.raises(OperationIdentityError, match="identity changed"):
            if path in {"prepare", "strict"}:
                manager._create_prepared_public_allocation(
                    cloud, "subnet-1", "gateway-ip", None, {}, strict=path == "strict"
                )
            elif path == "public":
                manager._ensure_public_allocation(cloud, "gw", "eth0", "subnet-1", None, None)
            else:
                manager._ensure_private_allocation(cloud, "gw", "eth0", "subnet-1")
        assert lookup.call_count == (0 if path in {"prepare", "strict"} else 1)
        cloud.operations.submit.assert_called_once()


def test_prepare_public_allocations_selects_only_passive_and_reuses_on_retry() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = GatewayGroupSpec(
        ingress_policies={i: {"peer_ips": []} for i in range(2)},
        name="nebius-vpn-gw",
        instance_count=2,
        region="eu-north1",
        external_ips=[],
        vm_spec={"num_nics": 1},
    )
    allocation = _public_allocation(
        "203.0.113.20",
        name="nebius-vpn-gw-1-eth0-ip",
        subnet_id="subnet-1",
    )
    resolved_names: list[str] = []

    def resolve(_client, _subnet_id, alloc_name, _desired_ip, allocations_by_ip):
        resolved_names.append(alloc_name)
        if "-0-" in alloc_name:
            raise AssertionError("the active allocation must not be looked up")
        return allocation, allocations_by_ip

    with (
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=object()),
        patch.object(
            vm_mgr,
            "_resolve_prepared_public_allocation",
            side_effect=resolve,
        ),
        patch.object(
            vm_mgr,
            "_create_prepared_public_allocation",
            side_effect=AssertionError("retry must reuse the canonical passive allocation"),
        ),
        patch.object(vm_mgr, "_resolve_prepared_public_ip", return_value="203.0.113.20"),
        patch.object(vm_mgr, "_hydrate_allocation", return_value=allocation),
        patch.object(vm_mgr, "_validate_requested_public_allocation", return_value=allocation),
    ):
        first = vm_mgr._prepare_public_allocations_for_subnet(
            cloud_client(),
            spec,
            "subnet-1",
            instance_indices={1},
            desired_external_ips=[],
            require_unattached=True,
        )
        second = vm_mgr._prepare_public_allocations_for_subnet(
            cloud_client(),
            spec,
            "subnet-1",
            instance_indices={1},
            desired_external_ips=[],
            require_unattached=True,
        )

    assert first == second == {1: ["203.0.113.20"]}
    assert resolved_names == [
        "nebius-vpn-gw-1-eth0-ip",
        "nebius-vpn-gw-1-eth0-ip",
    ]


def test_passive_allocation_retry_reuses_create_accepted_before_resolution_failure() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = GatewayGroupSpec(
        ingress_policies={i: {"peer_ips": []} for i in range(2)},
        name="nebius-vpn-gw",
        instance_count=2,
        region="eu-north1",
        external_ips=[],
        vm_spec={"num_nics": 1},
    )
    allocation = _public_allocation(
        "203.0.113.20",
        name="nebius-vpn-gw-1-eth0-ip",
        subnet_id="subnet-1",
    )
    resolve_calls = 0

    def resolve(_client, _subnet_id, alloc_name, _desired_ip, allocations_by_ip):
        nonlocal resolve_calls
        resolve_calls += 1
        assert alloc_name == "nebius-vpn-gw-1-eth0-ip"
        return (None if resolve_calls == 1 else allocation), allocations_by_ip

    with (
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=object()),
        patch.object(vm_mgr, "_resolve_prepared_public_allocation", side_effect=resolve),
        patch.object(
            vm_mgr,
            "_create_prepared_public_allocation",
            return_value=allocation,
        ) as create,
        patch.object(
            vm_mgr,
            "_resolve_prepared_public_ip",
            side_effect=[RuntimeError("operation status unavailable"), "203.0.113.20"],
        ),
        patch.object(vm_mgr, "_hydrate_allocation", return_value=allocation),
        patch.object(vm_mgr, "_validate_requested_public_allocation", return_value=allocation),
    ):
        with pytest.raises(RuntimeError, match="operation status unavailable"):
            vm_mgr._prepare_public_allocations_for_subnet(
                cloud_client(),
                spec,
                "subnet-1",
                instance_indices={1},
                desired_external_ips=[],
                require_unattached=True,
            )
        retry = vm_mgr._prepare_public_allocations_for_subnet(
            cloud_client(),
            spec,
            "subnet-1",
            instance_indices={1},
            desired_external_ips=[],
            require_unattached=True,
        )

    assert retry == {1: ["203.0.113.20"]}
    create.assert_called_once()


def test_require_public_allocation_in_gateway_subnet_rejects_different_subnet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    alloc = _public_allocation(
        "204.12.163.64",
        name="manual-migrate-ip",
        subnet_id="subnet-old",
    )

    with pytest.raises(RuntimeError, match="cannot be moved to gateway subnet subnet-new"):
        vm_mgr._require_public_allocation_in_gateway_subnet(
            _allocation_cloud(
                monkeypatch,
                _reader(alloc),
            ),
            alloc,
            "subnet-new",
            "204.12.163.64",
        )


def test_set_ha_private_alias_updates_only_exact_nic_and_preserves_primary() -> None:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import (
        Instance,
        InstanceSpec,
        IPAddress,
        IPAlias,
        NetworkInterfaceSpec,
    )

    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    instance = Instance(
        metadata=ResourceMetadata(
            id="instance-new", parent_id="project-1", name="new", resource_version=7
        ),
        spec=InstanceSpec(
            network_interfaces=[
                NetworkInterfaceSpec(
                    subnet_id="subnet-1",
                    name="eth0",
                    ip_address=IPAddress(allocation_id="old-private"),
                    aliases=[IPAlias(allocation_id="existing-alias")],
                ),
                NetworkInterfaceSpec(
                    subnet_id="subnet-2",
                    name="eth1",
                    ip_address=IPAddress(allocation_id="other-private"),
                ),
            ]
        ),
    )
    operation = MagicMock(id="operation-update-alias")
    service = MagicMock()
    service.update.return_value.wait.return_value = operation

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "get_ha_instance",
            return_value=observations.instance(instance, retain_source=True),
        ),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
    ):
        vm_mgr.set_ha_private_alias("instance-new", "eth0", "shared-private", True)

    request = service.update.call_args.args[0]
    assert request.metadata.id == "instance-new"
    assert request.spec.network_interfaces[0].ip_address.allocation_id == "old-private"
    assert [alias.allocation_id for alias in request.spec.network_interfaces[0].aliases] == [
        "existing-alias",
        "shared-private",
    ]
    assert request.spec.network_interfaces[1].ip_address.allocation_id == "other-private"
    assert [alias.allocation_id for alias in instance.spec.network_interfaces[0].aliases] == [
        "existing-alias"
    ]


def test_set_ha_private_alias_replay_skips_update() -> None:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import (
        Instance,
        InstanceSpec,
        IPAddress,
        IPAlias,
        NetworkInterfaceSpec,
    )

    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    instance = Instance(
        metadata=ResourceMetadata(
            id="instance-new", parent_id="project-1", name="new", resource_version=7
        ),
        spec=InstanceSpec(
            network_interfaces=[
                NetworkInterfaceSpec(
                    subnet_id="subnet-1",
                    name="eth0",
                    ip_address=IPAddress(allocation_id="member-primary"),
                    aliases=[IPAlias(allocation_id="shared-private")],
                )
            ]
        ),
    )
    service = MagicMock()

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "get_ha_instance",
            return_value=observations.instance(instance, retain_source=True),
        ),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
    ):
        vm_mgr.set_ha_private_alias("instance-new", "eth0", "shared-private", True)

    service.update.assert_not_called()


def test_set_ha_private_alias_requires_exact_nic() -> None:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.compute.v1 import Instance, InstanceSpec, NetworkInterfaceSpec

    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    instance = Instance(
        metadata=ResourceMetadata(
            id="instance-new", parent_id="project-1", name="new", resource_version=7
        ),
        spec=InstanceSpec(
            network_interfaces=[NetworkInterfaceSpec(subnet_id="subnet-1", name="eth1")]
        ),
    )

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "get_ha_instance",
            return_value=observations.instance(instance, retain_source=True),
        ),
        pytest.raises(RuntimeError, match="exactly one NIC named eth0"),
    ):
        vm_mgr.set_ha_private_alias("instance-new", "eth0", "shared-private", True)


def test_set_ha_private_alias_keeps_its_positive_revision_precondition() -> None:
    """This owner refused revision 0 before the boundary moved; it still does."""
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    service = MagicMock()

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "get_ha_instance",
            return_value=observed.instance(id="instance-new", resource_version=0),
        ),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        pytest.raises(RuntimeError, match="no positive resource-version precondition"),
    ):
        vm_mgr.set_ha_private_alias("instance-new", "eth0", "shared-private", True)

    service.update.assert_not_called()


def _ha_spec() -> GatewayGroupSpec:
    generation = SimpleNamespace(
        generation_id="a" * 64,
        logical_manifests=SimpleNamespace(static_routes_json="[]", bgp_policy_json="[]"),
        digests=SimpleNamespace(
            configuration="a" * 64,
            static_routes="b" * 64,
            bgp_policy="c" * 64,
        ),
    )
    return GatewayGroupSpec(
        ingress_policies={i: {"peer_ips": []} for i in range(2)},
        name="gateway",
        instance_count=2,
        region="eu-north1",
        external_ips=[[], []],
        vm_spec={},
        vm_ha=SimpleNamespace(
            cluster_id="cluster",
            active_instance_index=0,
            generation=generation,
            members=(
                SimpleNamespace(node_id="node-a", instance_index=0, role=VMHARole.ACTIVE),
                SimpleNamespace(node_id="node-b", instance_index=1, role=VMHARole.PASSIVE),
            ),
        ),
    )


def _install_vm_ha_journal(
    vm_mgr: VMManager,
    tmp_path,
    *,
    bindings: dict[str, str] | None = None,
) -> VMHALifecycleJournal:
    config_path = tmp_path / "gateway.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    state = VMHALifecycleState.start_provisioning(
        project_id="project-1",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_name="gateway-cluster-shared-private-ip",
        members=(
            VMHALifecycleMember(0, "gateway-0", "node-a", "active", "", "", ""),
            VMHALifecycleMember(1, "gateway-1", "node-b", "passive", "", "", ""),
        ),
        operation_id="fixture-operation",
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest="b" * 64,
        current_state_digest="c" * 64,
        initial_resource_bindings=bindings,
    )
    store = VMHALifecycleStore(config_path)
    store.write_verified(state)
    journal = VMHALifecycleJournal(store, state)
    vm_mgr.set_vm_ha_lifecycle_journal(journal)
    return journal


def _install_vm_ha_activating_journal(
    vm_mgr: VMManager,
    tmp_path,
    *,
    credential_bindings: dict[str, str] | None = None,
    pending_effect: str | None = None,
    route_effect_completed: bool = False,
) -> tuple[VMHALifecycleJournal, dict[str, object], SimpleNamespace]:
    journal = _install_vm_ha_journal(vm_mgr, tmp_path)
    target = _route_targets()[0]
    members = (
        VMHALifecycleMember(
            0,
            "gateway-0",
            "node-a",
            "active",
            "compute-0",
            "eth0",
            "203.0.113.10",
            "11",
            "disk-0",
            "subnet-1",
            "primary-0",
            "public-0",
            ("shared-private",),
        ),
        VMHALifecycleMember(
            1,
            "gateway-1",
            "node-b",
            "passive",
            "compute-1",
            "eth0",
            "203.0.113.11",
            "12",
            "disk-1",
            "subnet-1",
            "primary-1",
            "public-1",
        ),
    )
    observation: dict[str, object] = {
        "members": [
            {
                "aliases": ["shared-private"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "11",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "parent_id": "project-1",
                "present": True,
                "primary_allocation_id": "primary-0",
                "public_allocation_id": "public-0",
                "public_ip": "203.0.113.10",
                "subnet_id": "subnet-1",
            },
            {
                "aliases": [],
                "boot_disk_id": "disk-1",
                "compute_id": "compute-1",
                "compute_revision": "12",
                "instance_name": "gateway-1",
                "network_interface_name": "eth0",
                "parent_id": "project-1",
                "present": True,
                "primary_allocation_id": "primary-1",
                "public_allocation_id": "public-1",
                "public_ip": "203.0.113.11",
                "subnet_id": "subnet-1",
            },
        ],
        "project_id": "project-1",
        "route_targets": [target.model_dump(mode="json")],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "allocation_name": "gateway-cluster-shared-private-ip",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "parent_id": "project-1",
            "present": True,
            "private_subnet_id": "subnet-1",
            "public_shape_present": False,
            "resource_revision": "7",
        },
    }
    route_runtime_id = "route-runtime-a"
    bindings = vm_mgr._observation_resource_bindings(observation)
    bindings.update(credential_bindings or {})
    bindings["route-runtime-id"] = route_runtime_id
    assert journal.state.transaction is not None
    completed_effects = ("verify-active-forwarding-and-routes",) if route_effect_completed else ()
    transaction = replace(
        journal.state.transaction,
        pending_effect=pending_effect,
        completed_effects=completed_effects,
        resource_bindings=tuple(sorted(bindings.items())),
        observation=normalize_vm_ha_observation(observation),
        observation_guard=None,
    )
    state = replace(
        journal.state,
        status=VMHALifecycleStatus.ACTIVATING,
        allocation_id="shared-private",
        members=members,
        route_runtime_id=route_runtime_id,
        route_targets=vm_mgr._serialized_route_targets((target,)),
        transaction=transaction,
    )
    journal.state = state
    binding = SimpleNamespace(
        cluster_id="cluster",
        shared_allocation_id="shared-private",
        route_runtime_id=route_runtime_id,
        route_targets=(target,),
        nodes=(
            SimpleNamespace(
                node_id="node-a",
                compute_id="compute-0",
                network_interface_name="eth0",
                role=SimpleNamespace(value="active"),
            ),
            SimpleNamespace(
                node_id="node-b",
                compute_id="compute-1",
                network_interface_name="eth0",
                role=SimpleNamespace(value="passive"),
            ),
        ),
    )
    return journal, observation, binding


def test_runtime_binding_selects_exact_approved_primary_and_shared_routes(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal, observation, _binding = _install_vm_ha_activating_journal(vm_mgr, tmp_path)
    shared_route_name = next(
        iter(
            vm_mgr._vm_ha_managed_route_names(
                cluster_id="cluster",
                route_target=_route_targets()[0],
                prefix="10.35.0.0/16",
                allocation_id="shared-private",
            )
        )
    )
    observation["routes"] = [
        {
            "allocation_id": "primary-0",
            "name": "vpngw-10.20.0.0-16",
            "prefix": "10.20.0.0/16",
            "route_id": "route-approved",
            "route_table_id": "route-table-1",
            "revision": "7",
        },
        {
            "allocation_id": "primary-1",
            "name": "vpngw-10.30.0.0-16",
            "prefix": "10.30.0.0/16",
            "route_id": "route-passive-primary",
            "route_table_id": "route-table-1",
            "revision": "8",
        },
        {
            "allocation_id": "shared-private",
            "name": shared_route_name,
            "prefix": "10.35.0.0/16",
            "route_id": "route-shared",
            "route_table_id": "route-table-1",
            "revision": "10",
        },
        {
            "allocation_id": "primary-0",
            "name": "customer-route",
            "prefix": "10.40.0.0/16",
            "route_id": "route-foreign",
            "route_table_id": "route-table-1",
            "revision": "9",
        },
    ]
    assert journal.state.transaction is not None
    journal.state = replace(
        journal.state,
        transaction=replace(
            journal.state.transaction,
            observation=normalize_vm_ha_observation(observation),
        ),
    )

    result = vm_mgr._vm_ha_migration_route_bindings(_ha_spec(), _route_targets(), "shared-private")

    assert [(route.route_id, route.allocation_id, route.resource_revision) for route in result] == [
        ("route-approved", "primary-0", "7"),
        ("route-shared", "shared-private", "10"),
    ]


@pytest.mark.parametrize("route_source", [False, True])
def test_vm_ha_activation_resume_rebuilds_binding_without_provisioning(
    tmp_path, route_source
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _journal, observation, binding = _install_vm_ha_activating_journal(
        vm_mgr,
        tmp_path,
        pending_effect="activate-node-b",
    )
    if route_source:
        transaction = _journal.state.transaction
        assert transaction is not None
        _journal.state = replace(
            _journal.state,
            transaction=replace(
                transaction,
                resource_bindings=tuple(
                    sorted(
                        {
                            **dict(transaction.resource_bindings),
                            "ordinary-route-source": json.dumps(
                                {
                                    "schema": "nebius-vpngw.ordinary-route-migration.v1",
                                    "sources": {"gateway-0": None},
                                }
                            ),
                        }.items()
                    )
                ),
            ),
        )

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            side_effect=[deepcopy(observation), deepcopy(observation)],
        ) as observe,
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_build_vm_ha_runtime_binding",
            return_value=binding,
        ) as build_binding,
        patch.object(
            vm_mgr,
            "ensure_group",
            side_effect=AssertionError("activation resume must not provision"),
        ),
    ):
        result = vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])

    assert result == {
        "gateway-0": "203.0.113.10",
        "gateway-1": "203.0.113.11",
    }
    assert result.vm_ha_runtime_binding is binding
    assert observe.call_count == 2
    build_binding.assert_called_once()


@pytest.mark.parametrize(
    "case",
    [
        "original",
        "transferred",
        "foreign",
        "other-nic",
        "double-alias",
        "detached",
        "changed-disk",
        "missing-marker",
        "unverified",
        "other-effect",
        "racing-owner",
        "old-other-nic",
        "old-foreign",
        "reverse",
        "changed-allocation",
        "extra-alias",
        "wrong-standby",
    ],
)
def test_rolling_transfer_resume_preserves_exact_owner_proof(tmp_path, case) -> None:
    from nebius_vpngw import cli
    from nebius_vpngw.deploy import rolling_upgrade as rolling
    from nebius_vpngw.schema import VMHARuntimeBinding

    credentials = _runtime_credentials()
    manager = VMManager(project_id="project-1", region="eu-north1", vm_ha_credentials=credentials)
    journal, current, _ = _install_vm_ha_activating_journal(
        manager, tmp_path, pending_effect=rolling.transfer_effect("node-b")
    )
    tx = journal.state.transaction
    assert tx is not None
    runtime = VMHARuntimeBinding.derive_route_runtime_id(
        "cluster", "shared-private", _route_targets()
    )
    bindings = dict(tx.resource_bindings)
    bindings.update(credentials.resource_bindings())
    bindings["route-runtime-id"] = runtime
    bindings[rolling.ARTIFACT] = "a" * 64
    if case == "old-other-nic":
        bindings["shared-allocation-owner-nic"] = "eth1"
    elif case == "old-foreign":
        bindings["shared-allocation-owner-compute"] = "foreign"
    elif case == "reverse":
        bindings["shared-allocation-owner-compute"] = "compute-1"
    previous, target = ("node-b", "node-a") if case == "reverse" else ("node-a", "node-b")
    if case != "missing-marker":
        bindings[rolling.AUTHORITY] = rolling.authority_value(
            owner_node=previous,
            standby_node=target,
            artifact="a" * 64,
            wire_capability="independent-heartbeat-v6",
            mtls_identity="d" * 64,
        )
    done = [rolling.PREPARE, "stage-node-a", "stage-node-b"]
    if case != "unverified":
        done.extend(
            rolling.leg_effect("standby", action, target)
            for action in ("lock", "stop-writers", "install", "verify")
        )
    journal.state = replace(
        journal.state,
        route_runtime_id=runtime,
        transaction=replace(
            tx,
            predecessor_sha256="7" * 64,
            resource_bindings=tuple(sorted(bindings.items())),
            completed_effects=tuple(sorted(done)),
            pending_effect="stage-node-b"
            if case == "other-effect"
            else rolling.transfer_effect(previous if case == "wrong-standby" else target),
        ),
    )
    initial = journal.state
    if case not in {"original", "reverse"}:
        current["shared_allocation"]["owner"]["compute_id"] = "compute-1"
        current["shared_allocation"]["resource_revision"] = "8"
        current["members"][0]["aliases"] = []
        current["members"][1]["aliases"] = ["shared-private"]
        current["members"][0]["compute_revision"] = "15"
        current["members"][1]["compute_revision"] = "16"
    if case == "foreign":
        current["shared_allocation"]["owner"]["compute_id"] = "foreign"
    elif case == "other-nic":
        current["shared_allocation"]["owner"]["network_interface_name"] = "eth1"
    elif case == "double-alias":
        current["members"][0]["aliases"] = ["shared-private"]
    elif case == "detached":
        current["shared_allocation"]["owner"] = None
    elif case == "changed-disk":
        current["members"][1]["boot_disk_id"] = "another-disk"

    elif case == "changed-allocation":
        current["shared_allocation"]["allocation_id"] = "another-allocation"
    elif case == "extra-alias":
        current["members"][0]["aliases"] = ["foreign"]

    accepted = case in {"original", "transferred", "racing-owner", "reverse"}
    assert (
        cli._vm_ha_observation_matches_bindings(
            current,
            bindings,
            credential_bindings=credentials.resource_bindings(),
            lifecycle=initial,
        )
        is accepted
    )
    owner = 0 if case in {"original", "racing-owner", "reverse"} else 1
    allocation = observed.allocation(
        id="shared-private",
        family="ipv4_private",
        state="ASSIGNED",
        owner=(f"compute-{owner}", "eth0"),
    )

    def member(client, name):
        index = int(name[-1])
        return observed.instance(
            id=f"compute-{index}",
            name=name,
            interfaces=(
                observed.nic(
                    allocation_id=f"primary-{index}",
                    address=f"10.0.0.{10 + index}/32",
                    aliases=("shared-private",) if index == owner else (),
                ),
            ),
        )

    with (
        patch.object(manager, "observe_vm_ha_migration_state", return_value=current),
        patch.object(manager, "_get_client", return_value=cloud_client()),
        patch.object(manager, "get_ha_allocation", return_value=allocation),
        patch.object(manager, "_get_ha_instance_by_name", side_effect=member),
        patch.object(manager, "ensure_group", side_effect=AssertionError("no provisioning")),
    ):
        if accepted and case != "racing-owner":
            result = manager.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])
            assert result.vm_ha_runtime_binding.shared_allocation_id == "shared-private"
        else:
            with pytest.raises(RuntimeError):
                manager.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])
    assert journal.state == initial


@pytest.mark.parametrize("preparation", ["valid", "missing", "invalid", "foreign-drift"])
def test_vm_ha_activation_resume_reconciles_preparation_revision(tmp_path, preparation) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal, observation, binding = _install_vm_ha_activating_journal(vm_mgr, tmp_path)
    changed = deepcopy(observation)
    changed["shared_allocation"]["resource_revision"] = "8"
    if preparation == "foreign-drift":
        changed["members"][0]["compute_revision"] = "99"

    def reconcile(manager, current):
        assert manager is vm_mgr and current == changed
        if preparation == "invalid":
            raise ValueError("preparation receipt mismatch")
        if preparation == "missing":
            return False
        assert journal.state.transaction is not None
        journal.state = replace(
            journal.state,
            transaction=replace(
                journal.state.transaction,
                observation=normalize_vm_ha_observation(current),
                checkpoint="enforced-route-allocation-revision",
            ),
        )
        return True

    with (
        patch.object(vm_mgr, "observe_vm_ha_migration_state", return_value=changed),
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(vm_mgr, "_build_vm_ha_runtime_binding", return_value=binding),
        patch(
            "nebius_vpngw.deploy.ha_enforced_preparation.reconcile", side_effect=reconcile
        ) as prepare,
        patch("nebius_vpngw.deploy.ha_enforced_resume.admit", return_value=False),
        patch.object(vm_mgr, "ensure_group", side_effect=AssertionError("must not provision")),
    ):
        if preparation == "valid":
            result = vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])
            assert result.vm_ha_runtime_binding is binding
            assert journal.state.transaction.observation == normalize_vm_ha_observation(changed)
        elif preparation == "invalid":
            with pytest.raises(ValueError, match="preparation receipt mismatch"):
                vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])
        else:
            with pytest.raises(RuntimeError, match="before route activation"):
                vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])
    assert prepare.call_count == (0 if preparation == "foreign-drift" else 1)


def test_vm_ha_activation_resume_accepts_exact_verified_credential_bindings(
    tmp_path,
) -> None:
    credentials = _runtime_credentials()
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=credentials,
    )
    _journal, observation, binding = _install_vm_ha_activating_journal(
        vm_mgr,
        tmp_path,
        credential_bindings=credentials.resource_bindings(),
    )

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            side_effect=[deepcopy(observation), deepcopy(observation)],
        ),
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(vm_mgr, "_build_vm_ha_runtime_binding", return_value=binding),
    ):
        result = vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])

    assert result.vm_ha_runtime_binding is binding


def test_vm_ha_activation_resume_rejects_verified_credential_drift(tmp_path) -> None:
    prior = _runtime_credentials()
    current = replace(
        prior,
        nodes=tuple(replace(node, authorized_key_id="authorized-key-b") for node in prior.nodes),
    )
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=current,
    )
    _journal, observation, _binding = _install_vm_ha_activating_journal(
        vm_mgr,
        tmp_path,
        credential_bindings=prior.resource_bindings(),
    )

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            return_value=deepcopy(observation),
        ),
        pytest.raises(RuntimeError, match="credential-authorized-key:node-a"),
    ):
        vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])


@pytest.mark.parametrize("route_effect_completed", [False, True])
def test_vm_ha_activation_resume_authorizes_only_post_route_effect_route_drift(
    tmp_path,
    route_effect_completed: bool,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _journal, observation, binding = _install_vm_ha_activating_journal(
        vm_mgr,
        tmp_path,
        route_effect_completed=route_effect_completed,
    )
    changed = deepcopy(observation)
    changed["routes"] = [
        {
            "allocation_id": "shared-private",
            "name": "vpngw-ha-route",
            "prefix": "10.0.0.0/8",
            "route_id": "route-a",
            "route_table_id": "route-table-1",
            "revision": "9",
        }
    ]
    changed["shared_allocation"]["resource_revision"] = "8"

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            side_effect=[deepcopy(changed), deepcopy(changed)],
        ),
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(vm_mgr, "_build_vm_ha_runtime_binding", return_value=binding),
    ):
        if route_effect_completed:
            result = vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])
            assert result.vm_ha_runtime_binding is binding
        else:
            with pytest.raises(RuntimeError, match="before route activation"):
                vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])


def test_vm_ha_activation_resume_accepts_only_route_revision_drift_before_effect(
    tmp_path,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal, observation, binding = _install_vm_ha_activating_journal(vm_mgr, tmp_path)
    observation["routes"] = [
        {
            "allocation_id": "shared-private",
            "name": "vpngw-ha-route",
            "prefix": "10.0.0.0/8",
            "route_id": "route-a",
            "route_table_id": "route-table-1",
            "revision": "7",
        }
    ]
    assert journal.state.transaction is not None
    journal.state = replace(
        journal.state,
        transaction=replace(
            journal.state.transaction,
            observation=normalize_vm_ha_observation(observation),
        ),
    )
    changed = deepcopy(observation)
    changed["routes"][0]["revision"] = "8"

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            side_effect=[deepcopy(changed), deepcopy(changed)],
        ),
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(vm_mgr, "_build_vm_ha_runtime_binding", return_value=binding),
    ):
        result = vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])

    assert result.vm_ha_runtime_binding is binding


def test_vm_ha_activation_resume_rejects_non_route_drift_after_route_effect(
    tmp_path,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _journal, observation, binding = _install_vm_ha_activating_journal(
        vm_mgr,
        tmp_path,
        route_effect_completed=True,
    )
    changed = deepcopy(observation)
    changed["members"][0]["compute_revision"] = "99"

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            return_value=changed,
        ),
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(vm_mgr, "_build_vm_ha_runtime_binding", return_value=binding),
        pytest.raises(RuntimeError, match="non-route cloud state changed"),
    ):
        vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])


def test_vm_ha_activation_resume_rejects_unknown_pending_effect(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_activating_journal(
        vm_mgr,
        tmp_path,
        pending_effect="provision-gateway-0-compute",
    )

    with pytest.raises(RuntimeError, match="unknown pending effect"):
        vm_mgr.resume_vm_ha_activation(_ha_spec(), ["10.0.0.0/8"])


@pytest.mark.parametrize("accepted", [False, True])
def test_ensure_vm_ha_shared_allocation_reuses_one_approved_identity(tmp_path, accepted) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(
        vm_mgr,
        tmp_path,
        bindings={} if accepted else {"shared-allocation-id": "shared-private"},
    )
    allocation = observed.allocation(
        id="shared-private",
        name="gateway-cluster-shared-private-ip",
        family="ipv4_private",
        subnet_id="subnet-1",
    )
    client = cloud_client()
    allocation_service = Mock()
    allocation_service.create.side_effect = AssertionError("accepted allocation was resubmitted")

    stable_observation = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }
    if accepted:
        effect = "provision-shared-allocation"
        journal.begin(
            effect,
            observation=stable_observation,
            permitted_paths=vm_mgr._vm_ha_effect_permitted_paths(effect, stable_observation),
        )
        journal.record_cloud_operation(effect, "cloud-operation")
        op = SimpleNamespace(
            id="cloud-operation",
            resource_id="shared-private",
            done=lambda: True,
            successful=lambda: True,
            sync_wait=Mock(),
        )
        vm_mgr._get_client = Mock(return_value=client)
        endpoint = allocation_service.operation_service.return_value
        endpoint.get.return_value.wait.return_value = op
    with (
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=allocation_service),
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(
            vm_mgr,
            "_stable_vm_ha_effect_observation",
            return_value=stable_observation,
        ),
    ):
        allocation_id = vm_mgr._ensure_vm_ha_shared_allocation(
            client,
            _ha_spec(),
            "subnet-1",
        )

    assert allocation_id == "shared-private"
    assert vm_mgr._vm_ha_shared_allocation_id == "shared-private"
    allocation_service.create.assert_not_called()
    assert vm_mgr._vm_ha_resource_binding("shared-allocation-id") == allocation_id


@pytest.mark.parametrize(
    ("kind", "case", "error"),
    [
        ("shared", "success", None),
        ("private", "success", None),
        ("public", "success", None),
        ("shared", "wrong-operation", "cannot prove the accepted creation"),
        ("private", "wrong-resource", "cannot prove the accepted creation"),
        ("public", "failed", "cannot prove the accepted creation"),
        ("shared", "owner", "foreign resource shape"),
        ("private", "subnet", "foreign resource shape"),
        ("public", "address", "foreign resource shape"),
    ],
)
def test_accepted_vm_ha_allocation_recovers_through_originating_history(
    tmp_path, kind, case, error
):
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    effect, key, name = {
        "shared": (
            "provision-shared-allocation",
            "shared-allocation-id",
            "gateway-cluster-shared-private-ip",
        ),
        "private": (
            "provision-gateway-0-eth0-primary-allocation",
            "primary-allocation:gateway-0:eth0",
            "gateway-0-eth0-private-ip",
        ),
        "public": (
            "provision-gateway-0-eth0-public-allocation",
            "public-allocation:gateway-0:eth0",
            "gateway-0-eth0-ip",
        ),
    }[kind]
    observation = {
        "members": [
            {"instance_name": "gateway-0", "present": False},
            {"instance_name": "gateway-1", "present": False},
        ],
        "routes": [],
        "route_targets": [],
        "shared_allocation": {"present": False},
    }
    if kind == "private":
        public_effect = "provision-gateway-0-eth0-public-allocation"
        journal.begin(public_effect, observation=observation, permitted_paths=())
        journal.complete(
            public_effect,
            resource_updates={"public-allocation:gateway-0:eth0": "reserved-public"},
            observation=observation,
        )
    journal.begin(
        effect,
        observation=observation,
        permitted_paths=manager._vm_ha_effect_permitted_paths(effect, observation),
    )
    journal.record_cloud_operation(effect, "allocation-operation")
    manager._stable_vm_ha_effect_observation = Mock(return_value=observation)
    client = cloud_client()
    manager._get_client = Mock(return_value=client)
    service = Mock()
    endpoint = _unsupported_operation_lookup(
        service, "allocation-created", "allocation-operation", case
    )
    spec = _ha_spec()
    public_ip = "203.0.113.20"
    spec.external_ips[0] = [public_ip]
    allocation = observed.allocation_message(
        id="allocation-created",
        name=name,
        family="ipv4_public" if kind == "public" else "ipv4_private",
        subnet_id="subnet-foreign" if case == "subnet" else "subnet-1",
        cidr=f"{public_ip}/32" if kind == "public" else "",
        allocated_cidr=(
            ("203.0.113.21/32" if case == "address" else f"{public_ip}/32")
            if kind == "public"
            else "10.0.0.2/32"
        ),
        state="ASSIGNED" if case == "owner" else "ALLOCATED",
        owner=("foreign-compute", "eth0") if case == "owner" else None,
    )
    service.get_by_name.return_value.wait.return_value = allocation
    service.get.return_value.wait.return_value = allocation
    if kind == "private":
        manager._ensure_public_allocation = Mock(
            return_value=(
                "public",
                observed.allocation(id="reserved-public", cidr=f"{public_ip}/32"),
            )
        )
        manager.get_allocation_ip = Mock(return_value=public_ip)
    elif kind == "public":
        manager._ensure_private_allocation = Mock(
            return_value=(
                "private",
                observed.allocation(id="primary", family="ipv4_private"),
            )
        )

    def recover():
        if kind == "shared":
            return manager._ensure_vm_ha_shared_allocation(client, spec, "subnet-1")
        return manager._ensure_instance_allocations(
            client,
            spec,
            "gateway-0",
            0,
            SimpleNamespace(num_nics=1, subnet_id="subnet-1"),
            [],
            {},
        )

    with patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service):
        if error:
            with pytest.raises(RuntimeError, match=error):
                recover()
            assert journal.state.transaction.accepted_cloud_operation_id == "allocation-operation"
            assert manager._vm_ha_resource_binding(key) is None
        else:
            recover()
            assert manager._vm_ha_resource_binding(key) == "allocation-created"
            assert effect in journal.state.transaction.completed_effects
    if case in {"owner", "subnet", "address"}:
        endpoint.list.assert_not_called()
    else:
        assert endpoint.list.call_args.args[0].resource_id == "allocation-created"
    service.create.assert_not_called()


def test_ensure_vm_ha_shared_allocation_propagates_ambiguous_sdk_failure(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)
    client = SimpleNamespace(
        create=lambda *_args, **_kwargs: SimpleNamespace(
            wait=lambda: (_ for _ in ()).throw(OSError("denied"))
        )
    )

    with (
        patch.object(
            vm_mgr,
            "_stable_vm_ha_effect_observation",
            return_value={
                "members": [],
                "route_targets": [],
                "routes": [],
                "shared_allocation": {"present": False},
            },
        ),
        pytest.raises(RuntimeError, match="could not be created"),
    ):
        vm_mgr._ensure_vm_ha_shared_allocation(client, _ha_spec(), "subnet-1")


def test_ensure_vm_ha_shared_allocation_resolves_typed_already_exists(
    tmp_path, monkeypatch
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)
    error = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.ALREADY_EXISTS)
    )
    client = _allocation_cloud(
        monkeypatch,
        SimpleNamespace(
            create=lambda *_args, **_kwargs: SimpleNamespace(
                wait=lambda: (_ for _ in ()).throw(error)
            )
        ),
    )
    allocation = observed.allocation(
        id="shared-private",
        name="gateway-cluster-shared-private-ip",
        family="ipv4_private",
        subnet_id="subnet-1",
    )
    before = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_name": "gateway-cluster-shared-private-ip",
            "present": False,
        },
    }
    after = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "allocation_name": "gateway-cluster-shared-private-ip",
            "owner": None,
            "parent_id": "project-1",
            "present": True,
            "private_subnet_id": "subnet-1",
            "public_shape_present": False,
            "resource_revision": "1",
        },
    }

    with (
        patch.object(
            vm_mgr,
            "_stable_vm_ha_effect_observation",
            side_effect=(before, after),
        ),
        patch.object(
            vm_mgr,
            "_find_ha_allocation_by_name",
            return_value=allocation,
        ),
    ):
        allocation_id = vm_mgr._ensure_vm_ha_shared_allocation(client, _ha_spec(), "subnet-1")

    assert allocation_id == "shared-private"


@pytest.mark.parametrize(
    ("parent_id", "private_subnet", "public_shape", "message"),
    (
        ("foreign-project", "subnet-1", None, "parent project"),
        ("project-1", "foreign-subnet", None, "subnet"),
        ("project-1", "subnet-1", SimpleNamespace(), "private and not public"),
    ),
)
def test_shared_allocation_validator_rejects_foreign_shape(
    parent_id,
    private_subnet,
    public_shape,
    message,
) -> None:
    # A generated spec holds one IP family; "public_shape" makes it public.
    allocation = observed.allocation(
        id="shared-private",
        name="gateway-cluster-shared-private-ip",
        parent_id=parent_id,
        family="ipv4_private" if public_shape is None else "ipv4_public",
        subnet_id=private_subnet,
    )

    with pytest.raises(RuntimeError, match=message):
        validate_vm_ha_shared_allocation(
            allocation,
            expected_allocation_id="shared-private",
            expected_name="gateway-cluster-shared-private-ip",
            expected_project_id="project-1",
            expected_subnet_id="subnet-1",
            expected_owner=None,
        )


def test_vm_ha_resume_reports_passive_revision_drift_without_advancing(tmp_path) -> None:
    from nebius_vpngw import cli
    from nebius_vpngw.deploy.recovery import Invocation, advice

    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    initial = {
        "members": [
            {"instance_name": "gateway-0", "compute_revision": 2},
            {"instance_name": "gateway-1", "compute_revision": 1},
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": True},
    }
    assert journal.state.transaction is not None
    journal.state = replace(
        journal.state,
        transaction=replace(
            journal.state.transaction,
            observation=normalize_vm_ha_observation(initial),
        ),
    )
    original = journal.state
    current = deepcopy(initial)
    current["members"][1]["compute_revision"] = 3
    with (
        patch.object(manager, "observe_vm_ha_migration_state", return_value=current),
        pytest.raises(RuntimeError) as caught,
    ):
        manager._verify_vm_ha_transaction_preconditions(_ha_spec(), ["10.0.0.0/8"])
    assert journal.state == original
    wrapped = RuntimeError("private provider context")
    wrapped.__cause__ = caught.value
    reasons = cli._vm_ha_convergence_diagnostics(
        wrapped, cli._VMHAProgressPhase.RECONCILE_COMPUTE
    )
    assert reasons == ("phase-reconcile-compute", "predicate-provisioning-observation-changed")
    invocation = Invocation(command="apply")
    for report in (advice(invocation, wrapped), advice(invocation, codes=reasons)):
        assert report.reason_code == "provisioning-observation-changed"
        assert "revision" in report.reason
        assert "private provider context" not in report.text()
        assert "gateway-1" not in report.text()


def test_vm_ha_transaction_preflight_rejects_unapproved_current_state_drift(
    tmp_path,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)
    observation = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }

    with (
        patch.object(vm_mgr, "observe_vm_ha_migration_state", return_value=observation),
        pytest.raises(RuntimeError, match="approved current state changed"),
    ):
        vm_mgr._verify_vm_ha_transaction_preconditions(_ha_spec(), ["10.0.0.0/8"])


@pytest.mark.parametrize("route_source", [False, True])
def test_vm_ha_transaction_preflight_uses_v4_trusted_observation_for_recovery(
    tmp_path,
    route_source,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(vm_mgr, tmp_path)
    observation = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }
    assert journal.state.transaction is not None
    journal.state = replace(
        journal.state,
        transaction=replace(
            journal.state.transaction,
            approval_kind="recovery",
            current_state_digest="e" * 64,
            observation=normalize_vm_ha_observation(observation),
        ),
    )
    if route_source:
        transaction = journal.state.transaction
        journal.state = replace(
            journal.state,
            transaction=replace(
                transaction,
                resource_bindings=(
                    (
                        "ordinary-route-source",
                        json.dumps(
                            {
                                "schema": "nebius-vpngw.ordinary-route-migration.v1",
                                "sources": {"gateway-0": None},
                            }
                        ),
                    ),
                ),
            ),
        )

    with patch.object(
        vm_mgr,
        "observe_vm_ha_migration_state",
        return_value=observation,
    ):
        vm_mgr._verify_vm_ha_transaction_preconditions(_ha_spec(), ["10.0.0.0/8"])


def test_vm_ha_transaction_preflight_matches_verified_credential_bindings(
    tmp_path,
) -> None:
    credentials = _runtime_credentials()
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=credentials,
    )
    journal = _install_vm_ha_journal(
        vm_mgr,
        tmp_path,
        bindings=credentials.resource_bindings(),
    )
    observation = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }
    assert journal.state.transaction is not None
    journal.state = replace(
        journal.state,
        transaction=replace(
            journal.state.transaction,
            approval_kind="recovery",
            current_state_digest="e" * 64,
            observation=normalize_vm_ha_observation(observation),
        ),
    )

    with patch.object(
        vm_mgr,
        "observe_vm_ha_migration_state",
        return_value=observation,
    ):
        vm_mgr._verify_vm_ha_transaction_preconditions(_ha_spec(), ["10.0.0.0/8"])


def test_vm_ha_transaction_preflight_rejects_verified_credential_drift(
    tmp_path,
) -> None:
    prior = _runtime_credentials()
    current = replace(
        prior,
        nodes=tuple(replace(node, authorized_key_id="authorized-key-b") for node in prior.nodes),
    )
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=current,
    )
    journal = _install_vm_ha_journal(
        vm_mgr,
        tmp_path,
        bindings=prior.resource_bindings(),
    )
    observation = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }
    assert journal.state.transaction is not None
    journal.state = replace(
        journal.state,
        transaction=replace(
            journal.state.transaction,
            approval_kind="recovery",
            current_state_digest="e" * 64,
            observation=normalize_vm_ha_observation(observation),
        ),
    )

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            return_value=observation,
        ),
        pytest.raises(RuntimeError, match="credential-authorized-key:node-a"),
    ):
        vm_mgr._verify_vm_ha_transaction_preconditions(_ha_spec(), ["10.0.0.0/8"])


def test_vm_ha_transaction_preflight_allows_pending_effect_outcome_resolution(
    tmp_path,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(vm_mgr, tmp_path)
    observation = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }
    journal.begin(
        "provision-shared-allocation",
        observation=observation,
        permitted_paths=("/shared_allocation/allocation_id",),
    )

    with patch.object(
        vm_mgr,
        "observe_vm_ha_migration_state",
        return_value=observation,
    ):
        vm_mgr._verify_vm_ha_transaction_preconditions(
            _ha_spec(),
            ["10.0.0.0/8"],
        )


def test_shared_allocation_effect_allows_new_unattached_owner_shape(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(vm_mgr, tmp_path)
    before = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_name": "gateway-cluster-shared-private-ip",
            "present": False,
        },
    }
    after = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "allocation_name": "gateway-cluster-shared-private-ip",
            "owner": None,
            "parent_id": "project-1",
            "present": True,
            "private_subnet_id": "subnet-1",
            "public_shape_present": False,
            "resource_revision": "1",
        },
    }
    permitted = vm_mgr._vm_ha_effect_permitted_paths("provision-shared-allocation", before)

    assert "/shared_allocation/owner" in permitted
    journal.begin(
        "provision-shared-allocation",
        observation=before,
        permitted_paths=permitted,
    )
    journal.complete(
        "provision-shared-allocation",
        resource_updates={"shared-allocation-id": "shared-private"},
        observation=after,
    )


@pytest.mark.parametrize(
    "case",
    [
        "foreign-disk",
        "missing-disk",
        "missing-accepted-disk",
        "unowned-disk",
        "accepted-compute",
        "foreign-compute",
        "accepted-disk",
        "fresh",
        "unowned-vm",
    ],
)
def test_failed_passive_retry_uses_only_exact_creation_receipts(monkeypatch, case):
    from test_vm_ha_lifecycle import _replacement_observation, _replacement_state

    manager = VMManager(project_id="project-1", region="eu-north1")
    state = _replacement_state().authorize_failed_passive_replacement(
        passive_instance_name="gateway-1",
        approval_digest="d" * 64,
        retired_compute_id="vm-1",
        retired_disk_id="disk-1",
        current_observation=_replacement_observation(),
    )
    journal = VMHALifecycleJournal(Mock(), state)
    manager._vm_ha_journal = journal
    prefix = "replace-failed-gateway-1-"
    disk_effect = prefix + "create-boot-disk"
    compute_effect = prefix + "create-compute"
    journal.begin(prefix + "delete-compute")
    journal.complete(
        prefix + "delete-compute",
        resource_updates={
            "primary-allocation:gateway-1:eth0": "private-1",
            "public-allocation:gateway-1:eth0": "public-1",
        },
    )
    journal.begin(prefix + "delete-boot-disk")
    journal.complete(prefix + "delete-boot-disk")
    if case not in {"fresh", "unowned-disk"}:
        journal.begin(disk_effect)
    if case in {"foreign-disk", "accepted-disk", "missing-accepted-disk"}:
        journal.record_cloud_operation(disk_effect, "disk-operation")
    elif case not in {"unowned-disk", "fresh"}:
        journal.complete(disk_effect, resource_updates={"replacement-disk:gateway-1": "disk-new"})
    if case.endswith("compute"):
        journal.begin(compute_effect)
        journal.record_cloud_operation(compute_effect, "compute-operation")
    compute = SimpleNamespace(id="foreign" if case == "foreign-compute" else "vm-new")
    disk = SimpleNamespace(id="foreign" if case == "foreign-disk" else "disk-new")
    manager._get_ha_disk_by_name = Mock(
        return_value=None if case in {"missing-disk", "missing-accepted-disk"} else disk
    )
    manager._get_client = Mock(return_value=cloud_client())
    manager._stable_vm_ha_effect_observation = Mock(return_value={})
    manager._verify_vm_ha_transaction_preconditions = Mock()
    members = {"gateway-0": object()}
    if case.endswith("compute") or case == "unowned-vm":
        members["gateway-1"] = compute
    manager._discover_vm_ha_members = Mock(return_value=members)
    manager._prepare_gateway_ssh_enrollment_cloud_inits = Mock(return_value={"gateway-1": "init"})
    manager._build_vm_provisioning_config = Mock(
        return_value=VMProvisioningConfig(
            subnet_id="subnet-1",
            num_nics=1,
            platform="cpu-d3",
            preset=None,
            boot_image="ubuntu",
            disk_gb=20,
            disk_type="NETWORK_SSD",
            disk_block_bytes=4096,
            cloud_init="init",
        )
    )
    manager._optional_cloud = Mock(return_value=object())
    manager._require_retained_allocation = Mock()
    manager._get_vm_by_name_for_vm_ha_preflight = Mock(return_value=members.get("gateway-1"))
    manager._vm_public_ip_from_object = Mock(return_value="203.0.113.11")
    manager._wait_for_vm_ha_member_ssh = Mock()
    manager._submit_boot_disk_create = Mock(side_effect=AssertionError("duplicate disk create"))
    manager._resolve_boot_image_id = Mock(return_value="image")
    manager._create_instance_with_fallback = Mock(side_effect=AssertionError("duplicate VM create"))
    manager._complete_vm_ha_effect = Mock()
    monkeypatch.setattr("nebius_vpngw.deploy.security_groups.verify_desired", Mock())

    def resume(effect, *, read_created=None, initial_bindings=None):
        if journal.state.transaction.accepted_cloud_operation_effect == effect:
            manager._vm_ha_accepted_resource_ids[effect] = (
                "disk-new" if effect == disk_effect else "vm-new"
            )
        return "original-operation"

    manager._begin_vm_ha_effect = Mock(side_effect=resume)
    if case in {"fresh", "accepted-disk"}:

        def submit_disk(*args):
            assert args[-1] == "original-operation"
            manager._vm_ha_accepted_resource_ids[disk_effect] = disk.id
            return disk.id

        def submit_vm(*args, **kwargs):
            assert kwargs["operation_id"] == "original-operation"
            manager._vm_ha_accepted_resource_ids[compute_effect] = compute.id
            return True

        if case == "fresh":
            manager._get_ha_disk_by_name.side_effect = [None, disk]
            manager._submit_boot_disk_create.side_effect = submit_disk
        manager._create_instance_with_fallback.side_effect = submit_vm
        manager._get_ha_instance_by_name = Mock(return_value=compute)
        manager.replace_failed_vm_ha_passive(_ha_spec(), [], approval_digest="d" * 64)
        assert manager._submit_boot_disk_create.call_count == int(case == "fresh")
        manager._create_instance_with_fallback.assert_called_once()
        assert manager._complete_vm_ha_effect.call_args_list == [
            call(disk_effect, resource_updates={"replacement-disk:gateway-1": "disk-new"}),
            call(compute_effect, resource_updates={"replacement-compute:gateway-1": "vm-new"}),
        ]
        return
    if case == "accepted-compute":
        manager.replace_failed_vm_ha_passive(_ha_spec(), [], approval_digest="d" * 64)
        manager._begin_vm_ha_effect.assert_called_once_with(compute_effect)
        for allocation in ("private-1", "public-1"):
            manager._require_retained_allocation.assert_any_call(
                manager._optional_cloud.return_value,
                allocation,
                require_detached=False,
                expected_owner=AllocationOwner("vm-new", "eth0"),
            )
        manager._complete_vm_ha_effect.assert_called_once_with(
            compute_effect, resource_updates={"replacement-compute:gateway-1": "vm-new"}
        )
    else:
        with pytest.raises(RuntimeError, match="identity|occupied"):
            manager.replace_failed_vm_ha_passive(_ha_spec(), [], approval_digest="d" * 64)
        manager._complete_vm_ha_effect.assert_not_called()
    manager._submit_boot_disk_create.assert_not_called()
    manager._create_instance_with_fallback.assert_not_called()


@pytest.mark.parametrize("kind", ["compute", "disk"])
@pytest.mark.parametrize(
    "case",
    [
        "success",
        "still-present",
        "unproven",
        "renamed",
        "failed",
        "pending",
        "wrong-operation",
        "wrong-resource",
        "get-wrong-resource",
        "duplicate",
        "missing",
        "denied",
    ],
)
def test_accepted_passive_deletion_requires_terminal_success_and_absence(tmp_path, kind, case):
    visible = case != "still-present"
    from test_vm_ha_lifecycle import _replacement_observation, _replacement_state
    from tests.unit.test_vm_ha_cloud import _request_error

    class StopAfterDelete(Exception):
        pass

    manager = VMManager(project_id="project-1", region="eu-north1")
    before = _replacement_observation()
    after_compute = deepcopy(before)
    after_compute["members"][1] = {"instance_name": "gateway-1", "present": False}
    state = _replacement_state()
    transaction = state.transaction
    bindings = dict(transaction.resource_bindings)
    bindings.update(
        {
            "primary-allocation:gateway-1:eth0": "private-1",
            "public-allocation:gateway-1:eth0": "public-1",
        }
    )
    state = replace(
        state, transaction=replace(transaction, resource_bindings=tuple(sorted(bindings.items())))
    )
    state = state.authorize_failed_passive_replacement(
        passive_instance_name="gateway-1",
        approval_digest="d" * 64,
        retired_compute_id="vm-1",
        retired_disk_id="disk-1",
        current_observation=before,
    )
    store = VMHALifecycleStore(tmp_path / "gateway.yaml")
    store.path.write_text(json.dumps(state.to_dict()), encoding="utf-8")
    journal = VMHALifecycleJournal(store, state)
    manager.set_vm_ha_lifecycle_journal(journal)

    compute_effect = "replace-failed-gateway-1-delete-compute"
    disk_effect = "replace-failed-gateway-1-delete-boot-disk"
    effect = compute_effect if kind == "compute" else disk_effect
    compute_paths = manager._vm_ha_effect_permitted_paths(compute_effect, before)
    if kind == "disk":
        journal.begin(compute_effect, observation=before, permitted_paths=compute_paths)
        journal.complete(compute_effect, observation=after_compute)
    journal.begin(
        effect,
        observation=before if kind == "compute" else after_compute,
        permitted_paths=compute_paths if kind == "compute" else (),
    )
    if case == "unproven":
        prior = replace(
            journal.state,
            transaction=replace(journal.state.transaction, checkpoint=f"before-{effect}"),
        )
        store.path.write_text(json.dumps(prior.to_dict()), encoding="utf-8")
        manager = VMManager(project_id="project-1", region="eu-north1")
        manager.set_vm_ha_lifecycle_journal(VMHALifecycleJournal(store, prior))
        manager._stable_vm_ha_effect_observation = Mock(
            return_value=before if kind == "compute" else after_compute
        )
        with pytest.raises(RuntimeError, match="dispatch"):
            manager._begin_vm_ha_effect(effect)
        saved = store.read(expected_project_id="project-1", expected_gateway_name="gateway")
        assert saved == prior
        return
    journal.record_cloud_operation(effect, "accepted-delete")
    current = after_compute if kind == "disk" or visible else before
    manager._stable_vm_ha_effect_observation = Mock(return_value=current)
    manager._verify_vm_ha_transaction_preconditions = Mock()
    manager._prepare_gateway_ssh_enrollment_cloud_inits = Mock(
        return_value={"gateway-1": "#cloud-config"}
    )
    manager._build_vm_provisioning_config = Mock(
        return_value=VMProvisioningConfig(
            subnet_id="subnet-1",
            num_nics=1,
            platform="cpu-d3",
            preset=None,
            boot_image="ubuntu",
            disk_gb=20,
            disk_type="NETWORK_SSD",
            disk_block_bytes=4096,
            cloud_init="#cloud-config",
        )
    )
    manager._get_client = Mock(return_value=cloud_client())

    instance_service, disk_service, allocation_service = Mock(), Mock(), Mock()
    target_service = instance_service if kind == "compute" else disk_service
    target_id = "vm-1" if kind == "compute" else "disk-1"
    operation_service = _recovery_lookup(target_service, target_id, "accepted-delete", case)
    if case == "renamed":
        target_service.get.return_value.wait.return_value = (
            observed.instance_message(id=target_id, name="renamed")
            if kind == "compute"
            else observed.disk_message(id=target_id, name="renamed")
        )
    else:
        target_service.get.side_effect = _request_error(
            StatusCode.PERMISSION_DENIED if case == "denied" else StatusCode.NOT_FOUND
        )

    def get_member(request, **_options):
        if request.name == "gateway-1" and current is after_compute:
            raise _request_error(StatusCode.NOT_FOUND)
        index = int(request.name[-1])
        instance = observed.instance_message(
            id=f"vm-{index}",
            name=request.name,
            boot_disk_id=f"disk-{index}",
            interfaces=(observed.nic(public_address=f"198.51.100.{index + 10}"),),
        )
        return Mock(wait=Mock(return_value=instance))

    instance_service.get_by_name.side_effect = get_member
    instance_service.list.return_value.wait.return_value = SimpleNamespace(
        items=[], next_page_token=""
    )
    if kind == "disk" and visible:
        disk_service.get_by_name.side_effect = _request_error(StatusCode.NOT_FOUND)
    else:
        disk_service.get_by_name.return_value.wait.return_value = observed.disk_message(
            id="disk-1", name="gateway-1-boot"
        )

    def get_allocation(request, **_options):
        allocation = observed.allocation_message(
            id=request.id,
            family="ipv4_private" if request.id == "private-1" else "ipv4_public",
            state="ALLOCATED",
            subnet_id="subnet-1",
        )
        return Mock(wait=Mock(return_value=allocation))

    allocation_service.get.side_effect = get_allocation
    complete = manager._complete_vm_ha_effect

    def stop_after_delete(completed_effect):
        assert completed_effect == effect
        complete(completed_effect)
        raise StopAfterDelete

    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=instance_service),
        patch("nebius.api.nebius.compute.v1.DiskServiceClient", return_value=disk_service),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=allocation_service),
        patch.object(manager, "_complete_vm_ha_effect", side_effect=stop_after_delete),
    ):
        if case == "success":
            with pytest.raises(StopAfterDelete):
                manager.replace_failed_vm_ha_passive(_ha_spec(), [], approval_digest="d" * 64)
        else:
            with pytest.raises(RuntimeError, match=_recovery_failure(case)):
                manager.replace_failed_vm_ha_passive(_ha_spec(), [], approval_digest="d" * 64)

    saved = store.read(expected_project_id="project-1", expected_gateway_name="gateway")
    transaction = saved.transaction
    if case == "success":
        assert target_service.get.call_args.args[0].id == target_id
        assert effect in transaction.completed_effects
        assert transaction.pending_effect is None
        assert transaction.accepted_cloud_operation_id is None
        assert transaction.observation == normalize_vm_ha_observation(after_compute)
    else:
        assert effect not in transaction.completed_effects
        assert transaction.pending_effect == effect
        assert transaction.accepted_cloud_operation_effect == effect
        assert transaction.accepted_cloud_operation_id == "accepted-delete"
    assert operation_service.get.call_count == 1
    assert operation_service.get.call_args.args[0].id == "accepted-delete"
    if case != "get-wrong-resource":
        assert operation_service.list.call_args.args[0].resource_id == target_id
    instance_service.delete.assert_not_called()
    disk_service.delete.assert_not_called()
    instance_service.create.assert_not_called()
    disk_service.create.assert_not_called()


def test_failed_passive_replacement_effects_are_scoped_to_one_compute() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    vm_mgr._vm_ha_effect_spec = _ha_spec()
    observation = {
        "members": [
            {"instance_name": "gateway-0", "present": True},
            {
                "aliases": [],
                "boot_disk_id": "disk-1",
                "compute_id": "compute-1",
                "compute_revision": "11",
                "instance_name": "gateway-1",
                "network_interface_name": "eth0",
                "parent_id": "project-1",
                "present": True,
                "primary_allocation_id": "primary-1",
                "public_allocation_id": "public-1",
                "public_ip": "203.0.113.11",
                "subnet_id": "subnet-1",
            },
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": True},
    }

    delete_paths = vm_mgr._vm_ha_effect_permitted_paths(
        "replace-failed-gateway-1-delete-compute",
        observation,
    )
    create_paths = vm_mgr._vm_ha_effect_permitted_paths(
        "replace-failed-gateway-1-create-compute",
        observation,
    )

    assert delete_paths == (
        "/members/1",
        "/members/1/*",
        "/members/1/aliases/*",
    )
    assert all(path.startswith("/members/1") for path in create_paths)
    assert all(
        path.startswith("/members/1")
        for path in vm_mgr._vm_ha_effect_permitted_paths(
            "replace-failed-2-gateway-1-create-compute",
            observation,
        )
    )
    assert (
        vm_mgr._vm_ha_effect_permitted_paths(
            "replace-failed-gateway-1-delete-boot-disk",
            observation,
        )
        == ()
    )


def test_failed_passive_replacement_waits_for_pinned_ssh_readiness() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    progress = Mock()

    with (
        patch.object(
            vm_mgr,
            "verify_vm_ha_existing_identities",
            side_effect=[RuntimeError("unreachable"), None],
        ) as verify,
        patch("nebius_vpngw.deploy.vm_manager.time.sleep") as sleep,
        patch(
            "nebius_vpngw.deploy.vm_manager.time.monotonic",
            side_effect=[0.0, 1.0, 2.0, 3.0],
        ),
    ):
        vm_mgr._wait_for_vm_ha_member_ssh(
            "gateway-1",
            "203.0.113.11",
            username="ubuntu",
            timeout=300,
            progress_callback=progress,
        )

    assert verify.call_count == 2
    sleep.assert_called_once_with(5.0)
    progress.assert_called_once_with()


def test_failed_passive_replacement_bounds_probe_and_sleep_to_one_deadline() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")

    with (
        patch.object(
            vm_mgr,
            "verify_vm_ha_existing_identities",
            side_effect=RuntimeError("unreachable"),
        ) as verify,
        patch("nebius_vpngw.deploy.vm_manager.time.sleep") as sleep,
        patch(
            "nebius_vpngw.deploy.vm_manager.time.monotonic",
            side_effect=[0.0, 0.0, 0.25, 0.5],
        ),
        pytest.raises(RuntimeError, match="did not reach pinned SSH readiness"),
    ):
        vm_mgr._wait_for_vm_ha_member_ssh(
            "gateway-1",
            "203.0.113.11",
            username="ubuntu",
            timeout=0.5,
        )

    assert verify.call_args.kwargs["probe_timeout"] == 0.5
    sleep.assert_called_once_with(0.25)


def test_failed_passive_replacement_never_retries_host_identity_failure() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")

    with (
        patch.object(
            vm_mgr,
            "verify_vm_ha_existing_identities",
            side_effect=RuntimeError("SSH host identity verification failed"),
        ) as verify,
        patch("nebius_vpngw.deploy.vm_manager.time.sleep") as sleep,
        pytest.raises(RuntimeError, match="identity verification failed"),
    ):
        vm_mgr._wait_for_vm_ha_member_ssh(
            "gateway-1",
            "203.0.113.11",
            username="ubuntu",
        )

    verify.assert_called_once()
    sleep.assert_not_called()


def test_completed_effect_revalidation_does_not_require_a_removed_guard(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(vm_mgr, tmp_path)
    observation = {
        "members": [],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }
    journal.begin(
        "resolve-authoritative-route-targets",
        observation=observation,
        permitted_paths=(),
    )
    journal.complete(
        "resolve-authoritative-route-targets",
        observation=observation,
    )

    with patch.object(
        vm_mgr,
        "_stable_vm_ha_effect_observation",
        side_effect=AssertionError("completed effect must not reopen its guard"),
    ):
        vm_mgr._complete_vm_ha_effect("resolve-authoritative-route-targets")


def test_effect_guard_reports_only_unapproved_path_names(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(vm_mgr, tmp_path)
    before = {"shared_allocation": {"present": False}, "members": []}
    journal.begin(
        "provision-shared-allocation",
        observation=before,
        permitted_paths=("/shared_allocation/present",),
    )

    with pytest.raises(ValueError, match=r"/members/0/present"):
        journal.complete(
            "provision-shared-allocation",
            observation={
                "shared_allocation": {"present": True},
                "members": [{"present": True}],
            },
        )


@pytest.mark.parametrize(
    "case",
    [
        "success",
        "not-attached",
        "wrong-resource",
        "get-wrong-resource",
        "wrong-operation",
        "failed",
        "pending",
        "duplicate",
        "missing",
    ],
)
def test_accepted_alias_attachment_requires_terminal_success_and_exact_owner(tmp_path, case):
    visible = case != "not-attached"

    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(
        manager, tmp_path, bindings={"shared-allocation-id": "shared-private"}
    )
    manager._vm_ha_effect_spec = _ha_spec()
    effect = "attach-shared-allocation-active"
    before = {
        "members": [
            {
                "instance_name": "gateway-0",
                "compute_id": "vm-0",
                "compute_revision": "7",
                "network_interface_name": "eth0",
                "aliases": [],
                "present": True,
            }
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": None,
            "present": True,
            "resource_revision": "4",
        },
    }
    journal.begin(
        effect,
        observation=before,
        permitted_paths=manager._vm_ha_effect_permitted_paths(effect, before),
    )
    journal.record_cloud_operation(effect, "accepted-alias")
    current = deepcopy(before)
    if visible:
        current["members"][0].update(aliases=["shared-private"], compute_revision="8")
        current["shared_allocation"].update(
            owner={"compute_id": "vm-0", "network_interface_name": "eth0"},
            resource_revision="5",
        )
    manager._stable_vm_ha_effect_observation = Mock(return_value=current)
    manager._get_client = Mock(return_value=cloud_client())

    instance_service = Mock()
    operation_service = _recovery_lookup(instance_service, "vm-0", "accepted-alias", case)
    allocation_service = Mock()
    allocation_service.get.return_value.wait.return_value = observed.allocation_message(
        id="shared-private",
        family="ipv4_private",
        subnet_id="subnet-1",
        state="ASSIGNED" if visible else "ALLOCATED",
        owner=("vm-0", "eth0") if visible else None,
    )
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=instance_service),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=allocation_service),
    ):

        def resume():
            manager._attach_vm_ha_shared_allocation_initially(
                allocation_id="shared-private",
                active_compute_id="vm-0",
                active_network_interface_name="eth0",
            )

        if case == "success":
            resume()
        else:
            with pytest.raises(RuntimeError, match=_recovery_failure(case)):
                resume()

    saved = journal.store.read(expected_project_id="project-1", expected_gateway_name="gateway")
    transaction = saved.transaction
    if case == "success":
        assert effect in transaction.completed_effects
        assert transaction.pending_effect is None
        assert transaction.accepted_cloud_operation_id is None
        assert transaction.observation == normalize_vm_ha_observation(current)
        assert manager._vm_ha_resource_binding("shared-allocation-owner-compute") == "vm-0"
        assert manager._vm_ha_resource_binding("shared-allocation-owner-nic") == "eth0"
    else:
        assert effect not in transaction.completed_effects
        assert transaction.pending_effect == effect
        assert transaction.accepted_cloud_operation_effect == effect
        assert transaction.accepted_cloud_operation_id == "accepted-alias"
        assert manager._vm_ha_resource_binding("shared-allocation-owner-compute") is None
    if case in {"success", "not-attached"}:
        assert allocation_service.get.call_args.args[0].id == "shared-private"
    operation_service.get.assert_called_once()
    assert operation_service.get.call_args.args[0].id == "accepted-alias"
    if case != "get-wrong-resource":
        assert operation_service.list.call_args.args[0].resource_id == "vm-0"
    instance_service.update.assert_not_called()


def test_vm_ha_attach_effect_rejects_an_extra_unrelated_alias(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(
        vm_mgr,
        tmp_path,
        bindings={"shared-allocation-id": "shared-private"},
    )
    vm_mgr._vm_ha_effect_spec = _ha_spec()
    vm_mgr._vm_ha_shared_allocation_id = "shared-private"
    before = {
        "members": [
            {
                "aliases": [],
                "compute_id": "compute-a",
                "compute_revision": "11",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "present": True,
            },
            {
                "aliases": [],
                "compute_id": "compute-b",
                "compute_revision": "12",
                "instance_name": "gateway-1",
                "network_interface_name": "eth0",
                "present": True,
            },
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": None,
            "present": True,
            "resource_revision": "5",
        },
    }
    after = deepcopy(before)
    after["members"][0]["aliases"] = ["shared-private", "foreign-alias"]
    after["members"][0]["compute_revision"] = "13"
    after["shared_allocation"]["owner"] = {
        "compute_id": "compute-a",
        "network_interface_name": "eth0",
    }
    after["shared_allocation"]["resource_revision"] = "6"

    with patch.object(
        vm_mgr,
        "_stable_vm_ha_effect_observation",
        side_effect=[before, after],
    ):
        vm_mgr._begin_vm_ha_effect("attach-shared-allocation-active")
        with pytest.raises(RuntimeError, match="unrelated alias"):
            vm_mgr._complete_vm_ha_effect("attach-shared-allocation-active")


@pytest.fixture
def ha_compute_creation(tmp_path):
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(
        vm_mgr,
        tmp_path,
        bindings={
            "disk:gateway-0": "disk-0",
            "primary-allocation:gateway-0:eth0": "primary-0",
            "public-allocation:gateway-0:eth0": "public-0",
            "shared-allocation-id": "shared-private",
        },
    )
    vm_mgr._vm_ha_effect_spec = _ha_spec()
    before = {
        "members": [
            {"instance_name": "gateway-0", "present": False},
            {"instance_name": "gateway-1", "present": False},
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "present": True,
            "private_subnet_id": "subnet-1",
        },
    }
    after = deepcopy(before)
    after["members"][0] = {
        "aliases": [],
        "boot_disk_id": "disk-0",
        "compute_id": "compute-0",
        "compute_revision": "11",
        "instance_name": "gateway-0",
        "network_interface_name": "eth0",
        "parent_id": "project-1",
        "present": True,
        "primary_allocation_id": "primary-0",
        "public_allocation_id": "public-0",
        "public_ip": "203.0.113.10",
        "state": "RUNNING",
        "subnet_id": "subnet-1",
    }
    return vm_mgr, before, after


@pytest.mark.parametrize(
    ("changed_field", "changed_value"),
    (
        (None, None),
        ("aliases", ["foreign-alias"]),
        ("boot_disk_id", "foreign-disk"),
        ("primary_allocation_id", "foreign-primary"),
        ("public_allocation_id", "foreign-public"),
        ("subnet_id", "foreign-subnet"),
    ),
)
def test_vm_ha_compute_effect_validates_exact_create_footprint(
    ha_compute_creation, changed_field: str | None, changed_value: object
) -> None:
    vm_mgr, before, after = ha_compute_creation
    if changed_field is not None:
        after["members"][0][changed_field] = changed_value

    with patch.object(
        vm_mgr,
        "_stable_vm_ha_effect_observation",
        side_effect=[before, after],
    ):
        vm_mgr._begin_vm_ha_effect("provision-gateway-0-compute")
        if changed_field is None:
            vm_mgr._complete_vm_ha_effect("provision-gateway-0-compute")
        else:
            with pytest.raises(RuntimeError, match="Compute create footprint"):
                vm_mgr._complete_vm_ha_effect("provision-gateway-0-compute")


@pytest.mark.parametrize("drift", [None, "compute_id", "public_allocation_id"])
@pytest.mark.parametrize("history", [False, True])
def test_resume_accepted_compute_after_its_public_ip_is_attached(
    ha_compute_creation, drift, history
):
    manager, before, after = ha_compute_creation
    if drift:
        after["members"][0][drift] = "foreign"
    journal = manager._vm_ha_journal
    effect = "provision-gateway-0-compute"
    journal.begin(
        effect,
        observation=before,
        permitted_paths=manager._vm_ha_effect_permitted_paths(effect, before),
    )
    journal.record_cloud_operation(effect, "cloud-operation")
    accepted = SimpleNamespace(
        id="cloud-operation",
        resource_id="compute-0",
        done=lambda: True,
        successful=lambda: True,
        sync_wait=Mock(),
    )
    service = Mock()
    service.get.return_value.wait.return_value = accepted
    if history:
        from google.protobuf.any_pb2 import Any
        from tests.unit.test_vm_ha_cloud import _request_error

        service.get.return_value.wait.side_effect = _request_error(StatusCode.UNIMPLEMENTED)
        service.list.return_value.wait.return_value = SimpleNamespace(
            operations=[
                SimpleNamespace(
                    id="cloud-operation",
                    resource_id="compute-0",
                    status=SimpleNamespace(code=0),
                    request=Any(),
                    HasField=lambda key: key == "status",
                )
            ],
            next_page_token="",
        )
    cloud = cloud_client()
    manager._get_client = Mock(return_value=cloud)
    compute_service = Mock(operation_service=Mock(return_value=service))
    manager._instance_exists = Mock(return_value=True)
    visible = SimpleNamespace(id="compute-0")
    manager._get_ha_instance_by_name = Mock(return_value=visible)
    manager._get_vm_by_name = Mock(return_value=visible)
    manager.get_vm_public_ip = Mock(return_value="203.0.113.10")
    manager._ensure_boot_disk = Mock(side_effect=AssertionError("replayed disk prerequisite"))
    manager._ensure_instance_allocations = Mock(side_effect=AssertionError("IP already attached"))
    manager._create_instance_with_fallback = Mock(side_effect=AssertionError("duplicate create"))
    manager._stable_vm_ha_effect_observation = Mock(return_value=after)
    provisioning = SimpleNamespace(num_nics=1, subnet_id="subnet-1", security_group_ids=[])
    ips = {}
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=compute_service),
        patch(
            "nebius_vpngw.deploy.security_groups.capture",
            return_value=[SimpleNamespace(subnet_id="subnet-1", explicit_ids=())],
        ),
    ):
        args = (cloud, cloud, _ha_spec(), 0, False, provisioning, {}, ips)
        if drift:
            with pytest.raises(
                RuntimeError, match="Compute create footprint|Compute operation history"
            ):
                manager._provision_instance(*args)
            assert journal.state.transaction.accepted_cloud_operation_id == "cloud-operation"
        else:
            manager._provision_instance(*args)
            assert manager._vm_ha_resource_binding("compute:gateway-0") == "compute-0"
            assert effect in journal.state.transaction.completed_effects
            assert ips == {"gateway-0": "203.0.113.10"}
    assert service.get.call_args.args[0].id == "cloud-operation"
    service.get.assert_called_once()


@pytest.mark.parametrize("returned_id", ["cloud-operation", "other-operation", ""])
def test_vm_ha_accepted_compute_operation_uses_instance_service_lookup(
    tmp_path, returned_id
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(vm_mgr, tmp_path)
    vm_mgr._vm_ha_effect_spec = _ha_spec()
    effect = "provision-gateway-0-compute"
    observation = {
        "members": [
            {"instance_name": "gateway-0", "present": False},
            {"instance_name": "gateway-1", "present": False},
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }
    journal.begin(
        effect,
        observation=observation,
        permitted_paths=vm_mgr._vm_ha_effect_permitted_paths(effect, observation),
    )
    journal.record_cloud_operation(effect, "cloud-operation")
    accepted = SimpleNamespace(
        id=returned_id,
        resource_id="compute-0",
        sync_wait=Mock(),
        done=lambda: True,
        successful=Mock(return_value=True),
    )
    request = Mock(wait=Mock(return_value=accepted))
    operation_service = Mock(get=Mock(return_value=request))
    instance_service = Mock(operation_service=Mock(return_value=operation_service))
    vm_mgr._get_client = Mock(return_value=cloud_client())

    with (
        patch.object(vm_mgr, "_stable_vm_ha_effect_observation", return_value=observation),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=instance_service,
        ),
    ):
        if returned_id != "cloud-operation":
            message = (
                "operation identity changed" if returned_id else "operation identity is missing"
            )
            with pytest.raises(RuntimeError, match=message):
                vm_mgr._begin_vm_ha_effect(effect)
            assert journal.state.transaction.accepted_cloud_operation_id == "cloud-operation"
            accepted.sync_wait.assert_not_called()
            instance_service.create.assert_not_called()
            return
        vm_mgr._begin_vm_ha_effect(effect)

    instance_service.operation_service.assert_called_once_with()
    operation_service.get.assert_called_once()
    accepted.sync_wait.assert_called_once()
    assert vm_mgr._vm_ha_accepted_resource_ids[effect] == "compute-0"


def test_wait_vm_ha_operation_uses_sdk_poll_kwargs_without_duplicates() -> None:
    from nebius.aio.operation import Operation
    from nebius.api.nebius.common.v1 import Operation as OperationMessage

    observed: dict[str, object] = {}

    async def update_internal(**kwargs) -> None:
        kwargs.pop("request_deadline", None)
        kwargs.pop("authorization_deadline", None)
        observed.update(kwargs)

    class SynchronousChannel:
        @staticmethod
        def parent_id():
            return None

        @staticmethod
        def run_sync(coroutine, _timeout):
            return asyncio.run(coroutine)

    operation = Operation(
        "nebius.compute.v1.InstanceService.Update",
        SynchronousChannel(),  # type: ignore[arg-type]
        OperationMessage(id="operation-test"),
    )
    operation.done = MagicMock(side_effect=[False, False, False, True])  # type: ignore[method-assign]
    operation.update = update_internal  # type: ignore[method-assign]

    with patch(
        "nebius_vpngw.deploy.vm_ha_cloud.VM_HA_OPERATION_POLL_INTERVAL_SECONDS",
        1e-6,
    ):
        wait_vm_ha_operation(issued(operation, "UpdateInstanceRequest"))

    assert observed == {
        "auth_timeout": 30.0,
        "per_retry_timeout": 10.0,
        "retries": 3,
        "timeout": 30.0,
    }


def test_vm_ha_observation_requests_use_the_bounded_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    instance = observed.instance_message(id="compute-0", name="gateway-0")
    instance_request = MagicMock(wait=MagicMock(return_value=instance))
    instance_service = MagicMock(get_by_name=MagicMock(return_value=instance_request))
    route_request = MagicMock(
        wait=MagicMock(return_value=SimpleNamespace(items=[], next_page_token=""))
    )
    subnet_service = MagicMock(list_by_network=MagicMock(return_value=route_request))
    allocation_service = MagicMock()
    allocation_service.get_by_name.side_effect = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.NOT_FOUND)
    )

    with (
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=instance_service,
        ),
        patch.object(
            vm_mgr,
            "get_ha_instance",
            return_value=observed.instance(id="compute-0", name="gateway-0"),
        ),
    ):
        vm_mgr._get_ha_instance_by_name(cloud_client(), "gateway-0")

    with (
        patch.object(
            vm_mgr,
            "_resolve_gateway_network",
            return_value=(object(), "network-1", "network"),
        ),
        # The target listing goes through nebius.vpc.list_subnets_on, which
        # builds its own SubnetServiceClient from the SDK.
        patch("nebius.api.nebius.vpc.v1.SubnetServiceClient", return_value=subnet_service),
        patch(
            "nebius_vpngw.deploy.route_manager.RouteManager.resolve_vm_ha_route_targets",
            return_value=(),
        ),
    ):
        vm_mgr._resolve_vm_ha_route_targets(cloud_client(), _ha_spec(), ["10.0.0.0/8"])

    assert (
        vm_mgr._find_ha_allocation_by_name(
            _allocation_cloud(monkeypatch, allocation_service), "missing"
        )
        is None
    )

    expected = {
        "auth_timeout": 30.0,
        "per_retry_timeout": 10.0,
        "retries": 3,
        "timeout": 30.0,
    }
    assert instance_service.get_by_name.call_args.kwargs == expected
    assert subnet_service.list_by_network.call_args.kwargs == expected
    assert allocation_service.get_by_name.call_args.kwargs == expected


def test_vm_ha_operation_sync_propagates_failure() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    operation = SimpleNamespace(
        id="operation-1", sync_wait=MagicMock(side_effect=OSError("operation failed"))
    )

    with pytest.raises(OperationUnavailable) as raised:
        vm_mgr._sync_vm_ha_operation(issued(operation))
    assert isinstance(raised.value.__cause__, OSError)


@pytest.mark.parametrize(
    ("success", "resource_id", "message"),
    [(False, "compute-0", "did not succeed"), (True, "", "no resource identity")],
)
def test_vm_ha_incomplete_receipt_stays_pending(tmp_path, success, resource_id, message):
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    effect = "provision-gateway-0-compute"
    journal.begin(effect, observation={}, permitted_paths=())

    def check_recorded(**kwargs):
        assert journal.state.transaction.accepted_cloud_operation_id == "operation-id"

    operation = SimpleNamespace(
        id="operation-id",
        resource_id=resource_id,
        done=lambda: True,
        successful=lambda: success,
        sync_wait=check_recorded,
    )
    with pytest.raises(RuntimeError, match=message):
        manager._sync_vm_ha_operation(issued(operation, "CreateInstanceRequest"))
    assert journal.state.transaction.accepted_cloud_operation_id == "operation-id"
    assert effect not in manager._vm_ha_accepted_resource_ids


@pytest.mark.parametrize(
    "request_name", ["UpdateInstanceRequest", "DeleteInstanceRequest", "DeleteDiskRequest"]
)
def test_initial_vm_ha_write_rejects_another_resource(tmp_path, request_name):
    manager = VMManager(project_id="project-1", region="eu-north1")
    journal = _install_vm_ha_journal(manager, tmp_path)
    effect = (
        "attach-shared-allocation-active"
        if request_name == "UpdateInstanceRequest"
        else (
            "replace-failed-gateway-1-delete-compute"
            if request_name == "DeleteInstanceRequest"
            else "replace-failed-gateway-1-delete-boot-disk"
        )
    )
    journal.begin(effect, observation={}, permitted_paths=())
    operation = issued(
        SimpleNamespace(
            id="operation-1",
            resource_id="foreign",
            done=lambda: True,
            successful=lambda: True,
            sync_wait=Mock(),
        ),
        request_name,
    )

    with pytest.raises(OperationIdentityError, match="resource identity changed"):
        manager._sync_vm_ha_operation(operation, target_id="approved")

    assert journal.state.transaction.accepted_cloud_operation_id == "operation-1"
    assert effect not in manager._vm_ha_accepted_resource_ids


def test_build_vm_ha_runtime_binding_rereads_exact_active_owner() -> None:
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=_runtime_credentials(),
    )
    vm_mgr._vm_ha_shared_allocation_id = "shared-private"
    vm_mgr._vm_ha_route_targets = _route_targets()
    allocation = observed.allocation(
        id="shared-private",
        family="ipv4_private",
        state="ASSIGNED",
        owner=("compute-a", "eth0"),
    )

    def instance(name: str) -> ObservedInstance:
        suffix = "a" if name.endswith("-0") else "b"
        return observed.instance(
            id=f"compute-{suffix}",
            name=name,
            interfaces=(
                observed.nic(
                    allocation_id=f"primary-{suffix}",
                    address=f"10.0.0.{10 if suffix == 'a' else 11}/32",
                    aliases=("shared-private",) if suffix == "a" else (),
                ),
            ),
        )

    with (
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(
            vm_mgr, "_get_ha_instance_by_name", side_effect=lambda _, name: instance(name)
        ),
    ):
        binding = vm_mgr._build_vm_ha_runtime_binding(cloud_client(), _ha_spec())

    assert binding.shared_allocation_id == "shared-private"
    assert [node.compute_id for node in binding.nodes] == ["compute-a", "compute-b"]
    assert [node.peer_endpoint for node in binding.nodes] == ["10.0.0.10:9443", "10.0.0.11:9443"]


def test_build_vm_ha_runtime_binding_rejects_non_active_owner() -> None:
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=_runtime_credentials(),
    )
    vm_mgr._vm_ha_shared_allocation_id = "shared-private"
    vm_mgr._vm_ha_route_targets = _route_targets()
    allocation = observed.allocation(
        id="shared-private",
        family="ipv4_private",
        state="ASSIGNED",
        owner=("compute-b", "eth0"),
    )

    def instance(name: str) -> ObservedInstance:
        suffix = "a" if name.endswith("-0") else "b"
        return observed.instance(
            id=f"compute-{suffix}",
            name=name,
            interfaces=(
                observed.nic(
                    allocation_id=f"primary-{suffix}",
                    address="10.0.0.10/32",
                    aliases=("shared-private",) if suffix == "a" else (),
                ),
            ),
        )

    with (
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(
            vm_mgr, "_get_ha_instance_by_name", side_effect=lambda _, name: instance(name)
        ),
        pytest.raises(RuntimeError, match="owner does not match the exact member NIC"),
    ):
        vm_mgr._build_vm_ha_runtime_binding(cloud_client(), _ha_spec())


def test_build_vm_ha_runtime_binding_rejects_conflicting_passive_compute_owner() -> None:
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=_runtime_credentials(),
    )
    vm_mgr._vm_ha_shared_allocation_id = "shared-private"
    vm_mgr._vm_ha_route_targets = _route_targets()
    allocation = observed.allocation(
        id="shared-private",
        family="ipv4_private",
        state="ASSIGNED",
        owner=("compute-a", "eth0"),
    )

    def instance(name: str) -> ObservedInstance:
        suffix = "a" if name.endswith("-0") else "b"
        return observed.instance(
            id=f"compute-{suffix}",
            name=name,
            interfaces=(
                observed.nic(
                    allocation_id=f"primary-{suffix}",
                    address="10.0.0.10/32",
                    aliases=("shared-private",),
                ),
            ),
        )

    with (
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(
            vm_mgr, "_get_ha_instance_by_name", side_effect=lambda _, name: instance(name)
        ),
        pytest.raises(RuntimeError, match="passive Compute NIC conflicts"),
    ):
        vm_mgr._build_vm_ha_runtime_binding(cloud_client(), _ha_spec())


def test_initial_vm_ha_attachment_rejects_existing_passive_owner_without_mutation() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    allocation = observed.allocation(
        id="shared-private",
        family="ipv4_private",
        state="ASSIGNED",
        owner=("compute-b", "eth0"),
    )
    setter = MagicMock()

    with (
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(vm_mgr, "set_ha_private_alias", setter),
        pytest.raises(RuntimeError, match="outside configured active"),
    ):
        vm_mgr._attach_vm_ha_shared_allocation_initially(
            allocation_id="shared-private",
            active_compute_id="compute-a",
            active_network_interface_name="eth0",
        )

    setter.assert_not_called()


def test_managed_reapply_retains_exact_promoted_owner_without_mutation(tmp_path) -> None:
    vm_mgr = VMManager(
        project_id="project-1",
        region="eu-north1",
        vm_ha_credentials=_runtime_credentials(),
    )
    members = (
        VMHALifecycleMember(
            0,
            "gateway-0",
            "node-a",
            "active",
            "compute-a",
            "eth0",
            "203.0.113.10",
            "11",
            "disk-a",
            "subnet-1",
            "primary-a",
            "public-a",
        ),
        VMHALifecycleMember(
            1,
            "gateway-1",
            "node-b",
            "passive",
            "compute-b",
            "eth0",
            "203.0.113.11",
            "12",
            "disk-b",
            "subnet-1",
            "primary-b",
            "public-b",
            ("shared-private",),
        ),
    )
    observation: dict[str, object] = {
        "members": [
            {
                "aliases": [],
                "boot_disk_id": "disk-a",
                "compute_id": "compute-a",
                "compute_revision": "11",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "parent_id": "project-1",
                "present": True,
                "primary_allocation_id": "primary-a",
                "public_allocation_id": "public-a",
                "public_ip": "203.0.113.10",
                "subnet_id": "subnet-1",
            },
            {
                "aliases": ["shared-private"],
                "boot_disk_id": "disk-b",
                "compute_id": "compute-b",
                "compute_revision": "13",
                "instance_name": "gateway-1",
                "network_interface_name": "eth0",
                "parent_id": "project-1",
                "present": True,
                "primary_allocation_id": "primary-b",
                "public_allocation_id": "public-b",
                "public_ip": "203.0.113.11",
                "subnet_id": "subnet-1",
            },
        ],
        "project_id": "project-1",
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "allocation_name": "gateway-cluster-shared-private-ip",
            "owner": {
                "compute_id": "compute-b",
                "network_interface_name": "eth0",
            },
            "parent_id": "project-1",
            "present": True,
            "private_subnet_id": "subnet-1",
            "public_shape_present": False,
            "resource_revision": "8",
        },
    }
    bindings = vm_mgr._observation_resource_bindings(observation)
    state = VMHALifecycleState(
        status=VMHALifecycleStatus.PROVISIONING,
        project_id="project-1",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_id="shared-private",
        allocation_name="gateway-cluster-shared-private-ip",
        members=members,
        route_runtime_id="route-runtime",
        route_targets=vm_mgr._serialized_route_targets(_route_targets()),
        transaction=VMHAMigrationTransaction(
            operation_id="managed-reapply",
            approval_kind="migration",
            approval_digest="a" * 64,
            desired_state_digest="b" * 64,
            current_state_digest="c" * 64,
            checkpoint="approved-intent",
            pending_effect=None,
            completed_effects=(),
            resource_bindings=tuple(sorted(bindings.items())),
            revision=1,
            predecessor_sha256="d" * 64,
            observation=normalize_vm_ha_observation(observation),
        ),
    )
    config_path = tmp_path / "gateway.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    store = VMHALifecycleStore(config_path)
    store.write_verified(state)
    journal = VMHALifecycleJournal(store, state)
    vm_mgr.set_vm_ha_lifecycle_journal(journal)
    vm_mgr._vm_ha_effect_spec = _ha_spec()
    allocation = observed.allocation(
        id="shared-private",
        family="ipv4_private",
        state="ASSIGNED",
        owner=("compute-b", "eth0"),
    )
    setter = MagicMock()

    with (
        patch.object(
            vm_mgr,
            "observe_vm_ha_migration_state",
            return_value=deepcopy(observation),
        ),
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(vm_mgr, "set_ha_private_alias", setter),
    ):
        vm_mgr._attach_vm_ha_shared_allocation_initially(
            allocation_id="shared-private",
            active_compute_id="compute-a",
            active_network_interface_name="eth0",
        )

    setter.assert_not_called()
    assert journal.state.transaction is not None
    assert "attach-shared-allocation-active" in journal.state.transaction.completed_effects
    assert (
        dict(journal.state.transaction.resource_bindings)["shared-allocation-owner-compute"]
        == "compute-b"
    )

    vm_mgr._vm_ha_shared_allocation_id = "shared-private"
    vm_mgr._vm_ha_route_targets = _route_targets()

    def instance(name: str) -> ObservedInstance:
        suffix = "a" if name.endswith("-0") else "b"
        return observed.instance(
            id=f"compute-{suffix}",
            name=name,
            interfaces=(
                observed.nic(
                    address=f"10.0.0.{10 if suffix == 'a' else 11}/32",
                    aliases=("shared-private",) if suffix == "b" else (),
                ),
            ),
        )

    with (
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(
            vm_mgr,
            "_get_ha_instance_by_name",
            side_effect=lambda _, name: instance(name),
        ),
    ):
        binding = vm_mgr._build_vm_ha_runtime_binding(cloud_client(), _ha_spec())

    assert [node.compute_id for node in binding.nodes] == ["compute-a", "compute-b"]

    journal.state = replace(journal.state, status=VMHALifecycleStatus.ACTIVATING)
    with (
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(
            vm_mgr,
            "_get_ha_instance_by_name",
            side_effect=lambda _, name: instance(name),
        ),
    ):
        resumed_binding = vm_mgr._build_vm_ha_runtime_binding(cloud_client(), _ha_spec())

    assert [node.compute_id for node in resumed_binding.nodes] == ["compute-a", "compute-b"]

    journal.state = replace(journal.state, status=VMHALifecycleStatus.ACTIVE)
    with (
        patch.object(vm_mgr, "get_ha_allocation", return_value=allocation),
        patch.object(
            vm_mgr,
            "_get_ha_instance_by_name",
            side_effect=lambda _, name: instance(name),
        ),
        pytest.raises(RuntimeError, match="not exact on configured active"),
    ):
        vm_mgr._build_vm_ha_runtime_binding(cloud_client(), _ha_spec())


def test_vm_ha_instance_allocations_use_independent_primary_ids() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    vm_mgr._vm_ha_shared_allocation_id = "shared-private"
    provisioning = VMProvisioningConfig(
        subnet_id="subnet-1",
        num_nics=1,
        platform="cpu-d3",
        preset=None,
        boot_image="image",
        disk_gb=20,
        disk_type="network-ssd",
        disk_block_bytes=4096,
        cloud_init="",
    )

    with (
        patch.object(vm_mgr, "get_allocation_ip", return_value=None) as get_allocation_ip,
        patch.object(
            vm_mgr,
            "_ensure_public_allocation",
            return_value=("public", SimpleNamespace(id="public-allocation")),
        ),
        patch.object(
            vm_mgr,
            "_ensure_private_allocation",
            side_effect=[
                ("gateway-0-eth0-private-ip", SimpleNamespace(id="private-0")),
                ("gateway-1-eth0-private-ip", SimpleNamespace(id="private-1")),
            ],
        ) as per_node_private,
    ):
        vm_mgr._ensure_instance_allocations(
            cloud_client(), _ha_spec(), "gateway-0", 0, provisioning, [], {}
        )
        vm_mgr._ensure_instance_allocations(
            cloud_client(), _ha_spec(), "gateway-1", 1, provisioning, [], {}
        )

    assert vm_mgr._private_alloc_ids == {
        "gateway-0": ["private-0"],
        "gateway-1": ["private-1"],
    }
    assert per_node_private.call_count == 2
    assert get_allocation_ip.call_count == 2


def test_vm_ha_ensure_group_returns_binding_only_after_attachment_and_reread(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)
    spec = _ha_spec()
    provisioning = VMProvisioningConfig(
        subnet_id="subnet-1",
        num_nics=1,
        platform="cpu-d3",
        preset=None,
        boot_image="ubuntu",
        disk_gb=20,
        disk_type="NETWORK_SSD",
        disk_block_bytes=4096,
        cloud_init="#cloud-config\n",
    )
    active = observed.instance(id="compute-a")
    binding = SimpleNamespace(
        route_runtime_id="route-runtime",
        nebius_service_account_id="service-account-a",
        nebius_authorized_key_id="authorized-key-a",
        nodes=(
            SimpleNamespace(node_id="node-a", nebius_credentials_sha256="d" * 64),
            SimpleNamespace(node_id="node-b", nebius_credentials_sha256="d" * 64),
        ),
    )

    with (
        patch.object(vm_mgr, "_verify_vm_ha_transaction_preconditions"),
        patch.object(vm_mgr, "_begin_vm_ha_effect"),
        patch.object(vm_mgr, "_complete_vm_ha_effect"),
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(vm_mgr, "_optional_cloud", return_value=object()),
        patch.object(vm_mgr, "_discover_vm_ha_members", return_value={}),
        patch.object(vm_mgr, "verify_vm_ha_existing_identities"),
        patch.object(
            vm_mgr,
            "_prepare_gateway_ssh_enrollment_cloud_inits",
            return_value={"gateway-0": "cloud-0", "gateway-1": "cloud-1"},
        ),
        patch.object(vm_mgr, "_build_vm_provisioning_config", return_value=provisioning),
        patch.object(
            vm_mgr,
            "_ensure_vm_ha_shared_allocation",
            side_effect=lambda *_: setattr(vm_mgr, "_vm_ha_shared_allocation_id", "shared-private"),
        ) as ensure_shared,
        patch.object(vm_mgr, "_instance_exists", return_value=False),
        patch.object(vm_mgr, "_resolve_vm_ha_route_targets", return_value=_route_targets()),
        patch.object(vm_mgr, "_provision_instance") as provision,
        patch.object(vm_mgr, "_get_ha_instance_by_name", return_value=active),
        patch.object(vm_mgr, "_attach_vm_ha_shared_allocation_initially") as attach,
        patch.object(vm_mgr, "_build_vm_ha_runtime_binding", return_value=binding) as reread,
    ):
        result = vm_mgr.ensure_group(spec, local_prefixes=["10.0.0.0/8"])

    assert isinstance(result, VMProvisioningResult)
    assert result.vm_ha_runtime_binding is binding
    ensure_shared.assert_called_once()
    assert provision.call_count == 2
    attach.assert_called_once_with(
        allocation_id="shared-private",
        active_compute_id="compute-a",
        active_network_interface_name="eth0",
    )
    reread.assert_called_once()


def test_vm_ha_attachment_failure_emits_no_runtime_binding(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)
    active = observed.instance(id="compute-a")

    with (
        patch.object(vm_mgr, "_verify_vm_ha_transaction_preconditions"),
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(vm_mgr, "_optional_cloud", return_value=object()),
        patch.object(vm_mgr, "_discover_existing_instances", return_value=[]),
        patch.object(
            vm_mgr,
            "_build_vm_provisioning_config",
            return_value=SimpleNamespace(subnet_id="subnet-1"),
        ),
        patch.object(
            vm_mgr,
            "_ensure_vm_ha_shared_allocation",
            side_effect=lambda *_: setattr(vm_mgr, "_vm_ha_shared_allocation_id", "shared-private"),
        ),
        patch.object(vm_mgr, "_instance_exists", return_value=False),
        patch.object(vm_mgr, "_provision_instance"),
        patch.object(vm_mgr, "_get_ha_instance_by_name", return_value=active),
        patch.object(
            vm_mgr,
            "_attach_vm_ha_shared_allocation_initially",
            side_effect=OSError("attach failed"),
        ),
        patch.object(vm_mgr, "_build_vm_ha_runtime_binding") as binding,
        pytest.raises(RuntimeError, match="failed closed"),
    ):
        vm_mgr.ensure_group(_ha_spec())

    binding.assert_not_called()
    assert vm_mgr._vm_ha_shared_allocation_id is None


def test_explicit_vm_ha_rejects_scaffold_fallback(tmp_path) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    _install_vm_ha_journal(vm_mgr, tmp_path)

    with (
        patch.object(vm_mgr, "_verify_vm_ha_transaction_preconditions"),
        patch.object(vm_mgr, "_get_client", return_value=None),
        pytest.raises(RuntimeError, match="failed closed"),
    ):
        vm_mgr.ensure_group(_ha_spec())


def test_omitted_vm_ha_preserves_scaffold_return_shape() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None

    with patch.object(vm_mgr, "_get_client", return_value=None):
        result = vm_mgr.ensure_group(spec)

    assert result == {}
    assert type(result) is dict


class _Waitable:
    def __init__(self, value) -> None:
        self.value = value

    def wait(self):
        return self.value


class _FormerAllocationService:
    def __init__(self, allocations: list[object], current: object | None = None) -> None:
        self.allocations = allocations
        self.current = current if current is not None else (allocations[0] if allocations else None)
        self.list_requests: list[object] = []
        self.get_requests: list[object] = []

    def list(self, request):
        self.list_requests.append(request)
        return _Waitable(SimpleNamespace(items=self.allocations, next_page_token=""))

    def get(self, request):
        self.get_requests.append(request)
        return _Waitable(self.current)


def _former_allocation(
    *,
    owner_instance_id: str | None = "compute-0",
    owner_nic_name: str = "eth0",
    private: bool = True,
    alloc_id: str = "shared-private",
    name: str = "gateway-cluster-shared-private-ip",
):
    """The generated Allocation message the SDK fake returns."""
    return observed.allocation_message(
        id=alloc_id,
        name=name,
        family="ipv4_private" if private else "ipv4_public",
        subnet_id="subnet-1",
        state="ASSIGNED" if owner_instance_id is not None else "ALLOCATED",
        owner=(owner_instance_id, owner_nic_name) if owner_instance_id is not None else None,
    )


def _former_member(
    *,
    index: int,
    marker: str | None,
    allocation_id: str = "",
    alias_allocation_ids: tuple[str, ...] = (),
    compute_id: str | None = None,
    legacy_signature: bool = False,
) -> ObservedInstance:
    name = f"gateway-{index}"
    return observed.instance(
        id=compute_id or f"compute-{index}",
        name=name,
        user_data=(
            f"#cloud-config\n# nebius-vpngw-vm-ha-provisioning-v1: {marker}\n"
            if marker is not None
            else (
                "#cloud-config\n"
                "write_files:\n"
                "  - path: /etc/ssh/ssh_host_vpngw_key\n"
                "    content: fixture\n"
                "            HostKey /etc/ssh/ssh_host_vpngw_key\n"
                if legacy_signature
                else "#cloud-config\n"
            )
        ),
        interfaces=(
            observed.nic(
                allocation_id=allocation_id,
                aliases=alias_allocation_ids,
                public_address=f"203.0.113.{10 + index}/32",
            ),
        ),
    )


def _legacy_identity(index: int) -> LegacyVMHAIdentity:
    nodes = (
        ("node-active", "active", "compute-0", "eth0"),
        ("node-passive", "passive", "compute-1", "eth0"),
    )
    return LegacyVMHAIdentity(
        instance_name=f"gateway-{index}",
        cluster_id="cluster",
        allocation_id="shared-private",
        instance_index=index,
        node_id=nodes[index][0],
        role=nodes[index][1],
        nodes=nodes,
    )


def _retained_lifecycle_state() -> VMHALifecycleState:
    return VMHALifecycleState(
        status=VMHALifecycleStatus.ACTIVE,
        project_id="project-1",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_id="shared-private",
        allocation_name="gateway-cluster-shared-private-ip",
        members=(
            VMHALifecycleMember(
                0,
                "gateway-0",
                "node-active",
                "active",
                "compute-0",
                "eth0",
                "203.0.113.10",
                "11",
                "disk-0",
                "subnet-1",
                "primary-0",
                "public-0",
                ("shared-private",),
            ),
            VMHALifecycleMember(
                1,
                "gateway-1",
                "node-passive",
                "passive",
                "compute-1",
                "eth0",
                "203.0.113.11",
                "12",
                "disk-1",
                "subnet-1",
                "primary-1",
                "public-1",
            ),
        ),
        route_runtime_id="route-runtime",
        route_targets=("route-table-1:10.0.0.0/8",),
        transaction=VMHAMigrationTransaction(
            operation_id="fixture-operation",
            approval_kind="migration",
            approval_digest="a" * 64,
            desired_state_digest="b" * 64,
            current_state_digest="c" * 64,
            checkpoint="fixture",
            pending_effect=None,
            completed_effects=(),
            resource_bindings=(("shared-allocation-id", "shared-private"),),
            revision=1,
            predecessor_sha256=None,
        ),
    )


def _former_identity_fixture():
    ha_spec = _ha_spec()
    markers = [render_provisioning_marker(ha_spec, index) for index in range(2)]
    ordinary_spec = _ha_spec()
    ordinary_spec.vm_ha = None
    ordinary_spec.instance_count = 1
    members = {
        f"gateway-{index}": _former_member(
            index=index,
            marker=markers[index],
            alias_allocation_ids=("shared-private",) if index == 0 else (),
        )
        for index in range(2)
    }
    allocation = _former_allocation()
    return ordinary_spec, members, allocation


def test_vm_ha_enrollment_cloud_init_persists_exact_member_identity() -> None:
    spec = _ha_spec()
    identity = SimpleNamespace(cloud_init_entries=lambda: "  - path: /etc/ssh/vpngw_host_key\n")
    base = "#cloud-config\nwrite_files:\n  - content: |\n            Port 22\n"
    marker = render_provisioning_marker(spec, 0)

    rendered = VMManager._render_gateway_ssh_enrollment_cloud_init(base, identity, marker)
    parsed = parse_provisioning_marker(observed.instance(user_data=rendered))

    assert parsed is not None
    assert parsed["cluster_id"] == "cluster"
    assert parsed["member"]["instance_name"] == "gateway-0"
    assert [member["instance_name"] for member in parsed["members"]] == [
        "gateway-0",
        "gateway-1",
    ]


def test_ordinary_enrollment_cloud_init_persists_the_prepinned_identity() -> None:
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    identity = SimpleNamespace(cloud_init_entries=lambda: "  - path: /etc/ssh/vpngw_host_key\n")
    policy = SimpleNamespace(identity_for=lambda hostname: identity)
    base = "#cloud-config\nwrite_files:\n  - content: |\n            Port 22\n"
    manager = VMManager(
        project_id="project-test",
        region="eu-west1",
        ssh_policy=policy,
    )

    with patch.object(manager, "_build_cloud_init", return_value=base):
        rendered = manager._prepare_gateway_ssh_enrollment_cloud_inits(
            spec,
            ["10.0.0.0/8"],
            existing_names=set(),
            recreate=False,
        )["gateway-0"]

    assert "  - path: /etc/ssh/vpngw_host_key\n" in rendered
    assert "            HostKey /etc/ssh/vpngw_host_key\n" in rendered
    assert "nebius-vpngw-vm-ha-provisioning" not in rendered


def test_product_cloud_init_recovers_exact_legacy_host_key_entry() -> None:
    private_key = b"legacy-private-host-key\n"
    encoded = base64.b64encode(private_key).decode("ascii")
    cloud_init = (
        "#cloud-config\n"
        "write_files:\n"
        f"  - path: {LEGACY_VM_HA_SSH_HOST_KEY_PATH}\n"
        '    permissions: "0600"\n'
        "    owner: root:root\n"
        "    encoding: b64\n"
        f"    content: {encoded}\n"
        "runcmd:\n"
        f"  - echo 'HostKey {LEGACY_VM_HA_SSH_HOST_KEY_PATH}'\n"
    )
    instance = observed.instance(user_data=cloud_init)

    assert recover_product_host_key(instance, path=LEGACY_VM_HA_SSH_HOST_KEY_PATH) == private_key


def test_product_cloud_init_recovery_rejects_duplicate_yaml_keys() -> None:
    path = LEGACY_VM_HA_SSH_HOST_KEY_PATH
    cloud_init = (
        "#cloud-config\n"
        "write_files: []\n"
        "write_files:\n"
        f"  - path: {path}\n"
        '    permissions: "0600"\n'
        "    owner: root:root\n"
        "    encoding: b64\n"
        "    content: Zml4dHVyZQ==\n"
        "runcmd:\n"
        f"  - echo 'HostKey {path}'\n"
    )
    instance = observed.instance(user_data=cloud_init)

    with pytest.raises(RuntimeError, match="duplicate key"):
        recover_product_host_key(instance, path=path)


def test_current_product_marker_binds_exact_compute_member_for_ssh_recovery() -> None:
    spec = _ha_spec()
    marker = render_provisioning_marker(spec, 0)
    cloud_init = f"#cloud-config\n# nebius-vpngw-vm-ha-provisioning-v1: {marker}\n"
    instance = observed.instance(
        id="compute-0",
        name="gateway-0",
        resource_version=7,
        user_data=cloud_init,
        interfaces=(observed.nic(public_address="203.0.113.10/32"),),
    )

    provenance = VMManager(
        project_id="project-1",
        region="eu-north1",
    )._validate_vm_ha_ssh_member_binding(
        name="gateway-0",
        vm_obj=instance,
        public_ip="203.0.113.10",
        spec=spec,
        lifecycle_snapshot=None,
    )

    assert provenance is FormerVMHAProvenance.CURRENT_MARKER

    # Retained upgrades need lifecycle identity even when a copied marker is valid.
    manager = VMManager(project_id="project-1", region="eu-north1")
    with pytest.raises(RuntimeError, match="hardened lifecycle"):
        manager._validate_vm_ha_ssh_member_binding(
            name="gateway-0",
            vm_obj=instance,
            public_ip="203.0.113.10",
            spec=spec,
            lifecycle_snapshot=None,
            require_lifecycle_identity=True,
        )
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus

    members = [
        SimpleNamespace(
            instance_name=f"gateway-{m.instance_index}",
            compute_id=f"compute-{m.instance_index}",
            public_ip=f"203.0.113.{10 + m.instance_index}",
            node_id=m.node_id,
            role=m.role.value,
        )
        for m in spec.vm_ha.members
    ]
    state = SimpleNamespace(
        status=VMHALifecycleStatus.ACTIVE,
        project_id="project-1",
        gateway_name="gateway",
        cluster_id=spec.vm_ha.cluster_id,
        members=members,
    )
    snapshot = SimpleNamespace(state=state)
    assert (
        manager._validate_vm_ha_ssh_member_binding(
            name="gateway-0",
            vm_obj=instance,
            public_ip="203.0.113.10",
            spec=spec,
            lifecycle_snapshot=snapshot,
            require_lifecycle_identity=True,
        )
        is FormerVMHAProvenance.CURRENT_MARKER
    )
    members[0].compute_id = "foreign-same-name"
    with pytest.raises(RuntimeError, match="lifecycle binding"):
        manager._validate_vm_ha_ssh_member_binding(
            name="gateway-0",
            vm_obj=instance,
            public_ip="203.0.113.10",
            spec=spec,
            lifecycle_snapshot=snapshot,
            require_lifecycle_identity=True,
        )


def test_vm_ha_ssh_compute_reread_uses_bounded_request_policy() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    response = observed.instance_message(id="compute-0", name="gateway-0", user_data="private")
    operation = SimpleNamespace(wait=MagicMock(return_value=response))
    service = SimpleNamespace(get=MagicMock(return_value=operation))

    with (
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
    ):
        result = vm_mgr._get_vm_by_id_for_vm_ha_preflight(cloud_client(), "compute-0")

    assert result == observations.instance(response)
    assert result.user_data is not None and result.user_data.reveal() == "private"
    assert service.get.call_args.kwargs == {
        "timeout": 10.0,
        "auth_timeout": 10.0,
        "per_retry_timeout": 10.0,
        "retries": 1,
    }


def test_malformed_compute_read_preserves_unknown_without_identity_drift():
    from nebius_vpngw.deploy.authority_observation import AuthorityUnavailable

    manager = VMManager(project_id="project-1", region="eu-north1")
    operation = SimpleNamespace(wait=MagicMock(return_value=SimpleNamespace(metadata=None)))
    service = SimpleNamespace(get=MagicMock(return_value=operation))
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        pytest.raises(AuthorityUnavailable) as caught,
    ):
        manager._get_vm_by_id_for_vm_ha_preflight(cloud_client(), "compute-0")
    assert caught.value.first.reasons == ("compute-response-incomplete",)
    assert not caught.value.retryable and operation.wait.call_count == 1


@pytest.mark.parametrize("revision", ["7", "8"])
def test_transient_reread_rechecks_exact_identity_before_admitting_ssh(revision):
    spec = _ha_spec()
    marker = render_provisioning_marker(spec, 0)
    fields = dict(
        id="compute-0",
        name="gateway-0",
        user_data=f"#cloud-config\n# nebius-vpngw-vm-ha-provisioning-v1: {marker}\n",
        interfaces=(observed.nic(public_address="203.0.113.10/32"),),
    )
    expected = observed.instance(resource_version=7, **fields)
    fresh = observed.instance_message(resource_version=int(revision), **fields)
    manager = VMManager(project_id="project-1", region="eu-north1")
    manager._vm_ha_ssh_preflight_snapshot = {"gateway-0": (expected, "203.0.113.10")}
    service = SimpleNamespace(
        get=MagicMock(
            return_value=SimpleNamespace(wait=MagicMock(side_effect=[TimeoutError(), fresh]))
        )
    )
    with (
        patch.object(manager, "_get_client", return_value=cloud_client()),
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
    ):
        check = manager.vm_ha_ssh_trust_bindings(spec, retained_hosts={"gateway-0"})["gateway-0"]
        if revision == "7":
            check()
        else:
            from nebius_vpngw.deploy.apply_diagnostics import SSHBootstrapConflict
            from nebius_vpngw.deploy.recovery import Invocation, advice

            policy = SimpleNamespace(assert_current=Mock())
            manager.set_ssh_policy(policy)
            policy.assert_current.side_effect = check
            with (
                patch("time.sleep"),
                patch("subprocess.run") as ssh,
                pytest.raises(SSHBootstrapConflict, match="evidence changed") as raised,
            ):
                manager.check_vm_health("gateway-0", "203.0.113.10")
            ssh.assert_not_called()
            report = advice(Invocation("apply", structured=True), raised.value)
            assert report.reason_code == "ssh-bootstrap-conflict"
            assert "gateway-0" not in str(raised.value)
    assert service.get.call_count == 2


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError("sensitive"), "compute-read-timeout"),
        (PermissionError("sensitive"), "compute-read-denied"),
        (RuntimeError("DEADLINE_EXCEEDED sensitive"), "compute-read-failed"),
        (None, "compute-response-empty"),
        *[
            (
                RequestError(SimpleNamespace(code=code)),  # type: ignore[arg-type]
                reason,
            )
            for code, reason in (
                (StatusCode.DEADLINE_EXCEEDED, "compute-read-timeout"),
                (StatusCode.UNAVAILABLE, "compute-read-unavailable"),
                (StatusCode.PERMISSION_DENIED, "compute-read-denied"),
                (StatusCode.UNAUTHENTICATED, "compute-read-unauthenticated"),
                (StatusCode.NOT_FOUND, "compute-not-found"),
            )
        ],
    ],
)
def test_ssh_compute_observation_failure_is_not_reported_as_identity_drift(error, reason):
    from nebius_vpngw.deploy.apply_diagnostics import first_failure
    from nebius_vpngw.deploy.apply_result import ApplyReport
    from nebius_vpngw.deploy.vm_ha_package import package_step

    manager = VMManager(project_id="project-1", region="eu-north1")
    operation = SimpleNamespace(wait=MagicMock(side_effect=error, return_value=None))
    service = SimpleNamespace(get=MagicMock(return_value=operation))
    with (
        patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service),
        pytest.raises(RuntimeError) as caught,
        package_step("package-admission"),
        package_step("inspect-predecessor"),
    ):
        manager._get_vm_by_id_for_vm_ha_preflight(cloud_client(), "compute-0")
        pytest.fail("Missing Compute authority must stop before SSH or guest work")

    failure = first_failure(caught.value)
    assert failure is not None
    assert failure.phase == "verify-ssh-authority"
    assert failure.predicate == "compute-observation-unavailable"
    assert failure.reasons == (reason,)
    if error is None or isinstance(error, TimeoutError):
        assert caught.value.__cause__ is error
    else:
        assert isinstance(caught.value.__cause__, NebiusReadUnavailable)
        assert caught.value.__cause__.__cause__ is error
    report = ApplyReport(started=True)
    report.failed(caught.value)
    assert report.mapping()["failure"] == failure.mapping()
    from nebius_vpngw import cli

    projected = cli._vm_ha_convergence_diagnostics(
        caught.value, cli._VMHAProgressPhase.EXECUTE_APPLY
    )
    assert "phase-verify-ssh-authority" in projected
    assert "predicate-compute-observation-unavailable" in projected
    assert reason in projected
    assert "identity changed" not in str(caught.value)
    assert "sensitive" not in str(caught.value) + str(report.mapping())
    attempts = 3 if reason in {"compute-read-timeout", "compute-read-unavailable"} else 1
    assert operation.wait.call_count == service.get.call_count == attempts
    assert all(call.args == () and call.kwargs == {} for call in operation.wait.call_args_list)


def test_retained_ordinary_members_are_adopted_from_exact_lifecycle_and_runtime_proof() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    lifecycle = _retained_lifecycle_state()
    allocation = _former_allocation()
    service = _FormerAllocationService([], current=allocation)
    members = {
        f"gateway-{index}": _former_member(
            index=index,
            marker=None,
            alias_allocation_ids=("shared-private",) if index == 0 else (),
        )
        for index in range(2)
    }
    identities = {f"gateway-{index}": _legacy_identity(index) for index in range(2)}

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        candidates = vm_mgr.discover_former_vm_ha_candidate_members(spec, lifecycle_state=lifecycle)
        discovered = vm_mgr.discover_former_vm_ha_members(
            spec,
            legacy_identities=identities,
            lifecycle_state=lifecycle,
        )
        vm_mgr.verify_former_vm_ha_member_snapshot(
            spec,
            discovered,
            legacy_identities=identities,
            lifecycle_state=lifecycle,
        )

    assert (
        candidates
        == discovered
        == {
            "gateway-0": "203.0.113.10",
            "gateway-1": "203.0.113.11",
        }
    )
    assert vm_mgr.former_vm_ha_candidate_provenance is FormerVMHAProvenance.LIFECYCLE_STATE
    assert service.list_requests == []
    assert len(service.get_requests) == 3


def test_retained_lifecycle_rejects_shared_allocation_as_primary_and_alias() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    lifecycle = _retained_lifecycle_state()
    service = _FormerAllocationService([], current=_former_allocation())
    members = {
        "gateway-0": _former_member(
            index=0,
            marker=None,
            allocation_id="shared-private",
            alias_allocation_ids=("shared-private",),
        ),
        "gateway-1": _former_member(index=1, marker=None),
    }
    identities = {f"gateway-{index}": _legacy_identity(index) for index in range(2)}

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        vm_mgr.discover_former_vm_ha_candidate_members(spec, lifecycle_state=lifecycle)
        with pytest.raises(RuntimeError, match="both primary and alias"):
            vm_mgr.discover_former_vm_ha_members(
                spec,
                legacy_identities=identities,
                lifecycle_state=lifecycle,
            )


def test_retained_lifecycle_compute_identity_mismatch_fails_closed() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    members = {f"gateway-{index}": _former_member(index=index, marker=None) for index in range(2)}
    members["gateway-1"] = _former_member(
        index=1,
        marker=None,
        compute_id="replacement-compute",
    )

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        pytest.raises(RuntimeError, match="lifecycle member identity changed"),
    ):
        vm_mgr.discover_former_vm_ha_candidate_members(
            spec, lifecycle_state=_retained_lifecycle_state()
        )


def test_removal_lifecycle_transition_rejects_stale_active_reversal() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    active = _retained_lifecycle_state()
    removing = active.with_status(VMHALifecycleStatus.REMOVAL_IN_PROGRESS)
    allocation = _former_allocation()
    service = _FormerAllocationService([], current=allocation)
    members = {
        f"gateway-{index}": _former_member(
            index=index,
            marker=None,
            alias_allocation_ids=("shared-private",) if index == 0 else (),
        )
        for index in range(2)
    }
    identities = {f"gateway-{index}": _legacy_identity(index) for index in range(2)}

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        candidates = vm_mgr.discover_former_vm_ha_candidate_members(
            spec,
            lifecycle_state=active,
        )
        discovered = vm_mgr.discover_former_vm_ha_members(
            spec,
            legacy_identities=identities,
            lifecycle_state=active,
        )
        vm_mgr.verify_former_vm_ha_member_snapshot(
            spec,
            discovered,
            lifecycle_state=removing,
        )
        with pytest.raises(RuntimeError, match="unavailable or stale"):
            vm_mgr.verify_former_vm_ha_member_snapshot(
                spec,
                discovered,
                legacy_identities=identities,
                lifecycle_state=active,
            )

    assert candidates == discovered
    assert service.list_requests == []
    assert len(service.get_requests) == 3


def test_ordinary_compute_without_ha_provenance_does_not_list_allocations() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    service = _FormerAllocationService([])

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            return_value=None,
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {}
    assert service.list_requests == []


def test_pre_marker_vm_ha_uses_exact_runtime_allocation_without_list_authority() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    allocation = _former_allocation()
    service = _FormerAllocationService([], current=allocation)
    members = {
        f"gateway-{index}": _former_member(
            index=index,
            marker=None,
            legacy_signature=True,
            allocation_id="shared-private" if index == 0 else "",
        )
        for index in range(2)
    }
    identities = {f"gateway-{index}": _legacy_identity(index) for index in range(2)}

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        candidates = vm_mgr.discover_former_vm_ha_candidate_members(spec)
        result = vm_mgr.discover_former_vm_ha_members(spec, legacy_identities=identities)
        vm_mgr.verify_former_vm_ha_member_snapshot(spec, result, legacy_identities=identities)

    assert candidates == {
        "gateway-0": "203.0.113.10",
        "gateway-1": "203.0.113.11",
    }
    assert result == candidates
    assert vm_mgr.former_vm_ha_candidate_provenance is FormerVMHAProvenance.LEGACY_RUNTIME
    assert service.list_requests == []
    assert len(service.get_requests) == 3


def test_unmarked_retained_vm_ha_uses_runtime_first_then_exact_allocation_get() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    allocation = _former_allocation()
    service = _FormerAllocationService([], current=allocation)
    members = {
        f"gateway-{index}": _former_member(
            index=index,
            marker=None,
            allocation_id="shared-private" if index == 0 else "",
        )
        for index in range(2)
    }
    identities = {f"gateway-{index}": _legacy_identity(index) for index in range(2)}

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        candidates = vm_mgr.discover_former_vm_ha_candidate_members(
            spec,
            allow_unmarked_runtime_probe=True,
        )
        discovered = vm_mgr.discover_former_vm_ha_members(
            spec,
            legacy_identities=identities,
        )
        vm_mgr.verify_former_vm_ha_member_snapshot(
            spec,
            discovered,
            legacy_identities=identities,
        )

    assert (
        candidates
        == discovered
        == {
            "gateway-0": "203.0.113.10",
            "gateway-1": "203.0.113.11",
        }
    )
    assert vm_mgr.former_vm_ha_candidate_provenance is None
    assert service.list_requests == []
    assert len(service.get_requests) == 3


def test_unmarked_two_ordinary_runtimes_need_no_vpc_read_or_teardown_evidence() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    service = _FormerAllocationService([])
    members = {f"gateway-{index}": _former_member(index=index, marker=None) for index in range(2)}
    identities = {f"gateway-{index}": None for index in range(2)}

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        candidates = vm_mgr.discover_former_vm_ha_candidate_members(
            spec,
            allow_unmarked_runtime_probe=True,
        )
        discovered = vm_mgr.discover_former_vm_ha_members(
            spec,
            legacy_identities=identities,
        )

    assert candidates == {
        "gateway-0": "203.0.113.10",
        "gateway-1": "203.0.113.11",
    }
    assert discovered == {}
    assert vm_mgr._former_vm_ha_snapshot is None
    assert vm_mgr._former_vm_ha_evidence is None
    assert service.list_requests == []
    assert service.get_requests == []


def test_unmarked_one_sided_runtime_ha_fails_closed_before_vpc_read() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    service = _FormerAllocationService([])
    members = {f"gateway-{index}": _former_member(index=index, marker=None) for index in range(2)}

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        vm_mgr.discover_former_vm_ha_candidate_members(
            spec,
            allow_unmarked_runtime_probe=True,
        )
        with pytest.raises(RuntimeError, match="partial or one-sided"):
            vm_mgr.discover_former_vm_ha_members(
                spec,
                legacy_identities={"gateway-0": _legacy_identity(0), "gateway-1": None},
            )

    assert service.list_requests == []
    assert service.get_requests == []


def test_pre_marker_vm_ha_requires_complete_exact_pinned_runtime_identity() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    members = {
        f"gateway-{index}": _former_member(
            index=index,
            marker=None,
            legacy_signature=True,
            allocation_id="shared-private" if index == 0 else "",
        )
        for index in range(2)
    }

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
    ):
        vm_mgr.discover_former_vm_ha_candidate_members(spec)
        with pytest.raises(RuntimeError, match="exact-pinned runtime inspection"):
            vm_mgr.discover_former_vm_ha_members(spec)


def test_partial_pre_marker_vm_ha_signature_fails_closed() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    members = {
        "gateway-0": _former_member(
            index=0,
            marker=None,
            legacy_signature=True,
            allocation_id="shared-private",
        ),
        "gateway-1": _former_member(index=1, marker=None),
    }

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        pytest.raises(RuntimeError, match="incomplete or mixed"),
    ):
        vm_mgr.discover_former_vm_ha_candidate_members(spec)


def test_name_collision_and_two_ordinary_vms_do_not_infer_former_vm_ha() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec = _ha_spec()
    spec.vm_ha = None
    spec.instance_count = 1
    allocation = _former_allocation()
    service = _FormerAllocationService([allocation])
    ordinary_members = {
        f"gateway-{index}": _former_member(
            index=index,
            marker=None,
            allocation_id="shared-private" if index == 0 else "",
        )
        for index in range(2)
    }

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: ordinary_members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {}
    assert vm_mgr._former_vm_ha_snapshot is None
    assert vm_mgr._former_vm_ha_evidence is None
    assert service.list_requests == []


def test_mismatched_member_marker_does_not_infer_former_vm_ha() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, allocation = _former_identity_fixture()
    service = _FormerAllocationService([allocation])
    mismatched = render_provisioning_marker(_ha_spec(), 1).replace(
        '"cluster_id":"cluster"', '"cluster_id":"other-cluster"'
    )
    members["gateway-1"] = _former_member(index=1, marker=mismatched)

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {}


def test_ambiguous_allocation_names_do_not_infer_former_vm_ha() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, allocation = _former_identity_fixture()
    other = _former_allocation(
        alloc_id="other-private",
        name="gateway-other-cluster-shared-private-ip",
    )
    service = _FormerAllocationService([allocation, other])

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {}


def test_incomplete_member_set_does_not_infer_former_vm_ha() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, allocation = _former_identity_fixture()
    service = _FormerAllocationService([allocation])

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members.get(name) if name == "gateway-0" else None,
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {}


@pytest.mark.parametrize(
    "allocation",
    [
        _former_allocation(owner_instance_id=None),
        _former_allocation(private=False),
        _former_allocation(owner_instance_id="unrelated-compute"),
    ],
    ids=("orphaned", "public", "unrelated-owner"),
)
def test_non_authoritative_allocation_evidence_remains_ordinary_non_ha(allocation) -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, _ = _former_identity_fixture()
    service = _FormerAllocationService([allocation])

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {}


def test_unattached_private_allocation_does_not_infer_former_vm_ha() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, allocation = _former_identity_fixture()
    members["gateway-0"] = _former_member(
        index=0,
        marker=render_provisioning_marker(_ha_spec(), 0),
    )
    service = _FormerAllocationService([allocation])

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {}


def test_former_vm_ha_discovery_requires_coherent_allocation_and_member_records() -> None:
    from nebius.api.nebius.vpc.v1 import ListAllocationsRequest

    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, allocation = _former_identity_fixture()
    service = _FormerAllocationService([allocation])

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert result == {
        "gateway-0": "203.0.113.10",
        "gateway-1": "203.0.113.11",
    }
    assert vm_mgr._former_vm_ha_snapshot is not None
    assert vm_mgr._former_vm_ha_evidence is not None
    assert vm_mgr._former_vm_ha_evidence.cluster_id == "cluster"
    assert vm_mgr._former_vm_ha_evidence.owner_instance_id == "compute-0"
    assert len(service.list_requests) == 1
    request = service.list_requests[0]
    assert isinstance(request, ListAllocationsRequest)
    assert request.parent_id == "project-1"
    assert request.page_size == 1000
    assert request.page_token == ""
    assert not hasattr(request, "metadata_filter")


def test_former_vm_ha_discovery_reads_later_allocation_pages() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, allocation = _former_identity_fixture()

    class PagedService(_FormerAllocationService):
        def list(self, request):
            self.list_requests.append(request)
            if not request.page_token:
                return _Waitable(SimpleNamespace(items=[], next_page_token="allocations-next"))
            return _Waitable(SimpleNamespace(items=[allocation], next_page_token=""))

    service = PagedService([allocation])

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        result = vm_mgr.discover_former_vm_ha_members(spec)

    assert sorted(result) == ["gateway-0", "gateway-1"]
    assert [request.page_token for request in service.list_requests] == [
        "",
        "allocations-next",
    ]


def test_former_vm_ha_identity_drift_blocks_teardown_after_classification() -> None:
    vm_mgr = VMManager(project_id="project-1", region="eu-north1")
    spec, members, allocation = _former_identity_fixture()
    service = _FormerAllocationService([allocation])
    current_members = dict(members)

    with (
        patch.object(vm_mgr, "_get_client", return_value=cloud_client()),
        patch.object(
            vm_mgr,
            "_get_vm_by_name_for_vm_ha_preflight",
            side_effect=lambda _, name: current_members[name],
        ),
        patch("nebius.api.nebius.vpc.v1.AllocationServiceClient", return_value=service),
    ):
        expected = vm_mgr.discover_former_vm_ha_members(spec)
        current_members["gateway-1"] = _former_member(
            index=1,
            marker=render_provisioning_marker(_ha_spec(), 1),
            compute_id="replacement-compute",
        )
        with pytest.raises(RuntimeError, match="evidence changed"):
            vm_mgr.verify_former_vm_ha_member_snapshot(spec, expected)


def test_retained_ordinary_origin_uses_current_product_host_key_path(monkeypatch):
    manager = VMManager(project_id="project-1", region="eu-north1")
    instance = object()
    manager._vm_ha_ssh_preflight_snapshot = {"gateway-0": (instance, "203.0.113.10")}
    check = MagicMock()
    manager._vm_ha_ssh_binding_assertions = {"gateway-0": check}
    monkeypatch.setattr(
        manager,
        "_validate_vm_ha_ssh_member_binding",
        lambda **_: FormerVMHAProvenance.LIFECYCLE_STATE,
    )
    recover = MagicMock(return_value=b"fixture-private-key")
    monkeypatch.setattr("nebius_vpngw.deploy.vm_manager.recover_product_host_key", recover)
    result = manager.recover_vm_ha_ssh_host_keys(frozenset({"gateway-0"}), spec=_ha_spec())
    recover.assert_called_once_with(instance, path="/etc/ssh/vpngw_host_key")
    assert result["gateway-0"].assert_current is check


@pytest.mark.parametrize("late", [False, True])
def test_member_discovery_shares_parent_observation_deadline(late):
    manager = VMManager(project_id="project-1", region="eu-north1")
    response = observed.instance_message(id="compute-0", name="gateway-0")
    now = [0.0]

    def wait():
        now[0] = 1.1 if late else 0.1
        return response

    service = SimpleNamespace(get_by_name=MagicMock(return_value=SimpleNamespace(wait=wait)))
    with patch("nebius.api.nebius.compute.v1.InstanceServiceClient", return_value=service):
        if late:
            with (
                pytest.raises(RuntimeError, match="could not be classified"),
                vm_ha_observation_budget(seconds=1, clock=lambda: now[0]),
            ):
                manager._get_vm_by_name_for_vm_ha_preflight(cloud_client(), "gateway-0")
        else:
            with vm_ha_observation_budget(seconds=1, clock=lambda: now[0]):
                assert manager._get_vm_by_name_for_vm_ha_preflight(
                    cloud_client(), "gateway-0"
                ) == observations.instance(response)
    assert service.get_by_name.call_args.kwargs == {
        "timeout": 0.8,
        "auth_timeout": 0.8,
        "per_retry_timeout": 0.8,
        "retries": 1,
    }


@pytest.mark.parametrize("late", [False, True])
def test_identity_probe_shares_remaining_observation_deadline(late):
    manager = VMManager(project_id="project-1", region="eu-north1")
    now = [0.0]

    def command(**_):
        now[0] = 0.6  # Compute authority checks consume part of the shared budget.
        return ["ssh"]

    def run(*_, **kwargs):
        assert kwargs["timeout"] == pytest.approx(0.4)
        now[0] = 1.1 if late else 0.7
        return SimpleNamespace(returncode=0)

    with (
        patch.object(manager, "_require_ssh_client_auth", return_value=None),
        patch("nebius_vpngw.deploy.vm_manager.build_openssh_base_command", side_effect=command),
        patch("nebius_vpngw.deploy.vm_manager.subprocess.run", side_effect=run) as probe,
    ):
        if late:
            with (
                pytest.raises(RuntimeError, match="unreachable"),
                vm_ha_observation_budget(seconds=1, clock=lambda: now[0]),
            ):
                manager.verify_vm_ha_existing_identities(
                    {"gateway-0": "203.0.113.10"}, policy=object()
                )
        else:
            with vm_ha_observation_budget(seconds=1, clock=lambda: now[0]):
                manager.verify_vm_ha_existing_identities(
                    {"gateway-0": "203.0.113.10"}, policy=object()
                )
    assert probe.call_count == 1


def test_current_marker_binding_follows_exact_lifecycle_journal_updates():
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus

    spec = _ha_spec()
    marker = render_provisioning_marker(spec, 0)
    instance = observed.instance(
        id="compute-0",
        name="gateway-0",
        resource_version=8,
        user_data=f"#cloud-config\n# nebius-vpngw-vm-ha-provisioning-v1: {marker}\n",
        interfaces=(observed.nic(public_address="203.0.113.10/32"),),
    )
    members = [
        SimpleNamespace(
            instance_name=f"gateway-{m.instance_index}",
            compute_id=f"compute-{m.instance_index}",
            public_ip=f"203.0.113.{10 + m.instance_index}",
            node_id=m.node_id,
            role=m.role.value,
        )
        for m in spec.vm_ha.members
    ]
    state = SimpleNamespace(
        status=VMHALifecycleStatus.ACTIVE,
        project_id="project-1",
        gateway_name="gateway",
        cluster_id=spec.vm_ha.cluster_id,
        members=members,
    )
    first, current = (SimpleNamespace(state=state, assert_current=MagicMock()) for _ in range(2))
    snapshots = [first]
    manager = VMManager(project_id="project-1", region="eu-north1")
    manager._vm_ha_ssh_preflight_snapshot = {"gateway-0": (instance, "203.0.113.10")}
    with (
        patch.object(manager, "_get_client", return_value=cloud_client()),
        patch.object(manager, "_get_vm_by_id_for_vm_ha_preflight", return_value=instance) as read,
    ):
        binding = manager.vm_ha_ssh_trust_bindings(
            spec,
            retained_hosts={"gateway-0"},
            require_lifecycle_identity=True,
            lifecycle_snapshot_loader=lambda: snapshots[0],
        )["gateway-0"]
        binding()
        snapshots[0] = current
        binding()
        assert first.assert_current.call_count == 1
        assert current.assert_current.call_count == 1
        # A copied valid marker/address cannot admit a replacement Compute ID.
        instance = replace(instance, id="replacement")
        manager._vm_ha_ssh_preflight_snapshot = {"gateway-0": (instance, "203.0.113.10")}
        replacement = manager.vm_ha_ssh_trust_bindings(
            spec,
            retained_hosts={"gateway-0"},
            require_lifecycle_identity=True,
            lifecycle_snapshot_loader=lambda: snapshots[0],
        )["gateway-0"]
        before = read.call_count
        with pytest.raises(RuntimeError, match="lifecycle binding"):
            replacement()
        assert read.call_count == before
