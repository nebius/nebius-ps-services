from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from nebius_vpngw.agent.main import (
    DefaultVMHAControllerRuntime,
    VMHACheckpointFileStore,
    VMHAControllerRuntime,
    VMHAEffectAdapter,
    VMHASnapshotAdapter,
    VMHASnapshotProviders,
    _advance_standby_restoration,
    _commit_promotion_receipt,
    _manual_failback_provider,
    _manual_failover_provider,
    _project_auto_healing_status,
    _project_transfer_progress,
    _promotion_committed_for_status,
    _read_vm_ha_config,
    _record_transfer_effect_lineage,
    _run_vm_ha_controller,
    _strict_apply_lock_record,
    _typed_transfer_intent_provider,
    _vm_ha_transfer_effect_guard,
    build_default_vm_ha_controller_runtime,
    build_vm_ha_controller_runtime,
    commit_vm_ha_standby_replacement_peer_binding,
    install_vm_ha_removal_inhibition,
    install_vm_ha_standby_replacement_inhibition,
    release_vm_ha_standby_replacement_inhibition,
    request_manual_failback,
    request_manual_failover,
    verify_vm_ha_apply_lock_quiescent,
    verify_vm_ha_removal_quiescent,
    verify_vm_ha_standby_replacement_quiescent,
    vm_ha_status,
)
from nebius_vpngw.agent.routing_guard import (
    _remove_table_220,
    enforce_periodic_routing_invariants,
    enforce_vm_ha_passive_routing_hygiene,
    has_table_220_rule,
    require_vm_ha_current_boot_ready,
    require_vm_ha_route_maintenance_ready,
)
from nebius_vpngw.agent.vm_ha import AtomicGenerationStore
from nebius_vpngw.agent.vm_ha.auto_healing import (
    AutoHealingPolicyError,
    AutoHealingPolicyPhase,
    AutoHealingPolicyRecord,
    AutoHealingPolicyStore,
    AutoHealingRecoveryPhase,
    AutoHealingRecoveryRecord,
    AutoHealingRecoveryStore,
    StandbyAutoHealing,
    policy_decision_digest,
    require_auto_healing_writer_quiescent,
)
from nebius_vpngw.agent.vm_ha.inhibition import (
    STANDBY_REPLACEMENT_INHIBITION_FILENAME,
    STANDBY_REPLACEMENT_INHIBITION_SCHEMA,
    STANDBY_REPLACEMENT_RELEASE_FILENAME,
    STANDBY_REPLACEMENT_RELEASE_SCHEMA,
    standby_replacement_inhibition_operation_id,
    standby_replacement_release_operation_id,
)
from nebius_vpngw.agent.vm_ha.models import (
    DigestSet,
    HeartbeatEvidence,
    PeerHeartbeat,
    StalePeerStateError,
    StateValidationError,
)
from nebius_vpngw.agent.vm_ha.progress import (
    TransferProgressIdentity,
    TransferProgressStore,
    planned_request_fingerprint,
)
from nebius_vpngw.agent.vm_ha.promotion_receipt import (
    PROMOTION_RECEIPT_SCHEMA,
    promotion_receipt_id_v1,
)
from nebius_vpngw.agent.vm_ha.restoration import (
    RESTORATION_AUTHORIZATION_FILENAME,
    PolicyAgreementStore,
    RestorationPhase,
    RestorationSource,
    StandbyRestorationError,
    StandbyRestorationStore,
)
from nebius_vpngw.agent.vm_ha.runtime import VMHARuntimePorts, _expected_bgp_exports
from nebius_vpngw.agent.vm_ha.transport import PeerTransportError
from nebius_vpngw.agent.vm_ha_controller import (
    ActionKind,
    CloudObservation,
    ComputeState,
    ConfiguredRole,
    ControllerAction,
    ControllerCheckpoint,
    ControllerResult,
    ControllerSnapshot,
    DataPlaneMode,
    HAState,
    LocalReadiness,
    RecoverableController,
    RouteReconciliationContext,
    TransferIntent,
    VMHAController,
)
from nebius_vpngw.agent.vm_ha_rearm import REARM_LOCK_PATH, _acquire_rearm_lock
from nebius_vpngw.schema import VMHARouteTarget, VMHARuntimeBinding


def _runtime_config() -> dict[str, object]:
    digest = "a" * 64
    credentials_path = "/etc/nebius-vpngw/vm-ha/nebius-credentials.json"
    route_targets = (
        VMHARouteTarget(
            project_id="project-a",
            network_id="network-a",
            workload_subnet_id="subnet-a",
            route_table_id="route-table-a",
        ),
    )
    return {
        "cluster_id": "cluster-a",
        "node": {"node_id": "node-a", "role": "active"},
        "generation": {
            "generation_id": digest,
            "digests": {"configuration": digest, "static_routes": "b" * 64, "bgp_policy": "c" * 64},
        },
        "runtime_binding": {
            "cluster_id": "cluster-a",
            "shared_allocation_id": "allocation-a",
            "nodes": [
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
            ],
            "route_targets": [target.model_dump(mode="json") for target in route_targets],
            "route_runtime_id": VMHARuntimeBinding.derive_route_runtime_id(
                "cluster-a", "allocation-a", route_targets
            ),
            "generation_id": digest,
            "configuration_digest": digest,
            "static_routes_digest": "b" * 64,
            "bgp_policy_digest": "c" * 64,
        },
    }


def _passive_runtime_config() -> dict[str, object]:
    config = _runtime_config()
    config["node"] = {"node_id": "node-b", "role": "passive"}
    return config


def _promotion_receipt(*, owner: str = "node-b", epoch: str = "9") -> dict[str, object]:
    return {
        "schema": "nebius-vpngw/vm-ha-promotion-receipt-v1",
        "receipt_id": "receipt-a",
        "intent": "planned-failover",
        "cluster_id": "cluster-a",
        "owner_node_id": owner,
        "former_owner_node_id": "node-a",
        "allocation_id": "allocation-a",
        "ownership_epoch": epoch,
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "route_operation_id": "route-operation-a",
        "committed_at": 10.0,
        "common_cutover_seconds": 5.0,
    }


def _durable_restoration_receipt(
    tmp_path: Path,
    digests: object,
) -> dict[str, object]:
    receipt: dict[str, object] = {
        "schema": PROMOTION_RECEIPT_SCHEMA,
        "intent": "planned-failback",
        "cluster_id": "cluster-a",
        "owner_node_id": "node-a",
        "former_owner_node_id": "node-b",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": digests,
        "ownership_epoch": "revision-10",
        "route_operation_id": "route-operation",
        "committed_at": 21.0,
        "common_cutover_seconds": 1.0,
    }
    receipt["receipt_id"] = promotion_receipt_id_v1(
        allocation_id="allocation-a",
        first_operation_id="first-effect",
        generation_id="a" * 64,
        intent="planned-failback",
        owner_node_id="node-a",
        ownership_epoch="revision-10",
        route_operation_id="route-operation",
    )
    (tmp_path / "promotion-receipt.json").write_text(
        json.dumps(receipt),
        encoding="utf-8",
    )
    return receipt


def _automatic_lineage() -> dict[str, object]:
    return {
        "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
        "intent": "automatic-failover",
        "cluster_id": "cluster-a",
        "candidate_node_id": "node-b",
        "former_owner_node_id": "node-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "first_operation_id": "post-promotion-prepare",
        "started_at": 20.0,
    }


def _apply_owner_adoption() -> dict[str, object]:
    return {
        "schema": "nebius-vpngw/vm-ha-apply-owner-adoption-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-b",
        "peer_node_id": "node-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "operation_id": "f" * 64,
    }


@pytest.mark.parametrize("delay", [12, 20])
def test_default_runtime_keeps_heartbeats_fresh_during_multiple_cloud_observations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delay: int
) -> None:
    """Pump the sender's clock while the real controller thread is blocked in a read."""
    now = [0.0]
    entered, release = threading.Event(), threading.Event()
    sent, cloud_reads, errors = [], [], []
    cloud = CloudObservation(
        True, "allocation-a", "node-a", "node-b", ComputeState.STOPPED, True, True, True, "7"
    )

    def observe_cloud():
        cloud_reads.append(True)
        entered.set()
        assert release.wait(5)
        return cloud

    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=observe_cloud,
            data_plane=lambda: DataPlaneMode.ACTIVE,
            routes=lambda: None,
        ),
        state_dir=tmp_path,
        clock=lambda: now[0],
        boot_id=lambda: "boot-a",
    )

    def step():
        adapter.observe()
        return {"promotion_ready": False}

    runtime = DefaultVMHAControllerRuntime(
        SimpleNamespace(
            snapshots=adapter, step=step, controller=SimpleNamespace(effects=SimpleNamespace())
        ),
        SimpleNamespace(
            install_shutdown_guard=lambda **kw: None,
            heartbeat=lambda **kw: kw,
            peer_runtime=SimpleNamespace(
                prepare=lambda hb: hb, send=lambda payload, **kw: sent.append((now[0], payload))
            ),
            close=lambda: None,
        ),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        clock=lambda: now[0],
    )
    monkeypatch.setattr(runtime, "_start_peer_listener", lambda: None)
    monkeypatch.setattr(runtime.publisher, "start", lambda: None)

    def run():
        try:
            runtime.step()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert entered.wait(2)
        for _ in range(delay):
            now[0] += 1
            runtime.publisher.publish()
        assert worker.is_alive()
        assert len(sent) == delay and len(cloud_reads) == 1
        assert max(b[0] - a[0] for a, b in zip(sent, sent[1:], strict=False)) == 1
        assert all(item[1]["snapshot"] is None for item in sent)
        assert all(item[1]["evidence"].state == "unknown" for item in sent)
    finally:
        release.set()
        worker.join(5)
        runtime.close()
    assert not errors and not worker.is_alive()


def test_snapshot_adapter_requires_binding_and_observes_current_guard(tmp_path: Path) -> None:
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}), encoding="utf-8")
    cloud = CloudObservation(
        True, "allocation-a", "node-a", "node-b", ComputeState.STOPPED, True, True, True, "7"
    )
    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
        ),
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )
    snapshot = adapter.observe()
    assert (snapshot.local_node_id, snapshot.peer_node_id) == ("node-a", "node-b")
    assert snapshot.guard_boot_id == "boot-a"
    assert (
        snapshot.route_reconciliation_context.route_runtime_id
        == (
            _runtime_config()["runtime_binding"]["route_runtime_id"]  # type: ignore[index]
        )
    )
    config = _runtime_config()
    config.pop("runtime_binding")
    with pytest.raises(ValueError, match="runtime binding"):
        VMHASnapshotAdapter(config=config, providers=adapter.providers)


def test_snapshot_adapter_keeps_mtls_transfer_inhibition_out_of_apply_lock(
    tmp_path: Path,
) -> None:
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}), encoding="utf-8")
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.STOPPED,
        True,
        True,
        True,
        "7",
    )

    def providers(*, apply_operation_id: str | None) -> VMHASnapshotProviders:
        return VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
            apply_lock_operation_id=lambda: apply_operation_id,
            transfer_inhibition_operation_id=lambda: "b" * 64,
        )

    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=providers(apply_operation_id=None),
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    snapshot = adapter.observe()

    assert snapshot.apply_locked is False
    assert snapshot.transfer_inhibited is True
    assert snapshot.standby_replacement_inhibited is False
    assert adapter.last_transfer_inhibition_operation_id == "b" * 64

    conflicting = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=providers(apply_operation_id="c" * 64),
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )
    with pytest.raises(ValueError, match="conflicting writer inhibitions"):
        conflicting.observe()


def test_snapshot_adapter_identifies_exact_standby_replacement_inhibition(
    tmp_path: Path,
) -> None:
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a"}),
        encoding="utf-8",
    )
    operation_id = "b" * 64
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.STOPPED,
        True,
        True,
        True,
        "7",
    )
    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
            transfer_inhibition_operation_id=lambda: operation_id,
            standby_replacement_inhibition_operation_id=lambda: operation_id,
        ),
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    snapshot = adapter.observe()

    assert snapshot.transfer_inhibited is True
    assert snapshot.standby_replacement_inhibited is True


def test_controller_status_proves_processed_quiescent_mtls_inhibition(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-b",
        ComputeState.RUNNING,
        False,
        False,
        False,
        "7",
        former_attachment_exact=True,
        candidate_attachment_absent=True,
    )
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    operation_id = "b" * 64
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
            transfer_inhibition_operation_id=lambda: operation_id,
        ),
        handlers={kind: (lambda _action: None) for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    _run_vm_ha_controller(runtime, once=True, config_path=config_path)
    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["state"] == "blocked"
    assert status["reasons"] == ["mtls-rotation-active"]
    assert status["controller_capabilities"] == [
        "independent-heartbeat-v6",
        "connection-tunnel-selection-v1",
        "exclusive-bgp-selection-v1",
        "bgp-tunnel-preference-v1",
        "vm-ha-mtls-rotation-quiescence-v1",
        "vm-ha-live-peer-replacement-v5",
        "vm-ha-standby-replacement-inhibition-v2",
        "vm-ha-standby-restoration-v3",
    ]
    assert status["transfer_inhibition_operation_id"] == operation_id
    assert status["transfer_inhibition_quiescent"] is True

    (tmp_path / "accepted-cloud-operation.json").write_text("{}", encoding="utf-8")
    _run_vm_ha_controller(runtime, once=True, config_path=config_path)
    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["transfer_inhibition_operation_id"] == operation_id
    assert status["transfer_inhibition_quiescent"] is False


def test_runtime_config_includes_resolved_top_level_bgp_export_policy(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "gateway": {
                    "local_prefixes": ["10.96.0.0/13"],
                },
                "connections": [
                    {
                        "name": "peer-a",
                        "bgp": {"advertise_local_prefixes": True},
                        "tunnels": [
                            {
                                "ha_role": "active",
                                "inner_remote_ip": "169.254.10.2",
                            }
                        ],
                    }
                ],
                "vm_ha": _runtime_config(),
            }
        ),
        encoding="utf-8",
    )

    config = _read_vm_ha_config(path)

    assert config is not None
    assert config["gateway"] == {
        "local_prefixes": ["10.96.0.0/13"],
    }
    assert _expected_bgp_exports(config, [{"connection": "peer-a"}]) == {
        "169.254.10.2": frozenset({"10.96.0.0/13"})
    }


def test_runtime_config_preserves_omitted_and_explicitly_disabled_vm_ha(tmp_path: Path) -> None:
    omitted = tmp_path / "omitted.yaml"
    disabled = tmp_path / "disabled.yaml"
    omitted.write_text("connections: []\n", encoding="utf-8")
    disabled.write_text("vm_ha:\n  enabled: false\n", encoding="utf-8")

    assert _read_vm_ha_config(omitted) is None
    assert _read_vm_ha_config(disabled) is None


def test_default_durable_gates_validate_exact_records(tmp_path: Path) -> None:
    apply_path = tmp_path / "apply.lock.json"
    assert (
        _strict_apply_lock_record(
            apply_path,
            cluster_id="cluster-a",
            node_id="node-a",
            generation_id="a" * 64,
        )
        is None
    )
    apply_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-apply-lock-v2",
                "apply_locked": True,
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "operation_id": "b" * 64,
            }
        ),
        encoding="utf-8",
    )
    assert (
        _strict_apply_lock_record(
            apply_path,
            cluster_id="cluster-a",
            node_id="node-a",
            generation_id="a" * 64,
        )
        == "b" * 64
    )
    assert (
        _strict_apply_lock_record(
            apply_path,
            cluster_id="cluster-a",
            node_id="node-a",
            generation_id="c" * 64,
        )
        == "b" * 64
    )
    with pytest.raises(ValueError, match="another node"):
        _strict_apply_lock_record(
            apply_path,
            cluster_id="cluster-a",
            node_id="node-b",
            generation_id="a" * 64,
        )
    apply_path.write_text('{"apply_locked":true}', encoding="utf-8")
    with pytest.raises(ValueError, match="apply-lock"):
        _strict_apply_lock_record(
            apply_path,
            cluster_id="cluster-a",
            node_id="node-a",
            generation_id="a" * 64,
        )


def test_removal_inhibition_serializes_and_requires_quiescent_controller(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    operation_id = "d" * 64

    inhibition = install_vm_ha_removal_inhibition(
        operation_id,
        config_path=config_path,
        state_dir=tmp_path,
    )

    assert inhibition == {
        "schema": "nebius-vpngw/vm-ha-removal-inhibition-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "generation_id": "a" * 64,
        "operation_id": operation_id,
    }
    assert (
        install_vm_ha_removal_inhibition(
            operation_id,
            config_path=config_path,
            state_dir=tmp_path,
        )
        == inhibition
    )
    (tmp_path / "status.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-status-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "apply_locked": True,
                "apply_operation_id": operation_id,
                "pending_operation_id": None,
                "promotion_ready": False,
                "standby_ready": False,
            }
        ),
        encoding="utf-8",
    )

    assert (
        verify_vm_ha_removal_quiescent(
            operation_id,
            config_path=config_path,
            state_dir=tmp_path,
            boot_id=lambda: "boot-a",
        )["schema"]
        == "nebius-vpngw/vm-ha-removal-quiescent-v1"
    )

    (tmp_path / "accepted-cloud-operation.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="quiescent controller"):
        verify_vm_ha_removal_quiescent(
            operation_id,
            config_path=config_path,
            state_dir=tmp_path,
            boot_id=lambda: "boot-a",
        )


def test_removal_inhibition_never_overwrites_a_foreign_apply_lock(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    (tmp_path / "apply.lock").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-apply-lock-v2",
                "apply_locked": True,
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "operation_id": "e" * 64,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="conflicts with another apply operation"):
        install_vm_ha_removal_inhibition(
            "d" * 64,
            config_path=config_path,
            state_dir=tmp_path,
        )


def test_standby_replacement_inhibition_preserves_active_owner_and_releases_idempotently(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    operation_id = "d" * 64

    inhibition = install_vm_ha_standby_replacement_inhibition(
        operation_id,
        config_path=config_path,
        state_dir=tmp_path,
    )

    assert inhibition == {
        "schema": "nebius-vpngw/vm-ha-standby-replacement-inhibition-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "generation_id": "a" * 64,
        "operation_id": operation_id,
    }
    assert not (tmp_path / "apply.lock").exists()
    (tmp_path / "status.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-status-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "state": "degraded",
                "reasons": ["peer-generation-unavailable"],
                "guard_boot_id": "boot-a",
                "data_plane_mode": "active",
                "promotion_ready": True,
                "observed_owner_node_id": "node-a",
                "apply_locked": False,
                "apply_operation_id": None,
                "transfer_inhibition_operation_id": operation_id,
                "transfer_inhibition_quiescent": True,
                "pending_operation_id": None,
                "controller_capabilities": [
                    "vm-ha-live-peer-replacement-v5",
                    "vm-ha-standby-replacement-inhibition-v2",
                ],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "guard.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-guard-v1",
                "guard_boot_id": "boot-a",
                "data_plane_mode": "active",
            }
        ),
        encoding="utf-8",
    )

    assert (
        verify_vm_ha_standby_replacement_quiescent(
            operation_id,
            config_path=config_path,
            state_dir=tmp_path,
            boot_id=lambda: "boot-a",
        )["schema"]
        == "nebius-vpngw/vm-ha-standby-replacement-quiescent-v1"
    )
    released = release_vm_ha_standby_replacement_inhibition(
        operation_id,
        config_path=config_path,
        state_dir=tmp_path,
        boot_id=lambda: "boot-a",
    )
    assert released["schema"] == "nebius-vpngw/vm-ha-standby-replacement-release-v1"
    assert not (tmp_path / "standby-replacement.inhibition.json").exists()
    assert (tmp_path / "standby-replacement.release.json").exists()
    assert (
        release_vm_ha_standby_replacement_inhibition(
            operation_id,
            config_path=config_path,
            state_dir=tmp_path,
            boot_id=lambda: "boot-a",
        )
        == released
    )


@pytest.mark.parametrize(
    ("reader", "filename", "schema", "record_name"),
    (
        (
            standby_replacement_inhibition_operation_id,
            STANDBY_REPLACEMENT_INHIBITION_FILENAME,
            STANDBY_REPLACEMENT_INHIBITION_SCHEMA,
            "inhibition",
        ),
        (
            standby_replacement_release_operation_id,
            STANDBY_REPLACEMENT_RELEASE_FILENAME,
            STANDBY_REPLACEMENT_RELEASE_SCHEMA,
            "release",
        ),
    ),
)
def test_standby_replacement_record_reader_is_strict_and_identity_bound(
    tmp_path: Path,
    reader,
    filename: str,
    schema: str,
    record_name: str,
) -> None:
    identity = {
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "generation_id": "a" * 64,
    }
    operation_id = "d" * 64
    path = tmp_path / filename

    assert reader(tmp_path, **identity) is None

    payload = {
        "schema": schema,
        **identity,
        "operation_id": operation_id,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert reader(tmp_path, **identity) == operation_id

    path.unlink()
    target = tmp_path / f"{filename}.target"
    target.write_text(json.dumps(payload), encoding="utf-8")
    path.symlink_to(target)
    with pytest.raises(ValueError, match=rf"{record_name} path is invalid"):
        reader(tmp_path, **identity)

    path.unlink()
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match=rf"{record_name} is malformed"):
        reader(tmp_path, **identity)

    path.write_text(json.dumps({**payload, "unexpected": True}), encoding="utf-8")
    with pytest.raises(ValueError, match=rf"{record_name} is invalid"):
        reader(tmp_path, **identity)

    path.write_text(
        json.dumps({**payload, "generation_id": "b" * 64}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=rf"{record_name} identity is stale"):
        reader(tmp_path, **identity)


def test_standby_replacement_inhibition_retires_exact_superseded_terminal_restoration(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    store = _awaiting_restoration(tmp_path)
    awaiting = store.load()
    assert awaiting is not None
    completed = store.complete(
        receipt_id=str(awaiting.promotion_receipt_id),
        updated_at=25.0,
    )
    receipt = json.loads(store.receipt_path.read_text(encoding="utf-8"))
    receipt.update(
        intent="apply-owner-adoption",
        ownership_epoch="revision-11",
        route_operation_id="apply-route-operation",
    )
    receipt["receipt_id"] = promotion_receipt_id_v1(
        allocation_id=completed.allocation_id,
        first_operation_id=str(completed.first_operation_id),
        generation_id=completed.generation_id,
        intent="apply-owner-adoption",
        owner_node_id=completed.owner_node_id,
        ownership_epoch="revision-11",
        route_operation_id="apply-route-operation",
    )
    store.receipt_path.write_text(json.dumps(receipt), encoding="utf-8")

    inhibition = install_vm_ha_standby_replacement_inhibition(
        "d" * 64,
        config_path=config_path,
        state_dir=tmp_path,
    )

    assert inhibition["operation_id"] == "d" * 64
    assert not store.path.exists()


def test_standby_replacement_peer_binding_commit_changes_only_peer_compute(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.yaml"
    current = {"vm_ha": _runtime_config()}
    config_path.write_text(yaml.safe_dump(current, sort_keys=False), encoding="utf-8")
    config_path.chmod(0o600)
    operation_id = "d" * 64
    install_vm_ha_standby_replacement_inhibition(
        operation_id,
        config_path=config_path,
        state_dir=tmp_path,
    )
    staged = yaml.safe_load(yaml.safe_dump(current))
    staged["vm_ha"]["runtime_binding"]["nodes"][1]["compute_id"] = "compute-b-new"
    staged_dir = tmp_path / "staged"
    staged_dir.mkdir()
    staged_path = staged_dir / f"{'a' * 64}.yaml"
    staged_path.write_text(yaml.safe_dump(staged, sort_keys=False), encoding="utf-8")
    staged_path.chmod(0o600)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.ManagedMTLSStore",
        lambda *_args, **_kwargs: SimpleNamespace(
            snapshot=lambda: SimpleNamespace(
                peers=(SimpleNamespace(node_id="node-b", compute_id="compute-b-new", epoch=2),)
            )
        ),
    )

    receipt = commit_vm_ha_standby_replacement_peer_binding(
        operation_id,
        config_path=config_path,
        state_dir=tmp_path,
        staged_dir=staged_dir,
    )

    installed = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert receipt["schema"] == "vm-ha-live-peer-replacement-v5"
    assert installed["vm_ha"]["runtime_binding"]["nodes"][1]["compute_id"] == ("compute-b-new")
    assert (
        installed["vm_ha"]["runtime_binding"]["nodes"][0]
        == (current["vm_ha"]["runtime_binding"]["nodes"][0])
    )


def test_manual_failback_provider_requires_exact_current_identity(tmp_path: Path) -> None:
    failback_path = tmp_path / "manual-failback.json"
    failback_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-manual-failback-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "requested_at": 10.0,
            }
        ),
        encoding="utf-8",
    )
    requested = _manual_failback_provider(state_dir=tmp_path, config=_runtime_config())
    assert requested()
    failback_path.write_text(
        failback_path.read_text(encoding="utf-8").replace("cluster-a", "stale-cluster"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid or stale"):
        requested()


def test_manual_failover_provider_requires_exact_current_identity(tmp_path: Path) -> None:
    failover_path = tmp_path / "manual-failover.json"
    failover_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "requested_at": 10.0,
            }
        ),
        encoding="utf-8",
    )

    config = _runtime_config()
    config["node"] = {"node_id": "node-a", "role": "passive"}
    requested = _manual_failover_provider(state_dir=tmp_path, config=config)

    assert requested()
    failover_path.write_text(
        failover_path.read_text(encoding="utf-8").replace(
            "vm-ha-manual-failover-v1", "vm-ha-manual-failback-v1"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid or stale"):
        requested()


@pytest.mark.parametrize(
    ("role", "request_fn", "intent"),
    (
        ("active", request_manual_failback, "planned-failback"),
        ("passive", request_manual_failover, "automatic-failover"),
    ),
)
def test_manual_transfer_request_rejects_started_durable_lineage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    request_fn: object,
    intent: str,
) -> None:
    config = _runtime_config()
    config["node"] = {"node_id": "node-a", "role": role}
    binding = config["runtime_binding"]
    generation = config["generation"]
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": intent,
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": binding["shared_allocation_id"],  # type: ignore[index]
                "generation_id": generation["generation_id"],  # type: ignore[index]
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 10.0,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("nebius_vpngw.agent.main._read_vm_ha_config", lambda: config)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.require_vm_ha_runtime_prerequisites",
        lambda **_kwargs: None,
    )

    with pytest.raises(RuntimeError, match="durable transfer is in progress"):
        request_fn(state_dir=tmp_path)  # type: ignore[operator]

    assert not (tmp_path / "manual-failback.json").exists()
    assert not (tmp_path / "manual-failover.json").exists()


