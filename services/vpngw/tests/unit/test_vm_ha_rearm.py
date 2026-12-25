from __future__ import annotations

import fcntl
import json
import os
import typing as t
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from tests.sdk_boundary import cloud_client

from nebius_vpngw.agent import main as agent_main
from nebius_vpngw.agent.main import _advance_standby_restoration
from nebius_vpngw.agent.vm_ha.auto_healing import (
    AutoHealingPolicyPhase,
    AutoHealingPolicyRecord,
    AutoHealingPolicyStore,
    AutoHealingRecoveryPhase,
    AutoHealingRecoveryRecord,
    AutoHealingRecoveryStore,
    StandbyAutoHealing,
    policy_decision_digest,
)
from nebius_vpngw.agent.vm_ha.models import DigestSet, PeerHeartbeat, ReplayState
from nebius_vpngw.agent.vm_ha.mtls import ManagedMTLSStore
from nebius_vpngw.agent.vm_ha.promotion_receipt import promotion_receipt_id_v1
from nebius_vpngw.agent.vm_ha.restoration import (
    PolicyAgreementStore,
    RestorationPhase,
    RestorationSource,
    StandbyRestorationStore,
)
from nebius_vpngw.agent.vm_ha.store import AtomicGenerationStore
from nebius_vpngw.agent.vm_ha_controller import (
    ActionKind,
    CloudObservation,
    ComputeState,
    ConfiguredRole,
    ControllerAction,
)
from nebius_vpngw.agent.vm_ha_rearm import (
    APPLY_LOCK_PATH,
    PROMOTION_RECEIPT_PATH,
    REARM_CHECKPOINT_PATH,
    REARM_LOCK_PATH,
    REARM_REQUEST_PATH,
    REARM_STATUS_PATH,
    RearmCheckpoint,
    RearmRuntime,
    _acquire_rearm_lock,
    _operation_id,
    _write_checkpoint,
    request_rearm_retry,
)
from nebius_vpngw.deploy.vm_ha_cloud import (
    AcceptedCloudOperation,
    AllocationObservation,
    AllocationOwner,
    ComputeObservation,
    InstanceCloudState,
    RetryableHACloudError,
)
from nebius_vpngw.schema import VMHARouteTarget, VMHARuntimeBinding

DIGESTS = {
    "configuration": "a" * 64,
    "static_routes": "b" * 64,
    "bgp_policy": "c" * 64,
}
NODE_A_RECEIPT_ID = promotion_receipt_id_v1(
    allocation_id="allocation-a",
    first_operation_id="stop-former-owner",
    generation_id="a" * 64,
    intent="planned-failback",
    owner_node_id="node-a",
    ownership_epoch="10",
    route_operation_id="route-operation",
)
NODE_A_AUTOMATIC_RECEIPT_ID = promotion_receipt_id_v1(
    allocation_id="allocation-a",
    first_operation_id="stop-former-owner",
    generation_id="a" * 64,
    intent="automatic-failover",
    owner_node_id="node-a",
    ownership_epoch="10",
    route_operation_id="route-operation",
)


def _binding() -> VMHARuntimeBinding:
    target = VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="route-table-a",
    )
    credentials_path = "/etc/nebius-vpngw/vm-ha/nebius-credentials.json"
    return VMHARuntimeBinding(
        cluster_id="cluster-a",
        shared_allocation_id="allocation-a",
        nodes=(
            {
                "node_id": "node-a",
                "role": "active",
                "compute_id": "compute-a",
                "network_interface_name": "eth0",
                "peer_endpoint": "10.0.0.1:9443",
                "nebius_credentials_path": credentials_path,
            },
            {
                "node_id": "node-b",
                "role": "passive",
                "compute_id": "compute-b",
                "network_interface_name": "eth0",
                "peer_endpoint": "10.0.0.2:9443",
                "nebius_credentials_path": credentials_path,
            },
        ),
        route_targets=(target,),
        route_runtime_id=VMHARuntimeBinding.derive_route_runtime_id(
            "cluster-a", "allocation-a", (target,)
        ),
        generation_id="a" * 64,
        configuration_digest=DIGESTS["configuration"],
        static_routes_digest=DIGESTS["static_routes"],
        bgp_policy_digest=DIGESTS["bgp_policy"],
    )


def _compute(
    instance_id: str,
    state: InstanceCloudState,
    *,
    revision: str,
    alias: bool,
) -> ComputeObservation:
    return ComputeObservation(
        instance_id=instance_id,
        state=state,
        resource_version=revision,
        nic_allocations=(("eth0", f"primary-{instance_id}"),),
        nic_alias_allocations=(("eth0", ("allocation-a",) if alias else ()),),
    )


class FakeCloud:
    def __init__(self, *, owner: str, target_state: InstanceCloudState) -> None:
        self.owner = owner
        target = "compute-b" if owner == "compute-a" else "compute-a"
        self.instances = {
            owner: _compute(owner, InstanceCloudState.RUNNING, revision="10", alias=True),
            target: _compute(target, target_state, revision="20", alias=False),
        }
        self.starts: list[tuple[str, str]] = []
        self.accepted: AcceptedCloudOperation | None = None
        self.finalized: list[AcceptedCloudOperation] = []
        self.fail_start = False
        self.start_errors: list[Exception] = []
        self.start_target_state = InstanceCloudState.RUNNING
        self.invalid_journal = False
        self.fail_finalize = False
        self.finalize_target_state: InstanceCloudState | None = InstanceCloudState.RUNNING
        self.on_start: t.Callable[[], None] | None = None

    def observe_instance(self, instance_id: str) -> ComputeObservation:
        return self.instances[instance_id]

    def observe_allocation(self, allocation_id: str) -> AllocationObservation:
        assert allocation_id == "allocation-a"
        return AllocationObservation(allocation_id, AllocationOwner(self.owner, "eth0"))

    def start_instance(self, instance_id: str, operation_id: str) -> None:
        self.starts.append((instance_id, operation_id))
        if self.on_start is not None:
            self.on_start()
        if self.start_errors:
            raise self.start_errors.pop(0)
        if self.fail_start:
            raise RuntimeError("start failed")
        self.instances[instance_id] = replace(
            self.instances[instance_id],
            state=self.start_target_state,
            resource_version=str(int(self.instances[instance_id].resource_version) + 1),
        )

    def accepted_operation(self) -> AcceptedCloudOperation | None:
        if self.invalid_journal:
            raise ValueError("invalid operation journal")
        return self.accepted

    def acknowledge_accepted_start(self, operation: AcceptedCloudOperation) -> None:
        assert self.accepted == operation
        self.accepted = None

    def finalize_accepted_start(self, operation: AcceptedCloudOperation) -> None:
        assert operation == self.accepted
        if self.fail_finalize:
            raise RuntimeError("operation status unavailable")
        self.finalized.append(operation)
        if self.finalize_target_state is not None:
            target = next(
                instance_id for instance_id in self.instances if instance_id != self.owner
            )
            self.instances[target] = replace(
                self.instances[target],
                state=self.finalize_target_state,
                resource_version=str(int(self.instances[target].resource_version) + 1),
            )


def _write_receipt(path: Path, *, owner: str, intent: str | None = None) -> None:
    former = "node-b" if owner == "node-a" else "node-a"
    effective_intent = intent or ("planned-failback" if owner == "node-a" else "planned-failover")
    receipt = {
        "schema": "nebius-vpngw/vm-ha-promotion-receipt-v1",
        "intent": effective_intent,
        "cluster_id": "cluster-a",
        "owner_node_id": owner,
        "former_owner_node_id": former,
        "allocation_id": "allocation-a",
        "ownership_epoch": "10",
        "generation_id": "a" * 64,
        "digests": DIGESTS,
        "route_operation_id": "route-operation",
        "committed_at": 10.0,
        "common_cutover_seconds": 2.0,
    }
    receipt["receipt_id"] = promotion_receipt_id_v1(
        allocation_id="allocation-a",
        first_operation_id="stop-former-owner",
        generation_id="a" * 64,
        intent=effective_intent,
        owner_node_id=owner,
        ownership_epoch="10",
        route_operation_id="route-operation",
    )
    path.write_text(json.dumps(receipt), encoding="utf-8")


def _runtime(
    tmp_path: Path,
    *,
    local_node_id: str,
    target_state: InstanceCloudState = InstanceCloudState.STOPPED,
    clock: t.Callable[[], float] = lambda: 100.0,
    receipt_intent: str | None = None,
) -> tuple[RearmRuntime, FakeCloud]:
    binding = _binding()
    local = next(node for node in binding.nodes if node.node_id == local_node_id)
    peer = next(node for node in binding.nodes if node.node_id != local_node_id)
    enabled = tmp_path / "enabled"
    enabled.touch()
    cloud = FakeCloud(owner=local.compute_id, target_state=target_state)
    _write_receipt(
        tmp_path / PROMOTION_RECEIPT_PATH.name,
        owner=local.node_id,
        intent=receipt_intent,
    )
    return (
        RearmRuntime(
            binding=binding,
            local=local,
            peer=peer,
            cloud=cloud,
            state_dir=tmp_path,
            enabled_path=enabled,
            clock=clock,
            auto_healing_inhibition_provider=lambda: None,
        ),
        cloud,
    )


def _commit_restoration_authority(
    tmp_path: Path,
    *,
    owner_node_id: str,
    source: RestorationSource | None = None,
) -> None:
    peer_node_id = "node-b" if owner_node_id == "node-a" else "node-a"
    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id=owner_node_id,
        peer_node_id=peer_node_id,
        generation_id="a" * 64,
        updated_at=90.0,
    )
    heartbeat = PeerHeartbeat(
        cluster_id="cluster-a",
        node_id=peer_node_id,
        boot_id=f"boot-{peer_node_id}",
        sequence=1,
        sent_at="1970-01-01T00:01:40Z",
        configured_role="passive" if peer_node_id == "node-b" else "active",
        observed_owner_id=owner_node_id,
        generation_id="a" * 64,
        mtls_epoch=1,
        certificate_fingerprint="d" * 64,
        digests=DigestSet.from_mapping(DIGESTS),
        service_healthy=True,
        route_ready=True,
        promotion_ready=False,
        auto_healing_policy_state="enabled",
        auto_healing_policy_digest=policy.decision_digest,
    )
    certificate = PolicyAgreementStore(tmp_path).capture(
        policy=policy,
        heartbeat=heartbeat,
        captured_at=100.0,
    )
    intent = source or (
        RestorationSource.PLANNED_FAILBACK
        if owner_node_id == "node-a"
        else RestorationSource.PLANNED_FAILOVER
    )
    store = StandbyRestorationStore(tmp_path)
    store.arm(
        source=intent,
        certificate=certificate,
        owner_node_id=owner_node_id,
        former_owner_node_id=peer_node_id,
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests=DIGESTS,
        request_fingerprint=(None if intent is RestorationSource.AUTOMATIC_FAILOVER else "e" * 64),
        first_operation_id="stop-former-owner",
        updated_at=101.0,
    )
    receipt = json.loads((tmp_path / PROMOTION_RECEIPT_PATH.name).read_text(encoding="utf-8"))
    from nebius_vpngw.agent.vm_ha_checkpoint import controller_checkpoint_to_dict
    from nebius_vpngw.agent.vm_ha_controller import ControllerCheckpoint

    (tmp_path / "controller-checkpoint.json").write_text(
        json.dumps(controller_checkpoint_to_dict(ControllerCheckpoint()))
    )
    store.anchor_ownership(incarnation=0, epoch=receipt["ownership_epoch"])
    store.commit(receipt=receipt, updated_at=102.0)