@pytest.mark.parametrize(
    ("role", "request_fn", "intent", "request_name", "schema"),
    (
        (
            "active",
            request_manual_failback,
            "planned-failback",
            "manual-failback.json",
            "nebius-vpngw/vm-ha-manual-failback-v1",
        ),
        (
            "passive",
            request_manual_failover,
            "planned-failover",
            "manual-failover.json",
            "nebius-vpngw/vm-ha-manual-failover-v1",
        ),
    ),
)
def test_manual_transfer_request_reuses_exact_request_that_started_lineage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    request_fn: object,
    intent: str,
    request_name: str,
    schema: str,
) -> None:
    config = _runtime_config()
    config["node"] = {"node_id": "node-a", "role": role}
    binding = config["runtime_binding"]
    generation = config["generation"]
    request = {
        "schema": schema,
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "generation_id": generation["generation_id"],  # type: ignore[index]
        "requested_at": 9.0,
    }
    request_path = tmp_path / request_name
    request_bytes = json.dumps(request, sort_keys=True)
    request_path.write_text(request_bytes, encoding="utf-8")
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": intent,
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": binding["shared_allocation_id"],  # type: ignore[index]
                "generation_id": generation["generation_id"],  # type: ignore[index]
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 10.0,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("nebius_vpngw.agent.main._read_vm_ha_config", lambda: config)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.require_vm_ha_runtime_prerequisites",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._require_planned_transfer_auto_healing_enabled",
        lambda **_kwargs: pytest.fail("resuming a started transfer must not be re-admitted"),
    )

    assert request_fn(state_dir=tmp_path) == request  # type: ignore[operator]

    assert request_path.read_text(encoding="utf-8") == request_bytes


def test_manual_transfer_request_rejects_later_same_direction_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _runtime_config()
    binding = config["runtime_binding"]
    generation = config["generation"]
    (tmp_path / "manual-failback.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-manual-failback-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": generation["generation_id"],  # type: ignore[index]
                "requested_at": 11.0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": "planned-failback",
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": binding["shared_allocation_id"],  # type: ignore[index]
                "generation_id": generation["generation_id"],  # type: ignore[index]
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 10.0,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("nebius_vpngw.agent.main._read_vm_ha_config", lambda: config)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.require_vm_ha_runtime_prerequisites",
        lambda **_kwargs: None,
    )

    with pytest.raises(RuntimeError, match="durable transfer is in progress"):
        request_manual_failback(state_dir=tmp_path)


def test_manual_transfer_request_rechecks_lineage_after_writer_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _runtime_config()
    observations = iter(((None, False), (None, True)))
    monkeypatch.setattr("nebius_vpngw.agent.main._read_vm_ha_config", lambda: config)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.require_vm_ha_runtime_prerequisites",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._matching_manual_transfer_request",
        lambda **_kwargs: next(observations),
    )

    with pytest.raises(RuntimeError, match="durable transfer is in progress"):
        request_manual_failback(state_dir=tmp_path)

    assert not (tmp_path / "manual-failback.json").exists()


def test_manual_transfer_request_rejects_disabled_standby_auto_healing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _runtime_config()
    local = AutoHealingPolicyStore(tmp_path)
    peer = AutoHealingPolicyStore(tmp_path / "peer")
    local_initial = local.initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=1.0,
    )
    peer_initial = peer.initialize(
        cluster_id="cluster-a",
        node_id="node-b",
        peer_node_id="node-a",
        generation_id="a" * 64,
        updated_at=1.0,
    )
    operation_id = "d" * 64
    local_prepared = local.prepare(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=operation_id,
        coordinator_node_id="node-a",
        predecessor_digest=local_initial.decision_digest,
        peer=peer_initial,
        updated_at=2.0,
    )
    peer.prepare(
        cluster_id="cluster-a",
        node_id="node-b",
        peer_node_id="node-a",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=operation_id,
        coordinator_node_id="node-a",
        predecessor_digest=peer_initial.decision_digest,
        peer=local_prepared,
        updated_at=2.0,
    )
    peer_committed = peer.commit(
        cluster_id="cluster-a",
        node_id="node-b",
        peer_node_id="node-a",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=operation_id,
        coordinator_node_id="node-a",
        predecessor_digest=peer_initial.decision_digest,
        peer=local_prepared,
        updated_at=3.0,
    )
    local.commit(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=operation_id,
        coordinator_node_id="node-a",
        predecessor_digest=local_initial.decision_digest,
        peer=peer_committed,
        updated_at=3.0,
    )
    monkeypatch.setattr("nebius_vpngw.agent.main._read_vm_ha_config", lambda: config)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.require_vm_ha_runtime_prerequisites",
        lambda **_kwargs: None,
    )

    with pytest.raises(RuntimeError, match="requires enabled two-member"):
        request_manual_failback(state_dir=tmp_path)

    assert not (tmp_path / "manual-failback.json").exists()


def test_typed_transfer_provider_keeps_started_lineage_after_request_consumption(
    tmp_path: Path,
) -> None:
    config = _runtime_config()
    request = tmp_path / "manual-failback.json"
    request.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-manual-failback-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "requested_at": 10.0,
            }
        ),
        encoding="utf-8",
    )
    provider = _typed_transfer_intent_provider(state_dir=tmp_path, config=config)
    assert provider() == (TransferIntent.PLANNED_FAILBACK, False)
    binding = config["runtime_binding"]
    generation = config["generation"]
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": "planned-failback",
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": binding["shared_allocation_id"],  # type: ignore[index]
                "generation_id": generation["generation_id"],  # type: ignore[index]
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 11.0,
            }
        ),
        encoding="utf-8",
    )
    request.unlink()

    assert provider() == (TransferIntent.PLANNED_FAILBACK, True)


def test_typed_transfer_provider_retires_only_later_conflicting_request(
    tmp_path: Path,
) -> None:
    config = _runtime_config()
    config["node"] = {"node_id": "node-a", "role": "passive"}
    binding = config["runtime_binding"]
    generation = config["generation"]
    request_path = tmp_path / "manual-failover.json"
    request_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "requested_at": 20.0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": "automatic-failover",
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": binding["shared_allocation_id"],  # type: ignore[index]
                "generation_id": generation["generation_id"],  # type: ignore[index]
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 10.0,
            }
        ),
        encoding="utf-8",
    )

    provider = _typed_transfer_intent_provider(state_dir=tmp_path, config=config)

    assert provider() == (TransferIntent.AUTOMATIC_FAILOVER, True)
    assert not request_path.exists()


def test_typed_transfer_provider_rejects_earlier_conflicting_request(
    tmp_path: Path,
) -> None:
    config = _runtime_config()
    config["node"] = {"node_id": "node-a", "role": "passive"}
    binding = config["runtime_binding"]
    generation = config["generation"]
    request_path = tmp_path / "manual-failover.json"
    request_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "requested_at": 5.0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": "automatic-failover",
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": binding["shared_allocation_id"],  # type: ignore[index]
                "generation_id": generation["generation_id"],  # type: ignore[index]
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 10.0,
            }
        ),
        encoding="utf-8",
    )

    provider = _typed_transfer_intent_provider(state_dir=tmp_path, config=config)

    with pytest.raises(ValueError, match="conflicts with sticky transfer lineage"):
        provider()
    assert request_path.exists()


@pytest.mark.parametrize(
    "action_kind",
    [
        ActionKind.PREPARE_CANDIDATE_DATAPLANE,
        ActionKind.RECONCILE_ROUTES,
        ActionKind.ENABLE_ACTIVE,
    ],
)
def test_configured_active_owner_reconciliation_does_not_create_transfer_lineage(
    tmp_path: Path, action_kind: ActionKind
) -> None:
    action = ControllerAction(
        action_kind,
        f"boot-a:1:{action_kind.value}:node-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=None,
            transfer_effect_started=False,
            configured_role=ConfiguredRole.ACTIVE,
            cluster_id="cluster-a",
            local_node_id="node-a",
            peer_node_id="node-b",
            data_plane_mode=DataPlaneMode.PASSIVE,
            cloud=SimpleNamespace(
                allocation_id="allocation-a",
                local_attachment_exact=lambda node_id: node_id == "node-a",
            ),
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )
    lineage_path = tmp_path / "transfer-lineage.json"
    _record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=_runtime_config(),
        path=lineage_path,
    )

    assert not lineage_path.exists()


def test_passive_owner_effect_without_request_creates_automatic_lineage(
    tmp_path: Path,
) -> None:
    action = ControllerAction(
        ActionKind.PREPARE_CANDIDATE_DATAPLANE,
        "boot-a:1:prepare-candidate-dataplane:node-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=None,
            transfer_effect_started=False,
            configured_role=ConfiguredRole.PASSIVE,
            cluster_id="cluster-a",
            local_node_id="node-a",
            peer_node_id="node-b",
            cloud=SimpleNamespace(allocation_id="allocation-a"),
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )
    lineage_path = tmp_path / "transfer-lineage.json"

    _record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=_runtime_config(),
        path=lineage_path,
    )

    assert json.loads(lineage_path.read_text(encoding="utf-8"))["intent"] == (
        TransferIntent.AUTOMATIC_FAILOVER.value
    )


def test_configured_active_survivor_creates_and_reloads_automatic_lineage(
    tmp_path: Path,
) -> None:
    action = ControllerAction(
        ActionKind.STOP_FORMER_OWNER,
        "boot-a:1:stop-former-owner:node-b",
        "boot-a",
        "node-b",
        "allocation-a",
        "9",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=None,
            transfer_effect_started=False,
            configured_role=ConfiguredRole.ACTIVE,
            cluster_id="cluster-a",
            local_node_id="node-a",
            peer_node_id="node-b",
            cloud=_planned_failback_pre_effect_cloud(),
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )
    lineage_path = tmp_path / "transfer-lineage.json"

    _record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=_runtime_config(),
        path=lineage_path,
        clock=lambda: 20.0,
    )

    lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
    assert lineage["intent"] == TransferIntent.AUTOMATIC_FAILOVER.value
    assert lineage["candidate_node_id"] == "node-a"
    assert lineage["former_owner_node_id"] == "node-b"
    assert _typed_transfer_intent_provider(
        state_dir=tmp_path,
        config=_runtime_config(),
    )() == (TransferIntent.AUTOMATIC_FAILOVER, True)


@pytest.mark.parametrize(
    "action_kind",
    [
        ActionKind.PREPARE_CANDIDATE_DATAPLANE,
        ActionKind.RECONCILE_ROUTES,
        ActionKind.ENABLE_ACTIVE,
    ],
)
def test_promoted_passive_owner_reconciliation_uses_exact_receipt_without_lineage(
    tmp_path: Path, action_kind: ActionKind
) -> None:
    config = _passive_runtime_config()
    (tmp_path / "promotion-receipt.json").write_text(
        json.dumps(_promotion_receipt()), encoding="utf-8"
    )
    action = ControllerAction(
        action_kind,
        f"boot-a:1:{action_kind.value}:node-b",
        "boot-a",
        "node-b",
        "allocation-a",
        "9",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-a",
        ComputeState.RUNNING,
        True,
        True,
        True,
        "9",
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=None,
            transfer_effect_started=False,
            configured_role=ConfiguredRole.PASSIVE,
            cluster_id="cluster-a",
            local_node_id="node-b",
            peer_node_id="node-a",
            data_plane_mode=DataPlaneMode.PASSIVE,
            cloud=cloud,
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )
    lineage_path = tmp_path / "transfer-lineage.json"

    _record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=config,
        path=lineage_path,
    )

    assert not lineage_path.exists()


@pytest.mark.parametrize(
    ("receipt_epoch", "lineage_started_at", "expected_discarded"),
    [
        ("9", 20.0, False),
        ("8", 20.0, False),
        ("9", 9.0, False),
    ],
)
def test_snapshot_discards_only_redundant_post_promotion_automatic_lineage(
    tmp_path: Path,
    receipt_epoch: str,
    lineage_started_at: float,
    expected_discarded: bool,
) -> None:
    config = _passive_runtime_config()
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}), encoding="utf-8")
    (tmp_path / "promotion-receipt.json").write_text(
        json.dumps(_promotion_receipt(epoch=receipt_epoch)), encoding="utf-8"
    )
    lineage_path = tmp_path / "transfer-lineage.json"
    lineage_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": "automatic-failover",
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-b",
                "former_owner_node_id": "node-a",
                "allocation_id": "allocation-a",
                "generation_id": "a" * 64,
                "digests": {
                    "configuration": "a" * 64,
                    "static_routes": "b" * 64,
                    "bgp_policy": "c" * 64,
                },
                "first_operation_id": "post-promotion-prepare",
                "started_at": lineage_started_at,
            }
        ),
        encoding="utf-8",
    )
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-a",
        ComputeState.RUNNING,
        True,
        True,
        True,
        "9",
    )
    adapter = VMHASnapshotAdapter(
        config=config,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
            transfer_intent=_typed_transfer_intent_provider(state_dir=tmp_path, config=config),
        ),
        state_dir=tmp_path,
        clock=lambda: 30.0,
        boot_id=lambda: "boot-a",
    )

    snapshot = adapter.observe()

    if expected_discarded:
        assert snapshot.transfer_intent is None
        assert snapshot.transfer_effect_started is False
        assert not lineage_path.exists()
    else:
        assert snapshot.transfer_intent is TransferIntent.AUTOMATIC_FAILOVER
        assert snapshot.transfer_effect_started is True
        assert lineage_path.exists()


@pytest.mark.parametrize("routing_mode", ["static", "bgp"])
def test_apply_owner_adoption_retires_exact_prior_generation_promotion_receipt(
    tmp_path: Path,
    routing_mode: str,
) -> None:
    config = _passive_runtime_config()
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}), encoding="utf-8")
    receipt = _promotion_receipt()
    receipt["generation_id"] = "d" * 64
    receipt["digests"] = {
        "configuration": "d" * 64,
        "static_routes": "e" * 64,
        "bgp_policy": "f" * 64,
    }
    receipt_path = tmp_path / "promotion-receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    (tmp_path / "apply-owner-adoption.json").write_text(
        json.dumps(_apply_owner_adoption()), encoding="utf-8"
    )
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(_automatic_lineage()), encoding="utf-8"
    )
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-a",
        ComputeState.RUNNING,
        True,
        True,
        True,
        "9",
    )
    adapter = VMHASnapshotAdapter(
        config=config,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
            apply_lock_operation_id=lambda: "f" * 64,
            transfer_intent=_typed_transfer_intent_provider(state_dir=tmp_path, config=config),
        ),
        state_dir=tmp_path,
        clock=lambda: 30.0,
        boot_id=lambda: "boot-a",
    )

    # The real controller calls tunnel processing before its ordinary snapshot.
    # Prior-generation adoption must not recurse into the held rearm lock,
    # crash the process, or discard the old receipt from the tunnel path.
    from tests.unit.test_ha_tunnel_selection import config as tunnel_config

    from nebius_vpngw.agent.vm_ha.tunnel_runtime import ControllerTunnelRuntime

    resolved = tunnel_config(routing_mode)
    resolved["vm_ha"] = config
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(resolved))
    tunnel_runtime = ControllerTunnelRuntime(
        path,
        tmp_path,
        SimpleNamespace(
            snapshots=adapter,
            controller=SimpleNamespace(
                checkpoints=VMHACheckpointFileStore(tmp_path / "controller-checkpoint.json")
            ),
        ),
        SimpleNamespace(
            routes=SimpleNamespace(),
            data_plane=SimpleNamespace(mode=lambda: DataPlaneMode.PASSIVE),
        ),
    )
    before = receipt_path.read_bytes()
    tunnel_runtime.step()
    assert receipt_path.read_bytes() == before
    assert not (tmp_path / "tunnel-selection.json").exists()
    snapshot = adapter.observe()

    assert snapshot.apply_locked is True
    assert snapshot.apply_owner_adoption is True
    assert snapshot.transfer_intent is None
    assert snapshot.transfer_effect_started is False
    assert not receipt_path.exists()
    assert not (tmp_path / "transfer-lineage.json").exists()


@pytest.mark.parametrize(
    "case",
    [
        "blocked",
        "passive",
        "active",
        "old-boot",
        "foreign-node",
        "cloud-effect",
        "wrong-operation",
        "wrong-allocation",
        "wrong-epoch",
        "wrong-incarnation",
        "old-guard",
    ],
)
def test_generation_adoption_defers_retirement_until_local_passive_replay_finishes(
    tmp_path: Path, case: str
) -> None:
    config = _passive_runtime_config()
    guard_mode = "active" if case == "active" else "blocked"
    (tmp_path / "guard.json").write_text(
        json.dumps(
            {
                "guard_boot_id": "boot-old" if case == "old-guard" else "boot-a",
                "data_plane_mode": guard_mode,
            }
        )
    )
    receipt = _promotion_receipt()
    receipt["generation_id"] = "d" * 64
    receipt["digests"] = {
        "configuration": "d" * 64,
        "static_routes": "e" * 64,
        "bgp_policy": "f" * 64,
    }
    receipt_path = tmp_path / "promotion-receipt.json"
    receipt_path.write_text(json.dumps(receipt))
    (tmp_path / "apply-owner-adoption.json").write_text(json.dumps(_apply_owner_adoption()))
    action = ControllerAction(
        kind=ActionKind.STOP_FORMER_OWNER if case == "cloud-effect" else ActionKind.ENTER_PASSIVE,
        operation_id="boot-a:1:enter-passive:node-b" if case != "wrong-operation" else "foreign",
        boot_id="boot-old" if case == "old-boot" else "boot-a",
        target_node_id="node-a" if case == "foreign-node" else "node-b",
        allocation_id="allocation-other" if case == "wrong-allocation" else "allocation-a",
        ownership_epoch="10" if case == "wrong-epoch" else "9",
        generation_id="d" * 64,
        digests=DigestSet("d" * 64, "e" * 64, "f" * 64),
        ownership_incarnation=1 if case == "wrong-incarnation" else 0,
    )
    checkpoints = VMHACheckpointFileStore(tmp_path / "controller-checkpoint.json")
    checkpoint = ControllerCheckpoint(sequence=1, pending_action=action)
    checkpoints.save(checkpoint)
    mode = DataPlaneMode(case) if case in {"active", "passive"} else DataPlaneMode.BLOCKED
    cloud = CloudObservation(
        True, "allocation-a", "node-b", "node-a", ComputeState.RUNNING, True, True, True, "9"
    )
    adapter = VMHASnapshotAdapter(
        config=config,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: mode,
            routes=lambda: None,
            apply_lock_operation_id=lambda: "f" * 64,
        ),
        state_dir=tmp_path,
        clock=lambda: 30.0,
        boot_id=lambda: "boot-a",
    )
    original_receipt = receipt_path.read_bytes()
    if case not in {"blocked", "passive"}:
        with pytest.raises(RuntimeError, match="authority changed"):
            adapter.observe()
        assert receipt_path.read_bytes() == original_receipt
        assert checkpoints.load() == checkpoint
        return
    # The snapshot must reach the pure controller without retiring any old proof.
    snapshot = adapter.observe()
    assert snapshot.apply_owner_adoption and snapshot.apply_locked
    assert receipt_path.read_bytes() == original_receipt
    assert checkpoints.load() == checkpoint
    binding = SimpleNamespace(
        shared_allocation_id=snapshot.cloud.allocation_id,
        generation_id=snapshot.local_generation_id,
        configuration_digest=snapshot.local_digests.configuration,
        static_routes_digest=snapshot.local_digests.static_routes,
        bgp_policy_digest=snapshot.local_digests.bgp_policy,
    )

    def enter_passive(current: ControllerAction) -> None:
        nonlocal mode
        assert checkpoints.load().pending_action == current
        VMHARuntimePorts._require_action_identity(SimpleNamespace(binding=binding), current)
        mode = DataPlaneMode.PASSIVE

    controller = RecoverableController(
        policy=VMHAController(peer_timeout_seconds=5, suspicion_seconds=1),
        snapshots=adapter,
        checkpoints=checkpoints,
        effects=SimpleNamespace(apply=enter_passive),
    )
    decision = controller.step()
    if case == "blocked":
        assert decision.action is not None and decision.action.kind is ActionKind.ENTER_PASSIVE
        assert decision.action.generation_id == snapshot.local_generation_id
        assert decision.action.digests == snapshot.local_digests
        assert decision.action.operation_id != action.operation_id
        assert decision.checkpoint.sequence == checkpoint.sequence + 1
        assert receipt_path.read_bytes() == original_receipt
        assert controller.step().checkpoint.pending_action is None
    else:
        assert decision.action is None
        assert decision.checkpoint.pending_action is None
    # Only after the controller completes/clears that local effect may retirement run.
    assert adapter.observe().apply_owner_adoption
    assert not receipt_path.exists()


@pytest.mark.parametrize("apply_locked", [False, True])
def test_prior_generation_promotion_receipt_retirement_remains_fail_closed(
    tmp_path: Path,
    apply_locked: bool,
) -> None:
    config = _passive_runtime_config()
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}), encoding="utf-8")
    receipt = _promotion_receipt()
    receipt["generation_id"] = "d" * 64
    receipt["digests"] = {
        "configuration": "d" * 64,
        "static_routes": "e" * 64,
        "bgp_policy": "f" * 64,
    }
    if apply_locked:
        receipt["cluster_id"] = "foreign-cluster"
    receipt_path = tmp_path / "promotion-receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    (tmp_path / "transfer-lineage.json").write_text(
        json.dumps(_automatic_lineage()), encoding="utf-8"
    )
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-a",
        ComputeState.RUNNING,
        True,
        True,
        True,
        "9",
    )
    adapter = VMHASnapshotAdapter(
        config=config,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
            apply_lock_operation_id=lambda: "f" * 64 if apply_locked else None,
            transfer_intent=_typed_transfer_intent_provider(state_dir=tmp_path, config=config),
        ),
        state_dir=tmp_path,
        clock=lambda: 30.0,
        boot_id=lambda: "boot-a",
    )

    with pytest.raises(ValueError, match="invalid or stale"):
        adapter.observe()

    assert receipt_path.exists()


def _prior_generation_active_receipt() -> dict[str, object]:
    receipt = _promotion_receipt(owner="node-a")
    receipt["intent"] = TransferIntent.PLANNED_FAILBACK.value
    receipt["former_owner_node_id"] = "node-b"
    receipt["generation_id"] = "d" * 64
    receipt["digests"] = {
        "configuration": "d" * 64,
        "static_routes": "e" * 64,
        "bgp_policy": "f" * 64,
    }
    return receipt


def _planned_failback_pre_effect_cloud() -> CloudObservation:
    return CloudObservation(
        authoritative=True,
        allocation_id="allocation-a",
        observed_owner_node_id="node-b",
        former_owner_node_id="node-b",
        former_owner_compute_state=ComputeState.RUNNING,
        former_attachment_absent=False,
        candidate_attachment_exact=False,
        ownership_re_read_exact=False,
        ownership_epoch="9",
        former_attachment_exact=True,
        candidate_attachment_absent=True,
    )


def test_first_planned_failback_effect_retires_exact_prior_generation_receipt(
    tmp_path: Path,
) -> None:
    receipt_path = tmp_path / "promotion-receipt.json"
    receipt_path.write_text(json.dumps(_prior_generation_active_receipt()), encoding="utf-8")
    action = ControllerAction(
        ActionKind.STOP_FORMER_OWNER,
        "boot-a:1:stop-former-owner:node-b",
        "boot-a",
        "node-b",
        "allocation-a",
        "9",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=TransferIntent.PLANNED_FAILBACK,
            transfer_effect_started=False,
            configured_role=ConfiguredRole.ACTIVE,
            cluster_id="cluster-a",
            local_node_id="node-a",
            peer_node_id="node-b",
            cloud=_planned_failback_pre_effect_cloud(),
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )
    lineage_path = tmp_path / "transfer-lineage.json"
    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=10.0,
    )
    heartbeat = PeerHeartbeat(
        cluster_id="cluster-a",
        node_id="node-b",
        boot_id="boot-b",
        sequence=1,
        sent_at="1970-01-01T00:00:20Z",
        configured_role="passive",
        observed_owner_id="node-b",
        generation_id="a" * 64,
        mtls_epoch=1,
        certificate_fingerprint="d" * 64,
        digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        service_healthy=True,
        route_ready=True,
        promotion_ready=False,
        auto_healing_policy_state="enabled",
        auto_healing_policy_digest=policy.decision_digest,
    )
    certificate = PolicyAgreementStore(tmp_path).capture(
        policy=policy,
        heartbeat=heartbeat,
        captured_at=20.0,
    )
    request = {
        "schema": "nebius-vpngw/vm-ha-manual-failback-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "generation_id": "a" * 64,
        "requested_at": 19.0,
    }
    (tmp_path / "manual-failback.json").write_text(
        json.dumps(request),
        encoding="utf-8",
    )
    StandbyRestorationStore(tmp_path).arm(
        source=RestorationSource.PLANNED_FAILBACK,
        certificate=certificate,
        owner_node_id="node-a",
        former_owner_node_id="node-b",
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests=certificate.digests,
        request_fingerprint=planned_request_fingerprint(request),
        first_operation_id=None,
        updated_at=20.0,
    )

    _record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=_runtime_config(),
        path=lineage_path,
        clock=lambda: 20.0,
    )

    assert not receipt_path.exists()
    assert json.loads(lineage_path.read_text(encoding="utf-8")) == {
        "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
        "intent": "planned-failback",
        "cluster_id": "cluster-a",
        "candidate_node_id": "node-a",
        "former_owner_node_id": "node-b",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "first_operation_id": "boot-a:1:stop-former-owner:node-b",
        "started_at": 20.0,
    }


@pytest.mark.parametrize(
    ("intent", "effect_started", "owner_node_id"),
    [
        (TransferIntent.PLANNED_FAILBACK, True, "node-b"),
        (TransferIntent.PLANNED_FAILBACK, False, "node-a"),
    ],
)
def test_prior_generation_receipt_retirement_requires_exact_fresh_planned_transfer(
    tmp_path: Path,
    intent: TransferIntent | None,
    effect_started: bool,
    owner_node_id: str,
) -> None:
    receipt_path = tmp_path / "promotion-receipt.json"
    receipt_path.write_text(json.dumps(_prior_generation_active_receipt()), encoding="utf-8")
    cloud = _planned_failback_pre_effect_cloud()
    if owner_node_id != "node-b":
        cloud = CloudObservation(
            **{
                **cloud.__dict__,
                "observed_owner_node_id": owner_node_id,
            }
        )
    action = ControllerAction(
        ActionKind.STOP_FORMER_OWNER,
        "boot-a:1:stop-former-owner:node-b",
        "boot-a",
        "node-b",
        "allocation-a",
        "9",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=intent,
            transfer_effect_started=effect_started,
            configured_role=ConfiguredRole.ACTIVE,
            cluster_id="cluster-a",
            local_node_id="node-a",
            peer_node_id="node-b",
            cloud=cloud,
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )

    with pytest.raises(ValueError, match="invalid or stale"):
        _record_transfer_effect_lineage(
            action=action,
            snapshots=snapshots,
            config=_runtime_config(),
            path=tmp_path / "transfer-lineage.json",
        )

    assert receipt_path.exists()


@pytest.mark.parametrize(
    ("action_kind", "former_state"),
    [
        (ActionKind.STOP_FORMER_OWNER, ComputeState.RUNNING),
        (ActionKind.DETACH_FORMER_ATTACHMENT, ComputeState.STOPPED),
    ],
)
def test_first_reverse_automatic_effect_retires_exact_prior_generation_receipt(
    tmp_path: Path,
    action_kind: ActionKind,
    former_state: ComputeState,
) -> None:
    receipt_path = tmp_path / "promotion-receipt.json"
    receipt_path.write_text(json.dumps(_prior_generation_active_receipt()), encoding="utf-8")
    action = ControllerAction(
        action_kind,
        f"boot-a:1:{action_kind.value}:node-b",
        "boot-a",
        "node-b",
        "allocation-a",
        "9",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=None,
            transfer_effect_started=False,
            configured_role=ConfiguredRole.ACTIVE,
            cluster_id="cluster-a",
            local_node_id="node-a",
            peer_node_id="node-b",
            cloud=CloudObservation(
                **{
                    **_planned_failback_pre_effect_cloud().__dict__,
                    "former_owner_compute_state": former_state,
                }
            ),
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )
    lineage_path = tmp_path / "transfer-lineage.json"

    _record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=_runtime_config(),
        path=lineage_path,
        clock=lambda: 20.0,
    )

    assert not receipt_path.exists()
    lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
    assert lineage["intent"] == TransferIntent.AUTOMATIC_FAILOVER.value
    assert lineage["candidate_node_id"] == "node-a"
    assert lineage["former_owner_node_id"] == "node-b"