def _refresh_latest_agreement(tmp_path: Path, *, owner_node_id: str) -> None:
    peer_node_id = "node-b" if owner_node_id == "node-a" else "node-a"
    policy = AutoHealingPolicyStore(tmp_path).require_bound(
        cluster_id="cluster-a",
        node_id=owner_node_id,
        peer_node_id=peer_node_id,
        generation_id="a" * 64,
    )
    previous = PolicyAgreementStore(tmp_path).load()
    assert previous is not None
    refreshed = PolicyAgreementStore(tmp_path).capture(
        policy=policy,
        heartbeat=PeerHeartbeat(
            cluster_id="cluster-a",
            node_id=peer_node_id,
            boot_id=f"boot-{peer_node_id}",
            sequence=previous.peer_sequence + 1,
            sent_at="1970-01-01T00:01:41Z",
            configured_role="passive" if peer_node_id == "node-b" else "active",
            observed_owner_id=owner_node_id,
            generation_id="a" * 64,
            mtls_epoch=1,
            certificate_fingerprint="d" * 64,
            digests=DigestSet.from_mapping(DIGESTS),
            service_healthy=True,
            route_ready=True,
            promotion_ready=False,
            auto_healing_policy_state="enabled",
            auto_healing_policy_digest=policy.decision_digest,
        ),
        captured_at=101.0,
    )
    assert refreshed.certificate_id != previous.certificate_id


def _arm_disabled_recovery(tmp_path: Path, *, stopped_revision: str = "20") -> str:
    owner_store = AutoHealingPolicyStore(tmp_path)
    peer_store = AutoHealingPolicyStore(tmp_path / "peer")
    owner_initial = owner_store.initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=1.0,
    )
    peer_initial = peer_store.initialize(
        cluster_id="cluster-a",
        node_id="node-b",
        peer_node_id="node-a",
        generation_id="a" * 64,
        updated_at=1.0,
    )
    disable_operation = "d" * 64
    owner_prepared = owner_store.prepare(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=disable_operation,
        coordinator_node_id="node-a",
        predecessor_digest=owner_initial.decision_digest,
        peer=peer_initial,
        updated_at=2.0,
    )
    peer_store.prepare(
        cluster_id="cluster-a",
        node_id="node-b",
        peer_node_id="node-a",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=disable_operation,
        coordinator_node_id="node-a",
        predecessor_digest=peer_initial.decision_digest,
        peer=owner_prepared,
        updated_at=2.0,
    )
    peer_committed = peer_store.commit(
        cluster_id="cluster-a",
        node_id="node-b",
        peer_node_id="node-a",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=disable_operation,
        coordinator_node_id="node-a",
        predecessor_digest=peer_initial.decision_digest,
        peer=owner_prepared,
        updated_at=3.0,
    )
    owner_committed = owner_store.commit(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=disable_operation,
        coordinator_node_id="node-a",
        predecessor_digest=owner_initial.decision_digest,
        peer=peer_committed,
        updated_at=3.0,
    )
    enable_operation = "e" * 64
    AutoHealingRecoveryStore(tmp_path).arm(
        AutoHealingRecoveryRecord(
            cluster_id="cluster-a",
            node_id="node-a",
            target_node_id="node-b",
            generation_id="a" * 64,
            desired=StandbyAutoHealing.ENABLED,
            operation_id=enable_operation,
            approval_digest="f" * 64,
            policy_digest=owner_committed.decision_digest,
            predecessor_digest=owner_committed.decision_digest,
            promotion_receipt_id=NODE_A_RECEIPT_ID,
            allocation_id="allocation-a",
            ownership_epoch="10",
            stopped_revision=stopped_revision,
            phase=AutoHealingRecoveryPhase.ARMED,
            rearm_operation_id=None,
            updated_at=4.0,
        )
    )
    return enable_operation


@pytest.mark.parametrize("local_node_id", ["node-a", "node-b"])
def test_rearm_starts_exact_non_owner_once_in_both_directions(
    tmp_path: Path, local_node_id: str
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id=local_node_id)

    first = runtime.step()
    second = runtime.step()

    assert first["phase"] == "running"
    assert second["phase"] == "running"
    assert len(cloud.starts) == 1
    checkpoint = json.loads((tmp_path / REARM_CHECKPOINT_PATH.name).read_text())
    assert checkpoint["phase"] == "running"


@pytest.mark.parametrize("local_node_id", ["node-a", "node-b"])
def test_committed_restoration_bypasses_expired_peer_heartbeat_once(
    tmp_path: Path,
    local_node_id: str,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id=local_node_id)
    _commit_restoration_authority(tmp_path, owner_node_id=local_node_id)
    runtime.auto_healing_inhibition_provider = lambda: (
        "standby-auto-healing-peer-policy-unavailable"
    )

    status = runtime.step()

    assert status["phase"] == "running"
    assert len(cloud.starts) == 1
    authority = StandbyRestorationStore(tmp_path).load()
    assert authority is not None
    assert authority.phase is RestorationPhase.AWAITING_STANDBY
    assert authority.attempt_count == 1


@pytest.mark.parametrize("local_node_id", ["node-a", "node-b"])
def test_committed_restoration_adopts_an_already_running_target_without_starting_it(
    tmp_path: Path,
    local_node_id: str,
) -> None:
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id=local_node_id,
        target_state=InstanceCloudState.RUNNING,
    )
    _commit_restoration_authority(tmp_path, owner_node_id=local_node_id)

    status = runtime.step()

    assert status["phase"] == "running"
    assert cloud.starts == []
    authority = StandbyRestorationStore(tmp_path).load()
    assert authority is not None
    assert authority.phase is RestorationPhase.AWAITING_STANDBY
    assert authority.stopped_revision == "20"
    assert authority.rearm_operation_id == _operation_id(
        authority.promotion_receipt_id or "",
        runtime.peer.node_id,
        "20",
    )
    assert authority.attempt_count == 0


@pytest.mark.parametrize(
    ("target_node_id", "operation_id"),
    (
        (
            "foreign-node",
            _operation_id(NODE_A_RECEIPT_ID, "foreign-node", "999"),
        ),
        ("node-b", "attacker-controlled-operation"),
    ),
)
def test_running_target_rejects_a_same_receipt_checkpoint_with_foreign_identity(
    tmp_path: Path,
    target_node_id: str,
    operation_id: str,
) -> None:
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
    )
    _commit_restoration_authority(tmp_path, owner_node_id="node-a")
    _write_checkpoint(
        tmp_path / REARM_CHECKPOINT_PATH.name,
        RearmCheckpoint(
            receipt_id=NODE_A_RECEIPT_ID,
            target_node_id=target_node_id,
            stopped_revision="999",
            operation_id=operation_id,
            phase="start-requested",
            attempted_at=90.0,
        ),
    )

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "rearm-checkpoint-invalid"
    assert cloud.starts == []
    authority = StandbyRestorationStore(tmp_path).load()
    assert authority is not None
    assert authority.phase is RestorationPhase.COMMITTED


@pytest.mark.parametrize("local_node_id", ["node-a", "node-b"])
def test_planned_restoration_completes_after_latest_agreement_refresh(
    tmp_path: Path,
    local_node_id: str,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id=local_node_id)
    _commit_restoration_authority(tmp_path, owner_node_id=local_node_id)
    authorization = StandbyRestorationStore(tmp_path).load()
    assert authorization is not None

    _refresh_latest_agreement(tmp_path, owner_node_id=local_node_id)
    latest = PolicyAgreementStore(tmp_path).load()
    assert latest is not None
    assert latest.certificate_id != authorization.certificate_id

    status = runtime.step()

    assert status["phase"] == "running"
    assert status["reason"] is None
    assert len(cloud.starts) == 1
    restored = StandbyRestorationStore(tmp_path).load()
    assert restored is not None
    assert restored.phase is RestorationPhase.AWAITING_STANDBY

    _advance_standby_restoration(
        status={
            "redundancy_ready": True,
            "observed_owner_node_id": local_node_id,
            "allocation_id": "allocation-a",
            "generation_id": "a" * 64,
            "digests": DIGESTS,
        },
        state_dir=tmp_path,
        clock=lambda: 104.0,
    )

    peer_compute_id = "compute-b" if cloud.owner == "compute-a" else "compute-a"
    assert cloud.instances[peer_compute_id].state is InstanceCloudState.RUNNING
    assert cloud.observe_allocation("allocation-a").owner == AllocationOwner(
        cloud.owner,
        "eth0",
    )
    completed = StandbyRestorationStore(tmp_path).load()
    assert completed is not None
    assert completed.phase is RestorationPhase.COMPLETED


def test_restoration_policy_failure_projects_closed_reason_code(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    _commit_restoration_authority(tmp_path, owner_node_id="node-a")
    AutoHealingPolicyStore(tmp_path).path.unlink()

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "standby-restoration-policy-unavailable"
    assert "authority" not in str(status["reason"])
    assert cloud.starts == []


def test_committed_restoration_retries_for_five_minutes_with_one_operation_id(
    tmp_path: Path,
) -> None:
    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        clock=lambda: now[0],
    )
    _commit_restoration_authority(tmp_path, owner_node_id="node-a")
    cloud.start_errors = [RetryableHACloudError("unavailable") for _ in range(60)]

    for delay in (5.0,) * 59:
        status = runtime.step()
        assert status["phase"] == "starting"
        assert status["reason"] == "compute-start-retry-scheduled"
        now[0] += delay

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "automatic-retry-exhausted"
    assert len(cloud.starts) == 60
    assert len({operation_id for _instance, operation_id in cloud.starts}) == 1
    authority = StandbyRestorationStore(tmp_path).load()
    assert authority is not None
    assert authority.phase is RestorationPhase.BLOCKED
    assert authority.attempt_count == 60