@pytest.mark.parametrize("retry_time", [12.0, 25.0, 5.0])
def test_promotion_receipt_requires_consumed_request_and_terminal_postconditions(
    tmp_path: Path,
    retry_time: float,
) -> None:
    config = _runtime_config()
    generation = config["generation"]
    lineage_path = tmp_path / "transfer-lineage.json"
    receipt_path = tmp_path / "promotion-receipt.json"
    request_path = tmp_path / "manual-failback.json"
    lineage_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": "planned-failback",
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": "allocation-a",
                "generation_id": "a" * 64,
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 10.0,
            }
        ),
        encoding="utf-8",
    )
    request_path.write_text("{}", encoding="utf-8")
    status = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-a",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": generation["digests"],  # type: ignore[index]
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": "42",
        "route_reconciliation": {
            "operation_id": "route-effect",
            "owner_node_id": "node-a",
            "allocation_id": "allocation-a",
        },
    }

    assert (
        _commit_promotion_receipt(
            status=status,
            config=config,
            lineage_path=lineage_path,
            receipt_path=receipt_path,
            request_paths=(request_path,),
            clock=lambda: 12.0,
        )
        is None
    )
    assert not receipt_path.exists()
    request_path.unlink()

    with pytest.raises(
        StandbyRestorationError,
        match="restoration authorization is unavailable",
    ):
        _commit_promotion_receipt(
            status=status,
            config=config,
            lineage_path=lineage_path,
            receipt_path=receipt_path,
            request_paths=(request_path,),
            clock=lambda: 12.0,
        )

    assert receipt_path.exists()
    assert lineage_path.exists()
    durable_receipt_bytes = receipt_path.read_bytes()

    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=10.0,
    )
    certificate = PolicyAgreementStore(tmp_path).capture(
        policy=policy,
        heartbeat=PeerHeartbeat(
            cluster_id="cluster-a",
            node_id="node-b",
            boot_id="boot-b",
            sequence=1,
            sent_at="1970-01-01T00:00:20Z",
            configured_role="passive",
            observed_owner_id="node-a",
            generation_id="a" * 64,
            mtls_epoch=1,
            certificate_fingerprint="d" * 64,
            digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
            service_healthy=True,
            route_ready=True,
            promotion_ready=False,
            auto_healing_policy_state="enabled",
            auto_healing_policy_digest=policy.decision_digest,
        ),
        captured_at=20.0,
    )
    StandbyRestorationStore(tmp_path).arm(
        source=RestorationSource.PLANNED_FAILBACK,
        certificate=certificate,
        owner_node_id="node-a",
        former_owner_node_id="node-b",
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests=certificate.digests,
        request_fingerprint="e" * 64,
        first_operation_id="first-effect",
        updated_at=20.0,
    )
    receipt = _commit_promotion_receipt(
        status=status,
        config=config,
        lineage_path=lineage_path,
        receipt_path=receipt_path,
        request_paths=(request_path,),
        clock=lambda: retry_time,
    )

    assert receipt is not None
    assert receipt["intent"] == "planned-failback"
    assert receipt["common_cutover_seconds"] == 2.0
    assert receipt["committed_at"] == 12.0
    assert receipt_path.read_bytes() == durable_receipt_bytes
    assert receipt_path.exists()
    assert not lineage_path.exists()
    committed = StandbyRestorationStore(tmp_path).load()
    assert committed is not None
    assert committed.phase is RestorationPhase.COMMITTED
    assert committed.promotion_receipt_id == receipt["receipt_id"]


def test_automatic_promotion_commit_ignores_unusable_restoration_evidence(
    tmp_path: Path,
) -> None:
    config = _passive_runtime_config()
    generation = config["generation"]
    lineage_path = tmp_path / "transfer-lineage.json"
    lineage_path.write_text(json.dumps(_automatic_lineage()), encoding="utf-8")
    receipt_path = tmp_path / "promotion-receipt.json"
    (tmp_path / RESTORATION_AUTHORIZATION_FILENAME).write_text("{", encoding="utf-8")
    status = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-b",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": generation["digests"],  # type: ignore[index]
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": "42",
        "route_reconciliation": {
            "operation_id": "route-effect",
            "owner_node_id": "node-b",
            "allocation_id": "allocation-a",
        },
    }

    receipt = _commit_promotion_receipt(
        status=status,
        config=config,
        lineage_path=lineage_path,
        receipt_path=receipt_path,
        request_paths=(),
        clock=lambda: 12.0,
    )

    assert receipt is not None
    assert receipt["intent"] == "automatic-failover"
    assert receipt_path.exists()
    assert not lineage_path.exists()
    assert not (tmp_path / RESTORATION_AUTHORIZATION_FILENAME).exists()

    _advance_standby_restoration(status=status, state_dir=tmp_path, clock=lambda: 13.0)


@pytest.mark.parametrize("defer_receipt", [False, True])
def test_automatic_promotion_runtime_disables_unusable_restoration_across_steps(
    tmp_path: Path,
    defer_receipt: bool,
) -> None:
    config = _passive_runtime_config()
    generation = config["generation"]
    assert isinstance(generation, dict)
    lineage_path = tmp_path / "transfer-lineage.json"
    lineage_path.write_text(json.dumps(_automatic_lineage()), encoding="utf-8")
    receipt_path = tmp_path / "promotion-receipt.json"
    authorization_path = tmp_path / RESTORATION_AUTHORIZATION_FILENAME
    authorization_path.write_text("{", encoding="utf-8")
    status = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-b",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": generation["digests"],
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": "42",
        "route_reconciliation": {
            "operation_id": "route-effect",
            "owner_node_id": "node-b",
            "allocation_id": "allocation-a",
        },
    }

    class Peer:
        def poll(self, *, timeout_seconds: float) -> None:
            raise PeerTransportError(f"offline peer fixture {timeout_seconds}")

        def prepare(self, heartbeat):
            return heartbeat

        def send(self, _heartbeat: object, *, timeout_seconds=2.0) -> None:
            return None

    class Ports:
        local = type(
            "Local",
            (),
            {"node_id": "node-b", "role": type("Role", (), {"value": "passive"})()},
        )()
        peer_runtime = Peer()

        def heartbeat(self, **_kwargs: object) -> object:
            return object()

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            return None

        def close(self) -> None:
            return None

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    class Controller:
        controller = SimpleNamespace(effects=SimpleNamespace())
        snapshots = SimpleNamespace(
            observation_observer=lambda snapshot: None, clock=time.monotonic
        )

        def step(self) -> dict[str, object]:
            self.snapshots.observation_observer(SimpleNamespace())
            return status

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-b",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        config=config,
        transfer_lineage_path=lineage_path,
        promotion_receipt_path=receipt_path,
        clock=lambda: 12.0,
    )
    try:
        if defer_receipt:
            writer = _acquire_rearm_lock(tmp_path / REARM_LOCK_PATH.name, timeout_seconds=0.0)
            assert writer is not None
            try:
                assert runtime.step() == status
                assert lineage_path.exists()
                assert not receipt_path.exists()
            finally:
                os.close(writer)
        assert runtime.step() == status
        assert runtime.step() == status
    finally:
        runtime.close(restore_guard=False)

    assert receipt_path.exists()
    assert not lineage_path.exists()
    assert not authorization_path.exists()


def _awaiting_restoration(tmp_path: Path) -> StandbyRestorationStore:
    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=10.0,
    )
    certificate = PolicyAgreementStore(tmp_path).capture(
        policy=policy,
        heartbeat=PeerHeartbeat(
            cluster_id="cluster-a",
            node_id="node-b",
            boot_id="boot-b",
            sequence=1,
            sent_at="1970-01-01T00:00:20Z",
            configured_role="passive",
            observed_owner_id="node-a",
            generation_id="a" * 64,
            mtls_epoch=1,
            certificate_fingerprint="d" * 64,
            digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
            service_healthy=True,
            route_ready=True,
            promotion_ready=False,
            auto_healing_policy_state="enabled",
            auto_healing_policy_digest=policy.decision_digest,
        ),
        captured_at=20.0,
    )
    store = StandbyRestorationStore(tmp_path)
    store.arm(
        source=RestorationSource.PLANNED_FAILBACK,
        certificate=certificate,
        owner_node_id="node-a",
        former_owner_node_id="node-b",
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests=certificate.digests,
        request_fingerprint="e" * 64,
        first_operation_id="first-effect",
        updated_at=20.0,
    )
    committed = store.commit(
        receipt=_durable_restoration_receipt(tmp_path, certificate.digests),
        updated_at=21.0,
    )
    receipt_id = str(committed.promotion_receipt_id)
    store.accept_start(
        receipt_id=receipt_id,
        stopped_revision="revision-9",
        rearm_operation_id="rearm-operation",
        updated_at=22.0,
    )
    store.mark_running(receipt_id=receipt_id, updated_at=23.0)
    store.await_standby(receipt_id=receipt_id, updated_at=24.0)
    return store


def _redundancy_status(**overrides: object) -> dict[str, object]:
    status: dict[str, object] = {
        "redundancy_ready": True,
        "observed_owner_node_id": "node-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
    }
    status.update(overrides)
    return status


def test_advance_standby_restoration_completes_only_exact_redundancy(
    tmp_path: Path,
) -> None:
    store = _awaiting_restoration(tmp_path)

    _advance_standby_restoration(
        status=_redundancy_status(),
        state_dir=tmp_path,
        clock=lambda: 25.0,
    )

    record = store.load()
    assert record is not None
    assert record.phase is RestorationPhase.COMPLETED


def test_advance_standby_restoration_ignores_mismatched_redundancy(
    tmp_path: Path,
) -> None:
    store = _awaiting_restoration(tmp_path)

    _advance_standby_restoration(
        status=_redundancy_status(observed_owner_node_id="node-b"),
        state_dir=tmp_path,
        clock=lambda: 25.0,
    )

    record = store.load()
    assert record is not None
    assert record.phase is RestorationPhase.AWAITING_STANDBY


def test_advance_standby_restoration_blocks_after_its_deadline(tmp_path: Path) -> None:
    store = _awaiting_restoration(tmp_path)

    _advance_standby_restoration(
        status=_redundancy_status(redundancy_ready=False),
        state_dir=tmp_path,
        clock=lambda: 324.0,
    )

    record = store.load()
    assert record is not None
    assert record.phase is RestorationPhase.BLOCKED
    assert record.blocked_reason == "standby-readiness-timeout"


def test_default_runtime_defers_restoration_advance_while_writer_lock_is_held(
    tmp_path: Path,
) -> None:
    store = _awaiting_restoration(tmp_path)
    status = _redundancy_status()

    class Peer:
        def poll(self, *, timeout_seconds: float) -> None:
            raise PeerTransportError(f"fixture timeout {timeout_seconds}")

        def prepare(self, heartbeat):
            return heartbeat

        def send(self, _heartbeat: object, *, timeout_seconds=2.0) -> None:
            return None

    class Ports:
        peer_runtime = Peer()

        def heartbeat(self, **_kwargs: object) -> object:
            return object()

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            return None

        def close(self) -> None:
            return None

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    class Controller:
        controller = SimpleNamespace(effects=SimpleNamespace())
        snapshots = SimpleNamespace(
            observation_observer=lambda snapshot: None, clock=time.monotonic
        )

        def step(self) -> dict[str, object]:
            self.snapshots.observation_observer(SimpleNamespace())
            return status

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        promotion_receipt_path=tmp_path / "promotion-receipt.json",
        peer_retry_seconds=0.01,
        sleeper=lambda _seconds: None,
        clock=lambda: 25.0,
    )
    writer_lock = _acquire_rearm_lock(
        tmp_path / REARM_LOCK_PATH.name,
        timeout_seconds=0.0,
    )
    assert writer_lock is not None
    try:
        try:
            runtime.step()
            record = store.load()
            assert record is not None
            assert record.phase is RestorationPhase.AWAITING_STANDBY
        finally:
            os.close(writer_lock)

        runtime.step()
        record = store.load()
        assert record is not None
        assert record.phase is RestorationPhase.COMPLETED
    finally:
        runtime.close(restore_guard=False)


@pytest.mark.parametrize(
    ("restoration_phase", "expected_state"),
    (
        (RestorationPhase.COMMITTED, "transitioning"),
        (RestorationPhase.BLOCKED, "enabled"),
    ),
)
def test_auto_healing_projection_uses_exact_restoration_phase(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restoration_phase: RestorationPhase,
    expected_state: str,
) -> None:
    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=10.0,
    )
    certificate = PolicyAgreementStore(tmp_path).capture(
        policy=policy,
        heartbeat=PeerHeartbeat(
            cluster_id="cluster-a",
            node_id="node-b",
            boot_id="boot-b",
            sequence=1,
            sent_at="1970-01-01T00:00:20Z",
            configured_role="passive",
            observed_owner_id="node-a",
            generation_id="a" * 64,
            mtls_epoch=1,
            certificate_fingerprint="d" * 64,
            digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
            service_healthy=True,
            route_ready=True,
            promotion_ready=False,
            auto_healing_policy_state="enabled",
            auto_healing_policy_digest=policy.decision_digest,
        ),
        captured_at=20.0,
    )
    store = StandbyRestorationStore(tmp_path)
    store.arm(
        source=RestorationSource.PLANNED_FAILBACK,
        certificate=certificate,
        owner_node_id="node-a",
        former_owner_node_id="node-b",
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests=certificate.digests,
        request_fingerprint="e" * 64,
        first_operation_id="first-effect",
        updated_at=20.0,
    )
    committed = store.commit(
        receipt=_durable_restoration_receipt(tmp_path, certificate.digests),
        updated_at=21.0,
    )
    if restoration_phase is RestorationPhase.BLOCKED:
        store.block(
            receipt_id=str(committed.promotion_receipt_id),
            reason="automatic-retry-exhausted",
            updated_at=22.0,
        )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.vm_ha_auto_healing_policy",
        lambda *_args, **_kwargs: {
            "desired": "enabled",
            "phase": "committed",
            "peer_agrees": False,
            "accepted_start": False,
            "recovery_phase": None,
            "record": policy.to_dict(),
        },
    )

    projected = _project_auto_healing_status({}, state_dir=tmp_path)

    assert projected["auto_healing"] == {
        "evidence_reason": None,
        "state": expected_state,
        "peer_agrees": False,
        "accepted_start": False,
    }


def test_auto_healing_projection_blocks_malformed_restoration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=10.0,
    )
    (tmp_path / RESTORATION_AUTHORIZATION_FILENAME).write_text("{", encoding="utf-8")
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.vm_ha_auto_healing_policy",
        lambda *_args, **_kwargs: {
            "desired": "enabled",
            "phase": "committed",
            "peer_agrees": False,
            "accepted_start": False,
            "recovery_phase": None,
            "record": policy.to_dict(),
        },
    )

    projected = _project_auto_healing_status({}, state_dir=tmp_path)

    assert projected["auto_healing"] == {
        "evidence_reason": "standby-auto-healing-policy-invalid",
        "state": "blocked",
        "peer_agrees": False,
        "accepted_start": False,
    }


@pytest.mark.parametrize(
    ("cluster_id", "peer_node_id", "generation_id"),
    (
        ("cluster-a", "node-b", "b" * 64),
        ("cluster-b", "node-b", "a" * 64),
        ("cluster-a", "node-c", "a" * 64),
    ),
)
def test_auto_healing_projection_blocks_foreign_restoration_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cluster_id: str,
    peer_node_id: str,
    generation_id: str,
) -> None:
    local_policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=10.0,
    )
    certificate = PolicyAgreementStore(tmp_path).capture(
        policy=local_policy,
        heartbeat=PeerHeartbeat(
            cluster_id="cluster-a",
            node_id="node-b",
            boot_id="boot-b",
            sequence=1,
            sent_at="1970-01-01T00:00:20Z",
            configured_role="passive",
            observed_owner_id="node-a",
            generation_id="a" * 64,
            mtls_epoch=1,
            certificate_fingerprint="d" * 64,
            digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
            service_healthy=True,
            route_ready=True,
            promotion_ready=False,
            auto_healing_policy_state="enabled",
            auto_healing_policy_digest=local_policy.decision_digest,
        ),
        captured_at=20.0,
    )
    StandbyRestorationStore(tmp_path).arm(
        source=RestorationSource.PLANNED_FAILBACK,
        certificate=certificate,
        owner_node_id="node-a",
        former_owner_node_id="node-b",
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests=certificate.digests,
        request_fingerprint="e" * 64,
        first_operation_id="first-effect",
        updated_at=20.0,
    )
    foreign_policy = AutoHealingPolicyStore(tmp_path / "foreign").initialize(
        cluster_id=cluster_id,
        node_id="node-a",
        peer_node_id=peer_node_id,
        generation_id=generation_id,
        updated_at=21.0,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.vm_ha_auto_healing_policy",
        lambda *_args, **_kwargs: {
            "desired": "enabled",
            "phase": "committed",
            "peer_agrees": False,
            "accepted_start": False,
            "recovery_phase": None,
            "record": foreign_policy.to_dict(),
        },
    )

    projected = _project_auto_healing_status({}, state_dir=tmp_path)

    assert projected["auto_healing"]["state"] == "blocked"


def test_auto_healing_projection_ignores_completed_restoration_after_policy_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = AutoHealingPolicyStore(tmp_path).initialize(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        updated_at=10.0,
    )
    certificate = PolicyAgreementStore(tmp_path).capture(
        policy=policy,
        heartbeat=PeerHeartbeat(
            cluster_id="cluster-a",
            node_id="node-b",
            boot_id="boot-b",
            sequence=1,
            sent_at="1970-01-01T00:00:20Z",
            configured_role="passive",
            observed_owner_id="node-a",
            generation_id="a" * 64,
            mtls_epoch=1,
            certificate_fingerprint="d" * 64,
            digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
            service_healthy=True,
            route_ready=True,
            promotion_ready=False,
            auto_healing_policy_state="enabled",
            auto_healing_policy_digest=policy.decision_digest,
        ),
        captured_at=20.0,
    )
    store = StandbyRestorationStore(tmp_path)
    store.arm(
        source=RestorationSource.PLANNED_FAILBACK,
        certificate=certificate,
        owner_node_id="node-a",
        former_owner_node_id="node-b",
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests=certificate.digests,
        request_fingerprint="e" * 64,
        first_operation_id="first-effect",
        updated_at=20.0,
    )
    committed = store.commit(
        receipt=_durable_restoration_receipt(tmp_path, certificate.digests),
        updated_at=21.0,
    )
    receipt_id = str(committed.promotion_receipt_id)
    store.accept_start(
        receipt_id=receipt_id,
        stopped_revision="revision-9",
        rearm_operation_id="rearm-operation",
        updated_at=22.0,
    )
    store.mark_running(receipt_id=receipt_id, updated_at=23.0)
    store.await_standby(receipt_id=receipt_id, updated_at=24.0)
    store.complete(receipt_id=receipt_id, updated_at=25.0)

    operation_id = "f" * 64
    decision_digest = policy_decision_digest(
        cluster_id="cluster-a",
        member_node_ids=("node-a", "node-b"),
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=operation_id,
        coordinator_node_id="node-a",
        predecessor_digest=policy.decision_digest,
    )
    disabled_policy = AutoHealingPolicyRecord(
        cluster_id="cluster-a",
        node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        desired=StandbyAutoHealing.DISABLED,
        operation_id=operation_id,
        coordinator_node_id="node-a",
        predecessor_digest=policy.decision_digest,
        phase=AutoHealingPolicyPhase.COMMITTED,
        decision_digest=decision_digest,
        peer_ack_digest=decision_digest,
        updated_at=26.0,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.vm_ha_auto_healing_policy",
        lambda *_args, **_kwargs: {
            "desired": "disabled",
            "phase": "committed",
            "peer_agrees": True,
            "accepted_start": False,
            "recovery_phase": None,
            "record": disabled_policy.to_dict(),
        },
    )

    projected = _project_auto_healing_status({}, state_dir=tmp_path)

    assert projected["auto_healing"] == {
        "evidence_reason": None,
        "state": "disabled",
        "peer_agrees": True,
        "accepted_start": False,
    }


def test_runtime_journals_when_owner_route_publication_is_deferred_and_resumes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = object.__new__(VMHAControllerRuntime)
    runtime._route_refresh_deferral = None

    def result(*reasons: str) -> ControllerResult:
        return ControllerResult(
            state=HAState.DEGRADED,
            reasons=reasons,
            forwarding_enabled=True,
            action=None,
            checkpoint=ControllerCheckpoint(),
        )

    deferred = result("owner-route-refresh-deferred-member-mismatch", "generation-mismatch")
    runtime._log_route_refresh_deferral(deferred)
    runtime._log_route_refresh_deferral(deferred)
    first = capsys.readouterr().out.splitlines()
    assert len(first) == 1
    assert "WARNING routing degraded" in first[0]
    assert "generation-mismatch" in first[0]
    assert "nebius-vpngw apply" in first[0]

    runtime._log_route_refresh_deferral(
        result("owner-route-refresh-deferred-member-mismatch", "peer-generation-unavailable")
    )
    changed = capsys.readouterr().out.splitlines()
    assert len(changed) == 1 and "peer-generation-unavailable" in changed[0]

    runtime._log_route_refresh_deferral(result("authoritative-owner-active"))
    runtime._log_route_refresh_deferral(result("authoritative-owner-active"))
    resumed = capsys.readouterr().out.splitlines()
    assert resumed == ["[VM-HA] BGP-learned route publication is no longer deferred."]


def test_runtime_journals_a_failed_owner_route_refresh_once_per_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = object.__new__(VMHAControllerRuntime)
    runtime._route_refresh_deferral = None
    runtime.controller = SimpleNamespace(
        owner_refresh_error="RuntimeError: route mutation already pending"
    )
    deferred = ControllerResult(
        state=HAState.DEGRADED,
        reasons=("owner-route-refresh-deferred",),
        forwarding_enabled=True,
        action=None,
        checkpoint=ControllerCheckpoint(),
    )

    runtime._log_route_refresh_deferral(deferred)
    runtime._log_route_refresh_deferral(deferred)
    first = capsys.readouterr().out.splitlines()
    assert len(first) == 1
    assert "WARNING routing degraded" in first[0]
    assert "RuntimeError: route mutation already pending" in first[0]
    assert "retries automatically" in first[0]
    assert "nebius-vpngw apply" in first[0]

    runtime.controller.owner_refresh_error = "TimeoutError: route list timed out"
    runtime._log_route_refresh_deferral(deferred)
    changed = capsys.readouterr().out.splitlines()
    assert len(changed) == 1 and "TimeoutError: route list timed out" in changed[0]

    runtime.controller.owner_refresh_error = None
    runtime._log_route_refresh_deferral(replace(deferred, state=HAState.ACTIVE, reasons=()))
    resumed = capsys.readouterr().out.splitlines()
    assert resumed == ["[VM-HA] BGP-learned route publication is no longer deferred."]


@pytest.mark.parametrize(
    "intent",
    [TransferIntent.PLANNED_FAILBACK, TransferIntent.AUTOMATIC_FAILOVER],
)
def test_status_projects_only_current_exact_committed_promotion(
    tmp_path: Path,
    intent: TransferIntent,
) -> None:
    config = _runtime_config()
    receipt = _promotion_receipt(owner="node-a", epoch="7")
    receipt["intent"] = intent.value
    receipt["former_owner_node_id"] = "node-b"
    receipt_path = tmp_path / "promotion-receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.STOPPED,
        True,
        True,
        True,
        "7",
    )
    route_context = RouteReconciliationContext(
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        route_runtime_id=str(config["runtime_binding"]["route_runtime_id"]),  # type: ignore[index]
        operation_id="route-operation-a",
    )
    snapshot = SimpleNamespace(
        apply_locked=False,
        cloud=cloud,
        local_node_id="node-a",
        local_generation_id="a" * 64,
        local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    assert (
        _promotion_committed_for_status(
            snapshot=snapshot,
            config=config,
            route_context=route_context,
            receipt_path=receipt_path,
            promotion_ready=True,
            pending_operation=None,
        )
        is True
    )

    # A later in-place refresh by the same owner in the same epoch keeps the
    # promotion committed; a route receipt from any other owner, allocation or
    # epoch never does.
    refreshed = replace(route_context, operation_id="route-operation-refresh")
    assert (
        _promotion_committed_for_status(
            snapshot=snapshot,
            config=config,
            route_context=refreshed,
            receipt_path=receipt_path,
            promotion_ready=True,
            pending_operation=None,
        )
        is True
    )
    for foreign in (
        replace(refreshed, owner_node_id="node-b"),
        replace(refreshed, allocation_id="allocation-b"),
        replace(refreshed, ownership_epoch="6"),
        replace(refreshed, generation_id="d" * 64),
    ):
        assert (
            _promotion_committed_for_status(
                snapshot=snapshot,
                config=config,
                route_context=foreign,
                receipt_path=receipt_path,
                promotion_ready=True,
                pending_operation=None,
            )
            is False
        )

    receipt["generation_id"] = "d" * 64
    receipt["digests"] = {
        "configuration": "d" * 64,
        "static_routes": "e" * 64,
        "bgp_policy": "f" * 64,
    }
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    assert (
        _promotion_committed_for_status(
            snapshot=snapshot,
            config=config,
            route_context=route_context,
            receipt_path=receipt_path,
            promotion_ready=True,
            pending_operation=None,
        )
        is False
    )


def test_apply_owner_adoption_commits_current_generation_terminal_receipt(
    tmp_path: Path,
) -> None:
    config = _passive_runtime_config()
    adoption_path = tmp_path / "apply-owner-adoption.json"
    adoption_path.write_text(json.dumps(_apply_owner_adoption()), encoding="utf-8")
    receipt_path = tmp_path / "promotion-receipt.json"
    status = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-b",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "former_owner_compute_state": "running",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": "42",
        "route_reconciliation": {
            "operation_id": "route-effect",
            "owner_node_id": "node-b",
            "allocation_id": "allocation-a",
        },
    }

    receipt = _commit_promotion_receipt(
        status=status,
        config=config,
        lineage_path=tmp_path / "transfer-lineage.json",
        receipt_path=receipt_path,
        adoption_path=adoption_path,
        request_paths=(),
        clock=lambda: 12.0,
    )

    assert receipt is not None
    assert receipt["intent"] == "apply-owner-adoption"
    assert receipt["generation_id"] == "a" * 64
    assert receipt["route_operation_id"] == "route-effect"
    assert receipt["common_cutover_seconds"] == 0.0
    assert receipt_path.exists()
    assert not adoption_path.exists()


def test_apply_owner_adoption_retires_completed_restoration_before_receipt_replacement(
    tmp_path: Path,
) -> None:
    store = _awaiting_restoration(tmp_path)
    restoration = store.load()
    assert restoration is not None
    completed = store.complete(
        receipt_id=str(restoration.promotion_receipt_id),
        updated_at=22.0,
    )
    adoption_path = tmp_path / "apply-owner-adoption.json"
    adoption_path.write_text(
        json.dumps(
            {
                **_apply_owner_adoption(),
                "node_id": "node-a",
                "peer_node_id": "node-b",
            }
        ),
        encoding="utf-8",
    )
    status = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-a",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "former_owner_compute_state": "running",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": "42",
        "route_reconciliation": {
            "operation_id": "route-effect",
            "owner_node_id": "node-a",
            "allocation_id": "allocation-a",
        },
    }

    receipt = _commit_promotion_receipt(
        status=status,
        config=_runtime_config(),
        lineage_path=tmp_path / "transfer-lineage.json",
        receipt_path=store.receipt_path,
        adoption_path=adoption_path,
        request_paths=(),
        clock=lambda: 23.0,
    )

    assert receipt is not None
    assert receipt["intent"] == "apply-owner-adoption"
    assert not store.path.exists()
    assert not adoption_path.exists()
    assert completed.phase is RestorationPhase.COMPLETED


@pytest.mark.parametrize(
    "case",
    [
        "orphan",
        "intact",
        "active",
        "blocked",
        "corrupt",
        "bad-receipt",
        "forged-receipt-id",
        "foreign-cluster",
        "foreign-owner",
        "foreign-peer",
        "foreign-allocation",
        "current-generation",
        "target-generation",
        "incoming-cluster",
        "incoming-node",
        "incoming-operation",
        "prepared-policy",
        "armed-recovery",
        "consumed-recovery",
    ],
)
def test_apply_lock_admission_recovers_only_inert_exact_residue(tmp_path: Path, case: str) -> None:
    store = _awaiting_restoration(tmp_path)
    record = store.load()
    assert record is not None
    if case == "blocked":
        store.block(
            receipt_id=str(record.promotion_receipt_id),
            reason="compute-start-failed",
            updated_at=25.0,
        )
    elif case != "active":
        store.complete(receipt_id=str(record.promotion_receipt_id), updated_at=25.0)
    if case != "intact":
        store.receipt_path.unlink()
    if case == "bad-receipt":
        store.receipt_path.write_text("{}")
    if case == "corrupt":
        store.path.write_text("{}")
    if case == "forged-receipt-id":
        payload = json.loads(store.path.read_text())
        payload["promotion_receipt_id"] = "0" * 64
        store.path.write_text(json.dumps(payload))

    config = _runtime_config()
    generation_id = "a" * 64 if case == "current-generation" else "d" * 64
    config["generation"]["generation_id"] = generation_id
    config["generation"]["digests"]["configuration"] = generation_id
    binding = config["runtime_binding"]
    binding.update(generation_id=generation_id, configuration_digest=generation_id)
    if case == "foreign-cluster":
        config["cluster_id"] = binding["cluster_id"] = "cluster-other"
    if case == "foreign-owner":
        config["node"]["node_id"] = binding["nodes"][0]["node_id"] = "node-other"
    if case == "foreign-peer":
        binding["nodes"][1]["node_id"] = "node-other"
    if case == "foreign-allocation":
        binding["shared_allocation_id"] = "allocation-other"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": config}))
    lock_path = tmp_path / "incoming-lock.json"
    lock = {
        "schema": "nebius-vpngw/vm-ha-apply-lock-v2",
        "apply_locked": True,
        "cluster_id": config["cluster_id"],
        "node_id": config["node"]["node_id"],
        "generation_id": "a" * 64 if case == "target-generation" else "e" * 64,
        "operation_id": "f" * 64,
    }
    if case.startswith("incoming-"):
        lock[
            {
                "incoming-cluster": "cluster_id",
                "incoming-node": "node_id",
                "incoming-operation": "operation_id",
            }[case]
        ] = "invalid"
    lock_path.write_text(json.dumps(lock))
    if case == "prepared-policy":
        policy_store = AutoHealingPolicyStore(tmp_path)
        policy = policy_store.load()
        assert policy is not None
        policy_store.path.write_text(
            json.dumps(replace(policy, phase=AutoHealingPolicyPhase.PREPARED).to_dict())
        )
    if case in {"armed-recovery", "consumed-recovery"}:
        recovery_store = AutoHealingRecoveryStore(tmp_path)
        recovery_store.arm(
            AutoHealingRecoveryRecord(
                cluster_id="cluster-a",
                node_id="node-a",
                target_node_id="node-b",
                generation_id="d" * 64,
                desired=StandbyAutoHealing.ENABLED,
                operation_id="b" * 64,
                approval_digest="c" * 64,
                policy_digest="d" * 64,
                predecessor_digest="d" * 64,
                promotion_receipt_id="receipt-a",
                allocation_id="allocation-a",
                ownership_epoch="7",
                stopped_revision="8",
                phase=AutoHealingRecoveryPhase.ARMED,
                rearm_operation_id=None,
                updated_at=1.0,
            )
        )
        if case == "consumed-recovery":
            recovery_store.consume(
                operation_id="b" * 64, rearm_operation_id="rearm-a", updated_at=2.0
            )
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    if case in {"orphan", "intact"}:
        verify_vm_ha_apply_lock_quiescent(lock_path, config_path=config_path, state_dir=tmp_path)
        if case == "orphan":
            with pytest.raises(StandbyRestorationError, match="receipt is unavailable"):
                require_auto_healing_writer_quiescent(tmp_path)
    else:
        with pytest.raises((StandbyRestorationError, AutoHealingPolicyError, ValueError)):
            verify_vm_ha_apply_lock_quiescent(
                lock_path, config_path=config_path, state_dir=tmp_path
            )
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


@pytest.mark.parametrize(
    ("receipt_missing", "interrupt_retirement", "rejected_gate"),
    [(False, False, None), (True, False, None), (False, True, None)]
    + [
        (False, False, gate)
        for gate in ("lock", "adoption", "cloud", "writer", "pending", "accepted")
    ],
)
def test_generation_adoption_retires_completed_restoration_before_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    receipt_missing: bool,
    interrupt_retirement: bool,
    rejected_gate: str | None,
) -> None:
    store = _awaiting_restoration(tmp_path)
    prior = store.load()
    assert prior is not None
    store.complete(receipt_id=str(prior.promotion_receipt_id), updated_at=25.0)
    if receipt_missing:
        store.receipt_path.unlink()  # Interrupted retirement must resume under exact authority.
    config = _runtime_config()
    generation = {
        "generation_id": "d" * 64,
        "digests": {"configuration": "d" * 64, "static_routes": "b" * 64, "bgp_policy": "c" * 64},
    }
    config["generation"] = generation
    config["runtime_binding"].update(  # type: ignore[union-attr]
        generation_id="d" * 64, configuration_digest="d" * 64
    )
    adoption = {
        **_apply_owner_adoption(),
        **generation,
        "node_id": "node-a",
        "peer_node_id": "node-b",
    }
    adoption_path = tmp_path / "apply-owner-adoption.json"
    adoption_path.write_text(json.dumps(adoption), encoding="utf-8")
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}))
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.RUNNING,
        True,
        True,
        True,
        str(prior.ownership_epoch),
    )
    operation_reads = 0
    cloud_reads = 0

    def operation():
        nonlocal operation_reads
        operation_reads += 1
        if operation_reads == 2:
            if rejected_gate == "lock":
                return None
            if rejected_gate == "adoption":
                adoption_path.unlink()
        return "f" * 64

    def observe_cloud():
        nonlocal cloud_reads
        cloud_reads += 1
        return (
            replace(cloud, authoritative=False)
            if rejected_gate == "cloud" and cloud_reads > 1
            else cloud
        )

    adapter = VMHASnapshotAdapter(
        config=config,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=observe_cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
            apply_lock_operation_id=operation,
        ),
        state_dir=tmp_path,
        clock=lambda: 30.0,
        boot_id=lambda: "boot-a",
    )
    if rejected_gate is not None:
        before = store.path.read_bytes(), store.receipt_path.read_bytes()
        writer = None
        if rejected_gate == "writer":
            writer = _acquire_rearm_lock(tmp_path / REARM_LOCK_PATH.name, timeout_seconds=0.0)
            assert writer is not None
        elif rejected_gate == "accepted":
            (tmp_path / "accepted-cloud-operation.json").write_text("{}")
        elif rejected_gate == "pending":
            monkeypatch.setattr(
                VMHACheckpointFileStore,
                "load",
                lambda self: SimpleNamespace(pending_action=object()),
            )
        try:
            with pytest.raises(RuntimeError, match="quiesce|authority changed"):
                adapter.observe()
        finally:
            if writer is not None:
                os.close(writer)
        assert (store.path.read_bytes(), store.receipt_path.read_bytes()) == before
        return
    original_unlink = Path.unlink

    def ordered_unlink(path: Path, *args, **kwargs):
        if path == store.receipt_path:
            assert not store.path.exists(), "dependent restoration must be retired first"
            if interrupt_retirement:
                raise OSError("interrupted receipt retirement")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", ordered_unlink)
    if interrupt_retirement:
        with pytest.raises(OSError, match="interrupted receipt retirement"):
            adapter.observe()
        assert not store.path.exists()
        assert store.receipt_path.exists()
        interrupt_retirement = False
    assert adapter.observe().apply_owner_adoption
    assert not store.path.exists()
    assert not store.receipt_path.exists()
    assert adapter.observe().apply_owner_adoption  # Retry is idempotent.
    # After retirement, ordinary materialization can persist its pending action.
    # Cleanup must become a no-op so the controller can observe and finish it.
    with monkeypatch.context() as pending_patch:
        pending_patch.setattr(
            VMHACheckpointFileStore, "load", lambda self: SimpleNamespace(pending_action=object())
        )
        assert adapter.observe().apply_owner_adoption
        writer = _acquire_rearm_lock(tmp_path / REARM_LOCK_PATH.name, timeout_seconds=0.0)
        assert writer is not None
        try:
            assert adapter.observe().apply_owner_adoption
        finally:
            os.close(writer)
    status = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-a",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        **generation,
        "former_owner_compute_state": "running",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": str(prior.ownership_epoch),
        "route_reconciliation": {
            "operation_id": "new-route-effect",
            "owner_node_id": "node-a",
            "allocation_id": "allocation-a",
        },
    }
    receipt = _commit_promotion_receipt(
        status=status,
        config=config,
        lineage_path=tmp_path / "transfer-lineage.json",
        receipt_path=store.receipt_path,
        adoption_path=adoption_path,
        request_paths=(),
        clock=lambda: 35.0,
    )
    assert receipt is not None and receipt["generation_id"] == "d" * 64
    assert not adoption_path.exists()


def test_apply_owner_adoption_preserves_active_restoration_and_prior_receipt(
    tmp_path: Path,
) -> None:
    store = _awaiting_restoration(tmp_path)
    prior_receipt = store.receipt_path.read_bytes()
    adoption_path = tmp_path / "apply-owner-adoption.json"
    adoption_path.write_text(
        json.dumps(
            {
                **_apply_owner_adoption(),
                "node_id": "node-a",
                "peer_node_id": "node-b",
            }
        ),
        encoding="utf-8",
    )
    status = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-a",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "former_owner_compute_state": "running",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": "42",
        "route_reconciliation": {
            "operation_id": "route-effect",
            "owner_node_id": "node-a",
            "allocation_id": "allocation-a",
        },
    }

    with pytest.raises(
        StandbyRestorationError,
        match="active standby restoration conflicts with apply owner adoption",
    ):
        _commit_promotion_receipt(
            status=status,
            config=_runtime_config(),
            lineage_path=tmp_path / "transfer-lineage.json",
            receipt_path=store.receipt_path,
            adoption_path=adoption_path,
            request_paths=(),
            clock=lambda: 23.0,
        )

    assert store.receipt_path.read_bytes() == prior_receipt
    assert store.load() is not None
    assert adoption_path.exists()


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("promotion_ready", False),
        ("data_plane_mode", "passive"),
        ("observed_owner_node_id", "node-b"),
        ("cluster_id", "foreign-cluster"),
        ("allocation_id", "foreign-allocation"),
        ("generation_id", "b" * 64),
        ("digests", {"configuration": "f" * 64}),
        ("former_owner_compute_state", "running"),
        ("former_attachment_absent", False),
        ("candidate_attachment_exact", False),
        ("ownership_re_read_exact", False),
        ("ownership_epoch", ""),
        ("apply_locked", True),
        ("pending_operation_id", "pending-effect"),
        ("route_reconciliation", None),
        ("route_reconciliation.operation_id", ""),
        ("route_reconciliation.owner_node_id", "node-b"),
        ("route_reconciliation.allocation_id", "foreign-allocation"),
    ],
)
def test_promotion_receipt_fails_closed_for_each_terminal_gate(
    tmp_path: Path,
    field: str,
    invalid_value: object,
) -> None:
    config = _runtime_config()
    generation = config["generation"]
    lineage_path = tmp_path / "transfer-lineage.json"
    receipt_path = tmp_path / "promotion-receipt.json"
    lineage_path.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                "intent": "planned-failback",
                "cluster_id": "cluster-a",
                "candidate_node_id": "node-a",
                "former_owner_node_id": "node-b",
                "allocation_id": "allocation-a",
                "generation_id": "a" * 64,
                "digests": generation["digests"],  # type: ignore[index]
                "first_operation_id": "first-effect",
                "started_at": 10.0,
            }
        ),
        encoding="utf-8",
    )
    status: dict[str, object] = {
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": "node-a",
        "cluster_id": "cluster-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": generation["digests"],  # type: ignore[index]
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "ownership_epoch": "42",
        "route_reconciliation": {
            "operation_id": "route-effect",
            "owner_node_id": "node-a",
            "allocation_id": "allocation-a",
        },
    }
    if field.startswith("route_reconciliation."):
        route = status["route_reconciliation"]
        assert isinstance(route, dict)
        route[field.removeprefix("route_reconciliation.")] = invalid_value
    else:
        status[field] = invalid_value

    assert (
        _commit_promotion_receipt(
            status=status,
            config=config,
            lineage_path=lineage_path,
            receipt_path=receipt_path,
            request_paths=(),
            clock=lambda: 12.0,
        )
        is None
    )
    assert lineage_path.exists()
    assert not receipt_path.exists()


def test_effect_adapter_replays_completed_exact_operation_after_guard_restore(
    tmp_path: Path,
) -> None:
    calls: list[str] = []
    handlers = {kind: (lambda action: calls.append(action.operation_id)) for kind in ActionKind}
    adapter = VMHAEffectAdapter(handlers, receipt_path=tmp_path / "effect.json")
    action = ControllerAction(
        ActionKind.ENTER_PASSIVE,
        "boot-a:1:enter-passive:node-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    adapter.apply(action)
    adapter.apply(action)
    assert calls == [action.operation_id, action.operation_id]
    assert json.loads((tmp_path / "effect.json").read_text())["operation_id"] == action.operation_id


def test_transfer_effect_rechecks_mtls_inhibition_after_controller_decision(
    tmp_path: Path,
) -> None:
    operation_id = "boot-a:1:stop-former-owner:node-b"
    action = ControllerAction(
        ActionKind.STOP_FORMER_OWNER,
        operation_id,
        "boot-a",
        "node-b",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    pending = ControllerCheckpoint(
        sequence=1,
        state=HAState.FENCING,
        pending_action=action,
    )
    decision = ControllerResult(
        state=HAState.FENCING,
        reasons=("former-owner-must-be-stopped",),
        forwarding_enabled=False,
        action=action,
        checkpoint=pending,
    )
    inhibition: list[str | None] = [None]
    calls: list[ActionKind] = []
    snapshot = SimpleNamespace(
        transfer_intent=None,
        transfer_effect_started=False,
    )
    snapshots = SimpleNamespace(
        providers=SimpleNamespace(
            apply_lock_operation_id=lambda: None,
            transfer_inhibition_operation_id=lambda: inhibition[0],
            transfer_intent=lambda: (None, False),
        ),
        last_snapshot=snapshot,
        observe=lambda: snapshot,
    )

    class _Checkpoints:
        current = ControllerCheckpoint()

        def load(self) -> ControllerCheckpoint:
            return self.current

        def save(self, checkpoint: ControllerCheckpoint) -> None:
            self.current = checkpoint

    effects = VMHAEffectAdapter(
        {kind: (lambda _action, kind=kind: calls.append(kind)) for kind in ActionKind},
        receipt_path=tmp_path / "effect.json",
        effect_guard=lambda candidate: _vm_ha_transfer_effect_guard(
            candidate,
            snapshots=snapshots,  # type: ignore[arg-type]
            state_dir=tmp_path,
        ),
    )
    controller = RecoverableController(
        policy=SimpleNamespace(decide=lambda _snapshot, _checkpoint: decision),
        snapshots=snapshots,
        checkpoints=_Checkpoints(),
        effects=effects,
        decision_observer=lambda _snapshot, _checkpoint, _decision: inhibition.__setitem__(
            0, "f" * 64
        ),
    )

    assert controller.step() is decision
    assert calls == []
    assert not (tmp_path / "effect.json").exists()


def test_transfer_effect_inhibition_allows_only_exact_owner_forwarding_restore(
    tmp_path: Path,
) -> None:
    operation_id = "f" * 64
    action = ControllerAction(
        ActionKind.ENABLE_ACTIVE,
        "boot-a:1:enable-active:node-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    routes = RouteReconciliationContext(
        owner_node_id="node-a",
        allocation_id=action.allocation_id,
        ownership_epoch=action.ownership_epoch,
        generation_id=action.generation_id,
        digests=action.digests,
        route_runtime_id="route-runtime-a",
        ownership_incarnation=action.ownership_incarnation,
        operation_id="route-effect",
    )
    snapshot = ControllerSnapshot(
        now=10.0,
        boot_id=action.boot_id,
        cluster_id="cluster-a",
        local_node_id=action.target_node_id,
        peer_node_id="node-b",
        configured_role=ConfiguredRole.ACTIVE,
        local_generation_id=action.generation_id,
        local_digests=action.digests,
        peer_heartbeat=None,
        peer_received_at=None,
        apply_locked=False,
        emergency_active_only=False,
        readiness=LocalReadiness(True, True, True, True, protection_ready=True),
        cloud=CloudObservation(
            authoritative=True,
            allocation_id=action.allocation_id,
            observed_owner_node_id=action.target_node_id,
            former_owner_node_id="node-b",
            former_owner_compute_state=ComputeState.STOPPED,
            former_attachment_absent=True,
            candidate_attachment_exact=True,
            ownership_re_read_exact=True,
            ownership_epoch=action.ownership_epoch,
        ),
        guard_boot_id=action.boot_id,
        data_plane_mode=DataPlaneMode.PASSIVE,
        routes_reconciled_context=routes,
        route_runtime_id=routes.route_runtime_id,
        transfer_inhibited=True,
    )
    current_inhibition = [operation_id]
    snapshots = SimpleNamespace(
        providers=SimpleNamespace(
            apply_lock_operation_id=lambda: None,
            transfer_inhibition_operation_id=lambda: current_inhibition[0],
            transfer_intent=lambda: (None, False),
        ),
        last_snapshot=snapshot,
        last_transfer_inhibition_operation_id=operation_id,
    )

    with _vm_ha_transfer_effect_guard(
        action,
        snapshots=snapshots,  # type: ignore[arg-type]
        state_dir=tmp_path,
    ) as permitted:
        assert permitted

    snapshots.last_snapshot = replace(snapshot, routes_reconciled_context=None)
    with _vm_ha_transfer_effect_guard(
        action,
        snapshots=snapshots,  # type: ignore[arg-type]
        state_dir=tmp_path,
    ) as permitted:
        assert not permitted

    snapshots.last_snapshot = snapshot
    current_inhibition[0] = "e" * 64
    with _vm_ha_transfer_effect_guard(
        action,
        snapshots=snapshots,  # type: ignore[arg-type]
        state_dir=tmp_path,
    ) as permitted:
        assert not permitted


def test_transfer_effect_deferred_by_a_busy_vm_ha_writer_is_logged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # #305: a busy rearm.lock defers the effect to a later controller pass.
    # The deferral was silent, so its failover cost could only be inferred.
    action = ControllerAction(
        ActionKind.STOP_FORMER_OWNER,
        "boot-a:1:stop-former-owner:node-b",
        "boot-a",
        "node-b",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    writer = _acquire_rearm_lock(tmp_path / REARM_LOCK_PATH.name, timeout_seconds=0.0)
    assert writer is not None
    try:
        with _vm_ha_transfer_effect_guard(
            action,
            snapshots=SimpleNamespace(),  # type: ignore[arg-type]
            state_dir=tmp_path,
        ) as permitted:
            assert not permitted
    finally:
        os.close(writer)

    events = [
        json.loads(line.removeprefix("[VM-HA-EFFECT] "))
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("[VM-HA-EFFECT] ")
    ]
    assert len(events) == 1
    assert isinstance(events[0].pop("monotonic_ms"), float)
    assert events[0] == {
        "action": "stop-former-owner",
        "event": "writer-busy",
        "operation_id": "boot-a:1:stop-former-owner:node-b",
        "schema": "nebius-vpngw/vm-ha-effect-event-v1",
        "target_node_id": "node-b",
    }


def test_transfer_effect_inhibition_allows_exact_replacement_owner_preparation(
    tmp_path: Path,
) -> None:
    operation_id = "f" * 64
    action = ControllerAction(
        ActionKind.PREPARE_CANDIDATE_DATAPLANE,
        "boot-a:1:prepare-candidate-dataplane:node-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    snapshot = ControllerSnapshot(
        now=10.0,
        boot_id=action.boot_id,
        cluster_id="cluster-a",
        local_node_id=action.target_node_id,
        peer_node_id="node-b",
        configured_role=ConfiguredRole.ACTIVE,
        local_generation_id=action.generation_id,
        local_digests=action.digests,
        peer_heartbeat=None,
        peer_received_at=None,
        apply_locked=False,
        emergency_active_only=False,
        readiness=LocalReadiness(
            True,
            False,
            True,
            False,
            candidate_preparation_required=True,
            cold_standby_ready=True,
            protection_ready=True,
        ),
        cloud=CloudObservation(
            authoritative=True,
            allocation_id=action.allocation_id,
            observed_owner_node_id=action.target_node_id,
            former_owner_node_id="node-b",
            former_owner_compute_state=ComputeState.STOPPED,
            former_attachment_absent=True,
            candidate_attachment_exact=True,
            ownership_re_read_exact=True,
            ownership_epoch=action.ownership_epoch,
        ),
        guard_boot_id=action.boot_id,
        data_plane_mode=DataPlaneMode.PASSIVE,
        routes_reconciled_context=None,
        route_runtime_id="route-runtime-a",
        transfer_inhibited=True,
        standby_replacement_inhibited=True,
    )
    replacement_inhibition = [operation_id]
    snapshots = SimpleNamespace(
        providers=SimpleNamespace(
            apply_lock_operation_id=lambda: None,
            transfer_inhibition_operation_id=lambda: operation_id,
            standby_replacement_inhibition_operation_id=lambda: replacement_inhibition[0],
            transfer_intent=lambda: (None, False),
        ),
        last_snapshot=snapshot,
        last_transfer_inhibition_operation_id=operation_id,
    )

    with _vm_ha_transfer_effect_guard(
        action,
        snapshots=snapshots,  # type: ignore[arg-type]
        state_dir=tmp_path,
    ) as permitted:
        assert permitted

    replacement_inhibition[0] = None
    with _vm_ha_transfer_effect_guard(
        action,
        snapshots=snapshots,  # type: ignore[arg-type]
        state_dir=tmp_path,
    ) as permitted:
        assert not permitted


@pytest.mark.parametrize(
    "new_intent",
    (TransferIntent.PLANNED_FAILBACK, TransferIntent.PLANNED_FAILOVER),
)
def test_transfer_effect_rechecks_intent_after_controller_decision(
    tmp_path: Path,
    new_intent: TransferIntent,
) -> None:
    operation_id = "boot-a:1:stop-former-owner:node-b"
    action = ControllerAction(
        ActionKind.STOP_FORMER_OWNER,
        operation_id,
        "boot-a",
        "node-b",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    pending = ControllerCheckpoint(
        sequence=1,
        state=HAState.FENCING,
        pending_action=action,
    )
    decision = ControllerResult(
        state=HAState.FENCING,
        reasons=("former-owner-must-be-stopped",),
        forwarding_enabled=False,
        action=action,
        checkpoint=pending,
    )
    current_intent: list[tuple[TransferIntent | None, bool]] = [(None, False)]
    calls: list[ActionKind] = []
    snapshot = SimpleNamespace(
        transfer_intent=None,
        transfer_effect_started=False,
    )
    snapshots = SimpleNamespace(
        providers=SimpleNamespace(
            apply_lock_operation_id=lambda: None,
            transfer_inhibition_operation_id=lambda: None,
            transfer_intent=lambda: current_intent[0],
        ),
        last_snapshot=snapshot,
        observe=lambda: snapshot,
    )

    class _Checkpoints:
        current = ControllerCheckpoint()

        def load(self) -> ControllerCheckpoint:
            return self.current

        def save(self, checkpoint: ControllerCheckpoint) -> None:
            self.current = checkpoint

    effects = VMHAEffectAdapter(
        {kind: (lambda _action, kind=kind: calls.append(kind)) for kind in ActionKind},
        receipt_path=tmp_path / "effect.json",
        effect_guard=lambda candidate: _vm_ha_transfer_effect_guard(
            candidate,
            snapshots=snapshots,  # type: ignore[arg-type]
            state_dir=tmp_path,
        ),
    )
    controller = RecoverableController(
        policy=SimpleNamespace(decide=lambda _snapshot, _checkpoint: decision),
        snapshots=snapshots,
        checkpoints=_Checkpoints(),
        effects=effects,
        decision_observer=lambda _snapshot, _checkpoint, _decision: current_intent.__setitem__(
            0, (new_intent, False)
        ),
    )

    assert controller.step() is decision
    assert calls == []
    assert not (tmp_path / "effect.json").exists()


def test_effect_adapter_emits_structured_secret_free_timing_events(tmp_path: Path) -> None:
    events: list[dict[str, object]] = []
    clock_values = iter((1.0, 1.0, 1.125, 1.125))
    handlers = {kind: (lambda _action: None) for kind in ActionKind}
    adapter = VMHAEffectAdapter(
        handlers,
        receipt_path=tmp_path / "effect.json",
        clock=lambda: next(clock_values),
        event_sink=lambda event: events.append(dict(event)),
    )
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        "operation-a",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    adapter.apply(action)

    assert [event["event"] for event in events] == ["started", "completed"]
    assert events[0] == {
        "action": "reconcile-routes",
        "event": "started",
        "monotonic_ms": 1000.0,
        "operation_id": "operation-a",
        "schema": "nebius-vpngw/vm-ha-effect-event-v1",
        "target_node_id": "node-a",
    }
    assert events[1]["duration_ms"] == 125.0


def test_effect_adapter_failure_event_omits_exception_text(tmp_path: Path) -> None:
    events: list[dict[str, object]] = []
    failed_operations: list[str] = []

    def fail(_action: ControllerAction) -> None:
        raise RuntimeError("fixture-secret-must-not-be-logged")

    handlers = {kind: fail for kind in ActionKind}
    clock_values = iter((2.0, 2.0, 2.25, 2.25))
    adapter = VMHAEffectAdapter(
        handlers,
        receipt_path=tmp_path / "effect.json",
        clock=lambda: next(clock_values),
        event_sink=lambda event: events.append(dict(event)),
        effect_failed=lambda action: failed_operations.append(action.operation_id),
    )
    action = ControllerAction(
        ActionKind.ATTACH_CANDIDATE,
        "operation-b",
        "boot-a",
        "node-a",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )

    with pytest.raises(RuntimeError, match="fixture-secret"):
        adapter.apply(action)

    assert [event["event"] for event in events] == ["started", "failed"]
    assert events[1]["duration_ms"] == 250.0
    assert events[1]["error_type"] == "RuntimeError"
    assert failed_operations == ["operation-b"]
    assert "fixture-secret" not in json.dumps(events)


@pytest.mark.parametrize("state", ["active", "degraded", "degraded-path"])
def test_current_boot_gate_rejects_stale_status_and_preserves_non_ha(
    tmp_path: Path, state: str
) -> None:
    boot = tmp_path / "boot-id"
    status = tmp_path / "status.json"
    guard = tmp_path / "guard.json"
    boot.write_text("boot-a\n", encoding="utf-8")
    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "active"}),
        encoding="utf-8",
    )
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "controller_ready_boot_id": "boot-old",
        "guard_boot_id": "boot-a",
        "promotion_ready": True,
        "data_plane_mode": "active",
        "state": state,
    }
    status.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(RuntimeError, match="current boot"):
        require_vm_ha_current_boot_ready({"vm_ha": {}}, status_path=status, boot_id_path=boot)
    payload["controller_ready_boot_id"] = "boot-a"
    status.write_text(json.dumps(payload), encoding="utf-8")
    require_vm_ha_current_boot_ready({"vm_ha": {}}, status_path=status, boot_id_path=boot)
    payload["promotion_ready"] = False
    status.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(RuntimeError, match="current boot"):
        require_vm_ha_current_boot_ready({"vm_ha": {}}, status_path=status, boot_id_path=boot)
    payload["promotion_ready"] = True
    status.write_text(json.dumps(payload), encoding="utf-8")
    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "blocked"}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="current boot"):
        require_vm_ha_current_boot_ready({"vm_ha": {}}, status_path=status, boot_id_path=boot)
    require_vm_ha_current_boot_ready({}, status_path=tmp_path / "missing", boot_id_path=boot)