def test_committed_restoration_untyped_start_failure_blocks_authority(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    _commit_restoration_authority(tmp_path, owner_node_id="node-a")
    cloud.fail_start = True

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "compute-start-failed"
    authority = StandbyRestorationStore(tmp_path).load()
    assert authority is not None
    assert authority.phase is RestorationPhase.BLOCKED
    assert authority.blocked_reason == "compute-start-failed"
    assert authority.attempt_count == 1


def test_explicit_vm_ha_retry_restarts_exact_blocked_restoration(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    _commit_restoration_authority(tmp_path, owner_node_id="node-a")
    operation_id = _operation_id(NODE_A_RECEIPT_ID, "node-b", "20")
    store = StandbyRestorationStore(tmp_path)
    store.accept_start(
        receipt_id=NODE_A_RECEIPT_ID,
        stopped_revision="20",
        rearm_operation_id=operation_id,
        updated_at=103.0,
    )
    store.block(
        receipt_id=NODE_A_RECEIPT_ID,
        reason="automatic-retry-exhausted",
        updated_at=104.0,
    )
    config_path = tmp_path / "config-resolved.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "vm_ha": {
                    "enabled": True,
                    "node": {"node_id": "node-a"},
                    "runtime_binding": _binding().model_dump(mode="json"),
                }
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    request = request_rearm_retry(config_path=config_path, state_dir=tmp_path)
    assert runtime.step()["phase"] == "blocked"
    assert cloud.starts == []
    assert (tmp_path / REARM_REQUEST_PATH.name).exists()
    # Controller publication is the sole fresh-authority boundary.
    store.authorize_operator(
        request_id=request["request_id"], incarnation=0, epoch="10", updated_at=105.0
    )
    status = runtime.step()

    assert status["phase"] == "running"
    assert cloud.starts == [("compute-b", operation_id)]
    restarted = store.load()
    assert restarted is not None
    assert restarted.source is RestorationSource.OPERATOR_RESTORATION
    assert restarted.phase is RestorationPhase.AWAITING_STANDBY


def test_operator_retry_rejects_automatic_prepared_disable_authority(
    tmp_path: Path,
) -> None:
    _runtime(
        tmp_path,
        local_node_id="node-a",
        receipt_intent=RestorationSource.AUTOMATIC_FAILOVER.value,
    )
    _commit_restoration_authority(
        tmp_path,
        owner_node_id="node-a",
        source=RestorationSource.AUTOMATIC_FAILOVER,
    )
    store = StandbyRestorationStore(tmp_path)
    operation_id = _operation_id(NODE_A_AUTOMATIC_RECEIPT_ID, "node-b", "20")
    store.accept_start(
        receipt_id=NODE_A_AUTOMATIC_RECEIPT_ID,
        stopped_revision="20",
        rearm_operation_id=operation_id,
        updated_at=103.0,
    )
    store.block(
        receipt_id=NODE_A_AUTOMATIC_RECEIPT_ID,
        reason="automatic-retry-exhausted",
        updated_at=104.0,
    )
    policy_store = AutoHealingPolicyStore(tmp_path)
    enabled = policy_store.load()
    assert enabled is not None
    disable_operation_id = "f" * 64
    prepared = AutoHealingPolicyRecord(
        cluster_id=enabled.cluster_id,
        node_id=enabled.node_id,
        peer_node_id=enabled.peer_node_id,
        generation_id=enabled.generation_id,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=disable_operation_id,
        coordinator_node_id=enabled.coordinator_node_id,
        predecessor_digest=enabled.decision_digest,
        phase=AutoHealingPolicyPhase.PREPARED,
        decision_digest=policy_decision_digest(
            cluster_id=enabled.cluster_id,
            member_node_ids=(enabled.node_id, enabled.peer_node_id),
            generation_id=enabled.generation_id,
            desired=StandbyAutoHealing.DISABLED,
            operation_id=disable_operation_id,
            coordinator_node_id=enabled.coordinator_node_id,
            predecessor_digest=enabled.decision_digest,
        ),
        peer_ack_digest=None,
        updated_at=105.0,
    )
    policy_store.path.write_text(
        json.dumps(prepared.to_dict(), sort_keys=True),
        encoding="utf-8",
    )
    config_path = tmp_path / "config-resolved.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "vm_ha": {
                    "enabled": True,
                    "node": {"node_id": "node-a"},
                    "runtime_binding": _binding().model_dump(mode="json"),
                }
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    with pytest.raises(
        RuntimeError,
        match="blocked standby restoration requires committed enabled policy",
    ):
        request_rearm_retry(config_path=config_path, state_dir=tmp_path)

    unchanged = store.load()
    assert unchanged is not None
    assert unchanged.source is RestorationSource.AUTOMATIC_FAILOVER
    assert unchanged.phase is RestorationPhase.BLOCKED