def test_passive_routing_hygiene_requires_current_fenced_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nebius_vpngw.agent.underlay.reconcile_locked", lambda cfg: None)
    boot = tmp_path / "boot-id"
    guard = tmp_path / "guard.json"
    boot.write_text("boot-a\n", encoding="utf-8")
    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    removed: list[str] = []
    monkeypatch.setattr("nebius_vpngw.agent.routing_guard._ipv4_forwarding_disabled", lambda: True)
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard.acquire_routing_lock",
        lambda blocking=False: os.open(tmp_path / "routing.lock", os.O_CREAT | os.O_RDWR, 0o600),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._remove_table_220",
        lambda: not removed.append("table-220"),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._remove_broad_apipa_route",
        lambda: not removed.append("broad-apipa"),
    )
    monkeypatch.setattr("nebius_vpngw.agent.routing_guard._flush_route_cache", lambda: None)

    def run(argv, **_kwargs):
        if argv == ["ip", "rule", "show"]:
            return SimpleNamespace(returncode=0, stdout="")
        if argv == ["ip", "-j", "-4", "route", "show", "table", "all"]:
            return SimpleNamespace(returncode=0, stdout="[]")
        if argv == ["ip", "route", "show", "169.254.0.0/16"]:
            return SimpleNamespace(returncode=0, stdout="")
        raise AssertionError(argv)

    monkeypatch.setattr("nebius_vpngw.agent.routing_guard.run", run)
    enforce_vm_ha_passive_routing_hygiene({"vm_ha": {}}, guard_path=guard, boot_id_path=boot)
    assert removed == ["table-220", "broad-apipa"]

    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "blocked"}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="current and fenced"):
        enforce_vm_ha_passive_routing_hygiene({"vm_ha": {}}, guard_path=guard, boot_id_path=boot)


def test_route_maintenance_admits_only_current_active_or_fenced_passive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boot = tmp_path / "boot-id"
    guard = tmp_path / "guard.json"
    status = tmp_path / "status.json"
    boot.write_text("boot-a\n", encoding="utf-8")
    forwarding_disabled = True
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._ipv4_forwarding_disabled",
        lambda: forwarding_disabled,
    )

    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    require_vm_ha_route_maintenance_ready(
        {"vm_ha": {}}, status_path=status, guard_path=guard, boot_id_path=boot
    )

    forwarding_disabled = False
    with pytest.raises(RuntimeError, match="current and fenced"):
        require_vm_ha_route_maintenance_ready(
            {"vm_ha": {}}, status_path=status, guard_path=guard, boot_id_path=boot
        )
    forwarding_disabled = True

    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "active"}),
        encoding="utf-8",
    )
    status.write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-status-v1",
                "controller_ready_boot_id": "boot-a",
                "guard_boot_id": "boot-a",
                "promotion_ready": True,
                "data_plane_mode": "active",
                "state": "active",
            }
        ),
        encoding="utf-8",
    )
    require_vm_ha_route_maintenance_ready(
        {"vm_ha": {}}, status_path=status, guard_path=guard, boot_id_path=boot
    )

    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "blocked"}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="active or fenced-passive"):
        require_vm_ha_route_maintenance_ready(
            {"vm_ha": {}}, status_path=status, guard_path=guard, boot_id_path=boot
        )

    require_vm_ha_route_maintenance_ready(
        {"vm_ha": {"enabled": False}},
        status_path=tmp_path / "missing-status",
        guard_path=tmp_path / "missing-guard",
        boot_id_path=tmp_path / "missing-boot",
    )


def test_periodic_routing_reenforces_only_passive_hygiene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import contextlib

    @contextlib.contextmanager
    def writer_locks(*args, **kwargs):
        yield

    monkeypatch.setattr("nebius_vpngw.ha_repair.writer_locks", writer_locks)
    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.auto_healing.require_auto_healing_writer_quiescent",
        lambda state: None,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._vm_ha_writer_inhibition_operation_id", lambda **kwargs: None
    )
    cfg = {
        "vm_ha": {
            "cluster_id": "cluster",
            "node": {"node_id": "a"},
            "generation": {"generation_id": "a" * 64},
        }
    }
    calls: list[str] = []
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard.acquire_routing_lock",
        lambda blocking=False: os.open(tmp_path / "routing.lock", os.O_CREAT | os.O_RDWR, 0o600),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._vm_ha_route_maintenance_mode",
        lambda _cfg: "passive",
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard.enforce_vm_ha_passive_routing_hygiene_locked",
        lambda _cfg: calls.append("passive"),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._enforce_routing_invariants_locked",
        lambda _cfg: pytest.fail("passive maintenance used the active reconciler"),
    )

    enforce_periodic_routing_invariants(cfg)
    # Model DHCP/network renewal reintroducing drift before the next timer run:
    # the periodic owner must invoke the narrow cleanup again.
    enforce_periodic_routing_invariants(cfg)

    assert calls == ["passive", "passive"]

    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard.enforce_vm_ha_passive_routing_hygiene_locked",
        lambda _cfg: (_ for _ in ()).throw(RuntimeError("postcondition failed")),
    )
    with pytest.raises(RuntimeError, match="postcondition failed"):
        enforce_periodic_routing_invariants(cfg)


def test_periodic_routing_preserves_active_and_lock_contention_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import contextlib

    @contextlib.contextmanager
    def writer_locks(*args, **kwargs):
        yield

    monkeypatch.setattr("nebius_vpngw.ha_repair.writer_locks", writer_locks)
    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.auto_healing.require_auto_healing_writer_quiescent",
        lambda state: None,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._vm_ha_writer_inhibition_operation_id", lambda **kwargs: None
    )
    cfg = {
        "vm_ha": {
            "cluster_id": "cluster",
            "node": {"node_id": "a"},
            "generation": {"generation_id": "a" * 64},
        }
    }
    calls: list[str] = []
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._vm_ha_route_maintenance_mode",
        lambda _cfg: "active",
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._enforce_routing_invariants_locked",
        lambda _cfg: calls.append("active"),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard.enforce_vm_ha_passive_routing_hygiene_locked",
        lambda _cfg: pytest.fail("active maintenance used passive cleanup"),
    )

    enforce_periodic_routing_invariants(cfg)

    @contextlib.contextmanager
    def busy(*args, **kwargs):
        raise RuntimeError("HA repair writer did not settle")
        yield

    monkeypatch.setattr("nebius_vpngw.ha_repair.writer_locks", busy)
    enforce_periodic_routing_invariants(cfg)

    assert calls == ["active"]


def test_periodic_routing_skips_while_another_ha_writer_owns_the_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The fix-routes timer skips (exit 0) during a restoration, like a held lock.

    A failover leaves an exact standby restoration active for minutes; the
    timer firing then used to exit 1 and leave the unit failed until its next
    run. An unreadable or invalid record still raises.
    """
    import contextlib

    from nebius_vpngw.agent.vm_ha import auto_healing, restoration

    @contextlib.contextmanager
    def writer_locks(*args, **kwargs):
        yield

    monkeypatch.setattr("nebius_vpngw.ha_repair.writer_locks", writer_locks)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._vm_ha_writer_inhibition_operation_id",
        lambda **kwargs: pytest.fail("a skipped run read no further authority"),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard._enforce_routing_invariants_locked",
        lambda _cfg: pytest.fail("a skipped run repaired routes"),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard.enforce_vm_ha_passive_routing_hygiene_locked",
        lambda _cfg: pytest.fail("a skipped run repaired routes"),
    )
    cfg = {
        "vm_ha": {
            "cluster_id": "cluster",
            "node": {"node_id": "a"},
            "generation": {"generation_id": "a" * 64},
        }
    }
    for active in (
        restoration.StandbyRestorationActive("a standby restoration is active"),
        auto_healing.AutoHealingWriterActive("a standby auto-healing recovery is active"),
    ):

        def raise_active(state, error=active):
            raise error

        monkeypatch.setattr(auto_healing, "require_auto_healing_writer_quiescent", raise_active)
        enforce_periodic_routing_invariants(cfg)
        assert f"HA writer active ({active}); skipping" in capsys.readouterr().out

    for invalid in (
        restoration.StandbyRestorationError("restoration record is invalid"),
        auto_healing.AutoHealingPolicyError("policy record is invalid"),
    ):

        def raise_invalid(state, error=invalid):
            raise error

        monkeypatch.setattr(auto_healing, "require_auto_healing_writer_quiescent", raise_invalid)
        with pytest.raises(type(invalid), match="invalid"):
            enforce_periodic_routing_invariants(cfg)


def test_standby_restoration_quiescence_raises_the_active_type(tmp_path: Path) -> None:
    """Only an active restoration record is ``StandbyRestorationActive``."""
    from nebius_vpngw.agent.vm_ha import restoration

    record = SimpleNamespace(phase=next(iter(restoration._ACTIVE_PHASES)))
    store = SimpleNamespace(load=lambda: record)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(restoration, "StandbyRestorationStore", lambda state_dir: store)
        with pytest.raises(restoration.StandbyRestorationActive, match="is active"):
            restoration.require_standby_restoration_writer_quiescent(tmp_path)
        record.phase = None
        restoration.require_standby_restoration_writer_quiescent(tmp_path)


def test_remove_table_220_flushes_route_only_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    table_reads = iter(
        (
            json.dumps([{"table": 220, "dst": "10.10.0.0/24", "dev": "xfrm0"}]),
            "[]",
        )
    )
    calls: list[tuple[str, ...]] = []

    def run(argv, **_kwargs):
        calls.append(tuple(argv))
        if argv == ["ip", "rule", "show"]:
            return SimpleNamespace(returncode=0, stdout="")
        if argv == ["ip", "-j", "-4", "route", "show", "table", "all"]:
            return SimpleNamespace(returncode=0, stdout=next(table_reads))
        if argv == ["ip", "route", "flush", "table", "220"]:
            return SimpleNamespace(returncode=0, stdout="")
        raise AssertionError(argv)

    monkeypatch.setattr("nebius_vpngw.agent.routing_guard.run", run)

    assert _remove_table_220() is True
    assert ("ip", "route", "flush", "table", "220") in calls


def test_table_220_rule_matching_uses_exact_lookup_table_not_priority() -> None:
    unrelated = "220: from all lookup main\n100: from all lookup 2200\n"
    assert has_table_220_rule(unrelated) is False
    assert has_table_220_rule(unrelated + "101: from all table 220\n") is True


def test_remove_table_220_preserves_unrelated_priority_and_lookup_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    def run(argv, **_kwargs):
        calls.append(tuple(argv))
        outputs = {
            ("ip", "rule", "show"): "220: from all lookup main\n100: from all lookup 2200\n",
            ("ip", "-j", "-4", "route", "show", "table", "all"): "[]",
        }
        return SimpleNamespace(returncode=0, stdout=outputs[tuple(argv)])

    monkeypatch.setattr("nebius_vpngw.agent.routing_guard.run", run)

    assert _remove_table_220() is False
    assert not any(call[:3] == ("ip", "rule", "del") for call in calls)
    assert ("ip", "route", "flush", "table", "220") not in calls


def test_remove_table_220_deletes_only_exact_table_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule_reads = iter(
        (
            "220: from all lookup main\n100: from all lookup 2200\n101: from all lookup 220\n",
            "220: from all lookup main\n100: from all lookup 2200\n",
        )
    )
    calls: list[tuple[str, ...]] = []

    def run(argv, **_kwargs):
        calls.append(tuple(argv))
        if argv == ["ip", "rule", "show"]:
            return SimpleNamespace(returncode=0, stdout=next(rule_reads))
        if argv == ["ip", "-j", "-4", "route", "show", "table", "all"]:
            return SimpleNamespace(returncode=0, stdout="[]")
        if argv in (
            ["ip", "route", "flush", "table", "220"],
            ["ip", "rule", "del", "lookup", "220"],
        ):
            return SimpleNamespace(returncode=0, stdout="")
        raise AssertionError(argv)

    monkeypatch.setattr("nebius_vpngw.agent.routing_guard.run", run)

    assert _remove_table_220() is True
    assert calls.count(("ip", "rule", "del", "lookup", "220")) == 1
    assert not any(call[:4] == ("ip", "rule", "del", "pref") for call in calls)


def test_passive_routing_hygiene_rejects_remaining_table_220_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nebius_vpngw.agent.underlay.reconcile_locked", lambda cfg: None)
    boot = tmp_path / "boot-id"
    guard = tmp_path / "guard.json"
    boot.write_text("boot-a\n", encoding="utf-8")
    guard.write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    monkeypatch.setattr("nebius_vpngw.agent.routing_guard._ipv4_forwarding_disabled", lambda: True)
    monkeypatch.setattr(
        "nebius_vpngw.agent.routing_guard.acquire_routing_lock",
        lambda blocking=False: os.open(tmp_path / "routing.lock", os.O_CREAT | os.O_RDWR, 0o600),
    )
    monkeypatch.setattr("nebius_vpngw.agent.routing_guard._remove_table_220", lambda: False)
    monkeypatch.setattr("nebius_vpngw.agent.routing_guard._remove_broad_apipa_route", lambda: False)

    def run(argv, **_kwargs):
        if argv == ["ip", "rule", "show"]:
            return SimpleNamespace(returncode=0, stdout="")
        if argv == ["ip", "-j", "-4", "route", "show", "table", "all"]:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps([{"table": 220, "dst": "10.10.0.0/24", "dev": "xfrm0"}]),
            )
        if argv == ["ip", "route", "show", "169.254.0.0/16"]:
            return SimpleNamespace(returncode=0, stdout="")
        raise AssertionError(argv)

    monkeypatch.setattr("nebius_vpngw.agent.routing_guard.run", run)

    with pytest.raises(RuntimeError, match="postcondition failed"):
        enforce_vm_ha_passive_routing_hygiene({"vm_ha": {}}, guard_path=guard, boot_id_path=boot)


def test_service_executes_verified_controller_from_authoritative_binding(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.STOPPED,
        True,
        True,
        True,
        "7",
    )
    calls: list[str] = []
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "blocked"}),
        encoding="utf-8",
    )
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.BLOCKED,
            routes=lambda: None,
        ),
        handlers={kind: (lambda action: calls.append(action.operation_id)) for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    _run_vm_ha_controller(runtime, once=True, config_path=config_path)
    status = json.loads((tmp_path / "status.json").read_text())
    assert status["state"] == "normal"
    assert status["reasons"] == ["owner-must-materialize-passive-dataplane"]
    assert status["apply_locked"] is False
    assert status["apply_operation_id"] is None
    assert status["route_runtime_id"] == _runtime_config()["runtime_binding"]["route_runtime_id"]  # type: ignore[index]
    assert status["route_reconciliation"] is None
    assert len(calls) == 1
    assert calls[0].endswith(":enter-passive:node-a")


def test_passive_standby_ready_uses_strict_current_boot_evidence(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-b",
        ComputeState.RUNNING,
        False,
        False,
        False,
        "7",
        former_attachment_exact=True,
        candidate_attachment_absent=True,
    )
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
        ),
        handlers={kind: (lambda _action: None) for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    _run_vm_ha_controller(runtime, once=True, config_path=config_path)

    evidence_path = tmp_path / "standby-ready.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["schema"] == "nebius-vpngw/vm-ha-standby-ready-v1"
    assert evidence["boot_id"] == "boot-a"
    assert (
        vm_ha_status(state_dir=tmp_path, clock=lambda: 10.0, boot_id=lambda: "boot-a")[
            "standby_ready"
        ]
        is True
    )

    stale_status = vm_ha_status(state_dir=tmp_path, clock=lambda: 20.0, boot_id=lambda: "boot-a")
    assert stale_status["standby_ready"] is False
    assert stale_status["redundancy_ready"] is False
    assert "standby-ready-evidence-invalid" in stale_status["standby_readiness_reasons"]

    evidence["extra"] = "invalid"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    status = vm_ha_status(state_dir=tmp_path, clock=lambda: 10.0, boot_id=lambda: "boot-a")
    assert status["standby_ready"] is False
    assert status["redundancy_ready"] is False
    assert "standby-ready-evidence-invalid" in status["standby_readiness_reasons"]


def test_passive_repair_requires_two_healthy_observations_before_standby_receipt(tmp_path):
    from tests.unit.test_vm_ha_controller import _peer

    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}))
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-b",
        ComputeState.RUNNING,
        False,
        False,
        False,
        "7",
        former_attachment_exact=True,
        candidate_attachment_absent=True,
    )
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"})
    )
    now = [100.0]
    peer = replace(
        _peer(node_id="node-b", configured_role="passive"),
        cluster_id="cluster-a",
        authority_ready=True,
        authority_valid_until=1000,
        evidence=HeartbeatEvidence(state="healthy", cloud_status="complete", cloud_age_seconds=0),
    )
    health = [
        LocalReadiness(
            False,
            True,
            False,
            False,
            protection_ready=True,
            local_defects=("daemon-configuration-missing:strongswan",),
        )
    ]
    effects = []
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (peer, now[0]),
            readiness=lambda: health[0],
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
        ),
        handlers={kind: effects.append for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: now[0],
        boot_id=lambda: "boot-a",
    )
    status = runtime.step()
    assert not status["standby_ready"]
    assert [action.kind for action in effects] == [ActionKind.REPAIR_LOCAL_DATAPLANE], status[
        "reasons"
    ]
    health[0] = LocalReadiness(True, True, True, True, protection_ready=True)
    now[0] += 2
    first = runtime.step()
    assert not first["standby_ready"]
    assert not (tmp_path / "standby-ready.json").exists()
    assert "standby-repair-verification-pending" in first["standby_readiness_reasons"]
    now[0] += 2
    second = runtime.step()
    assert second["standby_ready"]
    assert json.loads((tmp_path / "standby-ready.json").read_text())["boot_id"] == "boot-a"
    assert len(effects) == 1


def test_passive_routing_hygiene_drift_invalidates_standby_status(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-b",
        ComputeState.RUNNING,
        False,
        False,
        False,
        "7",
        former_attachment_exact=True,
        candidate_attachment_absent=True,
    )
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(
                True, True, True, True, routing_hygiene_ready=False, protection_ready=True
            ),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
        ),
        handlers={kind: (lambda _action: None) for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    _run_vm_ha_controller(runtime, once=True, config_path=config_path)

    status = vm_ha_status(state_dir=tmp_path, clock=lambda: 10.0, boot_id=lambda: "boot-a")
    assert status["promotion_ready"] is False
    assert status["standby_ready"] is False
    assert status["redundancy_ready"] is False
    assert "routing-hygiene-not-ready" in status["standby_readiness_reasons"]
    assert not (tmp_path / "standby-ready.json").exists()


@pytest.mark.parametrize("stale_mode", ("active", "passive"))
def test_status_rejects_pre_reboot_evidence_after_current_guard_exists(
    tmp_path: Path,
    stale_mode: str,
) -> None:
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "new-boot", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    (tmp_path / "apply.lock").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-apply-lock-v2",
                "apply_locked": True,
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
                "operation_id": "b" * 64,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "status.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-status-v1",
                "state": stale_mode,
                "reasons": [],
                "recovery_action": None,
                "guard_boot_id": "old-boot",
                "controller_ready_boot_id": "old-boot",
                "data_plane_mode": stale_mode,
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "configured_role": stale_mode,
                "observed_owner_node_id": "node-a",
                "allocation_id": "allocation-a",
                "ownership_epoch": "7",
                "former_owner_compute_state": "stopped",
                "former_attachment_absent": True,
                "former_attachment_exact": True,
                "candidate_attachment_exact": True,
                "candidate_attachment_absent": True,
                "ownership_re_read_exact": True,
                "generation_id": "a" * 64,
                "digests": {
                    "configuration": "a" * 64,
                    "static_routes": "c" * 64,
                    "bgp_policy": "d" * 64,
                },
                "apply_locked": False,
                "apply_operation_id": None,
                "route_runtime_id": "route-runtime-a",
                "route_reconciliation": {"old": "receipt"},
                "promotion_ready": True,
                "standby_ready": True,
                "standby_tunnel_state": "warm",
                "standby_readiness_reasons": [],
                "redundancy_ready": True,
                "rearm_phase": "running",
                "rearm_reason": None,
                "phase_durations_seconds": {
                    "preparation": 1.0,
                    "detection_repair": 2.0,
                    "common_cutover": 3.0,
                    "redundancy_restoration": 4.0,
                },
                "pending_operation_id": "old-operation",
                "repair": {"old": "repair"},
            }
        ),
        encoding="utf-8",
    )

    status = vm_ha_status(state_dir=tmp_path, boot_id=lambda: "new-boot")

    assert status["state"] == "blocked"
    assert status["data_plane_mode"] == "blocked"
    assert status["guard_boot_id"] == "new-boot"
    assert status["controller_ready_boot_id"] is None
    assert status["observed_owner_node_id"] is None
    assert status["ownership_epoch"] is None
    assert status["former_owner_compute_state"] == "unknown"
    assert status["former_attachment_absent"] is False
    assert status["former_attachment_exact"] is False
    assert status["candidate_attachment_exact"] is False
    assert status["candidate_attachment_absent"] is False
    assert status["ownership_re_read_exact"] is False
    assert status["route_reconciliation"] is None
    assert status["promotion_ready"] is False
    assert status["standby_ready"] is False
    assert status["redundancy_ready"] is False
    assert status["pending_operation_id"] is None
    assert status["repair"] is None
    assert set(status["phase_durations_seconds"].values()) == {None}
    assert status["apply_locked"] is True
    assert status["apply_operation_id"] == "b" * 64
    assert status["cluster_id"] == "cluster-a"
    assert status["node_id"] == "node-a"
    assert status["generation_id"] == "a" * 64
    assert status["allocation_id"] == "allocation-a"
    assert status["route_runtime_id"] == "route-runtime-a"
    assert status["reasons"] == ["current-boot-status-stale"]


@pytest.mark.parametrize("data_plane_mode", ("active", "passive"))
def test_current_boot_status_projection_is_unchanged(
    tmp_path: Path,
    data_plane_mode: str,
) -> None:
    guard = {
        "guard_boot_id": "boot-a",
        "data_plane_mode": data_plane_mode,
    }
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "state": data_plane_mode,
        "guard_boot_id": "boot-a",
        "data_plane_mode": data_plane_mode,
        "promotion_ready": False,
        "promotion_committed": False,
        "standby_ready": False,
    }
    (tmp_path / "guard.json").write_text(json.dumps(guard), encoding="utf-8")
    (tmp_path / "status.json").write_text(json.dumps(payload), encoding="utf-8")

    assert vm_ha_status(state_dir=tmp_path, boot_id=lambda: "boot-a") == {
        **payload,
        "runtime_identity": {
            "state": "unknown",
            "reason": "identity-proof-unavailable",
        },
        "auto_healing": {
            "evidence_reason": "standby-auto-healing-policy-invalid",
            "state": "blocked",
            "peer_agrees": False,
            "accepted_start": False,
        },
    }


def test_default_controller_consumes_only_the_current_systemd_invocation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invocation_id = "1" * 32
    observed: dict[str, object] = {}
    state_dir = tmp_path / "state"

    class Runtime:
        def step(self) -> dict[str, object]:
            return {}

        def close(self) -> None:
            observed["closed"] = True

    def build_default(**kwargs: object) -> Runtime:
        observed.update(kwargs)
        return Runtime()

    monkeypatch.setenv("INVOCATION_ID", invocation_id)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._read_vm_ha_config",
        lambda _path: _runtime_config(),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.require_vm_ha_runtime_prerequisites",
        lambda: None,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.build_default_vm_ha_controller_runtime",
        build_default,
    )

    _run_vm_ha_controller(
        once=True,
        config_path=tmp_path / "config.yaml",
        state_dir=state_dir,
    )

    assert observed["identity_proof_mode"] == "systemd-controller"
    assert observed["systemd_invocation_id"] == invocation_id
    assert observed["state_dir"] == state_dir
    assert observed["closed"] is True


def test_systemd_preflight_consumes_pending_activation_heartbeat_reset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("nebius_vpngw.agent.underlay.verify", lambda cfg: "underlay-proof")
    (tmp_path / "config.yaml").write_text("{}")
    state_dir = tmp_path / "state"
    generation_store = AtomicGenerationStore(state_dir / "generation-store")
    generation_store.request_accepted_peer_heartbeat_reset(
        "node-b",
        generation_id="a" * 64,
    )
    heartbeat_path = generation_store.peers / "node-b" / "accepted-heartbeat.json"
    reset_path = generation_store.peers / "node-b" / "accepted-heartbeat-reset.json"
    heartbeat_path.write_text("{legacy-writer", encoding="utf-8")
    observed: dict[str, bool] = {}

    def stop_after_boundary(*_args: object, **_kwargs: object) -> None:
        observed["heartbeat_exists"] = heartbeat_path.exists()
        observed["reset_exists"] = reset_path.exists()
        raise RuntimeError("stop after reset boundary")

    monkeypatch.setattr(
        "nebius_vpngw.agent.main._read_vm_ha_config",
        lambda _path: _runtime_config(),
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main.build_runtime_ports",
        stop_after_boundary,
    )

    with pytest.raises(RuntimeError, match="stop after reset boundary"):
        build_default_vm_ha_controller_runtime(
            config_path=tmp_path / "config.yaml",
            state_dir=state_dir,
            boot_id=lambda: "boot-a",
            identity_proof_mode="systemd-preflight",
            systemd_invocation_id="1" * 32,
        )

    assert observed == {"heartbeat_exists": False, "reset_exists": False}


def test_migration_required_identity_fences_stale_current_boot_status(tmp_path: Path) -> None:
    guard = {"guard_boot_id": "boot-a", "data_plane_mode": "passive"}
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "state": "active",
        "guard_boot_id": "boot-a",
        "data_plane_mode": "active",
        "promotion_ready": True,
        "promotion_committed": True,
        "standby_ready": False,
        "redundancy_ready": False,
        "reasons": [],
    }
    identity = {
        "schema": "nebius-vpngw/vm-ha-runtime-identity-v1",
        "state": "migration-required",
        "reason": "apply-required",
        "boot_id": "boot-a",
    }
    (tmp_path / "guard.json").write_text(json.dumps(guard), encoding="utf-8")
    (tmp_path / "status.json").write_text(json.dumps(payload), encoding="utf-8")
    identity_path = tmp_path / "runtime-identity.json"
    identity_path.write_text(json.dumps(identity), encoding="utf-8")
    identity_path.chmod(0o600)

    status = vm_ha_status(state_dir=tmp_path, boot_id=lambda: "boot-a")

    assert status["runtime_identity"] == {
        "state": "migration-required",
        "reason": "apply-required",
    }
    assert status["state"] == "blocked"
    assert status["data_plane_mode"] == "blocked"
    assert status["promotion_ready"] is False
    assert status["standby_ready"] is False
    assert status["redundancy_ready"] is False
    assert "runtime-identity-blocked" in status["reasons"]


def test_transfer_progress_projection_requires_the_exact_pending_checkpoint(
    tmp_path: Path,
) -> None:
    request = {
        "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    identity = TransferProgressIdentity(
        cluster_id="cluster-a",
        candidate_node_id="node-a",
        former_owner_node_id="node-b",
        allocation_id="allocation-a",
        generation_id="a" * 64,
        digests={
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        route_runtime_id="route-runtime-a",
        intent="planned-failover",
        request_fingerprint=planned_request_fingerprint(request),
        first_operation_id="boot-a:1:stop-former-owner:node-b",
        ownership_incarnation=0,
    )
    action = ControllerAction(
        ActionKind.STOP_FORMER_OWNER,
        identity.first_operation_id,
        "boot-a",
        "node-b",
        "allocation-a",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
    )
    checkpoint_store = VMHACheckpointFileStore(tmp_path / "controller-checkpoint.json")
    checkpoint_store.save(ControllerCheckpoint(sequence=1, pending_action=action))
    progress_store = TransferProgressStore(
        tmp_path / "transfer-progress.json",
        writer=lambda path, value: path.write_text(json.dumps(value), encoding="utf-8"),
        clock=lambda: 10.0,
    )
    progress_store.attempting(
        identity,
        action=action.kind.value,
        operation_id=action.operation_id,
        boot_id=action.boot_id,
        ownership_epoch=action.ownership_epoch,
    )
    payload = {
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": identity.to_dict()["digests"],
        "route_runtime_id": "route-runtime-a",
    }

    projected = _project_transfer_progress(
        dict(payload), state_dir=tmp_path, current_boot_id="boot-a"
    )
    assert projected["transfer_progress"]["history"][-1]["state"] == "attempting"
    assert "transfer_progress" not in _project_transfer_progress(
        {**payload, "promotion_committed": True},
        state_dir=tmp_path,
        current_boot_id="boot-a",
    )
    assert "transfer_progress" not in _project_transfer_progress(
        {**payload, "apply_locked": True},
        state_dir=tmp_path,
        current_boot_id="boot-a",
    )

    checkpoint_store.save(ControllerCheckpoint(sequence=1))
    assert "transfer_progress" not in _project_transfer_progress(
        dict(payload), state_dir=tmp_path, current_boot_id="boot-a"
    )


def test_current_boot_status_projects_live_writer_inhibition_over_stale_record(
    tmp_path: Path,
) -> None:
    guard = {
        "guard_boot_id": "boot-a",
        "data_plane_mode": "passive",
    }
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "state": "blocked",
        "reasons": ["apply-lock-held"],
        "guard_boot_id": "boot-a",
        "data_plane_mode": "passive",
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "generation_id": "a" * 64,
        "apply_locked": True,
        "apply_operation_id": "b" * 64,
        "promotion_ready": False,
        "standby_ready": False,
    }
    (tmp_path / "guard.json").write_text(json.dumps(guard), encoding="utf-8")
    (tmp_path / "status.json").write_text(json.dumps(payload), encoding="utf-8")

    status = vm_ha_status(state_dir=tmp_path, boot_id=lambda: "boot-a")

    assert status["apply_locked"] is False
    assert status["apply_operation_id"] is None


def test_controller_effect_failure_persists_secret_free_blocked_status(
    tmp_path: Path,
) -> None:
    config = _runtime_config()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": config}), encoding="utf-8")
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    (tmp_path / "apply-owner-adoption.json").write_text(
        json.dumps(
            {
                **_apply_owner_adoption(),
                "node_id": "node-a",
                "peer_node_id": "node-b",
            }
        ),
        encoding="utf-8",
    )
    peer = PeerHeartbeat(
        cluster_id="cluster-a",
        node_id="node-b",
        boot_id="boot-b",
        sequence=3,
        sent_at="2026-08-20T00:00:00Z",
        configured_role="passive",
        observed_owner_id="node-a",
        generation_id="a" * 64,
        mtls_epoch=1,
        certificate_fingerprint="d" * 64,
        digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        service_healthy=True,
        route_ready=True,
        promotion_ready=True,
        auto_healing_policy_state="enabled",
        auto_healing_policy_digest="e" * 64,
    )
    mode = [DataPlaneMode.PASSIVE]

    def reconcile(_action: ControllerAction) -> None:
        raise RuntimeError("VM-HA ledger route identity is not exact in cloud state")

    handlers = {kind: (lambda _action: None) for kind in ActionKind}
    handlers[ActionKind.RECONCILE_ROUTES] = reconcile
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (peer, 9.0),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: CloudObservation(
                True,
                "allocation-a",
                "node-a",
                "node-b",
                ComputeState.STOPPED,
                True,
                True,
                True,
                "7",
            ),
            data_plane=lambda: mode[0],
            routes=lambda: None,
        ),
        handlers=handlers,
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    def guard() -> dict[str, object]:
        mode[0] = DataPlaneMode.BLOCKED
        record = {"guard_boot_id": "boot-a", "data_plane_mode": "blocked"}
        (tmp_path / "guard.json").write_text(json.dumps(record), encoding="utf-8")
        return record

    runtime.guard = guard

    with pytest.raises(RuntimeError, match="ledger route identity"):
        runtime.step()

    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["state"] == "blocked"
    assert status["reasons"] == ["route-ledger-identity-not-exact"]
    assert status["data_plane_mode"] == "blocked"
    assert status["promotion_ready"] is False
    assert status["pending_operation_id"].endswith(":reconcile-routes:node-a")


def test_stale_status_projection_rejects_malformed_current_apply_lock(tmp_path: Path) -> None:
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "new-boot", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    (tmp_path / "apply.lock").write_text("{}", encoding="utf-8")
    (tmp_path / "status.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-status-v1",
                "guard_boot_id": "old-boot",
                "cluster_id": "cluster-a",
                "node_id": "node-a",
                "generation_id": "a" * 64,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="apply-lock record"):
        vm_ha_status(state_dir=tmp_path, boot_id=lambda: "new-boot")


def test_corrupt_rearm_status_cannot_fail_the_safety_controller(tmp_path: Path) -> None:
    config = _runtime_config()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": config}), encoding="utf-8")
    route_runtime_id = config["runtime_binding"]["route_runtime_id"]  # type: ignore[index]
    digests = DigestSet("a" * 64, "b" * 64, "c" * 64)
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.STOPPED,
        True,
        True,
        True,
        "7",
    )
    routes = RouteReconciliationContext(
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        digests=digests,
        route_runtime_id=route_runtime_id,
        operation_id="route-operation",
    )
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "active"}),
        encoding="utf-8",
    )
    (tmp_path / "rearm-status.json").write_text("not-json", encoding="utf-8")
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.ACTIVE,
            routes=lambda: routes,
        ),
        handlers={kind: (lambda _action: None) for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    _run_vm_ha_controller(runtime, once=True, config_path=config_path)

    status = json.loads((tmp_path / "status.json").read_text())
    assert status["promotion_ready"] is True
    assert status["rearm_phase"] == "blocked"
    assert status["rearm_reason"] == "rearm-status-invalid"


@pytest.mark.parametrize(
    "peer_case",
    (
        "complete",
        "in-progress",
        "stale",
        "unknown",
        "serving",
        "stopped",
        "wrong-peer",
        "alias-present",
    ),
)
@pytest.mark.parametrize(
    ("rearm_receipt_id", "expected_phase", "expected_redundancy"),
    (
        ("receipt-a", "running", True),
        ("stale-receipt", "idle", False),
    ),
)
def test_owner_redundancy_requires_rearm_bound_to_current_promotion(
    tmp_path: Path,
    peer_case: str,
    rearm_receipt_id: str,
    expected_phase: str,
    expected_redundancy: bool,
) -> None:
    config = _runtime_config()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": config}), encoding="utf-8")
    route_runtime_id = config["runtime_binding"]["route_runtime_id"]  # type: ignore[index]
    digests = DigestSet("a" * 64, "b" * 64, "c" * 64)
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.RUNNING,
        True,
        True,
        True,
        "7",
    )
    if peer_case == "stopped":
        cloud = replace(cloud, former_owner_compute_state=ComputeState.STOPPED)
    elif peer_case == "wrong-peer":
        cloud = replace(cloud, former_owner_node_id="other-node")
    elif peer_case == "alias-present":
        cloud = replace(cloud, former_attachment_absent=False)
    routes = RouteReconciliationContext(
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="7",
        generation_id="a" * 64,
        digests=digests,
        route_runtime_id=route_runtime_id,
        operation_id="route-operation",
    )
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "active"}),
        encoding="utf-8",
    )
    promotion = _promotion_receipt(owner="node-a", epoch="7")
    promotion.update(
        intent="planned-failback",
        former_owner_node_id="node-b",
        route_operation_id="route-operation",
    )
    (tmp_path / "promotion-receipt.json").write_text(
        json.dumps(promotion),
        encoding="utf-8",
    )
    (tmp_path / "rearm-status.json").write_text(
        json.dumps(
            {
                "schema": "nebius-vpngw/vm-ha-rearm-status-v1",
                "phase": "running",
                "reason": None,
                "promotion_receipt_id": rearm_receipt_id,
                "operation_id": "operation-a",
                "completed_at": 9.0,
                "updated_at": 9.0,
            }
        ),
        encoding="utf-8",
    )
    # Compose the actual producer, receiver freshness proof, status projection and
    # CLI terminal predicate. A manually supplied promotion flag hid this mismatch.
    from tests.unit.test_vm_ha_controller import _snapshot

    from nebius_vpngw.agent.vm_ha.evidence import PeerEvidenceTracker
    from nebius_vpngw.cli import _vm_ha_planned_owner_redundancy_matches

    binding = VMHARuntimeBinding.model_validate(config["runtime_binding"])
    producer = SimpleNamespace(
        binding=binding,
        local=SimpleNamespace(node_id="node-b", role=ConfiguredRole.PASSIVE),
        peer=SimpleNamespace(node_id="node-a"),
        mtls_snapshot_provider=lambda: SimpleNamespace(epoch=1, certificate_fingerprint="d" * 64),
        auto_healing_policy_provider=lambda: ("enabled", "e" * 64),
        tunnel_recovery_provider=lambda: None,
    )
    standby_snapshot = _snapshot(
        now=9.0,
        boot_id="boot-b",
        cluster_id="cluster-a",
        local_node_id="node-b",
        peer_node_id="node-a",
        local_generation_id="a" * 64,
        local_digests=digests,
        cloud=CloudObservation(
            authoritative=True,
            allocation_id="allocation-a",
            observed_owner_node_id="node-a",
            former_owner_node_id="node-a",
            former_owner_compute_state=ComputeState.RUNNING,
            ownership_epoch="7",
            former_attachment_absent=False,
            candidate_attachment_exact=False,
            ownership_re_read_exact=True,
            former_attachment_exact=True,
            candidate_attachment_absent=True,
        ),
    )
    receiver_time = [9.0]
    tracker = PeerEvidenceTracker(
        local_node_id="node-a",
        peer_node_id="node-b",
        generation_id="a" * 64,
        clock=lambda: receiver_time[0],
    )
    # issue() needs a locally bound message; only its random nonce is used here.
    challenge_message = VMHARuntimePorts.heartbeat(
        producer,
        boot_id="boot-b",
        sequence=1,
        clock=9.0,
        snapshot=standby_snapshot,
    )
    challenge = tracker.issue(replace(challenge_message, node_id="node-a")).evidence.challenge
    peer = VMHARuntimePorts.heartbeat(
        producer,
        boot_id="boot-b",
        sequence=3,
        clock=9.0,
        snapshot=standby_snapshot,
        local_readiness=LocalReadiness(True, True, True, True, protection_ready=True),
        evidence=HeartbeatEvidence(
            state="unknown" if peer_case == "unknown" else "healthy",
            serving=peer_case == "serving",
            process_id="f" * 32,
            sample_id=1,
            echo=challenge,
            cloud_status="in-progress" if peer_case == "in-progress" else "complete",
            cloud_age_seconds=1.0,
        ),
    )
    assert peer.promotion_ready is (peer_case not in {"in-progress", "unknown"})
    if peer_case == "stale":
        receiver_time[0] = 20.0  # Expired challenge grants no health proof.
    peer = tracker.accept(peer)
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (peer, 9.0),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.ACTIVE,
            routes=lambda: routes,
        ),
        handlers={kind: (lambda _action: None) for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    _run_vm_ha_controller(runtime, once=True, config_path=config_path)

    status = json.loads((tmp_path / "status.json").read_text())
    assert status["promotion_ready"] is (peer_case not in {"alias-present", "wrong-peer"})
    assert status["standby_ready"] is False
    assert status["rearm_phase"] == expected_phase
    assert status["redundancy_ready"] is (
        expected_redundancy and peer_case in {"complete", "in-progress"}
    )
    context = SimpleNamespace(
        target_member=SimpleNamespace(node_id="node-a"), runtime_binding=binding
    )
    assert _vm_ha_planned_owner_redundancy_matches(status, context=context) is (
        expected_redundancy and peer_case in {"complete", "in-progress"}
    )
    if rearm_receipt_id == "stale-receipt":
        assert status["rearm_reason"] == "rearm-status-unavailable"


def test_service_fails_closed_without_bound_runtime(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")

    def blocked(**_kwargs: object) -> None:
        raise RuntimeError("VM-HA activation BLOCKED: runtime adapters unavailable")

    monkeypatch.setattr("nebius_vpngw.agent.main.require_vm_ha_runtime_prerequisites", blocked)
    with pytest.raises(RuntimeError, match="activation BLOCKED"):
        _run_vm_ha_controller(config_path=config_path)


@pytest.mark.parametrize(
    "crash_after",
    [
        ActionKind.ENTER_PASSIVE,
        ActionKind.STOP_FORMER_OWNER,
        ActionKind.DETACH_FORMER_ATTACHMENT,
        ActionKind.ATTACH_CANDIDATE,
        ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
        ActionKind.RECONCILE_ROUTES,
        ActionKind.ENABLE_ACTIVE,
    ],
)
def test_default_factory_two_node_transfer_restarts_after_every_effect(
    tmp_path: Path, monkeypatch, crash_after: ActionKind
) -> None:
    monkeypatch.setattr("nebius_vpngw.agent.underlay.verify", lambda cfg: "underlay-proof")
    digest = "a" * 64
    clock = [0.0]
    shared: dict[str, object] = {
        "owner": "node-a",
        "former_state": ComputeState.RUNNING,
        "candidate_revision": 3,
        "confirmed": {"node-a"},
        "modes": {"node-a": DataPlaneMode.BLOCKED, "node-b": DataPlaneMode.BLOCKED},
        "receipts": {},
        "trace": [],
    }
    for node_id, role in (("node-a", "active"), ("node-b", "passive")):
        config = json.loads(json.dumps(_runtime_config()))
        config["node"] = {"node_id": node_id, "role": role}
        (tmp_path / f"{node_id}.yaml").write_text(
            yaml.safe_dump({"vm_ha": config}), encoding="utf-8"
        )

    class Cloud:
        def __init__(self, local_id: str, peer_id: str) -> None:
            self.local_id = local_id
            self.peer_id = peer_id

        def settle_pending_action(self, action) -> None:
            # This synchronous fake has no outstanding accepted operations.
            pass

        def observe(self) -> CloudObservation:
            owner = shared["owner"]
            owner_is_local = owner == self.local_id
            confirmed = shared["confirmed"]
            return CloudObservation(
                authoritative=True,
                allocation_id="allocation-a",
                observed_owner_node_id=owner if isinstance(owner, str) else None,
                former_owner_node_id=self.peer_id,
                former_owner_compute_state=(
                    shared["former_state"] if self.peer_id == "node-a" else ComputeState.STOPPED
                ),
                former_attachment_absent=owner != self.peer_id,
                candidate_attachment_exact=owner_is_local,
                ownership_re_read_exact=bool(
                    owner_is_local and isinstance(confirmed, set) and self.local_id in confirmed
                ),
                ownership_epoch=str(
                    shared["candidate_revision"] if self.local_id == "node-b" else 3
                ),
            )

    class Routes:
        def __init__(self, local_id: str, binding: VMHARuntimeBinding) -> None:
            self.local_id = local_id
            self.binding = binding

        def readiness(self) -> LocalReadiness:
            return LocalReadiness(True, True, True, True, protection_ready=True)

        def established_context(self) -> RouteReconciliationContext | None:
            return self.receipt_context()

        def route_refresh_required(self) -> bool:
            return False

        def pending_mutation_context(self) -> RouteReconciliationContext | None:
            return None

        def receipt_context(self) -> RouteReconciliationContext | None:
            receipts = shared["receipts"]
            assert isinstance(receipts, dict)
            value = receipts.get(self.local_id)
            return value if isinstance(value, RouteReconciliationContext) else None

    class Peer:
        def observe(self) -> tuple[PeerHeartbeat | None, float | None]:
            return (
                PeerHeartbeat(
                    cluster_id="cluster-a",
                    node_id="node-a",
                    boot_id="boot-a",
                    sequence=1,
                    sent_at="2026-08-13T00:00:00Z",
                    configured_role="active",
                    observed_owner_id="node-a",
                    generation_id=digest,
                    mtls_epoch=1,
                    certificate_fingerprint="d" * 64,
                    digests=DigestSet(digest, "b" * 64, "c" * 64),
                    service_healthy=True,
                    route_ready=True,
                    promotion_ready=True,
                    auto_healing_policy_state="enabled",
                    auto_healing_policy_digest="e" * 64,
                ),
                clock[0] - 100.0,
            )

        def poll(self, *, timeout_seconds: float) -> None:
            raise PeerTransportError(f"offline peer fixture {timeout_seconds}")

        def send(self, _heartbeat: PeerHeartbeat, *, timeout_seconds=2.0) -> None:
            return None

        def prepare(self, heartbeat):
            return heartbeat

    @dataclass
    class Ports:
        config: dict[str, object]
        state_dir: Path
        tunnel_recovery_provider: object = None

        def __init__(
            self,
            config: dict[str, object],
            state_dir: Path,
            tunnel_recovery_provider: object = None,
        ) -> None:
            self.config = config
            self.tunnel_recovery_provider = tunnel_recovery_provider
            self.binding = VMHARuntimeBinding.model_validate(config["runtime_binding"])
            node = config["node"]
            assert isinstance(node, dict)
            local_id = str(node["node_id"])
            nodes = {item.node_id: item for item in self.binding.nodes}
            self.local = nodes[local_id]
            self.peer = next(item for item in self.binding.nodes if item.node_id != local_id)
            self.cloud = Cloud(local_id, self.peer.node_id)
            self.routes = Routes(local_id, self.binding)
            self.peer_runtime = Peer()
            self.state_dir = state_dir
            self.data_plane = type("DataPlane", (), {"mode": self.data_mode})()

        def data_mode(self) -> DataPlaneMode:
            modes = shared["modes"]
            assert isinstance(modes, dict)
            value = modes[self.local.node_id]
            assert isinstance(value, DataPlaneMode)
            return value

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            modes = shared["modes"]
            trace = shared["trace"]
            assert isinstance(modes, dict) and isinstance(trace, list)
            modes[self.local.node_id] = DataPlaneMode.BLOCKED
            self.state_dir.mkdir(parents=True, exist_ok=True)
            (self.state_dir / "guard.json").write_text(
                json.dumps(
                    {
                        "schema": "nebius-vpngw/vm-ha-status-v1",
                        "guard_boot_id": boot_id,
                        "data_plane_mode": "blocked",
                    }
                ),
                encoding="utf-8",
            )
            trace.append("guard")

        def handlers(self) -> dict[ActionKind, object]:
            def effect(action: ControllerAction) -> None:
                trace = shared["trace"]
                modes = shared["modes"]
                confirmed = shared["confirmed"]
                receipts = shared["receipts"]
                assert isinstance(trace, list) and isinstance(modes, dict)
                assert isinstance(confirmed, set) and isinstance(receipts, dict)
                trace.append(action.kind)
                if action.kind is ActionKind.ENTER_PASSIVE:
                    modes[self.local.node_id] = DataPlaneMode.PASSIVE
                elif action.kind is ActionKind.DISABLE_ACTIVE:
                    modes[self.local.node_id] = DataPlaneMode.BLOCKED
                elif action.kind is ActionKind.STOP_FORMER_OWNER:
                    shared["former_state"] = ComputeState.STOPPED
                elif action.kind is ActionKind.DETACH_FORMER_ATTACHMENT:
                    shared["owner"] = None
                elif action.kind is ActionKind.ATTACH_CANDIDATE:
                    shared["owner"] = self.local.node_id
                    shared["candidate_revision"] = 4
                    confirmed.discard(self.local.node_id)
                elif action.kind is ActionKind.CONFIRM_CANDIDATE_OWNERSHIP:
                    confirmed.add(self.local.node_id)
                elif action.kind is ActionKind.RECONCILE_ROUTES:
                    receipts[self.local.node_id] = RouteReconciliationContext(
                        owner_node_id=self.local.node_id,
                        allocation_id=action.allocation_id,
                        ownership_epoch=action.ownership_epoch,
                        generation_id=action.generation_id,
                        digests=action.digests,
                        route_runtime_id=self.binding.route_runtime_id,
                        ownership_incarnation=action.ownership_incarnation,
                        operation_id=action.operation_id,
                    )
                elif action.kind is ActionKind.ENABLE_ACTIVE:
                    modes[self.local.node_id] = DataPlaneMode.ACTIVE

            return {kind: effect for kind in ActionKind}

        def heartbeat(
            self,
            *,
            boot_id: str,
            sequence: int,
            clock: float,
            snapshot,
            local_readiness=None,
            evidence=None,
        ) -> PeerHeartbeat:
            owner = shared["owner"]
            return PeerHeartbeat(
                cluster_id="cluster-a",
                node_id=self.local.node_id,
                boot_id=boot_id,
                sequence=sequence,
                sent_at="2026-08-13T00:00:00Z",
                configured_role=self.local.role.value,
                observed_owner_id=owner if isinstance(owner, str) else None,
                generation_id=digest,
                mtls_epoch=1,
                certificate_fingerprint="d" * 64,
                digests=DigestSet(digest, "b" * 64, "c" * 64),
                service_healthy=True,
                route_ready=True,
                promotion_ready=False,
                auto_healing_policy_state="enabled",
                auto_healing_policy_digest="e" * 64,
            )

        def close(self) -> None:
            return None

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    def fake_ports(config: dict[str, object], *, state_dir: Path, **_kwargs: object) -> Ports:
        return Ports(config, state_dir)

    monkeypatch.setattr("nebius_vpngw.agent.main.build_runtime_ports", fake_ports)
    active = build_default_vm_ha_controller_runtime(
        config_path=tmp_path / "node-a.yaml",
        state_dir=tmp_path / "active-state",
        clock=lambda: clock[0],
        boot_id=lambda: "boot-a",
    )
    # This fixture does not exercise listener pacing or failed peer sends. The
    # dedicated retry test below asserts the production delay schedule.
    active.sleeper = lambda _seconds: None
    try:
        active.step()
    finally:
        active.close()

    passive_state = tmp_path / f"passive-{crash_after.value}"

    def build_passive() -> DefaultVMHAControllerRuntime:
        runtime = build_default_vm_ha_controller_runtime(
            config_path=tmp_path / "node-b.yaml",
            state_dir=passive_state,
            clock=lambda: clock[0],
            boot_id=lambda: "boot-b",
        )
        # Avoid the real listener-startup pacing delay in this crash matrix.
        runtime.sleeper = lambda _seconds: None
        return runtime

    passive = build_passive()
    crashed = False
    try:
        for _attempt in range(30):
            trace = shared["trace"]
            assert isinstance(trace, list)
            previous = len(trace)
            status = passive.step()
            clock[0] += 10.0
            if not crashed and crash_after in trace[previous:]:
                passive.close()
                passive = build_passive()
                crashed = True
            elif status.get("promotion_ready") is True:
                break
        else:
            pytest.fail(f"default VM-HA runtime did not converge after crash replay: {status}")

        trace = shared["trace"]
        modes = shared["modes"]
        assert isinstance(trace, list) and isinstance(modes, dict)
        effects = [item for item in trace if isinstance(item, ActionKind)]
        expected = [
            ActionKind.STOP_FORMER_OWNER,
            ActionKind.DETACH_FORMER_ATTACHMENT,
            ActionKind.ATTACH_CANDIDATE,
            ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
            ActionKind.RECONCILE_ROUTES,
            ActionKind.ENABLE_ACTIVE,
        ]
        positions = [effects.index(kind) for kind in expected]
        assert positions == sorted(positions)
        assert trace[0] == "guard"
        assert shared["former_state"] is ComputeState.STOPPED
        assert shared["owner"] == "node-b"
        assert modes["node-b"] is DataPlaneMode.ACTIVE
        assert crashed is True
    finally:
        # This may be the replacement runtime created after the simulated crash.
        passive.close()


def test_default_service_runtime_exchanges_peer_state_and_closes_guarded(tmp_path: Path) -> None:
    calls: list[str] = []
    sent = threading.Event()

    class Peer:
        def poll(self, *, timeout_seconds: float) -> None:
            calls.append(f"receive:{timeout_seconds}")

        def prepare(self, heartbeat):
            return heartbeat

        def send(self, _heartbeat: object, *, timeout_seconds=2.0) -> None:
            calls.append("send")
            sent.set()

    class Ports:
        local = type("Local", (), {"role": type("Role", (), {"value": "active"})()})()
        peer_runtime = Peer()

        def heartbeat(self, **kwargs: object) -> object:
            calls.append(f"heartbeat:{kwargs['sequence']}")
            return object()

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            calls.append(f"guard:{boot_id}")

        def close(self) -> None:
            calls.append("close")

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    class Controller:
        controller = SimpleNamespace(effects=SimpleNamespace())
        snapshots = SimpleNamespace(
            observation_observer=lambda snapshot: None, clock=time.monotonic
        )

        def step(self) -> dict[str, object]:
            self.snapshots.observation_observer(SimpleNamespace())
            calls.append("step")
            return {}

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        clock=lambda: 10.0,
    )
    runtime.step()
    assert sent.wait(2)
    runtime.close()
    runtime.close()

    assert calls[0] == "guard:boot-a"
    assert calls.count("heartbeat:0") == 1
    assert calls.count("send") == 1
    assert calls.count("step") == 1
    assert calls[-2:] == ["guard:boot-a", "close"]
    assert "receive:2.0" in calls

    persisted = json.loads((tmp_path / "sequence.json").read_text(encoding="utf-8"))
    assert persisted["next_sequence"] == 1

    calls.clear()
    sent.clear()
    restarted = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        clock=lambda: 11.0,
    )
    restarted.step()
    assert sent.wait(2)
    restarted.close(restore_guard=False)
    assert "heartbeat:1" in calls


def test_default_service_runtime_retries_bounded_peer_send(tmp_path: Path) -> None:
    sends = 0
    finished = threading.Event()
    sleeps: list[float] = []

    class Peer:
        def prepare(self, heartbeat):
            return heartbeat

        def send(self, _heartbeat: object, *, timeout_seconds=2.0) -> None:
            nonlocal sends
            sends += 1
            if sends < 3:
                raise PeerTransportError("fixture unavailable")
            finished.set()

        def poll(self, *, timeout_seconds: float) -> None:
            raise PeerTransportError(f"fixture timeout {timeout_seconds}")

    class Ports:
        local = type("Local", (), {"role": type("Role", (), {"value": "passive"})()})()
        peer_runtime = Peer()

        def heartbeat(self, **_kwargs: object) -> object:
            return object()

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            return None

        def close(self) -> None:
            return None

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    class Controller:
        controller = SimpleNamespace(effects=SimpleNamespace())
        snapshots = SimpleNamespace(
            observation_observer=lambda snapshot: None, clock=time.monotonic
        )

        def step(self) -> dict[str, object]:
            self.snapshots.observation_observer(SimpleNamespace())
            return {}

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        peer_retry_seconds=0.05,
        sleeper=sleeps.append,
    )

    runtime.step()
    assert finished.wait(2)
    runtime.close(restore_guard=False)

    assert sends == 3
    assert sleeps == [0.05]  # Listener startup only; sender owns bounded retry waits.


@pytest.mark.parametrize(
    "invalid_state", [StateValidationError("invalid"), StalePeerStateError("stale")]
)
def test_default_service_runtime_treats_authenticated_invalid_peer_state_as_advisory(
    tmp_path: Path, invalid_state: Exception
) -> None:
    class Peer:
        def poll(self, *, timeout_seconds: float) -> None:
            assert timeout_seconds == 2.0
            runtime.listener_stop.set()
            raise invalid_state

    class Ports:
        peer_runtime = Peer()

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        SimpleNamespace(
            snapshots=SimpleNamespace(clock=time.monotonic),
            controller=SimpleNamespace(effects=SimpleNamespace()),
        ),
        Ports(),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
    )

    runtime._listen_for_peer_state()

    assert runtime.listener_error is None


def test_default_service_runtime_consumes_validated_manual_failback_after_restore(
    tmp_path: Path,
) -> None:
    failback_path = tmp_path / "manual-failback.json"
    failback_path.write_text("{}", encoding="utf-8")
    restored_guard = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "guard_boot_id": "boot-a",
        "data_plane_mode": "active",
        "node_id": "node-a",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {"configuration": "a" * 64, "static_routes": "b" * 64, "bgp_policy": "c" * 64},
        "installed_at": 10.0,
    }

    class Peer:
        def poll(self, *, timeout_seconds: float) -> None:
            raise PeerTransportError(f"fixture timeout {timeout_seconds}")

        def prepare(self, heartbeat):
            return heartbeat

        def send(self, _heartbeat: object, *, timeout_seconds=2.0) -> None:
            return None

    class Ports:
        local = type(
            "Local",
            (),
            {"node_id": "node-a", "role": type("Role", (), {"value": "active"})()},
        )()
        peer_runtime = Peer()

        def heartbeat(self, **_kwargs: object) -> object:
            return object()

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            return None

        def close(self) -> None:
            return None

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    class Controller:
        controller = SimpleNamespace(effects=SimpleNamespace())
        snapshots = SimpleNamespace(
            observation_observer=lambda snapshot: None, clock=time.monotonic
        )

        def step(self) -> dict[str, object]:
            self.snapshots.observation_observer(SimpleNamespace())
            # The admitted data-plane effect publishes the guard before readiness.
            from nebius_vpngw.agent.main import _atomic_write_json

            _atomic_write_json(tmp_path / "guard.json", restored_guard)
            return {"promotion_ready": True, "observed_owner_node_id": "node-a"}

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        manual_failback_path=failback_path,
    )

    try:
        runtime.step()
    finally:
        runtime.close(restore_guard=False)

    assert not failback_path.exists()
    guard = json.loads((tmp_path / "guard.json").read_text(encoding="utf-8"))
    assert guard == restored_guard


def test_default_service_runtime_consumes_validated_manual_failover_after_promotion(
    tmp_path: Path,
) -> None:
    failover_path = tmp_path / "manual-failover.json"
    failover_path.write_text("{}", encoding="utf-8")

    class Peer:
        def poll(self, *, timeout_seconds: float) -> None:
            raise PeerTransportError(f"fixture timeout {timeout_seconds}")

        def prepare(self, heartbeat):
            return heartbeat

        def send(self, _heartbeat: object, *, timeout_seconds=2.0) -> None:
            return None

    class Ports:
        local = type(
            "Local",
            (),
            {"node_id": "node-b", "role": type("Role", (), {"value": "passive"})()},
        )()
        peer_runtime = Peer()

        def heartbeat(self, **_kwargs: object) -> object:
            return object()

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            return None

        def close(self) -> None:
            return None

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    class Controller:
        controller = SimpleNamespace(effects=SimpleNamespace())
        snapshots = SimpleNamespace(
            observation_observer=lambda snapshot: None, clock=time.monotonic
        )

        def step(self) -> dict[str, object]:
            self.snapshots.observation_observer(SimpleNamespace())
            return {"promotion_ready": True, "observed_owner_node_id": "node-b"}

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-b",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        manual_failover_path=failover_path,
    )

    runtime.step()
    runtime.close(restore_guard=False)

    assert not failover_path.exists()


def test_rule_only_table_220_cleanup_does_not_record_a_spurious_failure(monkeypatch):
    import subprocess
    import time

    from nebius_vpngw.agent import local_commands, routing_guard

    remaining_rule = [True]
    commands = []

    def execute(args, **kwargs):
        commands.append(args)
        if args == ["ip", "rule", "show"]:
            output = "220: from all lookup 220\n" if remaining_rule[0] else ""
            return subprocess.CompletedProcess(args, 0, output, "")
        if args == ["ip", "-j", "-4", "route", "show", "table", "all"]:
            return subprocess.CompletedProcess(args, 0, "[]", "")
        if args == ["ip", "route", "flush", "table", "220"]:
            return subprocess.CompletedProcess(args, 2, "", "FIB table does not exist")
        assert args == ["ip", "rule", "del", "lookup", "220"]
        remaining_rule[0] = False
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(local_commands, "_bounded_run", execute)
    budget = local_commands.CommandBudget(time.monotonic() + 20)
    token = local_commands.CURRENT.set(budget)
    try:
        assert routing_guard._remove_table_220()
        budget.require_success()
        assert ["ip", "route", "flush", "table", "220"] not in commands
        assert not remaining_rule[0]
    finally:
        local_commands.CURRENT.reset(token)


@pytest.mark.parametrize("race", ["none", "apply", "inhibition", "transfer", "writer"])
def test_owner_repair_uses_the_same_dispatch_writer_exclusion(tmp_path, race):
    import fcntl

    from nebius_vpngw.agent.vm_ha_rearm import REARM_LOCK_PATH

    action = ControllerAction(
        ActionKind.REPAIR_LOCAL_DATAPLANE,
        "repair",
        "boot",
        "owner",
        "allocation",
        "7",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
        repair_deadline_at=15,
        repair_reasons=("bgp-not-ready",),
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(transfer_intent=None, transfer_effect_started=False),
        providers=SimpleNamespace(
            apply_lock_operation_id=lambda: "apply" if race == "apply" else None,
            transfer_inhibition_operation_id=lambda: "rotation" if race == "inhibition" else None,
            transfer_intent=lambda: (
                ("planned-failover", False) if race == "transfer" else (None, False)
            ),
        ),
    )
    descriptor = None
    try:
        if race == "writer":
            descriptor = os.open(tmp_path / REARM_LOCK_PATH.name, os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with _vm_ha_transfer_effect_guard(
            action, snapshots=snapshots, state_dir=tmp_path
        ) as permitted:
            assert permitted is (race == "none")
    finally:
        if descriptor is not None:
            os.close(descriptor)


@pytest.mark.parametrize(
    "dispatch", [None, "accepted", "lineage", "foreign", "rearm", "malformed", "dangling"]
)
def test_automatic_stop_cancellation_is_durable_only_before_dispatch(tmp_path, dispatch):
    from tests.unit.test_vm_ha_controller import _cloud, _peer, _snapshot

    from nebius_vpngw.agent.main import VM_HA_CHECKPOINT_PATH, VM_HA_TRANSFER_LINEAGE_PATH
    from nebius_vpngw.agent.vm_ha_controller import VMHAController
    from nebius_vpngw.deploy.vm_ha_cloud import AcceptedCloudOperation, VMHACloudOperationJournal

    policy = VMHAController(peer_timeout_seconds=10, suspicion_seconds=5)
    stale = _snapshot(
        peer_received_at=80,
        cloud=replace(_cloud(), former_attachment_exact=True, candidate_attachment_absent=True),
    )
    decision = policy.decide(
        stale,
        ControllerCheckpoint(
            state=HAState.SUSPECT, suspect_since=90, suspicion_boot_id=stale.boot_id
        ),
    )
    action = decision.action
    assert action.kind is ActionKind.STOP_FORMER_OWNER
    store = VMHACheckpointFileStore(tmp_path / VM_HA_CHECKPOINT_PATH.name)
    store.save(decision.checkpoint)
    fresh = replace(stale, peer_received_at=100, peer_heartbeat=_peer())
    observations = iter([stale, fresh])
    config = {
        "cluster_id": "cluster",
        "node": {"node_id": "node-b", "role": "passive"},
        "generation": {
            "generation_id": stale.local_generation_id,
            "digests": stale.local_digests.to_dict(),
        },
        "runtime_binding": {
            "shared_allocation_id": "allocation",
            "nodes": [{"node_id": "node-a"}, {"node_id": "node-b"}],
        },
    }
    snapshots = SimpleNamespace(
        config=config,
        last_snapshot=stale,
        observe=lambda: next(observations),
        providers=SimpleNamespace(
            apply_lock_operation_id=lambda: None,
            transfer_inhibition_operation_id=lambda: None,
            transfer_intent=lambda: (None, False),
        ),
    )
    journal_path = tmp_path / (
        "rearm-cloud-operation.json" if dispatch == "rearm" else "accepted-cloud-operation.json"
    )
    if dispatch in {"accepted", "foreign", "rearm"}:
        VMHACloudOperationJournal(journal_path).save(
            AcceptedCloudOperation(
                action.operation_id if dispatch == "accepted" else "different",
                "stop-instance" if dispatch != "rearm" else "start-instance",
                "cloud-operation",
            )
        )
    if dispatch == "malformed":
        journal_path.write_text("{}")
    if dispatch == "dangling":
        journal_path.symlink_to(tmp_path / "absent")
    if dispatch == "lineage":
        journal_path = tmp_path / VM_HA_TRANSFER_LINEAGE_PATH.name
        journal_path.write_text(
            json.dumps(
                {
                    "schema": "nebius-vpngw/vm-ha-transfer-lineage-v1",
                    "cluster_id": "cluster",
                    "candidate_node_id": "node-b",
                    "former_owner_node_id": "node-a",
                    "allocation_id": "allocation",
                    "generation_id": stale.local_generation_id,
                    "digests": stale.local_digests.to_dict(),
                    "first_operation_id": action.operation_id,
                    "intent": "automatic-failover",
                    "started_at": 1000,
                }
            )
        )
    before = journal_path.read_bytes() if journal_path.exists() else None
    calls = []
    effects = VMHAEffectAdapter(
        {kind: lambda value: calls.append(value) for kind in ActionKind},
        receipt_path=tmp_path / "effect.json",
        effect_guard=lambda value: _vm_ha_transfer_effect_guard(
            value, snapshots=snapshots, state_dir=tmp_path
        ),
    )
    controller = RecoverableController(
        policy=policy, snapshots=snapshots, checkpoints=store, effects=effects
    )
    if dispatch in {"foreign", "rearm", "malformed", "dangling"}:
        with pytest.raises((RuntimeError, ValueError)):
            controller.step()
        assert not calls and store.load().pending_action == action
    else:
        result = controller.step()
        if dispatch is None:
            assert result.state is HAState.NORMAL and result.action is None
            assert store.load().pending_action is None and store.load().suspect_since is None
            assert store.load().sequence == decision.checkpoint.sequence
            assert not calls
            assert not (tmp_path / VM_HA_TRANSFER_LINEAGE_PATH.name).exists()
        else:
            assert calls == [action] and result.action == action
            assert store.load().pending_action == action
    if before is not None:
        assert journal_path.read_bytes() == before
    if dispatch == "dangling":
        assert journal_path.is_symlink()


def _pending_repair_verification_case(tmp_path: Path) -> SimpleNamespace:
    """Real controller/checkpoint orchestration with deadline-obeying I/O fakes."""
    from nebius_vpngw.agent.local_commands import CURRENT
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_observation_remaining

    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}))
    now = [100.0]
    mode = [DataPlaneMode.ACTIVE]
    boot = ["boot-a"]
    route = [None]
    slow = [None]
    healthy = [False]
    calls: list[tuple[str, float]] = []
    budgets: list[tuple[str, float]] = []
    peer = PeerHeartbeat(
        cluster_id="cluster-a",
        node_id="node-b",
        boot_id="peer-boot",
        sequence=1,
        sent_at="2026-08-12T00:00:00Z",
        configured_role="passive",
        observed_owner_id="node-a",
        generation_id="a" * 64,
        mtls_epoch=1,
        certificate_fingerprint="d" * 64,
        digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        service_healthy=True,
        route_ready=True,
        promotion_ready=True,
        auto_healing_policy_state="enabled",
        auto_healing_policy_digest="e" * 64,
        evidence=HeartbeatEvidence(state="healthy"),
        health_valid_until=1000,
        service_valid_until=1000,
    )
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-a",
        "node-b",
        ComputeState.RUNNING,
        True,
        True,
        True,
        "7",
    )

    def consume(stage: str) -> None:
        remaining = vm_ha_observation_remaining()
        local = CURRENT.get()
        if stage == "local" and local is not None:
            remaining = min(remaining, local.deadline - now[0])
        budgets.append((stage, remaining))
        if slow[0] == stage:
            now[0] += min(8.0, remaining)
            if remaining <= 8:
                raise TimeoutError("observation exceeded its admitted allowance")

    def observe_cloud() -> CloudObservation:
        consume("cloud")
        return cloud

    def readiness() -> LocalReadiness:
        consume("local")
        return LocalReadiness(
            healthy[0],
            True,
            healthy[0],
            True,
            protection_ready=True,
            local_defects=() if healthy[0] else ("daemon-failed:frr",),
        )

    def guard_record() -> None:
        (tmp_path / "guard.json").write_text(
            json.dumps(
                {
                    "guard_boot_id": boot[0],
                    "data_plane_mode": mode[0].value,
                }
            )
        )

    def effect(action: ControllerAction) -> None:
        calls.append((action.kind.value, now[0]))
        if action.kind is ActionKind.DISABLE_ACTIVE:
            mode[0] = DataPlaneMode.BLOCKED
            guard_record()

    guard_record()
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (peer, now[0] - 1),
            readiness=readiness,
            cloud=observe_cloud,
            data_plane=lambda: mode[0],
            routes=lambda: route[0],
        ),
        handlers={kind: effect for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: now[0],
        boot_id=lambda: boot[0],
    )
    initial = runtime.snapshots.observe()
    route[0] = replace(initial.route_reconciliation_context, operation_id="existing-route")
    runtime.controller.checkpoints.save(ControllerCheckpoint(state=HAState.ACTIVE))
    runtime.step()
    repair = runtime.controller.checkpoints.load().repair_attempt
    assert repair is not None and repair.started_at == 100 and repair.deadline_at == 105
    assert calls == [("repair-local-dataplane", 100)]

    def physical_fence(_repair: object) -> None:
        calls.append(("emergency-fence", now[0]))
        mode[0] = DataPlaneMode.BLOCKED
        guard_record()

    def shutdown_guard() -> dict[str, object]:
        calls.append(("shutdown-guard", now[0]))
        mode[0] = DataPlaneMode.BLOCKED
        guard_record()
        return {}

    runtime.repair_fence = physical_fence
    runtime.guard = shutdown_guard
    runtime.tunnel_step = lambda: consume("tunnel")
    runtime.controller.before_observe = lambda _checkpoint: consume("settlement")
    return SimpleNamespace(
        runtime=runtime,
        now=now,
        mode=mode,
        boot=boot,
        slow=slow,
        healthy=healthy,
        calls=calls,
        budgets=budgets,
        repair=repair,
        guard_record=guard_record,
    )


@pytest.mark.parametrize("observation_seconds", [1.0, 1.3])
def test_active_repair_verification_precedes_competing_tunnel_observations(
    tmp_path: Path, observation_seconds: float
) -> None:
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_observation_remaining

    case = _pending_repair_verification_case(tmp_path)
    case.now[0] = 100.4  # The admitted effect completed within its original deadline.
    case.healthy[0] = True
    providers = case.runtime.snapshots.providers
    observations: list[tuple[str, float]] = []
    tunnel_calls: list[float] = []

    def delayed(stage: str, observe: Callable[[], Any]) -> Any:
        remaining = vm_ha_observation_remaining()
        duration = observation_seconds / 2
        case.now[0] += min(duration, remaining)
        if remaining <= duration:
            raise TimeoutError("fresh observation exhausted the admitted deadline")
        observations.append((stage, case.now[0]))
        return observe()

    case.runtime.snapshots.providers = replace(
        providers,
        cloud=lambda: delayed("cloud", providers.cloud),
        readiness=lambda: delayed("local", providers.readiness),
    )

    def tunnel_step() -> None:
        # The native tunnel selector obtains its own full authority/readiness
        # snapshot, which does not count toward component-repair confirmation.
        tunnel_calls.append(case.now[0])
        case.runtime.snapshots.observe()

    case.runtime.tunnel_step = tunnel_step
    for expected in (1, 2):
        case.runtime.step()
        repair = case.runtime.controller.checkpoints.load().repair_attempt
        assert repair is not None
        assert repair.healthy_observations == expected
        assert repair.operation_id == case.repair.operation_id
        assert repair.deadline_at == case.repair.deadline_at
        assert case.mode[0] is DataPlaneMode.ACTIVE
        case.now[0] += 0.25

    assert [stage for stage, _ in observations] == ["cloud", "local", "cloud", "local"]
    assert case.now[0] < case.repair.deadline_at - 1
    assert tunnel_calls == []
    assert [kind for kind, _ in case.calls] == ["repair-local-dataplane"]
    # Once both fresh confirmations exist, ordinary tunnel work resumes. The
    # consumed repair remains durable until the normal healthy reset interval.
    case.now[0] = 110
    case.runtime.step()
    assert tunnel_calls == [110]
    assert case.runtime.controller.checkpoints.load().repair_attempt is not None


@pytest.mark.parametrize(
    "repair_state", ["absent", "confirmed", "previous-boot", "passive", "fenced"]
)
def test_tunnel_work_runs_without_unfinished_active_repair(
    tmp_path: Path, repair_state: str
) -> None:
    case = _pending_repair_verification_case(tmp_path)
    checkpoint = case.runtime.controller.checkpoints.load()
    repair = case.repair
    if repair_state == "absent":
        repair = None
    elif repair_state == "confirmed":
        repair = replace(repair, healthy_since=100, healthy_observations=2)
    elif repair_state == "previous-boot":
        repair = replace(repair, boot_id="previous-boot")
    elif repair_state == "passive":
        repair = replace(repair, repair_mode=DataPlaneMode.PASSIVE)
    else:
        case.mode[0] = DataPlaneMode.BLOCKED
        case.guard_record()
    case.runtime.controller.checkpoints.save(
        replace(checkpoint, pending_action=None, repair_attempt=repair)
    )
    case.healthy[0] = True
    case.now[0] = 101
    tunnel_calls = []
    case.runtime.tunnel_step = lambda: tunnel_calls.append(case.now[0])
    case.runtime.step()
    assert tunnel_calls == [101]
    assert all(kind != "emergency-fence" for kind, _ in case.calls)


@pytest.mark.parametrize("stage", ["settlement", "cloud", "local"])
def test_pending_repair_verification_preserves_fencing_reserve(tmp_path: Path, stage: str) -> None:
    case = _pending_repair_verification_case(tmp_path)
    case.now[0] = 101
    case.slow[0] = stage
    with pytest.raises(TimeoutError):
        case.runtime.step()
    assert ("emergency-fence", 104) in case.calls
    assert case.calls.index(("emergency-fence", 104)) < case.calls.index(("shutdown-guard", 104))
    assert (stage, 3) in case.budgets
    assert case.runtime.controller.checkpoints.load().repair_attempt == case.repair
    assert [name for name, _ in case.calls].count("repair-local-dataplane") == 1


def test_expired_repair_verification_fences_before_any_new_observation(tmp_path: Path) -> None:
    case = _pending_repair_verification_case(tmp_path)
    case.now[0] = 104
    case.budgets.clear()
    with pytest.raises(TimeoutError):
        case.runtime.step()
    assert case.calls[1] == ("emergency-fence", 104)
    # Subsequent best-effort status reads happen only after the physical fence.
    assert case.calls[2] == ("shutdown-guard", 104)
    assert case.runtime.controller.checkpoints.load().repair_attempt == case.repair


def test_verified_repair_does_not_limit_later_healthy_observations(tmp_path: Path) -> None:
    case = _pending_repair_verification_case(tmp_path)
    case.healthy[0] = True
    for now in (101, 102):
        case.now[0] = now
        case.runtime.step()
    assert case.runtime.controller.checkpoints.load().repair_attempt.healthy_observations == 2
    case.now[0] = 170
    case.budgets.clear()
    case.runtime.step()
    assert ("cloud", 30) in case.budgets
    assert case.runtime.controller.checkpoints.load().repair_attempt is None
    assert all(name != "emergency-fence" for name, _ in case.calls)


def test_fenced_repair_does_not_reapply_expired_observation_budget(tmp_path: Path) -> None:
    case = _pending_repair_verification_case(tmp_path)
    case.mode[0] = DataPlaneMode.BLOCKED
    case.guard_record()
    case.now[0] = 110
    case.budgets.clear()
    case.runtime.step()
    assert ("cloud", 30) in case.budgets
    assert all(name != "emergency-fence" for name, _ in case.calls)


@pytest.mark.parametrize("parent_kind", ["cloud", "local"])
def test_repair_verification_inherits_stricter_parent_budget(
    tmp_path: Path, parent_kind: str
) -> None:
    from contextlib import nullcontext

    from nebius_vpngw.agent.local_commands import CURRENT, CommandBudget
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_observation_budget

    case = _pending_repair_verification_case(tmp_path)
    case.now[0] = 101
    case.slow[0] = "cloud"
    parent = CommandBudget(102) if parent_kind == "local" else None
    token = CURRENT.set(parent)
    context = (
        vm_ha_observation_budget(seconds=1, clock=lambda: case.now[0])
        if parent_kind == "cloud"
        else nullcontext()
    )
    try:
        with pytest.raises(TimeoutError), context:
            case.runtime.step()
        assert CURRENT.get() is parent
    finally:
        CURRENT.reset(token)
    assert ("emergency-fence", 102) in case.calls
    assert ("cloud", 1) in case.budgets
    assert case.runtime.controller.checkpoints.load().repair_attempt == case.repair


def test_prior_boot_repair_does_not_inherit_old_monotonic_deadline(tmp_path: Path) -> None:
    case = _pending_repair_verification_case(tmp_path)
    case.boot[0] = "boot-next"
    case.mode[0] = DataPlaneMode.BLOCKED
    case.guard_record()
    case.now[0] = 1000
    case.budgets.clear()
    case.runtime.step()
    assert ("cloud", 30) in case.budgets
    assert all(name != "emergency-fence" for name, _ in case.calls)


def test_blocked_guard_intent_does_not_replace_current_kernel_fence(tmp_path: Path) -> None:
    case = _pending_repair_verification_case(tmp_path)
    # Normal mode changes revoke the guard before their physical sysctl write.
    (tmp_path / "guard.json").write_text(
        json.dumps(
            {
                "guard_boot_id": "boot-a",
                "data_plane_mode": "blocked",
            }
        )
    )
    case.now[0] = 101
    case.slow[0] = "cloud"
    with pytest.raises(TimeoutError):
        case.runtime.step()
    assert ("emergency-fence", 104) in case.calls
    assert case.runtime.controller.checkpoints.load().repair_attempt == case.repair


@pytest.mark.parametrize("outcome", ["unavailable", "late", "unknown"])
def test_unproven_kernel_fence_preserves_original_repair_deadline(
    tmp_path: Path, outcome: str
) -> None:
    from nebius_vpngw.agent.local_commands import CURRENT

    case = _pending_repair_verification_case(tmp_path)
    case.mode[0] = DataPlaneMode.BLOCKED
    case.guard_record()
    case.now[0] = 104
    observed = []

    def unproven_fence():
        budget = CURRENT.get()
        observed.append(budget.deadline - case.now[0])
        if outcome == "unavailable":
            raise RuntimeError("kernel state unavailable")
        if outcome == "late":
            case.now[0] = budget.deadline
            return DataPlaneMode.BLOCKED
        return None

    case.runtime.snapshots.providers = replace(
        case.runtime.snapshots.providers, data_plane=unproven_fence
    )
    with pytest.raises(TimeoutError):
        case.runtime.step()
    assert observed[0] == pytest.approx(0.05)
    assert case.calls[1][0] == "emergency-fence"
    assert case.calls[1][1] <= 104.05
    assert CURRENT.get() is None
    assert case.runtime.controller.checkpoints.load().repair_attempt == case.repair


@pytest.fixture
def pending_completion(tmp_path):
    def prepare(intent="planned-failback", role="active", committed=False):
        config = _runtime_config() if role == "active" else _passive_runtime_config()
        owner = "node-a" if role == "active" else "node-b"
        peer = "node-b" if role == "active" else "node-a"
        policy = AutoHealingPolicyStore(tmp_path).initialize(
            cluster_id="cluster-a",
            node_id=owner,
            peer_node_id=peer,
            generation_id="a" * 64,
            updated_at=10.0,
        )
        certificate = PolicyAgreementStore(tmp_path).capture(
            policy=policy,
            heartbeat=PeerHeartbeat(
                cluster_id="cluster-a",
                node_id=peer,
                boot_id="peer-boot",
                sequence=1,
                sent_at="1970-01-01T00:00:10Z",
                configured_role="passive" if role == "active" else "active",
                observed_owner_id=owner,
                generation_id="a" * 64,
                mtls_epoch=1,
                certificate_fingerprint="d" * 64,
                digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
                service_healthy=True,
                route_ready=True,
                promotion_ready=False,
                auto_healing_policy_state="enabled",
                auto_healing_policy_digest=policy.decision_digest,
            ),
            captured_at=10.0,
        )
        store = StandbyRestorationStore(tmp_path)
        source = {
            "planned-failback": RestorationSource.PLANNED_FAILBACK,
            "planned-failover": RestorationSource.PLANNED_FAILOVER,
            "automatic-failover": RestorationSource.AUTOMATIC_FAILOVER,
        }[intent]
        store.arm(
            source=source,
            certificate=certificate,
            owner_node_id=owner,
            former_owner_node_id=peer,
            allocation_id="allocation-a",
            generation_id="a" * 64,
            digests=certificate.digests,
            request_fingerprint=None if intent == "automatic-failover" else "e" * 64,
            first_operation_id="first-effect",
            updated_at=10.0,
        )
        lineage = {
            **_automatic_lineage(),
            "intent": intent,
            "candidate_node_id": owner,
            "former_owner_node_id": peer,
            "first_operation_id": "first-effect",
            "started_at": 10.0,
        }
        receipt = {
            **_promotion_receipt(owner=owner),
            "intent": intent,
            "former_owner_node_id": peer,
            "committed_at": 20.0,
            "common_cutover_seconds": 10.0,
        }
        receipt["receipt_id"] = promotion_receipt_id_v1(
            allocation_id="allocation-a",
            first_operation_id="first-effect",
            generation_id="a" * 64,
            intent=intent,
            owner_node_id=owner,
            ownership_epoch="9",
            route_operation_id=receipt["route_operation_id"],
        )
        (tmp_path / "promotion-receipt.json").write_text(json.dumps(receipt))
        (tmp_path / "transfer-lineage.json").write_text(json.dumps(lineage))
        (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}))
        if committed:
            store.commit(receipt=receipt, updated_at=20.0)
            store.accept_start(
                receipt_id=receipt["receipt_id"],
                stopped_revision="revision-8",
                rearm_operation_id="rearm-operation",
                updated_at=21.0,
            )
            store.mark_running(receipt_id=receipt["receipt_id"], updated_at=22.0)
        cloud = CloudObservation(
            True, "allocation-a", owner, peer, ComputeState.RUNNING, True, True, True, "9"
        )
        adapter = VMHASnapshotAdapter(
            config=config,
            providers=VMHASnapshotProviders(
                peer=lambda: (None, None),
                readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
                cloud=lambda: cloud,
                data_plane=lambda: DataPlaneMode.ACTIVE,
                routes=lambda: None,
                transfer_intent=_typed_transfer_intent_provider(state_dir=tmp_path, config=config),
            ),
            state_dir=tmp_path,
            clock=lambda: 5.0,
            boot_id=lambda: "boot-a",
        )
        return config, store, cloud, adapter

    return prepare


@pytest.mark.parametrize(
    "intent,role",
    [
        ("planned-failback", "active"),
        ("planned-failover", "passive"),
        ("automatic-failover", "active"),
        ("automatic-failover", "passive"),
    ],
)
@pytest.mark.parametrize("committed", [False, True])
@pytest.mark.parametrize("contended", [False, True])
def test_committed_transfer_recovers_with_rearmed_peer_and_backward_clock(
    tmp_path, pending_completion, intent, role, committed, contended
):
    config, store, cloud, adapter = pending_completion(intent, role, committed)
    receipt_path = tmp_path / "promotion-receipt.json"
    lineage_path = tmp_path / "transfer-lineage.json"
    receipt_bytes, lineage_bytes = receipt_path.read_bytes(), lineage_path.read_bytes()
    descriptor = (
        _acquire_rearm_lock(tmp_path / REARM_LOCK_PATH.name, timeout_seconds=0)
        if contended
        else None
    )
    try:
        snapshot = adapter.observe()
        assert snapshot.transfer_completion_recorded
        assert snapshot.transfer_intent is None
        assert not snapshot.transfer_effect_started
        assert receipt_path.read_bytes() == receipt_bytes
        if contended:
            assert lineage_path.read_bytes() == lineage_bytes
        else:
            assert not lineage_path.exists()
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if contended:
        assert adapter.observe().transfer_completion_recorded
        assert not lineage_path.exists()
    record = store.load()
    assert record.phase is (RestorationPhase.RUNNING if committed else RestorationPhase.COMMITTED)
    assert receipt_path.read_bytes() == receipt_bytes


@pytest.mark.parametrize(
    "field,value",
    [
        ("first_operation_id", "other-effect"),
        ("intent", "automatic-failover"),
        ("generation_id", "f" * 64),
    ],
)
def test_completion_refuses_foreign_lineage(tmp_path, pending_completion, field, value):
    from nebius_vpngw.agent.main import _recover_committed_transfer

    config, store, cloud, adapter = pending_completion()
    path = tmp_path / "transfer-lineage.json"
    record = json.loads(path.read_text())
    record[field] = value
    path.write_text(json.dumps(record))
    before = path.read_bytes()
    if field == "generation_id":
        with pytest.raises(ValueError):
            _recover_committed_transfer(
                state_dir=tmp_path, config=config, cloud=cloud, node_id="node-a"
            )
    else:
        assert not _recover_committed_transfer(
            state_dir=tmp_path, config=config, cloud=cloud, node_id="node-a"
        )
    assert path.read_bytes() == before
    assert store.load().phase is RestorationPhase.ARMED


@pytest.mark.parametrize(
    "intent,role",
    [
        ("planned-failback", "active"),
        ("planned-failover", "passive"),
        ("automatic-failover", "active"),
    ],
)
@pytest.mark.parametrize("blocker", ["lock", "commit_io", "unlink_io", "missing_authorization"])
def test_committed_cleanup_blockers_preserve_real_controller_forwarding(
    tmp_path, pending_completion, monkeypatch, intent, role, blocker
):
    from nebius_vpngw.agent import main

    config, store, cloud, adapter = pending_completion(intent, role)
    receipt_path = tmp_path / "promotion-receipt.json"
    original_receipt = receipt_path.read_bytes()
    receipt = json.loads(original_receipt)
    context = RouteReconciliationContext(
        owner_node_id=receipt["owner_node_id"],
        allocation_id="allocation-a",
        ownership_epoch="9",
        generation_id="a" * 64,
        digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        route_runtime_id=adapter.route_runtime_id,
        operation_id=receipt["route_operation_id"],
    )
    adapter.providers = replace(
        adapter.providers, routes=lambda: context, established_routes=lambda: context
    )
    checkpoints = VMHACheckpointFileStore(tmp_path / "controller-checkpoint.json")
    calls = []
    controller = RecoverableController(
        policy=VMHAController(peer_timeout_seconds=5, suspicion_seconds=1),
        snapshots=adapter,
        checkpoints=checkpoints,
        effects=SimpleNamespace(apply=calls.append),
    )
    authorization = tmp_path / RESTORATION_AUTHORIZATION_FILENAME
    saved_authorization = authorization.read_bytes()

    def unavailable(*args, **kwargs):
        raise OSError("bookkeeping unavailable")

    descriptor = None
    with monkeypatch.context() as patch:
        if blocker == "lock":
            descriptor = _acquire_rearm_lock(tmp_path / REARM_LOCK_PATH.name, timeout_seconds=0)
        elif blocker == "commit_io":
            patch.setattr(StandbyRestorationStore, "commit", unavailable)
        elif blocker == "unlink_io":
            patch.setattr(main, "_durably_unlink", unavailable)
        else:
            authorization.unlink()
        try:
            decision = controller.step()
            assert decision.action is None
            assert decision.forwarding_enabled
            assert not calls
            assert receipt_path.read_bytes() == original_receipt
            assert (
                decision.checkpoint.established_ownership_context
                == adapter.observe().ownership_context
            )
        finally:
            if descriptor is not None:
                os.close(descriptor)
    if blocker == "missing_authorization":
        # Missing authorization is never reconstructed by product recovery.
        assert not authorization.exists()
        if intent == "automatic-failover":
            return  # Existing automatic policy deliberately discards unusable authorization.
        authorization.write_bytes(saved_authorization)
    # Reconstruct the controller against durable evidence, as after process restart.
    controller = RecoverableController(
        policy=VMHAController(peer_timeout_seconds=5, suspicion_seconds=1),
        snapshots=adapter,
        checkpoints=VMHACheckpointFileStore(checkpoints.path),
        effects=SimpleNamespace(apply=calls.append),
    )
    decision = controller.step()
    assert decision.action is None and decision.forwarding_enabled and not calls
    assert not (tmp_path / "transfer-lineage.json").exists()
    assert receipt_path.read_bytes() == original_receipt


@pytest.mark.parametrize("changed", ["epoch", "receipt_swap", "lineage_swap"])
def test_completion_rejects_changed_epoch_or_evidence_under_lock(
    tmp_path, pending_completion, monkeypatch, changed
):
    from nebius_vpngw.agent import main, vm_ha_rearm

    config, store, cloud, adapter = pending_completion()
    if changed == "epoch":
        assert not main._recover_committed_transfer(
            state_dir=tmp_path,
            config=config,
            cloud=replace(cloud, ownership_epoch="10"),
            node_id="node-a",
        )
    else:
        acquire = vm_ha_rearm._acquire_rearm_lock
        path = tmp_path / (
            "promotion-receipt.json" if changed == "receipt_swap" else "transfer-lineage.json"
        )

        def swap(*args, **kwargs):
            descriptor = acquire(*args, **kwargs)
            value = json.loads(path.read_text())
            value["committed_at" if changed == "receipt_swap" else "started_at"] += 1
            path.write_text(json.dumps(value))
            return descriptor

        monkeypatch.setattr(vm_ha_rearm, "_acquire_rearm_lock", swap)
        with pytest.raises(ValueError, match="changed under"):
            main._recover_committed_transfer(
                state_dir=tmp_path, config=config, cloud=cloud, node_id="node-a"
            )
    assert (tmp_path / "transfer-lineage.json").exists()
    assert store.load().phase is RestorationPhase.ARMED


@pytest.mark.parametrize("corruption", ["malformed", "foreign"])
def test_service_step_defers_invalid_planned_restoration_after_exact_completion(
    tmp_path, pending_completion, corruption
):
    from nebius_vpngw.agent.main import VMHAControllerRuntime

    config, store, cloud, adapter = pending_completion()
    context = RouteReconciliationContext(
        owner_node_id="node-a",
        allocation_id="allocation-a",
        ownership_epoch="9",
        generation_id="a" * 64,
        digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        route_runtime_id=adapter.route_runtime_id,
        operation_id="route-effect",
    )
    adapter.providers = replace(
        adapter.providers, routes=lambda: context, established_routes=lambda: context
    )
    authorization = tmp_path / RESTORATION_AUTHORIZATION_FILENAME
    if corruption == "malformed":
        authorization.write_text("{")
    else:
        value = json.loads(authorization.read_text())
        value["cluster_id"] = "foreign"
        authorization.write_text(json.dumps(value))
    evidence = {
        name: (tmp_path / name).read_bytes()
        for name in (
            "promotion-receipt.json",
            "transfer-lineage.json",
            RESTORATION_AUTHORIZATION_FILENAME,
        )
    }
    effects = []
    controller = VMHAControllerRuntime(
        snapshots=adapter,
        effects=SimpleNamespace(apply=effects.append),
        checkpoints=VMHACheckpointFileStore(tmp_path / "controller-checkpoint.json"),
        status_path=tmp_path / "status.json",
        guard=lambda: effects.append("guard"),
    )
    ports = SimpleNamespace(
        local=SimpleNamespace(node_id="node-a", role=ConfiguredRole.ACTIVE),
        install_shutdown_guard=lambda **kwargs: effects.append("shutdown-guard"),
        data_plane=SimpleNamespace(),
    )
    runtime = DefaultVMHAControllerRuntime(
        controller,
        ports,
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        config=config,
        transfer_lineage_path=tmp_path / "transfer-lineage.json",
        promotion_receipt_path=tmp_path / "promotion-receipt.json",
        clock=lambda: 30.0,
    )
    # Already-running owner; peer transport is outside this filesystem recovery test.
    runtime.started_guarded = True
    runtime.active_reconcile_requested = True
    runtime._start_peer_listener = lambda: None
    runtime.publisher = SimpleNamespace(
        start=lambda: None, check=lambda: None, progress=lambda value: None
    )
    adapter.observation_observer = lambda snapshot: None
    for _ in range(2):
        status = runtime.step()
        assert status["data_plane_mode"] == "active" and status["pending_operation_id"] is None
        assert adapter.last_snapshot.data_plane_mode is DataPlaneMode.ACTIVE
        assert not effects
        assert {name: (tmp_path / name).read_bytes() for name in evidence} == evidence


def test_controller_status_merges_injected_peer_send_health(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"vm_ha": _runtime_config()}), encoding="utf-8")
    cloud = CloudObservation(
        True,
        "allocation-a",
        "node-b",
        "node-b",
        ComputeState.RUNNING,
        False,
        False,
        False,
        "7",
        former_attachment_exact=True,
        candidate_attachment_absent=True,
    )
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "boot-a", "data_plane_mode": "passive"}),
        encoding="utf-8",
    )
    runtime = build_vm_ha_controller_runtime(
        config_path=config_path,
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.PASSIVE,
            routes=lambda: None,
        ),
        handlers={kind: (lambda _action: None) for kind in ActionKind},
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )
    runtime.heartbeat_send_status = lambda: {
        "peer_send_last_success_age_seconds": None,
        "peer_send_last_error_age_seconds": 2.0,
        "peer_send_error_kind": "unreachable",
        "peer_send_consecutive_failures": 12,
    }

    _run_vm_ha_controller(runtime, once=True, config_path=config_path)

    heartbeat = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))["heartbeat"]
    assert heartbeat["schema_version"] == 6
    assert heartbeat["peer_v6_fresh"] is False
    assert heartbeat["peer_send_error_kind"] == "unreachable"
    assert heartbeat["peer_send_consecutive_failures"] == 12
    assert heartbeat["peer_send_last_error_age_seconds"] == 2.0
    assert heartbeat["peer_send_last_success_age_seconds"] is None


def test_default_runtime_injects_publisher_send_health(tmp_path: Path) -> None:
    class Peer:
        def prepare(self, heartbeat):
            return heartbeat

        def send(self, _heartbeat: object, *, timeout_seconds=2.0) -> None:
            return None

        def poll(self, *, timeout_seconds: float) -> None:
            raise PeerTransportError(f"fixture timeout {timeout_seconds}")

    class Ports:
        local = type("Local", (), {"role": type("Role", (), {"value": "passive"})()})()
        peer_runtime = Peer()

        def heartbeat(self, **_kwargs: object) -> object:
            return object()

        def install_shutdown_guard(self, *, boot_id: str) -> None:
            return None

        def close(self) -> None:
            return None

        def sample_local_health(self, **kwargs):
            raise RuntimeError("fixture local health unavailable")

    class Controller:
        controller = SimpleNamespace(effects=SimpleNamespace())
        snapshots = SimpleNamespace(
            observation_observer=lambda snapshot: None, clock=time.monotonic
        )

        def step(self) -> dict[str, object]:
            return {}

    runtime = DefaultVMHAControllerRuntime(  # type: ignore[arg-type]
        Controller(),
        Ports(),
        boot_id="boot-a",
        sequence_path=tmp_path / "sequence.json",
        guard_path=tmp_path / "guard.json",
        peer_retry_seconds=0.05,
        sleeper=lambda _seconds: None,
    )
    try:
        assert runtime.controller.heartbeat_send_status == runtime.publisher.send_status
        assert runtime.publisher.send_status() == {
            "peer_send_last_success_age_seconds": None,
            "peer_send_last_error_age_seconds": None,
            "peer_send_error_kind": None,
            "peer_send_consecutive_failures": 0,
        }
    finally:
        runtime.close(restore_guard=False)


@pytest.mark.parametrize("after_wait", ["passive", "active", "inhibited"])
def test_periodic_ha_maintenance_waits_for_transient_writer_and_rechecks_authority(
    tmp_path, monkeypatch, after_wait
):
    import fcntl
    import threading

    from nebius_vpngw import ha_repair
    from nebius_vpngw.agent import routing_guard

    state = tmp_path / "state"
    (state / "mtls").mkdir(parents=True)
    monkeypatch.setattr(routing_guard, "VM_HA_STATUS_PATH", state / "status.json")
    original_path = ha_repair.Path
    monkeypatch.setattr(
        ha_repair,
        "Path",
        lambda value: (
            tmp_path / "routes.lock"
            if str(value) == "/run/nebius-vpngw/fix-routes.lock"
            else original_path(value)
        ),
    )
    fd = os.open(state / "rearm.lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    released = threading.Event()

    def release():
        released.set()
        os.close(fd)

    timer = threading.Timer(0.3, release)
    checks = []
    effects = []

    def quiescent(_state):
        assert released.is_set()
        checks.append("fresh")

    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.auto_healing.require_auto_healing_writer_quiescent", quiescent
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._vm_ha_writer_inhibition_operation_id",
        lambda **kwargs: "pending" if after_wait == "inhibited" else None,
    )
    monkeypatch.setattr(routing_guard, "_vm_ha_route_maintenance_mode", lambda cfg: after_wait)
    monkeypatch.setattr(
        routing_guard,
        "enforce_vm_ha_passive_routing_hygiene_locked",
        lambda cfg: effects.append("passive"),
    )
    monkeypatch.setattr(
        routing_guard, "_enforce_routing_invariants_locked", lambda cfg: effects.append("active")
    )
    cfg = {
        "vm_ha": {
            "cluster_id": "cluster",
            "node": {"node_id": "a"},
            "generation": {"generation_id": "a" * 64},
        }
    }
    timer.start()
    try:
        routing_guard.enforce_periodic_routing_invariants(cfg)
    finally:
        timer.join()
    assert checks == ["fresh"]
    assert effects == ([] if after_wait == "inhibited" else [after_wait])
    # Every acquired descriptor was released, including the inhibited return.
    with ha_repair.writer_locks(state, deadline=time.monotonic() + 0.1):
        pass


def test_tunnel_authority_projection_is_fresh_and_preserves_full_publication(tmp_path):
    from dataclasses import replace

    events = []
    now = [10.0]
    owner = ["node-a"]
    apply_owner = [None]
    ready = [LocalReadiness(True, True, True, True, protection_ready=True)]
    guard = tmp_path / "guard.json"
    guard.write_text(json.dumps({"guard_boot_id": "boot-a"}))
    base = CloudObservation(
        True, "allocation-a", "node-a", "node-b", ComputeState.STOPPED, True, True, True, "7"
    )

    def cloud():
        events.append("cloud")
        now[0] += 1
        return replace(base, observed_owner_node_id=owner[0])

    def route(kind):
        events.append(kind)
        now[0] += 9  # Repeated route collection would expire confirmation proofs.
        return None

    published = []
    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=VMHASnapshotProviders(
            peer=lambda: (None, now[0]),
            readiness=lambda: ready[0],
            cloud=cloud,
            data_plane=lambda: DataPlaneMode.ACTIVE,
            routes=lambda: route("routes"),
            established_routes=lambda: route("established"),
            apply_lock_operation_id=lambda: apply_owner[0],
        ),
        state_dir=tmp_path,
        clock=lambda: now[0],
        boot_id=lambda: "boot-a",
    )
    adapter.observation_observer = published.append
    full = adapter.observe()
    assert events == ["cloud", "routes", "established"] and published == [full]
    events.clear()
    started = now[0]
    apply_owner[0] = "new-writer"
    ready[0] = LocalReadiness(False, False, False, False)
    guard.write_text(json.dumps({"guard_boot_id": "changed-boot"}))
    narrow = adapter.observe_tunnel_authority()
    assert events == ["cloud"] and now[0] - started == 1
    assert narrow.apply_locked and not narrow.readiness.service_healthy
    assert narrow.guard_boot_id == "changed-boot"
    assert narrow.peer_received_at == narrow.now == now[0]
    assert adapter.last_snapshot is full and published == [full]
    assert adapter.last_apply_operation_id is None
    assert narrow.routes_reconciled_context is None
    assert narrow.established_routes_context is None
    owner[0] = "node-b"
    assert adapter.observe_tunnel_authority().cloud.observed_owner_node_id == "node-b"
    assert events == ["cloud", "cloud"]
    assert adapter.last_snapshot is full and published == [full]
    events.clear()
    updated = adapter.observe()
    assert events == ["cloud", "routes", "established"]
    assert adapter.last_snapshot is updated and published == [full, updated]
    assert adapter.last_apply_operation_id == "new-writer"


@pytest.mark.parametrize("collector", ["routes", "established"])
@pytest.mark.parametrize(
    ("before", "after"),
    [(False, True), (True, False), (True, None)],
    ids=["hygiene-recovered", "hygiene-became-unsafe", "native-observation-lost"],
)
def test_snapshot_native_readiness_reflects_changes_during_route_collection(
    tmp_path: Path, collector: str, before: bool, after: bool | None
) -> None:
    """Slow cloud reads must not publish obsolete local safety observations."""
    native_hygiene = [before]
    now = [10.0]
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}))
    cloud = CloudObservation(
        True, "allocation-a", "node-a", "node-b", ComputeState.STOPPED, True, True, True, "7"
    )

    def route(kind):
        now[0] += 5
        if kind == collector:
            # Model DHCP/maintenance or native-read failure while the cloud
            # route observation is in flight, without altering controller state.
            native_hygiene[0] = after
        return None

    def readiness():
        value = native_hygiene[0]
        return LocalReadiness(
            True,
            True,
            True,
            True,
            protection_ready=True,
            routing_hygiene_ready=value is True,
            sample_complete=value is not None,
        )

    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=VMHASnapshotProviders(
            peer=lambda: (None, now[0]),
            readiness=readiness,
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.ACTIVE,
            routes=lambda: route("routes"),
            established_routes=lambda: route("established"),
        ),
        state_dir=tmp_path,
        clock=lambda: now[0],
        boot_id=lambda: "boot-a",
    )
    snapshot = adapter.observe()
    assert snapshot.readiness.routing_hygiene_ready is (after is True)
    assert snapshot.readiness.sample_complete is (after is not None)
    assert snapshot.readiness.promotion_ready is (after is True)


def test_snapshot_adapter_carries_route_refresh_evidence_from_the_route_sample(
    tmp_path: Path,
) -> None:
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}), encoding="utf-8")
    cloud = CloudObservation(
        True, "allocation-a", "node-a", "node-b", ComputeState.STOPPED, True, True, True, "7"
    )
    order: list[str] = []
    receipt: list[RouteReconciliationContext | None] = [None]

    def routes() -> RouteReconciliationContext | None:
        order.append("routes")
        return receipt[0]

    def refresh() -> bool:
        order.append("refresh")
        return True

    def readiness() -> LocalReadiness:
        order.append("readiness")
        return LocalReadiness(True, True, True, True, protection_ready=True)

    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=readiness,
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.ACTIVE,
            routes=routes,
            route_refresh_required=refresh,
        ),
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )

    snapshot = adapter.observe()
    assert snapshot.route_refresh_required is True
    # The evidence belongs to the route sample, read before native readiness.
    assert order.index("refresh") == order.index("routes") + 1
    assert order.index("refresh") < order.index("readiness")

    # A current receipt never also requests a refresh.
    receipt[0] = replace(snapshot.route_reconciliation_context, operation_id="route-op")
    assert adapter.observe().route_refresh_required is False


def test_snapshot_adapter_carries_an_unfinished_route_mutation_only_without_proof(
    tmp_path: Path,
) -> None:
    (tmp_path / "guard.json").write_text(json.dumps({"guard_boot_id": "boot-a"}), encoding="utf-8")
    cloud = CloudObservation(
        True, "allocation-a", "node-a", "node-b", ComputeState.STOPPED, True, True, True, "7"
    )
    receipt: list[RouteReconciliationContext | None] = [None]
    established: list[RouteReconciliationContext | None] = [None]
    recorded: list[RouteReconciliationContext | None] = [None]
    consulted: list[bool] = []

    def pending() -> RouteReconciliationContext | None:
        consulted.append(True)
        return recorded[0]

    adapter = VMHASnapshotAdapter(
        config=_runtime_config(),
        providers=VMHASnapshotProviders(
            peer=lambda: (None, None),
            readiness=lambda: LocalReadiness(True, True, True, True, protection_ready=True),
            cloud=lambda: cloud,
            data_plane=lambda: DataPlaneMode.ACTIVE,
            routes=lambda: receipt[0],
            established_routes=lambda: established[0],
            pending_route_mutation=pending,
        ),
        state_dir=tmp_path,
        clock=lambda: 10.0,
        boot_id=lambda: "boot-a",
    )
    snapshot = adapter.observe()
    assert snapshot.pending_route_mutation_context is None
    recorded[0] = replace(snapshot.route_reconciliation_context, operation_id="failed-refresh")
    carried = adapter.observe().pending_route_mutation_context
    assert carried is not None and carried.operation_id == "failed-refresh"

    # Either proof makes the record irrelevant to the decision: not consulted.
    proven = replace(snapshot.route_reconciliation_context, operation_id="route-op")
    for current, retained in ((proven, None), (None, proven)):
        receipt[0], established[0] = current, retained
        consulted.clear()
        assert adapter.observe().pending_route_mutation_context is None
        assert consulted == []


@pytest.mark.parametrize("prior_receipt", [False, True])
def test_owner_route_refresh_never_manufactures_transfer_lineage(
    tmp_path: Path, prior_receipt: bool
) -> None:
    # A passive-configured owner that took over by automatic failover. Its
    # in-place route refresh is not a transfer, even without a current receipt.
    if prior_receipt:
        receipt = _promotion_receipt(owner="node-b", epoch="9")
        receipt["generation_id"] = "f" * 64
        (tmp_path / "promotion-receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        "boot-a:7:reconcile-routes:node-b",
        "boot-a",
        "node-b",
        "allocation-a",
        "9",
        "a" * 64,
        DigestSet("a" * 64, "b" * 64, "c" * 64),
        takeover_fence_required=False,
    )
    owner = CloudObservation(
        True, "allocation-a", "node-b", "node-a", ComputeState.RUNNING, True, True, True, "9"
    )
    snapshots = SimpleNamespace(
        last_snapshot=SimpleNamespace(
            transfer_intent=None,
            transfer_effect_started=False,
            configured_role=ConfiguredRole.PASSIVE,
            cluster_id="cluster-a",
            local_node_id="node-b",
            peer_node_id="node-a",
            data_plane_mode=DataPlaneMode.ACTIVE,
            cloud=owner,
            local_generation_id="a" * 64,
            local_digests=DigestSet("a" * 64, "b" * 64, "c" * 64),
        )
    )
    lineage_path = tmp_path / "transfer-lineage.json"

    _record_transfer_effect_lineage(
        action=action,
        snapshots=snapshots,
        config=_passive_runtime_config(),
        path=lineage_path,
    )

    assert not lineage_path.exists()
    assert (tmp_path / "promotion-receipt.json").exists() is prior_receipt