def test_rearm_consumes_owner_local_policy_recovery_once(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    recovery_operation = _arm_disabled_recovery(tmp_path)

    status = runtime.step()

    assert status["phase"] == "running"
    assert len(cloud.starts) == 1
    recovery = AutoHealingRecoveryStore(tmp_path).load()
    assert recovery is not None
    assert recovery.operation_id == recovery_operation
    assert recovery.phase is AutoHealingRecoveryPhase.COMPLETED


def test_rearm_rejects_recovery_for_a_different_stopped_revision(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    _arm_disabled_recovery(tmp_path, stopped_revision="19")

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == ("standby-auto-healing-recovery-authority-stale-or-foreign")
    assert cloud.starts == []


def test_rearm_projects_closed_reason_for_unavailable_recovery_policy(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    _arm_disabled_recovery(tmp_path)
    AutoHealingPolicyStore(tmp_path).path.unlink()

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "standby-auto-healing-recovery-policy-unavailable"
    assert cloud.starts == []


def test_rearm_projects_closed_reason_for_changed_recovery_policy(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    _arm_disabled_recovery(tmp_path)
    policy_store = AutoHealingPolicyStore(tmp_path)
    policy_store.path.unlink()
    policy_store.initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=5.0,
    )

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "standby-auto-healing-recovery-policy-changed"
    assert cloud.starts == []


def test_rearm_projects_closed_reason_for_invalid_recovery_record(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    AutoHealingRecoveryStore(tmp_path).path.write_text("{}", encoding="utf-8")

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "standby-auto-healing-recovery-invalid"
    assert cloud.starts == []


def test_rearm_publishes_starting_checkpoint_and_status_before_cloud_start(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    observed: dict[str, object] = {}

    def observe_in_flight_state() -> None:
        checkpoint = json.loads((tmp_path / REARM_CHECKPOINT_PATH.name).read_text(encoding="utf-8"))
        status = json.loads((tmp_path / REARM_STATUS_PATH.name).read_text(encoding="utf-8"))
        observed.update(checkpoint=checkpoint, status=status)

    cloud.on_start = observe_in_flight_state

    result = runtime.step()

    assert result["phase"] == "running"
    assert t.cast(dict[str, object], observed["checkpoint"])["phase"] == "starting"
    assert t.cast(dict[str, object], observed["status"])["phase"] == "starting"


def test_rearm_adopts_running_alias_free_target_without_mutation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(
        tmp_path, local_node_id="node-a", target_state=InstanceCloudState.RUNNING
    )

    status = runtime.step()

    assert status["phase"] == "running"
    assert cloud.starts == []


def test_rearm_never_infers_promotion_from_topology(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    (tmp_path / PROMOTION_RECEIPT_PATH.name).unlink()

    status = runtime.step()

    assert status == {
        "schema": "nebius-vpngw/vm-ha-rearm-status-v1",
        "phase": "idle",
        "reason": "promotion-receipt-unavailable",
        "promotion_receipt_id": None,
        "operation_id": None,
        "completed_at": None,
        "updated_at": 100.0,
    }
    assert cloud.starts == []


def test_rearm_blocks_owner_or_alias_drift_without_start(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    cloud.owner = "compute-b"

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "ownership-or-alias-drift"
    assert cloud.starts == []


@pytest.mark.parametrize("boundary", ["allocation", "owner", "target"])
@pytest.mark.parametrize("stage", ["initial", "after-finalize", "after-start"])
def test_rearm_preserves_authority_when_sdk_observation_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, boundary: str, stage: str
) -> None:
    from grpc import StatusCode
    from nebius.aio.service_error import RequestError

    from nebius_vpngw.agent.vm_ha_rearm import SDKRearmCloudPort

    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    path = tmp_path / REARM_CHECKPOINT_PATH.name
    if stage == "after-finalize":
        operation_id = _operation_id(NODE_A_RECEIPT_ID, "node-b", "20")
        _write_checkpoint(
            path,
            RearmCheckpoint(
                receipt_id=NODE_A_RECEIPT_ID,
                target_node_id="node-b",
                stopped_revision="20",
                operation_id=operation_id,
                phase="starting",
                attempted_at=90.0,
            ),
        )
        cloud.accepted = AcceptedCloudOperation(
            action_operation_id=operation_id,
            kind="start-instance",
            cloud_operation_id="cloud-operation-a",
        )
    baseline = path.read_bytes() if path.exists() else None
    port = SDKRearmCloudPort(cloud_client(), journal=t.cast(t.Any, SimpleNamespace()))
    error = RequestError(
        t.cast(t.Any, SimpleNamespace(code=StatusCode.NOT_FOUND, message="private-provider-detail"))
    )

    def failed_read(_: str) -> t.NoReturn:
        raise error

    monkeypatch.setattr(port.calls, "get_instance", failed_read)
    monkeypatch.setattr(port.calls, "get_allocation", failed_read)
    original_instance = cloud.observe_instance
    original_allocation = cloud.observe_allocation
    reads = 0

    def should_fail() -> bool:
        nonlocal reads
        reads += 1
        return reads == (3 if stage == "after-start" else 1)

    def instance(identifier: str) -> ComputeObservation:
        selected = "compute-a" if boundary == "owner" else "compute-b"
        if boundary != "allocation" and identifier == selected and should_fail():
            return port.observe_instance(identifier)
        return original_instance(identifier)

    def allocation(identifier: str) -> AllocationObservation:
        if boundary == "allocation" and should_fail():
            return port.observe_allocation(identifier)
        return original_allocation(identifier)

    monkeypatch.setattr(cloud, "observe_instance", instance)
    monkeypatch.setattr(cloud, "observe_allocation", allocation)
    status = runtime.step()
    assert status["phase"] == "blocked"
    assert status["reason"] == "rearm-cloud-observation-unavailable"
    assert "private-provider-detail" not in json.dumps(status)
    assert len(cloud.starts) == (1 if stage == "after-start" else 0)
    if stage == "after-start":
        assert json.loads(path.read_text())["phase"] == "starting"
    else:
        assert (path.read_bytes() if path.exists() else None) == baseline
    assert len(cloud.finalized) == (1 if stage == "after-finalize" else 0)
    if stage == "after-finalize":
        assert cloud.accepted is not None
    # A fresh observation completes the original authority without a duplicate Start.
    assert runtime.step()["phase"] == "running"
    assert len(cloud.starts) == (0 if stage == "after-finalize" else 1)


def test_rearm_blocks_a_stale_receipt_from_an_earlier_ownership_epoch(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    receipt_path = tmp_path / PROMOTION_RECEIPT_PATH.name
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["ownership_epoch"] = "9"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "ownership-or-alias-drift"
    assert cloud.starts == []


@pytest.mark.parametrize("method", ["instance", "allocation"])
@pytest.mark.parametrize("kind", [TimeoutError, ConnectionError, PermissionError, ValueError])
def test_rearm_sdk_read_errors_are_sanitized_at_the_read_boundary(
    monkeypatch: pytest.MonkeyPatch, method: str, kind: type[Exception]
) -> None:
    from nebius_vpngw.agent.vm_ha_rearm import (
        RearmCloudObservationUnavailable,
        SDKRearmCloudPort,
    )

    port = SDKRearmCloudPort(cloud_client(), journal=t.cast(t.Any, SimpleNamespace()))
    error = kind("private-provider-detail")

    def fail(_: str) -> t.NoReturn:
        raise error

    monkeypatch.setattr(port.calls, "get_" + method, fail)
    with pytest.raises(RearmCloudObservationUnavailable) as caught:
        getattr(port, "observe_" + method)("exact-resource")
    assert str(caught.value) == "rearm-cloud-observation-unavailable"
    assert caught.value.__cause__ is error


@pytest.mark.parametrize("method", ["instance", "allocation"])
def test_rearm_sdk_observation_parsing_is_not_classified_as_a_failed_read(
    monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    from nebius_vpngw.agent import vm_ha_rearm as rearm

    port = rearm.SDKRearmCloudPort(cloud_client(), journal=t.cast(t.Any, SimpleNamespace()))
    monkeypatch.setattr(port.calls, "get_" + method, lambda _: object())
    error = ValueError("malformed-observation")

    def fail(*_: object) -> t.NoReturn:
        raise error

    monkeypatch.setattr(
        rearm, "compute_observation" if method == "instance" else "allocation_observation", fail
    )
    with pytest.raises(ValueError) as caught:
        getattr(port, "observe_" + method)("exact-resource")
    assert caught.value is error


@pytest.mark.parametrize("method", ["instance", "allocation"])
def test_rearm_sdk_read_does_not_swallow_process_interruption(
    monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    from nebius_vpngw.agent.vm_ha_rearm import SDKRearmCloudPort

    port = SDKRearmCloudPort(cloud_client(), journal=t.cast(t.Any, SimpleNamespace()))

    def interrupt(_: str) -> t.NoReturn:
        raise KeyboardInterrupt

    monkeypatch.setattr(port.calls, "get_" + method, interrupt)
    with pytest.raises(KeyboardInterrupt):
        getattr(port, "observe_" + method)("exact-resource")


def test_rearm_service_reobserves_after_failed_read_without_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from nebius_vpngw.agent import vm_ha_rearm as rearm
    from nebius_vpngw.cli import _safe_vm_ha_reason

    runtime, cloud = _runtime(
        tmp_path, local_node_id="node-a", target_state=InstanceCloudState.RUNNING
    )
    original = cloud.observe_instance
    reads = 0
    sleeps = 0

    def observe(identifier: str) -> ComputeObservation:
        nonlocal reads
        reads += 1
        if reads == 1:
            raise rearm.RearmCloudObservationUnavailable("private-provider-detail")
        return original(identifier)

    def sleep(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 2:
            raise StopIteration

    monkeypatch.setattr(cloud, "observe_instance", observe)
    monkeypatch.setattr(rearm.time, "sleep", sleep)
    with pytest.raises(StopIteration):
        rearm.run_rearm_service(runtime)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert '"reason":"rearm-cloud-observation-unavailable"' in lines[0]
    assert '"phase":"running"' in lines[1]
    assert "private-provider-detail" not in "\n".join(lines)
    assert cloud.starts == []
    assert (
        _safe_vm_ha_reason("rearm-cloud-observation-unavailable")
        == "rearm-cloud-observation-unavailable"
    )
    assert _safe_vm_ha_reason("private-provider-detail") == "controller-reported-condition"


def _count_cloud_reads(cloud: FakeCloud, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    reads: list[str] = []
    observe_instance = cloud.observe_instance
    observe_allocation = cloud.observe_allocation

    def instance(identifier: str) -> ComputeObservation:
        reads.append(identifier)
        return observe_instance(identifier)

    def allocation(identifier: str) -> AllocationObservation:
        reads.append(identifier)
        return observe_allocation(identifier)

    monkeypatch.setattr(cloud, "observe_instance", instance)
    monkeypatch.setattr(cloud, "observe_allocation", allocation)
    return reads


def _enable_standby_auto_healing(tmp_path: Path) -> AutoHealingPolicyRecord:
    return AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=90.0,
    )


class _StandbyHeartbeats:
    """Publish node-b heartbeats the way the peer transport accepts them."""

    def __init__(self, tmp_path: Path, policy: AutoHealingPolicyRecord) -> None:
        self.store = AtomicGenerationStore(tmp_path / "generation-store")
        self.policy = policy
        self.sequence = 0

    def accept(self, sent_at: float) -> None:
        self.sequence += 1
        heartbeat = PeerHeartbeat(
            cluster_id="cluster-a",
            node_id="node-b",
            boot_id="boot-node-b",
            sequence=self.sequence,
            sent_at=datetime.fromtimestamp(sent_at, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            configured_role="passive",
            observed_owner_id="node-a",
            generation_id="a" * 64,
            mtls_epoch=1,
            certificate_fingerprint="d" * 64,
            digests=DigestSet.from_mapping(DIGESTS),
            service_healthy=True,
            route_ready=True,
            promotion_ready=False,
            auto_healing_policy_state="enabled",
            auto_healing_policy_digest=self.policy.decision_digest,
        )
        self.store.save_accepted_peer_heartbeat(
            "node-b",
            heartbeat,
            replay_state=ReplayState("boot-node-b", self.sequence, ()),
        )


@pytest.mark.parametrize("heartbeat_present", [False, True])
def test_settled_rearm_does_not_fsync_on_cached_running_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, heartbeat_present: bool
) -> None:
    import os

    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
        clock=lambda: now[0],
    )
    if heartbeat_present:
        heartbeats = _StandbyHeartbeats(tmp_path, _enable_standby_auto_healing(tmp_path))
        heartbeats.accept(now[0])
    reads = _count_cloud_reads(cloud, monkeypatch)
    assert runtime.step()["phase"] == "running"

    synced: list[int] = []
    monkeypatch.setattr(os, "fsync", synced.append)
    for _ in range(3):
        now[0] += 1.0
        assert runtime.step()["phase"] == "running"

    assert len(reads) == 3
    assert synced == []
    assert cloud.starts == []


def test_settled_rearm_does_not_reobserve_the_cloud_on_every_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #305: after the standby was Running, the 1 Hz service kept taking
    # rearm.lock for three provider reads and fsync'd rewrites on every pass,
    # so every timeout-0 writer (tunnel selector, transfer effects, restoration
    # completion, promotion receipt commit) skipped about half its passes.
    from nebius_vpngw.agent.vm_ha_rearm import SETTLED_REOBSERVE_SECONDS

    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
        clock=lambda: now[0],
    )
    reads = _count_cloud_reads(cloud, monkeypatch)

    first = runtime.step()
    assert (first["phase"], first["reason"]) == ("running", None)
    per_observation = len(reads)
    assert per_observation == 3
    status_path = tmp_path / REARM_STATUS_PATH.name
    status_identity = status_path.stat().st_ino

    for _ in range(10):
        now[0] += 1.0
        status = runtime.step()
        assert (status["phase"], status["reason"]) == ("running", None)
        assert status["promotion_receipt_id"] == first["promotion_receipt_id"]
        assert status["operation_id"] == first["operation_id"]
    assert len(reads) == per_observation
    assert status_path.stat().st_ino == status_identity

    now[0] += SETTLED_REOBSERVE_SECONDS
    assert runtime.step()["phase"] == "running"
    assert len(reads) == 2 * per_observation
    assert cloud.starts == []


def test_settled_rearm_still_restarts_a_standby_stopped_after_restoration(
    tmp_path: Path,
) -> None:
    # No accepted standby heartbeat: admission is injected, and the expired
    # heartbeat band leaves only the backstop re-read.
    from nebius_vpngw.agent.vm_ha_rearm import SETTLED_REOBSERVE_SECONDS

    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
        clock=lambda: now[0],
    )
    assert runtime.step()["phase"] == "running"
    cloud.instances["compute-b"] = _compute(
        "compute-b", InstanceCloudState.STOPPED, revision="30", alias=False
    )

    now[0] += 1.0
    assert runtime.step()["phase"] == "running"
    assert cloud.starts == []

    now[0] += SETTLED_REOBSERVE_SECONDS
    status = runtime.step()

    assert (status["phase"], status["reason"]) == ("running", None)
    assert cloud.starts == [("compute-b", _operation_id(NODE_A_RECEIPT_ID, "node-b", "30"))]


def test_settled_rearm_reobserves_at_once_when_local_authority_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
        clock=lambda: now[0],
    )
    reads = _count_cloud_reads(cloud, monkeypatch)
    assert runtime.step()["promotion_receipt_id"] == NODE_A_RECEIPT_ID
    per_observation = len(reads)

    now[0] += 1.0
    _commit_restoration_authority(tmp_path, owner_node_id="node-a")
    assert runtime.step()["phase"] == "running"
    assert len(reads) == 2 * per_observation
    authority = StandbyRestorationStore(tmp_path).load()
    assert authority is not None
    assert authority.phase is RestorationPhase.AWAITING_STANDBY

    now[0] += 1.0
    _write_receipt(
        tmp_path / PROMOTION_RECEIPT_PATH.name,
        owner="node-a",
        intent="automatic-failover",
    )
    status = runtime.step()
    assert status["promotion_receipt_id"] == NODE_A_AUTOMATIC_RECEIPT_ID
    assert len(reads) == 3 * per_observation


def test_superseded_former_owner_receipt_is_not_reobserved_on_every_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The former owner keeps its last receipt after ownership moves away; the
    # peer now holds the shared allocation, so the receipt cannot authorize a
    # Start until the controller commits a new one.
    from nebius_vpngw.agent.vm_ha_rearm import SETTLED_REOBSERVE_SECONDS

    now = [100.0]
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a", clock=lambda: now[0])
    cloud.owner = "compute-b"
    cloud.instances["compute-a"] = _compute(
        "compute-a", InstanceCloudState.RUNNING, revision="11", alias=False
    )
    cloud.instances["compute-b"] = _compute(
        "compute-b", InstanceCloudState.RUNNING, revision="21", alias=True
    )
    reads = _count_cloud_reads(cloud, monkeypatch)
    # The peer is the owner here, not a standby this node could restart, so
    # its heartbeat going quiet does not shorten the backstop.
    _StandbyHeartbeats(tmp_path, _enable_standby_auto_healing(tmp_path)).accept(now[0])

    first = runtime.step()
    assert (first["phase"], first["reason"]) == ("blocked", "ownership-or-alias-drift")
    per_observation = len(reads)

    for _ in range(10):
        now[0] += 1.0
        status = runtime.step()
        assert (status["phase"], status["reason"]) == ("blocked", "ownership-or-alias-drift")
    assert len(reads) == per_observation

    now[0] += SETTLED_REOBSERVE_SECONDS
    runtime.step()
    assert len(reads) == 2 * per_observation
    assert cloud.starts == []


def test_owner_side_alias_drift_is_reobserved_on_every_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a", clock=lambda: now[0])
    cloud.instances["compute-a"] = _compute(
        "compute-a", InstanceCloudState.RUNNING, revision="10", alias=False
    )
    reads = _count_cloud_reads(cloud, monkeypatch)

    assert runtime.step()["reason"] == "ownership-or-alias-drift"
    per_observation = len(reads)
    now[0] += 1.0
    cloud.instances["compute-a"] = _compute(
        "compute-a", InstanceCloudState.RUNNING, revision="10", alias=True
    )
    status = runtime.step()

    assert len(reads) > per_observation
    assert (status["phase"], status["reason"]) == ("running", None)
    assert len(cloud.starts) == 1


def test_settled_rearm_restarts_a_standby_that_stops_while_auto_healing_admits_it(
    tmp_path: Path,
) -> None:
    # #305: the standby stops heartbeating when its guest shuts down, before
    # Compute reports Stopped. Auto-healing admits a Start only while that last
    # heartbeat is at most 30 s old, so a fixed 30 s re-read could first see
    # Stopped after the window had closed, leaving the standby down until apply.
    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
        clock=lambda: now[0],
    )
    runtime.auto_healing_inhibition_provider = None
    heartbeats = _StandbyHeartbeats(tmp_path, _enable_standby_auto_healing(tmp_path))
    heartbeats.accept(now[0])
    assert runtime.step()["phase"] == "running"
    while now[0] < 125.0:
        now[0] += 1.0
        heartbeats.accept(now[0])
        assert runtime.step()["phase"] == "running"

    # The guest shuts down at 125; Compute stays Running for another 10 s.
    while now[0] < 135.0:
        now[0] += 1.0
        assert runtime.step()["phase"] == "running"
    cloud.instances["compute-b"] = _compute(
        "compute-b", InstanceCloudState.STOPPED, revision="30", alias=False
    )
    now[0] += 1.0
    runtime.step()

    assert cloud.starts == [("compute-b", _operation_id(NODE_A_RECEIPT_ID, "node-b", "30"))]


def test_settled_rearm_reads_every_pass_while_the_standby_heartbeat_is_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nebius_vpngw.agent.vm_ha_rearm import PEER_HEARTBEAT_QUIET_SECONDS

    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
        clock=lambda: now[0],
    )
    heartbeats = _StandbyHeartbeats(tmp_path, _enable_standby_auto_healing(tmp_path))
    reads = _count_cloud_reads(cloud, monkeypatch)
    heartbeats.accept(now[0])
    assert runtime.step()["phase"] == "running"
    per_observation = len(reads)

    now[0] += PEER_HEARTBEAT_QUIET_SECONDS
    assert runtime.step()["phase"] == "running"
    assert len(reads) == per_observation

    for quiet_pass in range(1, 4):
        now[0] += 1.0
        assert runtime.step()["phase"] == "running"
        assert len(reads) == (1 + quiet_pass) * per_observation

    # The standby is heartbeating again: one read on the band change, then reuse.
    now[0] += 1.0
    heartbeats.accept(now[0])
    assert runtime.step()["phase"] == "running"
    assert len(reads) == 5 * per_observation
    now[0] += 1.0
    heartbeats.accept(now[0])
    assert runtime.step()["phase"] == "running"
    assert len(reads) == 5 * per_observation


def test_settled_rearm_backs_off_once_the_standby_heartbeat_expires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Past the admission window only apply (or a local record change) can make
    # a Start possible, so per-pass reads would buy nothing.
    from nebius_vpngw.agent.vm_ha.auto_healing import PEER_POLICY_MAX_AGE_SECONDS
    from nebius_vpngw.agent.vm_ha_rearm import SETTLED_REOBSERVE_SECONDS

    now = [100.0]
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
        clock=lambda: now[0],
    )
    heartbeats = _StandbyHeartbeats(tmp_path, _enable_standby_auto_healing(tmp_path))
    reads = _count_cloud_reads(cloud, monkeypatch)
    heartbeats.accept(now[0])
    assert runtime.step()["phase"] == "running"
    per_observation = len(reads)

    now[0] = 100.0 + PEER_POLICY_MAX_AGE_SECONDS
    assert runtime.step()["phase"] == "running"
    assert len(reads) == 2 * per_observation

    now[0] += 1.0
    assert runtime.step()["phase"] == "running"
    assert len(reads) == 3 * per_observation
    expired_at = now[0]
    for _ in range(10):
        now[0] += 1.0
        assert runtime.step()["phase"] == "running"
    assert len(reads) == 3 * per_observation

    now[0] = expired_at + SETTLED_REOBSERVE_SECONDS
    assert runtime.step()["phase"] == "running"
    assert len(reads) == 4 * per_observation


def test_rearm_apply_lock_inhibits_before_cloud_observation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    (tmp_path / APPLY_LOCK_PATH.name).write_text("locked", encoding="utf-8")

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "apply-lock-held"
    assert cloud.starts == []


def test_rearm_disabled_marker_inhibits_before_cloud_observation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    runtime.enabled_path.unlink()

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "vm-ha-removal-or-disable-active"
    assert cloud.starts == []


def test_rearm_serializes_the_only_start_writer(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    descriptor = os.open(tmp_path / REARM_LOCK_PATH.name, os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        status = runtime.step()
    finally:
        os.close(descriptor)

    assert status["phase"] == "inhibited"
    assert status["reason"] == "rearm-writer-busy"
    assert cloud.starts == []


def test_rearm_lock_inode_survives_sibling_state_cleanup(tmp_path: Path) -> None:
    first = _acquire_rearm_lock(tmp_path / REARM_LOCK_PATH.name, timeout_seconds=0)
    assert first is not None
    lock_path = tmp_path / REARM_LOCK_PATH.name
    before = lock_path.stat().st_ino
    (tmp_path / "status.json").write_text("{}", encoding="utf-8")
    (tmp_path / "status.json").unlink()

    assert lock_path.stat().st_ino == before
    assert _acquire_rearm_lock(lock_path, timeout_seconds=0) is None
    os.close(first)

    second = _acquire_rearm_lock(lock_path, timeout_seconds=0)
    assert second is not None
    try:
        assert lock_path.stat().st_ino == before
    finally:
        os.close(second)


def test_rearm_observes_foreign_transitional_start_without_mutation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(
        tmp_path, local_node_id="node-a", target_state=InstanceCloudState.TRANSITIONAL
    )

    status = runtime.step()

    assert status["phase"] == "starting"
    assert cloud.starts == []


def test_rearm_observes_its_submitted_transitional_start_without_resubmitting(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    _commit_restoration_authority(tmp_path, owner_node_id="node-a")
    cloud.start_target_state = InstanceCloudState.TRANSITIONAL

    first = runtime.step()
    second = runtime.step()

    assert first["phase"] == "starting"
    assert second["phase"] == "starting"
    assert len(cloud.starts) == 1
    authority = StandbyRestorationStore(tmp_path).load()
    assert authority is not None
    assert authority.attempt_count == 1


@pytest.mark.parametrize(
    "target_state",
    [
        InstanceCloudState.ERROR,
        InstanceCloudState.STOPPING,
        InstanceCloudState.UNKNOWN,
    ],
)
def test_rearm_blocks_ambiguous_or_unsafe_target_states(
    tmp_path: Path, target_state: InstanceCloudState
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a", target_state=target_state)

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == f"target-compute-{target_state.value}"
    assert cloud.starts == []


def test_rearm_finalizes_only_its_accepted_transitional_operation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(
        tmp_path, local_node_id="node-a", target_state=InstanceCloudState.TRANSITIONAL
    )
    operation_id = _operation_id(NODE_A_RECEIPT_ID, "node-b", "20")
    checkpoint = RearmCheckpoint(
        receipt_id=NODE_A_RECEIPT_ID,
        target_node_id="node-b",
        stopped_revision="20",
        operation_id=operation_id,
        phase="starting",
        attempted_at=90.0,
    )
    _write_checkpoint(tmp_path / REARM_CHECKPOINT_PATH.name, checkpoint)
    cloud.accepted = AcceptedCloudOperation(
        action_operation_id=operation_id,
        kind="start-instance",
        cloud_operation_id="cloud-operation-a",
    )

    status = runtime.step()

    assert status["phase"] == "running"
    assert cloud.starts == []
    assert cloud.finalized == [
        AcceptedCloudOperation(
            action_operation_id=operation_id,
            kind="start-instance",
            cloud_operation_id="cloud-operation-a",
        )
    ]


def test_rearm_start_failure_is_checkpointed_and_requires_retry(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    cloud.fail_start = True

    failed = runtime.step()
    cloud.fail_start = False
    status = runtime.step()

    assert failed["phase"] == "blocked"
    assert failed["reason"] == "compute-start-failed"
    assert status["phase"] == "blocked"
    assert status["reason"] == "explicit-retry-required"
    assert len(cloud.starts) == 1


def test_rearm_explicit_retry_reuses_the_stable_logical_operation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    cloud.fail_start = True
    assert runtime.step()["reason"] == "compute-start-failed"
    checkpoint = json.loads((tmp_path / REARM_CHECKPOINT_PATH.name).read_text())
    operation_id = checkpoint["operation_id"]
    config_path = tmp_path / "config-resolved.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "vm_ha": {
                    "enabled": True,
                    "node": {"node_id": "node-a"},
                    "runtime_binding": _binding().model_dump(mode="json"),
                }
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    request = request_rearm_retry(config_path=config_path, state_dir=tmp_path)
    cloud.fail_start = False
    status = runtime.step()

    assert request["target_node_id"] == "node-b"
    assert status["phase"] == "running"
    assert [item[1] for item in cloud.starts] == [operation_id, operation_id]
    assert not (tmp_path / REARM_REQUEST_PATH.name).exists()


def test_rearm_corrupt_checkpoint_fails_closed(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    (tmp_path / REARM_CHECKPOINT_PATH.name).write_text("{}", encoding="utf-8")

    status = runtime.step()
    assert status["phase"] == "blocked"
    assert status["reason"] == "rearm-checkpoint-invalid"
    assert cloud.starts == []


def test_rearm_corrupt_retry_request_fails_closed(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    (tmp_path / REARM_REQUEST_PATH.name).write_text("{}", encoding="utf-8")

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "rearm-request-invalid"
    assert cloud.starts == []


def test_rearm_corrupt_operation_journal_fails_closed(tmp_path: Path) -> None:
    runtime, cloud = _runtime(
        tmp_path, local_node_id="node-a", target_state=InstanceCloudState.TRANSITIONAL
    )
    operation_id = _operation_id(NODE_A_RECEIPT_ID, "node-b", "20")
    _write_checkpoint(
        tmp_path / REARM_CHECKPOINT_PATH.name,
        RearmCheckpoint(
            receipt_id=NODE_A_RECEIPT_ID,
            target_node_id="node-b",
            stopped_revision="20",
            operation_id=operation_id,
            phase="starting",
            attempted_at=90.0,
        ),
    )
    cloud.invalid_journal = True

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "cloud-operation-journal-invalid"
    assert cloud.starts == []


def test_rearm_corrupt_promotion_receipt_fails_closed(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    (tmp_path / PROMOTION_RECEIPT_PATH.name).write_text("{}", encoding="utf-8")

    status = runtime.step()
    assert status["phase"] == "blocked"
    assert status["reason"] == "promotion-receipt-invalid"
    assert cloud.starts == []


@pytest.mark.parametrize("checkpoint_phase", ["starting", "running"])
def test_rearm_clears_successful_accepted_journal_before_adopting_running(
    tmp_path: Path,
    checkpoint_phase: str,
) -> None:
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.RUNNING,
    )
    operation_id = _operation_id(NODE_A_RECEIPT_ID, "node-b", "20")
    checkpoint = RearmCheckpoint(
        receipt_id=NODE_A_RECEIPT_ID,
        target_node_id="node-b",
        stopped_revision="20",
        operation_id=operation_id,
        phase=checkpoint_phase,
        attempted_at=90.0,
    )
    _write_checkpoint(tmp_path / REARM_CHECKPOINT_PATH.name, checkpoint)
    cloud.accepted = AcceptedCloudOperation(
        action_operation_id=operation_id,
        kind="start-instance",
        cloud_operation_id="cloud-operation-a",
    )

    status = runtime.step()

    assert status["phase"] == "running"
    assert cloud.starts == []
    assert cloud.accepted is None
    assert cloud.finalized


def test_rearm_clears_bound_old_receipt_journal_before_next_promotion_start(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    old_operation_id = _operation_id("receipt-old", "node-b", "19")
    _write_checkpoint(
        tmp_path / REARM_CHECKPOINT_PATH.name,
        RearmCheckpoint(
            receipt_id="receipt-old",
            target_node_id="node-b",
            stopped_revision="19",
            operation_id=old_operation_id,
            phase="starting",
            attempted_at=80.0,
        ),
    )
    cloud.accepted = AcceptedCloudOperation(
        action_operation_id=old_operation_id,
        kind="start-instance",
        cloud_operation_id="cloud-operation-old",
    )
    cloud.finalize_target_state = None

    status = runtime.step()

    assert status["phase"] == "running"
    assert cloud.finalized[0].action_operation_id == old_operation_id
    assert cloud.starts == [("compute-b", _operation_id(NODE_A_RECEIPT_ID, "node-b", "20"))]


def test_rearm_blocks_unbound_or_unavailable_accepted_operation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    cloud.accepted = AcceptedCloudOperation(
        action_operation_id="foreign-operation",
        kind="start-instance",
        cloud_operation_id="cloud-operation-a",
    )

    status = runtime.step()

    assert status["phase"] == "blocked"
    assert status["reason"] == "cloud-operation-journal-unbound"
    assert cloud.starts == []

    operation_id = _operation_id(NODE_A_RECEIPT_ID, "node-b", "20")
    _write_checkpoint(
        tmp_path / REARM_CHECKPOINT_PATH.name,
        RearmCheckpoint(
            receipt_id=NODE_A_RECEIPT_ID,
            target_node_id="node-b",
            stopped_revision="20",
            operation_id=operation_id,
            phase="starting",
            attempted_at=90.0,
        ),
    )
    cloud.accepted = AcceptedCloudOperation(
        action_operation_id=operation_id,
        kind="start-instance",
        cloud_operation_id="cloud-operation-a",
    )
    cloud.fail_finalize = True
    status = runtime.step()
    assert status["reason"] == "cloud-operation-finalization-failed"
    assert cloud.accepted is not None
    assert cloud.starts == []


def test_explicit_retry_is_consumed_before_failure_and_never_replays_on_restart(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    cloud.fail_start = True
    assert runtime.step()["reason"] == "compute-start-failed"
    config_path = tmp_path / "config-resolved.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "vm_ha": {
                    "enabled": True,
                    "node": {"node_id": "node-a"},
                    "runtime_binding": _binding().model_dump(mode="json"),
                }
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    first_request = request_rearm_retry(config_path=config_path, state_dir=tmp_path)
    assert request_rearm_retry(config_path=config_path, state_dir=tmp_path) == first_request

    assert runtime.step()["reason"] == "compute-start-failed"
    assert not (tmp_path / REARM_REQUEST_PATH.name).exists()
    status = runtime.step()
    assert status["reason"] == "explicit-retry-required"
    assert len(cloud.starts) == 2

    second_request = request_rearm_retry(config_path=config_path, state_dir=tmp_path)
    assert second_request["request_id"] != first_request["request_id"]
    cloud.fail_start = False
    assert runtime.step()["phase"] == "running"
    assert len(cloud.starts) == 3


def test_rearm_rechecks_inhibition_immediately_before_start(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    original = runtime._inhibition_reason
    calls = 0

    def inhibition() -> str | None:
        nonlocal calls
        calls += 1
        if calls == 2:
            (tmp_path / APPLY_LOCK_PATH.name).write_text("locked", encoding="utf-8")
        return original()

    runtime._inhibition_reason = inhibition  # type: ignore[method-assign]

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "apply-lock-held"
    assert cloud.starts == []


def test_rearm_rechecks_auto_healing_policy_immediately_before_start(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    calls = 0

    def policy_inhibition() -> str | None:
        nonlocal calls
        calls += 1
        if calls == 2:
            return "standby-auto-healing-policy-disabled"
        return None

    runtime.auto_healing_inhibition_provider = policy_inhibition

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "standby-auto-healing-policy-disabled"
    assert cloud.starts == []


def test_rearm_finalizes_an_accepted_start_after_policy_is_disabled(
    tmp_path: Path,
) -> None:
    runtime, cloud = _runtime(
        tmp_path,
        local_node_id="node-a",
        target_state=InstanceCloudState.TRANSITIONAL,
    )
    operation_id = _operation_id(NODE_A_RECEIPT_ID, "node-b", "20")
    _write_checkpoint(
        tmp_path / REARM_CHECKPOINT_PATH.name,
        RearmCheckpoint(
            receipt_id=NODE_A_RECEIPT_ID,
            target_node_id="node-b",
            stopped_revision="20",
            operation_id=operation_id,
            phase="starting",
            attempted_at=90.0,
        ),
    )
    cloud.accepted = AcceptedCloudOperation(
        action_operation_id=operation_id,
        kind="start-instance",
        cloud_operation_id="cloud-operation-a",
    )
    runtime.auto_healing_inhibition_provider = lambda: "standby-auto-healing-policy-disabled"

    status = runtime.step()

    assert status["phase"] == "running"
    assert cloud.starts == []
    assert cloud.accepted is None
    assert len(cloud.finalized) == 1


def test_rearm_and_explicit_retry_are_blocked_by_mtls_rotation(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    operation_id = "d" * 64
    ManagedMTLSStore(tmp_path / "mtls").install_inhibition(
        operation_id=operation_id,
        cluster_id="cluster-a",
        node_id="node-a",
        generation_id="a" * 64,
    )

    status = runtime.step()

    assert status["phase"] == "inhibited"
    assert status["reason"] == "mtls-rotation-active"
    assert cloud.starts == []

    config_path = tmp_path / "config-resolved.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "vm_ha": {
                    "enabled": True,
                    "node": {"node_id": "node-a"},
                    "runtime_binding": _binding().model_dump(mode="json"),
                }
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="inhibited by mTLS rotation"):
        request_rearm_retry(config_path=config_path, state_dir=tmp_path)


def _reverse_generation_transfer(
    tmp_path: Path,
    *,
    owner: str = "node-a",
    first_effect: ActionKind = ActionKind.STOP_FORMER_OWNER,
) -> tuple[RearmRuntime, FakeCloud, dict[str, t.Any], SimpleNamespace, ControllerAction]:
    """Complete an old restoration, then admit a new generation on the non-owner."""
    old_runtime, _ = _runtime(tmp_path, local_node_id=owner)
    _commit_restoration_authority(tmp_path, owner_node_id=owner)
    assert old_runtime.step()["phase"] == "running"
    _advance_standby_restoration(
        status={
            "redundancy_ready": True,
            "observed_owner_node_id": owner,
            "allocation_id": "allocation-a",
            "generation_id": "a" * 64,
            "digests": DIGESTS,
        },
        state_dir=tmp_path,
        clock=lambda: 104.0,
    )
    assert StandbyRestorationStore(tmp_path).load().phase is RestorationPhase.COMPLETED
    generation = "d" * 64
    digests = {**DIGESTS, "configuration": generation}
    binding = old_runtime.binding.model_copy(
        update={"generation_id": generation, "configuration_digest": generation}
    )
    peer = old_runtime.peer
    local = old_runtime.local
    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id=owner,
        peer_node_id=peer.node_id,
        generation_id=generation,
        updated_at=110.0,
    )
    heartbeat = PeerHeartbeat(
        cluster_id="cluster-a",
        node_id=peer.node_id,
        boot_id=f"boot-{peer.node_id}",
        sequence=2,
        sent_at="1970-01-01T00:02:00Z",
        configured_role=peer.role,
        observed_owner_id=peer.node_id,
        generation_id=generation,
        mtls_epoch=1,
        certificate_fingerprint="d" * 64,
        digests=DigestSet.from_mapping(digests),
        service_healthy=True,
        route_ready=True,
        promotion_ready=True,
        auto_healing_policy_state="enabled",
        auto_healing_policy_digest=policy.decision_digest,
    )
    generation_store = AtomicGenerationStore(tmp_path / "generation-store")
    generation_store.save_accepted_peer_heartbeat(
        peer.node_id,
        heartbeat,
        replay_state=ReplayState(heartbeat.boot_id, heartbeat.sequence, ()),
    )
    PolicyAgreementStore(tmp_path).capture(policy=policy, heartbeat=heartbeat, captured_at=120.0)
    config = {
        "cluster_id": "cluster-a",
        "node": {"node_id": owner, "role": local.role.value},
        "generation": {"generation_id": generation, "digests": digests},
        "runtime_binding": binding.model_dump(mode="json"),
    }
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=None,
            transfer_effect_started=False,
            configured_role=ConfiguredRole(local.role),
            cluster_id="cluster-a",
            local_node_id=owner,
            peer_node_id=peer.node_id,
            cloud=CloudObservation(
                authoritative=True,
                allocation_id="allocation-a",
                observed_owner_node_id=peer.node_id,
                former_owner_node_id=peer.node_id,
                former_owner_compute_state=(
                    ComputeState.RUNNING
                    if first_effect is ActionKind.STOP_FORMER_OWNER
                    else ComputeState.STOPPED
                ),
                former_attachment_absent=False,
                former_attachment_exact=True,
                candidate_attachment_absent=True,
                candidate_attachment_exact=False,
                ownership_re_read_exact=False,
                ownership_epoch="9",
            ),
            local_generation_id=generation,
            local_digests=DigestSet.from_mapping(digests),
        )
    )
    action = ControllerAction(
        first_effect,
        "new-first-effect",
        "new-boot",
        peer.node_id,
        "allocation-a",
        "9",
        generation,
        DigestSet.from_mapping(digests),
    )
    cloud = FakeCloud(owner=local.compute_id, target_state=InstanceCloudState.STOPPED)
    runtime = RearmRuntime(
        binding=binding,
        local=local,
        peer=peer,
        cloud=cloud,
        state_dir=tmp_path,
        enabled_path=tmp_path / "enabled",
        clock=lambda: 200.0,
    )
    return runtime, cloud, config, snapshots, action


def _record_generation_transfer(
    tmp_path: Path, config: dict[str, t.Any], snapshots: SimpleNamespace, action: ControllerAction
) -> None:
    agent_main._record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=config,
        path=tmp_path / "transfer-lineage.json",
        clock=lambda: 121.0,
    )


def _commit_generation_transfer(tmp_path: Path, config: dict[str, t.Any]) -> None:
    owner = config["node"]["node_id"]
    from nebius_vpngw.agent.vm_ha_checkpoint import controller_checkpoint_to_dict
    from nebius_vpngw.agent.vm_ha_controller import ControllerCheckpoint, HAState, OwnershipContext

    (tmp_path / "controller-checkpoint.json").write_text(
        json.dumps(
            controller_checkpoint_to_dict(
                ControllerCheckpoint(
                    state=HAState.ACTIVE,
                    established_ownership_context=OwnershipContext(owner, "allocation-a", "10"),
                )
            )
        )
    )
    receipt = agent_main._commit_promotion_receipt(
        status={
            "promotion_ready": True,
            "data_plane_mode": "active",
            "observed_owner_node_id": owner,
            "cluster_id": "cluster-a",
            "allocation_id": "allocation-a",
            **config["generation"],
            "former_owner_compute_state": "stopped",
            "former_attachment_absent": True,
            "candidate_attachment_exact": True,
            "ownership_re_read_exact": True,
            "apply_locked": False,
            "pending_operation_id": None,
            "ownership_epoch": "10",
            "route_reconciliation": {
                "operation_id": "new-route",
                "owner_node_id": owner,
                "allocation_id": "allocation-a",
            },
        },
        config=config,
        lineage_path=tmp_path / "transfer-lineage.json",
        receipt_path=tmp_path / PROMOTION_RECEIPT_PATH.name,
        request_paths=(),
        clock=lambda: 150.0,
    )
    assert receipt is not None


@pytest.mark.parametrize("owner", ["node-a", "node-b"])
@pytest.mark.parametrize(
    "first_effect", [ActionKind.STOP_FORMER_OWNER, ActionKind.DETACH_FORMER_ATTACHMENT]
)
def test_reverse_generation_restoration_survives_expired_peer_and_starts_once(
    tmp_path: Path,
    owner: str,
    first_effect: ActionKind,
) -> None:
    runtime, cloud, config, snapshots, action = _reverse_generation_transfer(
        tmp_path,
        owner=owner,
        first_effect=first_effect,
    )
    _record_generation_transfer(tmp_path, config, snapshots, action)
    authorization = StandbyRestorationStore(tmp_path).load()
    assert authorization is not None
    assert authorization.phase is RestorationPhase.ARMED
    assert authorization.generation_id == "d" * 64
    assert authorization.first_operation_id == action.operation_id
    _commit_generation_transfer(tmp_path, config)
    assert StandbyRestorationStore(tmp_path).load().phase is RestorationPhase.COMMITTED
    # Use the production policy predicate: there is no fresh peer evidence at
    # rearm time (80 seconds after capture), and no injected policy bypass.
    assert runtime._auto_healing_inhibition_reason() is not None
    assert runtime.step()["phase"] == "running"
    assert runtime.step()["phase"] == "running"
    assert len(cloud.starts) == 1
    assert StandbyRestorationStore(tmp_path).load().phase is RestorationPhase.AWAITING_STANDBY


class _TransferCrash(BaseException):
    """A process interruption must escape availability exception handling."""


@pytest.mark.parametrize(
    "boundary",
    [
        "before-retirement",
        "after-retirement",
        "after-receipt-removal",
        "after-arm",
        "after-lineage",
        "after-promotion-receipt",
    ],
)
def test_reverse_generation_crash_replay_retains_one_restoration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    runtime, cloud, config, snapshots, action = _reverse_generation_transfer(tmp_path)
    retire = StandbyRestorationStore.retire_terminal
    unlink = agent_main._durably_unlink
    write = agent_main._atomic_write_json

    def interrupted_retire(self: StandbyRestorationStore, **kwargs: t.Any) -> None:
        if boundary == "after-retirement":
            retire(self, **kwargs)
        raise _TransferCrash

    def interrupted_unlink(path: Path) -> None:
        unlink(path)
        if path.name == PROMOTION_RECEIPT_PATH.name:
            raise _TransferCrash

    def interrupted_write(path: Path, payload: t.Any) -> None:
        if path.name == "transfer-lineage.json":
            if boundary == "after-lineage":
                write(path, payload)
            raise _TransferCrash
        write(path, payload)

    def interrupted_commit(self: StandbyRestorationStore, **kwargs: t.Any) -> None:
        raise _TransferCrash

    with monkeypatch.context() as patch:
        if boundary in {"before-retirement", "after-retirement"}:
            patch.setattr(StandbyRestorationStore, "retire_terminal", interrupted_retire)
        elif boundary == "after-receipt-removal":
            patch.setattr(agent_main, "_durably_unlink", interrupted_unlink)
        elif boundary in {"after-arm", "after-lineage"}:
            patch.setattr(agent_main, "_atomic_write_json", interrupted_write)
        else:
            patch.setattr(StandbyRestorationStore, "commit", interrupted_commit)
        with pytest.raises(_TransferCrash):
            _record_generation_transfer(tmp_path, config, snapshots, action)
            if boundary == "after-promotion-receipt":
                _commit_generation_transfer(tmp_path, config)
    assert cloud.starts == []
    # A new process sees only persisted state; all injected faults are gone.
    _record_generation_transfer(tmp_path, config, snapshots, action)
    _commit_generation_transfer(tmp_path, config)
    assert runtime.step()["phase"] == "running"
    assert runtime.step()["phase"] == "running"
    assert len(cloud.starts) == 1
    assert StandbyRestorationStore(tmp_path).load().generation_id == "d" * 64


@pytest.mark.parametrize("failure", ["read", "unlink", "fsync"])
def test_optional_restoration_cleanup_io_does_not_veto_fenced_promotion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: str,
) -> None:
    runtime, cloud, config, snapshots, action = _reverse_generation_transfer(tmp_path)
    load = StandbyRestorationStore.load
    retire = StandbyRestorationStore.retire_terminal
    first = True

    def unreadable_once(self: StandbyRestorationStore) -> t.Any:
        nonlocal first
        if first:
            first = False
            raise OSError("private diagnostic must never reach logs")
        return load(self)

    def fail_io(*args: t.Any, **kwargs: t.Any) -> t.NoReturn:
        raise OSError("private diagnostic must never reach logs")

    def retirement_io_failure(self: StandbyRestorationStore, **kwargs: t.Any) -> None:
        with monkeypatch.context() as patch:
            if failure == "unlink":
                patch.setattr(Path, "unlink", fail_io)
            else:
                patch.setattr(os, "fsync", fail_io)
            retire(self, **kwargs)

    with monkeypatch.context() as patch:
        if failure == "read":
            patch.setattr(StandbyRestorationStore, "load", unreadable_once)
        else:
            patch.setattr(StandbyRestorationStore, "retire_terminal", retirement_io_failure)
        _record_generation_transfer(tmp_path, config, snapshots, action)
    assert (tmp_path / "transfer-lineage.json").exists()
    _commit_generation_transfer(tmp_path, config)
    assert (tmp_path / PROMOTION_RECEIPT_PATH.name).exists()
    if failure == "fsync":
        # Deletion happened; the later durable arm and receipt supersede it.
        assert runtime.step()["phase"] == "running"
        assert len(cloud.starts) == 1
    else:
        # Retained unusable residue cannot become new restoration authority.
        assert StandbyRestorationStore(tmp_path).load() is None
        assert runtime.step()["phase"] == "inhibited"
        assert cloud.starts == []
    output = capsys.readouterr().out
    assert "prior-generation-cleanup-unavailable" in output
    assert "private diagnostic" not in output
    assert "node-a" not in output


@pytest.mark.parametrize("boundary", ["receipt-removal", "arm", "lineage"])
def test_required_transfer_durability_failure_prevents_external_effect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    _, _, config, snapshots, action = _reverse_generation_transfer(tmp_path)
    effects: list[ControllerAction] = []
    write = agent_main._atomic_write_json

    def failed_write(path: Path, payload: t.Any) -> None:
        if path.name == "transfer-lineage.json":
            raise OSError("lineage durability failed")
        write(path, payload)

    def fail(*args: t.Any, **kwargs: t.Any) -> t.NoReturn:
        raise OSError("required durability failed")

    if boundary == "receipt-removal":
        monkeypatch.setattr(agent_main, "_durably_unlink", fail)
    elif boundary == "arm":
        monkeypatch.setattr(StandbyRestorationStore, "arm", fail)
    else:
        monkeypatch.setattr(agent_main, "_atomic_write_json", failed_write)
    adapter = agent_main.VMHAEffectAdapter(
        {kind: effects.append for kind in ActionKind},
        receipt_path=tmp_path / "effect.json",
        before_effect=lambda accepted: _record_generation_transfer(
            tmp_path, config, snapshots, accepted
        ),
    )
    with pytest.raises(OSError):
        adapter.apply(action)
    assert effects == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("cluster_id", "foreign-cluster"),
        ("owner_node_id", "foreign-owner"),
        ("former_owner_node_id", "foreign-peer"),
        ("allocation_id", "foreign-allocation"),
        ("generation_id", "f" * 64),
        ("receipt_id", "0" * 64),
    ],
)
def test_reverse_generation_mismatched_receipt_never_grants_restoration(
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    runtime, cloud, config, snapshots, action = _reverse_generation_transfer(tmp_path)
    store = StandbyRestorationStore(tmp_path)
    previous = store.path.read_bytes()
    receipt_path = tmp_path / PROMOTION_RECEIPT_PATH.name
    receipt = json.loads(receipt_path.read_text())
    receipt[field] = value
    receipt_path.write_text(json.dumps(receipt))
    if field in {"cluster_id", "owner_node_id", "former_owner_node_id", "allocation_id"}:
        with pytest.raises(ValueError):
            _record_generation_transfer(tmp_path, config, snapshots, action)
    else:
        _record_generation_transfer(tmp_path, config, snapshots, action)
        assert store.path.read_bytes() == previous
        _commit_generation_transfer(tmp_path, config)
    assert runtime.step()["phase"] == (
        "inhibited" if field in {"generation_id", "receipt_id"} else "blocked"
    )
    assert cloud.starts == []


@pytest.mark.parametrize(
    "drift",
    ["corrupt", "active", "blocked", "policy-missing", "policy-generation", "agreement-missing"],
)
def test_reverse_generation_unusable_evidence_never_authorizes_start(
    tmp_path: Path,
    drift: str,
) -> None:
    runtime, cloud, config, snapshots, action = _reverse_generation_transfer(tmp_path)
    store = StandbyRestorationStore(tmp_path)
    if drift == "corrupt":
        store.path.write_text("{broken")
    elif drift in {"active", "blocked"}:
        record = store.load()
        assert record is not None
        # Existing accepted start fields make this a valid awaiting record.
        store._write(replace(record, phase=RestorationPhase.AWAITING_STANDBY))
        if drift == "blocked":
            store.block(
                receipt_id=record.promotion_receipt_id or "",
                reason="standby-timeout",
                updated_at=110.0,
            )
    elif drift == "policy-missing":
        AutoHealingPolicyStore(tmp_path).path.unlink()
    elif drift == "policy-generation":
        AutoHealingPolicyStore(tmp_path).initialize(
            cluster_id="cluster-a",
            node_id=runtime.local.node_id,
            peer_node_id=runtime.peer.node_id,
            generation_id="f" * 64,
            updated_at=121.0,
        )
    else:
        PolicyAgreementStore(tmp_path).path.unlink()
    retained = store.path.read_bytes()
    _record_generation_transfer(tmp_path, config, snapshots, action)
    if drift in {"corrupt", "active", "blocked"}:
        assert store.path.read_bytes() == retained
    _commit_generation_transfer(tmp_path, config)
    assert runtime.step()["phase"] == "inhibited"
    assert cloud.starts == []


@pytest.mark.parametrize("local_node_id", ["node-a", "node-b"])
def test_rearm_tracks_replaced_peer_without_restarting_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_node_id: str
) -> None:
    from nebius_vpngw.agent.vm_ha_rearm import RearmCloudObservationUnavailable

    runtime, cloud = _runtime(
        tmp_path, local_node_id=local_node_id, target_state=InstanceCloudState.RUNNING
    )
    peer = runtime.peer
    # The production service remains running while managed mTLS publishes the
    # replacement identity. No config reload or owner restart is part of this path.
    runtime.peer_binding_provider = lambda: peer
    assert runtime.step()["phase"] == "running"
    old_compute_id = peer.compute_id
    replacement = peer.model_copy(update={"compute_id": old_compute_id + "-replacement"})
    cloud.instances[replacement.compute_id] = replace(
        cloud.instances.pop(old_compute_id), instance_id=replacement.compute_id
    )
    original = cloud.observe_instance
    reads: list[str] = []

    def observe(instance_id: str) -> ComputeObservation:
        reads.append(instance_id)
        if instance_id == old_compute_id:
            raise RearmCloudObservationUnavailable("rearm-cloud-observation-unavailable")
        return original(instance_id)

    monkeypatch.setattr(cloud, "observe_instance", observe)
    peer = replacement
    result = runtime.step()
    assert result["phase"] == "running", result
    assert old_compute_id not in reads
    assert replacement.compute_id in reads
    assert cloud.starts == []


@pytest.mark.parametrize(
    "failure",
    [
        "unavailable",
        "foreign-node",
        "changed-interface",
        "empty-compute",
        "pending",
        "malformed-journal",
    ],
)
def test_rearm_replacement_peer_failure_does_not_observe_or_mutate_cloud(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    original_peer = runtime.peer
    checkpoint = tmp_path / REARM_CHECKPOINT_PATH.name

    def provider():
        if failure == "unavailable":
            raise RuntimeError("sensitive diagnostic must not escape")
        updates = {"compute_id": "compute-b-new"}
        if failure == "foreign-node":
            updates["node_id"] = "foreign"
        if failure == "changed-interface":
            updates["network_interface_name"] = "eth9"
        if failure == "empty-compute":
            updates["compute_id"] = ""
        return original_peer.model_copy(update=updates)

    runtime.peer_binding_provider = provider
    if failure == "pending":
        cloud.accepted = AcceptedCloudOperation(
            action_operation_id="existing-start",
            kind="start-instance",
            cloud_operation_id="provider-operation",
        )
    if failure == "malformed-journal":
        cloud.invalid_journal = True

    def unexpected_read(*_args):
        pytest.fail("invalid peer identity must stop before cloud observation")

    monkeypatch.setattr(cloud, "observe_instance", unexpected_read)
    monkeypatch.setattr(cloud, "observe_allocation", unexpected_read)
    result = runtime.step()
    assert result["phase"] == "blocked"
    assert result["reason"] == (
        "rearm-peer-change-operation-pending"
        if failure == "pending"
        else "rearm-peer-binding-unavailable"
    )
    assert runtime.peer == original_peer
    assert cloud.starts == cloud.finalized == []
    assert not checkpoint.exists()
    assert "sensitive" not in json.dumps(result)


def test_rearm_inhibition_precedes_live_peer_refresh(tmp_path: Path) -> None:
    runtime, cloud = _runtime(tmp_path, local_node_id="node-a")
    (tmp_path / APPLY_LOCK_PATH.name).touch()

    def unexpected_refresh():
        pytest.fail("inhibited rearm must not refresh peer identity")

    runtime.peer_binding_provider = unexpected_refresh
    assert runtime.step()["reason"] == "apply-lock-held"
    assert cloud.starts == []


def test_default_rearm_reads_current_managed_peer_each_cycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nebius_vpngw.agent import vm_ha_rearm as rearm

    binding = _binding()
    local, peer = binding.nodes
    cloud = FakeCloud(owner=local.compute_id, target_state=InstanceCloudState.RUNNING)
    client = cloud_client()
    selected = SimpleNamespace(node_id=peer.node_id, compute_id=peer.compute_id)
    calls = []

    def snapshot():
        calls.append(selected.compute_id)
        return SimpleNamespace(
            cluster_id=binding.cluster_id,
            node_id=local.node_id,
            compute_id=local.compute_id,
            current_peer=selected,
            peers=(selected,),
        )

    monkeypatch.setattr(rearm, "_boot_id", lambda: "boot-a")
    monkeypatch.setattr(rearm, "begin_runtime_identity_preflight", lambda **_kw: None)
    monkeypatch.setattr(
        rearm,
        "_read_config",
        lambda _path: {
            "runtime_binding": binding.model_dump(),
            "node": {"node_id": local.node_id},
        },
    )
    monkeypatch.setattr(rearm, "runtime_identity_binding_is_explicit", lambda *_args: True)
    monkeypatch.setattr(rearm, "validate_installed_credential_bundle", lambda *_args: object())
    monkeypatch.setattr(rearm, "build_identity_bound_client", lambda **_kw: client)
    monkeypatch.setattr(rearm, "SDKRearmCloudPort", lambda *_args, **_kw: cloud)
    monkeypatch.setattr(
        rearm,
        "ManagedMTLSStore",
        lambda *_args, **_kw: SimpleNamespace(
            snapshot=snapshot,
            inhibition_operation_id=lambda: None,
        ),
    )
    active = rearm.build_default_rearm_runtime(state_dir=tmp_path)
    active.runtime.enabled_path = tmp_path / "enabled"
    active.runtime.enabled_path.touch()
    active.runtime.auto_healing_inhibition_provider = lambda: None
    _write_receipt(tmp_path / PROMOTION_RECEIPT_PATH.name, owner=local.node_id)
    try:
        assert active.step()["phase"] == "running"
        replacement = selected.compute_id + "-new"
        cloud.instances[replacement] = replace(
            cloud.instances.pop(selected.compute_id), instance_id=replacement
        )
        selected = SimpleNamespace(node_id=peer.node_id, compute_id=replacement)
        assert active.step()["phase"] == "running"
        assert calls == [peer.compute_id, replacement]
        assert active.runtime.peer.compute_id == replacement
        assert cloud.starts == []
    finally:
        active.close()
